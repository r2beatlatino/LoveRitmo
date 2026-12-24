"""Lo que el equipo puede hacer con el servidor en marcha: mirar, avisar, echar, cambiar monedas, nivel y
apodo, borrar (archivar) un personaje, poner o sacar bots en una sala, manejar la ropa (ropa.py) y las ranuras
y el archivo de personajes (ranuras.py). Lo usan el panel del Coordinador (panel.py) y los comandos de GM del
chat del juego (comandos.py).

Identificadores: el `id` de un personaje es el numero de su cuenta en este servidor (un personaje por
cuenta). Un Eñeños ID tiene hasta dos cuentas, una por ranura: la relacion es la tabla enenos_ranuras de la
base de cuentas.

Cambios en vivo (si el jugador esta conectado):
  - monedas (cash, cash adicional, Beat, puntos R, corazones): el 136 con los saldos absolutos le llega al
    momento (el mismo paquete que la tienda o el altavoz).
  - experiencia: si esta en la sala de espera y se SUMA, el 254 sub 5 (el de la caja de la suerte) se la
    suma en pantalla. Si no, queda guardada y se ve al volver a entrar.
  - nivel y apodo: quedan guardados al momento (la proxima cancion ya parte de ellos), pero el juego los
    muestra al volver a entrar.
Toda accion que cambia algo queda en auditoria.py con quien la pidio.
"""
import os
import struct
import time

from servidor.gestion.auditoria import Auditoria, limpio
from servidor.gestion.permisos import Permisos
from servidor.gestion.ranuras import MOTIVO_PANEL, Ranuras
from servidor.gestion.ropa import Ropa
from servidor.juego import rooms as rooms_module
from servidor.juego import shout

TOPE = 2147483647
# id para el panel, nombre, campo de character_settings (la experiencia vive en la misma tabla)
MONEDAS = (("cash", "Cash", "cash"), ("bonus_cash", "Cash adicional", "bonus_cash"), ("beat", "Beat", "beat"),
           ("points", "Puntos R", "points"), ("hearts", "Corazones", "hearts"), ("exp", "Experiencia", "experience"))
CAMPO = {mid: campo for mid, _, campo in MONEDAS}
PARTES = ("Pelo", "Cara", "Torso", "Pantalón", "Zapatos")
BOTS_MAX = 5
TOPE_BUSCAR = 50
AVISO_MAX = 120
NOMBRE_AVISO = b"Aviso"


class GestionError(Exception):
    """Codigo HTTP y texto para el panel (o el chat), en español neutro, de usted."""

    def __init__(self, codigo, texto):
        super().__init__(texto)
        self.codigo = codigo
        self.texto = texto


def entero(valor, nombre, minimo=None, maximo=None):
    """Entero de un cuerpo JSON (numero o texto con digitos). Booleanos y decimales no valen."""
    if isinstance(valor, bool) or valor is None:
        raise GestionError(400, f"Indique {nombre}.")
    if isinstance(valor, str):
        texto = valor.strip()
        if not texto or not (texto.isdigit() or (texto[0] in "+-" and texto[1:].isdigit())) or len(texto) > 15:
            raise GestionError(400, f"{nombre[0].upper() + nombre[1:]}: debe ser un número entero.")
        valor = int(texto)
    if not isinstance(valor, int):
        raise GestionError(400, f"{nombre[0].upper() + nombre[1:]}: debe ser un número entero.")
    if (minimo is not None and valor < minimo) or (maximo is not None and valor > maximo):
        raise GestionError(400, f"{nombre[0].upper() + nombre[1:]}: debe estar entre {minimo} y {maximo}.")
    return valor


class Gestion(Ropa, Ranuras):
    def __init__(self, server, version="", clock=time.time):
        self.server = server
        self.version = version
        self.clock = clock
        self.inicio = clock()
        self.auditoria = Auditoria(server.characters.connection, lambda *a, **k: server.event(*a, **k), clock)
        self.preparar_archivo()
        # Copia de seguridad antes de borrar (archivar) un personaje: run() la conecta con las copias del servidor.
        self.copia = None
        # Quien es GM en el chat: lo asigna el Coordinador (permisos.py); sin el, la lista gm_enenos.
        config = getattr(server, "config", None) or {}
        self.permisos = Permisos(config.get("permisos_url"), os.environ.get("R2_CUENTAS_FICHA_INTERNA"), config.get("enenos_game"))

    # --- ayudas ---------------------------------------------------------------------------------
    @property
    def characters(self):
        return self.server.characters

    @property
    def accounts(self):
        return self.server.accounts

    def enenos(self):
        """{cuenta: Eñeños ID}."""
        getter = getattr(self.accounts, "enenos_ids", None)
        return getter() if getter else {}

    def enenos_de(self, cuenta):
        getter = getattr(self.accounts, "enenos_id", None)
        return getter(cuenta) if getter else None

    def nick(self, cuenta):
        return bytes(self.server.player_name(cuenta)).decode("cp1252", errors="replace")

    def existe(self, cuenta):
        if self.characters.get(cuenta) is not None:
            return True
        username = getattr(self.accounts, "username", None)
        return bool(username and username(cuenta))

    def cuenta(self, valor):
        """La cuenta de un id del panel; 404 si no existe."""
        if isinstance(valor, str) and valor.strip().isdigit() and len(valor.strip()) <= 12:
            valor = int(valor.strip())
        if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0 or not self.existe(valor):
            raise GestionError(404, "No se encontró el personaje indicado.")
        return valor

    def con_personaje(self, cuenta):
        if self.characters.get(cuenta) is None:
            raise GestionError(409, "Ese jugador todavía no creó su personaje.")
        return self.characters.profile(cuenta)

    def conectado(self, cuenta):
        writer = self.server.online.get(cuenta)
        return writer is not None and not writer.is_closing() and cuenta in self.server.lobby.members

    def donde(self, cuenta):
        room = self.server.rooms.room_of(cuenta)
        if room is None:
            return "lobby"
        seat = room.seat_of(cuenta)
        if seat is not None and seat.group == 1:
            return f"sala {room.id} (mirando)"
        return f"sala {room.id} (jugando)" if room.session.started else f"sala {room.id}"

    def ip(self, cuenta):
        from servidor.comun.red import normal_ip
        writer = self.server.online.get(cuenta)
        peer = writer.get_extra_info("peername") if writer is not None else None
        return normal_ip(peer[0]) if peer else None

    def _en_sala(self, cuenta, profile):
        """Lo que la sala tiene guardado del jugador (34 y premios) sigue el nivel y la XP nuevos."""
        room = self.server.rooms.room_of(cuenta)
        seat = room.seat_of(cuenta) if room is not None else None
        if seat is None:
            return None, None
        seat.level, seat.experience = profile["level"], max(1, profile["experience"])
        human = room.session.humans.get(seat.slot) if seat.group == 0 else None
        if human is not None:
            human["level"], human["experience"] = profile["level"], profile["experience"]
        return room, seat

    def apariencia(self, cuenta):
        from servidor.juego.avatar_inventory import character_form
        prendas = self.characters.current_appearance(cuenta)
        try:
            forma = character_form(prendas)
        except (OSError, ValueError, KeyError):
            forma = None
        sexo = None if forma is None else ("f" if forma.endswith("Female") else "m")
        return {"cuerpo": forma, "sexo": sexo, "prendas": [{"parte": parte, "id": sn} for parte, sn in zip(PARTES, prendas)]}

    # --- lectura ----------------------------------------------------------------------------------
    def salud(self):
        salas = list(self.server.rooms.rooms.values())
        uptime = max(0, int(self.clock() - self.inicio))
        dias, resto = divmod(uptime, 86400)
        horas, resto = divmod(resto, 3600)
        detalle = [
            {"nombre": "Versión", "valor": self.version or "-"},
            {"nombre": "Entorno", "valor": (self.server.config or {}).get("environment") or "local"},
            {"nombre": "Salas abiertas", "valor": len(salas)},
            {"nombre": "Salas en partida", "valor": sum(1 for room in salas if room.session.started)},
            {"nombre": "Bots en salas", "valor": sum(room.session.bot_count for room in salas)},
            {"nombre": "Tiempo activo", "valor": (f"{dias}d " if dias else "") + f"{horas}h {resto // 60}m"},
        ]
        return {"en_linea": True, "jugando": self.server.online_count(), "detalle": detalle}

    def conectados(self):
        ranuras = self.ranuras_por_cuenta()
        filas = []
        for cuenta, member in list(self.server.lobby.members.items()):
            eid, ranura = ranuras.get(cuenta, (None, None))
            fila = {"id": cuenta, "nick": self.nick(cuenta), "enenos_id": eid, "ranura": ranura, "donde": self.donde(cuenta),
                    "desde": int(getattr(member, "since", 0) or 0)}
            ip = self.ip(cuenta)
            if ip:
                fila["ip"] = ip
            filas.append(fila)
        filas.sort(key=lambda f: (f["desde"], f["id"]))
        return {"filas": filas}

    def resumen(self, cuenta):
        if self.characters.get(cuenta) is None:
            return "Sin personaje"
        p = self.characters.profile(cuenta)
        return f"Nivel {p['level']} · Beat {p['beat']} · Cash {p['cash']} · Corazones {p['hearts']}"

    def buscar(self, q):
        q = str(q or "").strip()
        texto = q.casefold().lstrip("#")
        numero = texto[1:] if texto.startswith("e") and texto[1:].isdigit() else texto
        ranuras = self.ranuras_por_cuenta()
        nombres = {cuenta: bytes(creation[:20]).split(b"\0", 1)[0].decode("cp1252", errors="replace")
                   for cuenta, creation in self.characters.connection.execute("SELECT account, creation FROM characters")}
        # Un Eñeños ID puede tener dos cuentas (una por ranura): salen las dos, cada una con su ranura.
        cuentas = sorted(set(nombres) | set(ranuras))
        conectados = set(self.server.lobby.members)
        filas = []
        for cuenta in cuentas:
            nick = nombres.get(cuenta, "")
            eid, ranura = ranuras.get(cuenta, (None, None))
            if texto and not ((texto in nick.casefold()) or texto == str(cuenta) or (eid is not None and numero == str(eid))):
                continue
            filas.append({"id": cuenta, "nick": nick, "enenos_id": eid, "ranura": ranura, "conectado": cuenta in conectados,
                          "resumen": self.resumen(cuenta)})
            if len(filas) >= TOPE_BUSCAR:
                break
        return {"filas": filas}

    def ficha(self, valor):
        cuenta = self.cuenta(valor)
        conectado = self.conectado(cuenta)
        campos = []
        monedas = {}
        eid, ranura = self.ranura_de(cuenta) or (None, None)
        archivo = self.archivo_de(cuenta)
        if archivo is not None:
            eid, ranura = archivo["enenos_id"], None
        datos = {"id": cuenta, "nick": self.nick(cuenta), "enenos_id": eid, "ranura": ranura, "conectado": conectado,
                 "archivado": archivo is not None}
        if archivo is not None:
            import datetime
            fecha = datetime.datetime.fromtimestamp(archivo["archivado"]).strftime("%Y-%m-%d %H:%M")
            datos["nick"] = archivo["nombre"]
            campos.append({"nombre": "Personaje", "valor": f"Archivado el {fecha} por {archivo['quien']}: {archivo['motivo']}"
                           + (f" (estaba en la ranura {archivo['ranura']})" if archivo["ranura"] else "")})
        elif self.characters.get(cuenta) is None:
            campos.append({"nombre": "Personaje", "valor": "Sin crear"})
        else:
            p = self.characters.profile(cuenta)
            apariencia = self.apariencia(cuenta)
            cuerpos = {"Form_00": "Cuerpo 1", "Form_01": "Cuerpo 2", "Form_02": "Cuerpo 3", "Form_03": "Cuerpo 4"}
            cuerpo = apariencia["cuerpo"]
            texto_cuerpo = "Sin catálogo de ropa" if cuerpo is None else (
                cuerpos.get(cuerpo[:7], cuerpo[:7]) + (" (chica)" if apariencia["sexo"] == "f" else " (chico)"))
            titulos, _ = self.characters.titles(cuenta)
            pareja = self.server.couples.partner(cuenta)
            fam = self.server.fams.tag(cuenta)
            campos += [
                {"nombre": "Nivel", "valor": p["level"]},
                {"nombre": "Experiencia", "valor": p["experience"]},
                {"nombre": "Cuerpo", "valor": texto_cuerpo},
                {"nombre": "Ropa puesta", "valor": " · ".join(f"{x['parte']} {x['id']}" for x in apariencia["prendas"])},
                {"nombre": "Títulos", "valor": ", ".join(str(t) for t in titulos if t) or "-"},
                {"nombre": "Pareja", "valor": self.nick(pareja) if pareja else "-"},
                {"nombre": "Fam", "valor": bytes(fam[1]).split(b"\0", 1)[0].decode("cp1252", errors="replace") if fam else "-"},
            ]
            monedas = {mid: p[campo] for mid, _, campo in MONEDAS}
            datos["apariencia"] = apariencia
            try:
                datos["inventario"] = self.inventario(cuenta)
            except (OSError, ValueError, KeyError):
                datos["inventario"] = []
        if conectado:
            campos.append({"nombre": "Ubicación", "valor": self.donde(cuenta)})
        hasta = getattr(self.accounts, "banned_until", None)
        if hasta is not None:
            datos["baneado"] = hasta(cuenta) > self.clock()
        datos.setdefault("inventario", [])
        datos.update(campos=campos, monedas=monedas, movimientos=self.auditoria.de(cuenta))
        return datos

    def salas(self):
        filas = []
        for room in sorted(self.server.rooms.rooms.values(), key=lambda r: r.id):
            session = room.session
            dueno = room.master_seat()   # None en un Beat Lounge vacio (salas 301 y 302)
            filas.append({"sala": room.id, "nombre": bytes(session.room_name).decode("cp1252", errors="replace"),
                          "modo": session.mode, "jugadores": len(room.seats), "espectadores": len(room.watchers),
                          "bots": session.bot_count, "libres": sum(1 for s in range(session.CAPACITY)
                                                                    if s not in room.occupied() and s not in room.closed),
                          "en_partida": bool(session.started), "con_clave": room.has_password(),
                          "dueno": self.nick(dueno.account) if dueno is not None else "",
                          "precision": sorted({p["accuracy"] for p in session.bots.values()})})
        return {"filas": filas}

    # --- avisar y echar -------------------------------------------------------------------------
    def paquete_aviso(self, texto):
        datos = texto.encode("cp1252", errors="replace")[:AVISO_MAX]
        # 561 FF (difusion del altavoz): alcance 1 = rotulo grande para todos, categoria 0 = «Mensaje de anuncio».
        return shout.SC_MEGAPHONE, shout.encode_broadcast(NOMBRE_AVISO, shout.SCOPE_SERVER, 0, 0, datos)

    async def aviso(self, texto, a, valor, quien, origen="panel"):
        texto = limpio(texto, 500)
        if not texto:
            raise GestionError(400, "Indique el texto del aviso.")
        if a not in ("todos", "uno"):
            raise GestionError(400, "Indique un destino válido («todos» o «uno»).")
        paquete = self.paquete_aviso(texto)
        if a == "todos":
            destinos, cuenta = list(self.server.lobby.members), None
        else:
            cuenta = self.cuenta(valor)
            destinos = [cuenta] if cuenta in self.server.lobby.members else []
        llego_a = 0
        for destino in destinos:
            llego_a += bool(await self.server.push(destino, *paquete))
        self.auditoria.anotar(quien, origen, "aviso", cuenta, f"aviso a {a} (llegó a {llego_a}): {texto}", llego_a=llego_a)
        return {"ok": True, "llego_a": llego_a}

    def horario(self):
        """El horario semanal de bonos (servidor/juego/bonus_schedule.py)."""
        return self.server.schedule.state()

    async def horario_guardar(self, datos, quien, origen="panel"):
        """Guarda {activo?, tipos?, dias?} o vuelve al de fabrica con {restablecer: true}. Se aplica al momento."""
        horario = self.server.schedule
        if datos.get("restablecer") is True:
            horario.restore()
            que = "horario de bonos: volvió al de fábrica"
        elif not {"activo", "tipos", "dias"} & set(datos):
            raise GestionError(400, "Indique qué cambiar del horario: activo, tipos o días.")
        else:
            try:
                horario.save(datos, limpio(quien) or "desconocido")
            except ValueError as error:
                raise GestionError(400, str(error)) from error
            horas = horario.weekly_hours()
            que = (f"horario de bonos {'activo' if horario.plan['activo'] else 'apagado'}: {horas['evento']:g} h por semana "
                   f"({horas['exp']:g} h de EXP, {horas['beat']:g} h de Beat)")
        self.auditoria.anotar(quien, origen, "horario", None, que, horario=horario.plan)
        await self.server.announce_bonus()
        return {"ok": True, **horario.state()}

    async def echar(self, valor, motivo, quien, origen="panel"):
        cuenta = self.cuenta(valor)
        writer = self.server.online.get(cuenta)
        if writer is None or writer.is_closing():
            raise GestionError(404, "Ese personaje no está conectado.")
        # Fuera de la lista de conectados antes de cortar: al cerrarse su sesion no se renueva la entrada.
        self.server.online.pop(cuenta, None)
        end = getattr(self.accounts, "end_sessions", None)
        if end is not None:
            end(cuenta)
        writer.transport.abort()
        motivo = limpio(motivo, 200)
        self.auditoria.anotar(quien, origen, "echar", cuenta, "desconectado" + (f": {motivo}" if motivo else ""))
        return {"ok": True}

    # --- monedas, nivel y apodo -------------------------------------------------------------------
    async def moneda(self, valor, moneda, cantidad, quien, origen="panel"):
        cuenta = self.cuenta(valor)
        moneda = str(moneda or "").strip().lower()
        if moneda not in CAMPO:
            raise GestionError(400, "Moneda no válida. Use " + ", ".join(CAMPO) + ".")
        cantidad = entero(cantidad, "la cantidad", -TOPE, TOPE)
        if cantidad == 0:
            raise GestionError(400, "La cantidad debe ser un número entero distinto de cero.")
        campo = CAMPO[moneda]
        profile = self.con_personaje(cuenta)
        antes = profile[campo]
        if antes + cantidad < 0:
            raise GestionError(400, "Saldo insuficiente: la operación dejaría el saldo en negativo.")
        if antes + cantidad > TOPE:
            raise GestionError(400, "La cantidad supera el límite permitido.")
        nivel_antes = profile["level"]
        profile[campo] = antes + cantidad
        if campo == "experience":
            from servidor.juego.rewards import level_for_experience
            try:
                profile["level"] = min(99, max(1, level_for_experience(profile["experience"])))
            except ValueError:
                pass
        self.characters.update_profile(profile, cuenta)
        nuevo = self.characters.profile(cuenta)
        despues = nuevo[campo]
        en_vivo, nota = False, None
        if self.conectado(cuenta):
            if campo != "experience":
                en_vivo = await self.server.push(cuenta, 136, self.characters.economic(cuenta))
            else:
                room, seat = self._en_sala(cuenta, nuevo)
                if (room is not None and seat.group == 0 and not room.session.started and despues > antes
                        and nuevo["level"] >= nivel_antes):
                    en_vivo = await self.server.push(cuenta, 254, struct.pack("<HII", 5, cuenta, despues - antes))
            if not en_vivo:
                nota = "Quedó guardado: el jugador lo verá al volver a entrar."
        self.auditoria.anotar(quien, origen, "moneda", cuenta, f"{moneda} {cantidad:+d} ({antes} → {despues})",
                              moneda=moneda, cantidad=cantidad, antes=antes, despues=despues)
        respuesta = {"ok": True, "antes": antes, "despues": despues, "en_vivo": en_vivo}
        if campo == "experience":
            respuesta["nivel"] = nuevo["level"]
        if nota:
            respuesta["nota"] = nota
        return respuesta

    async def nivel(self, valor, nivel, quien, origen="panel"):
        cuenta = self.cuenta(valor)
        nivel = entero(nivel, "el nivel", 1, 99)
        profile = self.con_personaje(cuenta)
        antes = {"nivel": profile["level"], "exp": profile["experience"]}
        profile["level"] = nivel
        # La experiencia se acomoda al rango del nivel nuevo (leveltable del juego).
        self.characters.update_profile(profile, cuenta)
        nuevo = self.characters.profile(cuenta)
        despues = {"nivel": nuevo["level"], "exp": nuevo["experience"]}
        respuesta = {"ok": True, "antes": antes, "despues": despues, "en_vivo": False}
        if self.conectado(cuenta):
            self._en_sala(cuenta, nuevo)
            respuesta["nota"] = "Quedó guardado: el jugador verá el nivel nuevo al volver a entrar."
        self.auditoria.anotar(quien, origen, "nivel", cuenta, f"nivel {antes['nivel']} → {despues['nivel']} (exp {antes['exp']} → {despues['exp']})",
                              antes=antes, despues=despues)
        return respuesta

    async def apodo(self, valor, apodo, quien, origen="panel"):
        cuenta = self.cuenta(valor)
        profile = self.con_personaje(cuenta)
        if not isinstance(apodo, str) or apodo != apodo.strip() or not apodo:
            raise GestionError(400, "Indique el apodo nuevo, sin espacios al principio ni al final.")
        try:
            crudo = apodo.encode("cp1252")
        except UnicodeEncodeError:
            raise GestionError(400, "El apodo solo admite caracteres occidentales.") from None
        if len(crudo) > 19 or any(c < 32 or c == 127 for c in crudo):
            raise GestionError(400, "El apodo debe tener entre 1 y 19 caracteres, sin caracteres de control.")
        otro = self.characters.account_by_name(crudo)
        if otro is not None and otro != cuenta:
            raise GestionError(409, "Ese apodo ya lo usa otro personaje.")
        antes = profile["name"]
        if antes == apodo:
            return {"ok": True, "antes": antes, "despues": apodo, "en_vivo": False}
        profile["name"] = apodo
        self.characters.update_profile(profile, cuenta)
        respuesta = {"ok": True, "antes": antes, "despues": apodo, "en_vivo": False}
        if self.conectado(cuenta):
            respuesta["nota"] = "Quedó guardado: el jugador y los demás verán el apodo nuevo cuando vuelva a entrar."
        self.auditoria.anotar(quien, origen, "apodo", cuenta, f"apodo «{antes}» → «{apodo}»", antes=antes, despues=apodo)
        return respuesta

    # --- borrar (archivar) un personaje ----------------------------------------------------------
    async def borrar(self, valor, confirmar, quien, origen="panel"):
        """«Borrar» desde el panel = archivar (ranuras.py): nada se borra. Pide el apodo actual en `confirmar`,
        que no este conectado y que no tenga lazos con otros (pareja, anillo de pareja, Fam). La cuenta sale
        de su ranura (queda libre para otro personaje) y el nombre se libera. Antes hace una copia de seguridad."""
        cuenta = self.cuenta(valor)
        profile = self.con_personaje(cuenta)
        if not isinstance(confirmar, str) or confirmar.strip().casefold() != profile["name"].casefold():
            raise GestionError(400, "Para confirmar, escriba en «confirmar» el apodo actual del personaje.")
        if self.conectado(cuenta) or cuenta in self.server.online:
            raise GestionError(409, "El jugador está conectado: desconéctelo primero.")
        lazos = self.lazos(cuenta)
        if lazos:
            raise GestionError(409, "El personaje tiene " + " y ".join(lazos) + ": deshágalo en el juego antes de borrarlo.")
        copia = False
        if callable(self.copia):
            self.copia("antes-de-borrar")
            copia = True
        self._archivar(cuenta, quien, origen, MOTIVO_PANEL)
        return {"ok": True, "copia": copia, "archivado": True}

    # --- bots ---------------------------------------------------------------------------------------
    async def bots(self, sala, cantidad, precision, quien, origen="panel"):
        sala = entero(sala, "el número de sala", 1, rooms_module.MAX_ROOMS)
        cantidad = entero(cantidad, "la cantidad de bots", 0, BOTS_MAX)
        if precision is not None:
            precision = entero(precision, "la precisión", 0, 100)
        room = self.server.rooms.get(sala)
        if room is None:
            raise GestionError(404, f"No existe la sala {sala}.")
        if getattr(self.server, "room_stage", "full") != "full":
            raise GestionError(409, "Este servidor no arma las salas completas: los bots no se pueden poner.")
        try:
            perfiles = self.server.bot_profiles()
        except (OSError, ValueError, TypeError, KeyError):
            raise GestionError(503, "No se pudieron leer las fichas de los bots (bots.json o el catálogo de ropa).") from None
        antes = room.session.bot_count
        try:
            paquetes = room.set_bots(cantidad, perfiles, precision)
        except rooms_module.BotsRefused as error:
            raise GestionError(409, str(error)) from None
        except ValueError as error:
            raise GestionError(409, f"No se pudieron poner los bots: {error}") from None
        await room.deliver(room.members(), paquetes)
        await self.server.rooms.refresh(room)
        despues = room.session.bot_count
        precisiones = sorted({p["accuracy"] for p in room.session.bots.values()})
        self.auditoria.anotar(quien, origen, "bots", None, f"sala {sala}: bots {antes} → {despues}"
                              + (f", precisión {precision}" if precision is not None else ""),
                              sala=sala, antes=antes, despues=despues, precision=precision)
        return {"ok": True, "sala": sala, "antes": antes, "bots": despues, "precision": precisiones}
