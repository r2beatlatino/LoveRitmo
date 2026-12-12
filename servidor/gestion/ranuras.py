"""Ranuras de personaje de Cuenta Eñeños y el archivo de personajes: nada se borra nunca. Ver
documentacion/PANEL.md («Ranuras y archivo») y documentacion/SERVIDOR.md («Ranuras y género»).

Ranuras: el cliente tiene un personaje por cuenta, asi que cada ranura es una cuenta local. Cada Eñeños ID
tiene RANURAS_MAX (2): la 1 es la cuenta de siempre (e<ID>), la 2 se crea la primera vez que se usa
(e<ID>_2). La relacion vive en enenos_ranuras, en la base de cuentas (servidor/login/accounts.py).

Archivar (el jugador desde el launcher con personajes/archivar, o «borrar» del panel):
  - la fila del personaje en `characters` (nombre y ropa de creacion: lo que hace que exista) pasa a
    `personajes_archivados`, con fecha, quien, de donde y el motivo. Todo lo demas (monedas, nivel, ropa,
    compras, titulos, mensajero, correo, jardin, tutoriales...) se queda donde esta, con el mismo numero de
    cuenta: sin la fila de `characters` el juego y el panel lo tratan como «sin personaje»;
  - el nombre queda libre (el indice de nombres solo mira `characters`);
  - la cuenta sale de su ranura (la fila de enenos_ranuras se cierra con fecha y motivo) y queda suspendida
    como «archivada». La ranura queda libre: el proximo canje crea una cuenta nueva y vacia;
  - una cuenta propia (usuario y contraseña, sin Cuenta Eñeños) le pasa usuario y contraseña a una cuenta
    nueva: el jugador sigue entrando igual y crea otro personaje.
Restaurar: lo contrario, si la ranura pedida esta libre (sin cuenta, o con una cuenta sin personaje y
desconectada, que sale de la ranura) y nadie tomo el nombre. Solo personajes de Cuenta Eñeños.
"""
import json
import struct

ARCHIVO = """CREATE TABLE IF NOT EXISTS personajes_archivados (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER NOT NULL, creation BLOB NOT NULL, nombre TEXT NOT NULL,
    nivel INTEGER NOT NULL, enenos_id INTEGER, ranura INTEGER, archivado REAL NOT NULL, quien TEXT NOT NULL,
    origen TEXT NOT NULL, motivo TEXT NOT NULL, cuenta_antes TEXT NOT NULL DEFAULT '{}',
    restaurado REAL NOT NULL DEFAULT 0, restaurado_por TEXT NOT NULL DEFAULT '', ranura_restaurada INTEGER)"""
TOPE_ARCHIVADOS = 50
MOTIVO_LAUNCHER = "pedido por el jugador desde el launcher"
MOTIVO_PANEL = "borrado desde el panel"


def _ranuras_max():
    from servidor.login.accounts import RANURAS_MAX
    return RANURAS_MAX


class Ranuras:
    """Se mezcla en Gestion (operaciones.py): usa self.server, self.characters, self.accounts y self.auditoria."""

    def preparar_archivo(self):
        con = self.characters.connection
        with con:
            con.execute(ARCHIVO)
            con.execute("CREATE UNIQUE INDEX IF NOT EXISTS personajes_archivados_vivo ON personajes_archivados(account) WHERE restaurado = 0")
            con.execute("CREATE INDEX IF NOT EXISTS personajes_archivados_enenos ON personajes_archivados(enenos_id, restaurado)")

    # --- ayudas ---------------------------------------------------------------------------------
    def ranura_de(self, cuenta):
        """(Eñeños ID, ranura) viva de la cuenta, o None."""
        getter = getattr(self.accounts, "slot_of", None)
        return getter(cuenta) if getter else None

    def ranuras_por_cuenta(self):
        getter = getattr(self.accounts, "slots_by_account", None)
        return getter() if getter else {}

    def _slots(self, enenos_id):
        getter = getattr(self.accounts, "slots", None)
        return getter(enenos_id) if getter else {}

    def archivo_de(self, cuenta):
        """El archivo vivo (sin restaurar) de esa cuenta, o None."""
        fila = self.characters.connection.execute(
            "SELECT id, creation, nombre, nivel, enenos_id, ranura, archivado, quien, origen, motivo, cuenta_antes "
            "FROM personajes_archivados WHERE account = ? AND restaurado = 0", (cuenta,)).fetchone()
        if fila is None:
            return None
        claves = ("archivo", "creation", "nombre", "nivel", "enenos_id", "ranura", "archivado", "quien", "origen", "motivo", "cuenta_antes")
        datos = dict(zip(claves, fila))
        datos["cuenta_antes"] = json.loads(datos["cuenta_antes"] or "{}")
        return datos

    def sexo(self, cuenta, prendas=None):
        """"m" o "f": el del cuerpo (catalogo de ropa) y, si no se sabe, el genero guardado en la cuenta."""
        from servidor.juego.avatar_inventory import character_form
        try:
            forma = character_form(prendas if prendas is not None else self.characters.current_appearance(cuenta))
        except (OSError, ValueError, KeyError):
            forma = None
        if forma is not None:
            return "f" if forma.endswith("Female") else "m"
        genero = getattr(self.accounts, "gender", None)
        return "f" if genero is not None and genero(cuenta) == 1 else "m"

    def lazos(self, cuenta):
        """Lo que ata el personaje a otros (y no se puede archivar con el): pareja, anillo de pareja, Fam."""
        lazos = []
        if self.server.couples.couple_of(cuenta) is not None:
            lazos.append("una pareja")
        if self.characters.connection.execute("SELECT 1 FROM ring_couples WHERE (a = ? OR b = ?) AND (expires = 0 OR expires > ?)",
                                              (cuenta, cuenta, int(self.clock()))).fetchone():
            lazos.append("un anillo de pareja")
        if self.server.fams.tag(cuenta) is not None:
            lazos.append("una Fam")
        return lazos

    @staticmethod
    def _eid(valor):
        from servidor.gestion.operaciones import entero
        return entero(valor, "el Eñeños ID", 1, 2 ** 53)

    # --- launcher (a traves del Coordinador) -----------------------------------------------------
    def personajes(self, enenos_id):
        """Las ranuras de ese Eñeños ID que tienen un personaje vivo."""
        eid = self._eid(enenos_id)
        filas = []
        for ranura, cuenta in sorted(self._slots(eid).items()):
            if self.characters.get(cuenta) is None:
                continue
            p = self.characters.profile(cuenta)
            filas.append({"id": cuenta, "nick": p["name"], "sexo": self.sexo(cuenta), "nivel": p["level"],
                          "conectado": self.conectado(cuenta), "ranura": ranura})
        return {"personajes": filas, "maximo": _ranuras_max()}

    async def archivar(self, enenos_id, valor, quien, origen="launcher"):
        """El jugador archiva uno de sus personajes desde el launcher. 404 si no es suyo."""
        from servidor.gestion.operaciones import GestionError
        eid = self._eid(enenos_id)
        if isinstance(valor, str) and valor.strip().isdigit() and len(valor.strip()) <= 12:
            valor = int(valor.strip())
        if (isinstance(valor, bool) or not isinstance(valor, int) or valor not in self._slots(eid).values()
                or self.characters.get(valor) is None):
            raise GestionError(404, "No se encontró el personaje indicado.")
        self._archivar(valor, quien, origen, MOTIVO_LAUNCHER)
        return {"ok": True}

    # --- el archivo -------------------------------------------------------------------------------
    def _archivar(self, cuenta, quien, origen, motivo):
        """Archiva el personaje de la cuenta (ver el comienzo del archivo). 409 si esta conectado o tiene lazos."""
        from servidor.gestion.auditoria import limpio
        from servidor.gestion.operaciones import GestionError
        profile = self.con_personaje(cuenta)
        if self.conectado(cuenta) or cuenta in self.server.online:
            raise GestionError(409, "El jugador está conectado: desconéctelo primero.")
        lazos = self.lazos(cuenta)
        if lazos:
            raise GestionError(409, "El personaje tiene " + " y ".join(lazos) + ": deshágalo en el juego antes de borrarlo.")
        archive = getattr(self.accounts, "archive_account", None)
        if archive is None:
            raise GestionError(503, "Este servidor no tiene base de cuentas: no se puede archivar.")
        try:
            info = archive(cuenta, motivo)
        except ValueError as error:
            raise GestionError(409, str(error)) from None
        con = self.characters.connection
        creation = self.characters.get(cuenta)
        try:
            with con:
                con.execute("INSERT INTO personajes_archivados(account, creation, nombre, nivel, enenos_id, ranura, archivado, quien, origen, motivo, cuenta_antes) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (cuenta, creation, profile["name"], profile["level"], info["enenos_id"], info["ranura"], self.clock(),
                             limpio(quien) or "desconocido", origen, motivo, json.dumps(info)))
                # Se MUEVE (la copia queda arriba en la misma transaccion): sin esta fila no hay personaje.
                con.execute("DELETE FROM characters WHERE account = ?", (cuenta,))
        except Exception:
            # La base de personajes fallo: la cuenta vuelve a su ranura como estaba.
            self.accounts.unarchive_account(cuenta, info, info["enenos_id"], info["ranura"], None)
            raise
        donde = f" (Eñeños ID {info['enenos_id']}, ranura {info['ranura']})" if info["enenos_id"] is not None else ""
        self.auditoria.anotar(quien, origen, "archivar", cuenta,
                              f"personaje «{profile['name']}» archivado{donde}: {motivo}",
                              nivel=profile["level"], enenos_id=info["enenos_id"], ranura=info["ranura"], cuenta_nueva=info["cuenta_nueva"])
        return info

    def archivados(self, enenos_id=None):
        """Los personajes archivados (sin restaurar), del mas nuevo al mas viejo; con enenos_id, solo los suyos."""
        sql = ("SELECT account, creation, nombre, nivel, enenos_id, ranura, archivado, quien, origen, motivo "
               "FROM personajes_archivados WHERE restaurado = 0")
        args = ()
        if enenos_id not in (None, ""):
            sql += " AND enenos_id = ?"
            args = (self._eid(enenos_id),)
        filas = []
        for cuenta, creation, nombre, nivel, eid, ranura, cuando, quien, origen, motivo in self.characters.connection.execute(
                sql + " ORDER BY id DESC LIMIT ?", (*args, TOPE_ARCHIVADOS)):
            creation = bytes(creation)
            libre = self.characters.account_by_name(creation[:20]) is None
            filas.append({"id": cuenta, "nick": nombre, "sexo": self.sexo(cuenta, list(struct.unpack("<5I", creation[20:]))),
                          "nivel": nivel, "enenos_id": eid, "ranura": ranura, "archivado": int(cuando), "quien": quien,
                          "origen": origen, "motivo": motivo, "nombre_libre": libre})
        return {"filas": filas}

    async def restaurar(self, valor, ranura, quien, origen="panel"):
        from servidor.gestion.operaciones import GestionError, entero
        if isinstance(valor, str) and valor.strip().isdigit() and len(valor.strip()) <= 12:
            valor = int(valor.strip())
        archivo = None if isinstance(valor, bool) or not isinstance(valor, int) else self.archivo_de(valor)
        if archivo is None:
            raise GestionError(404, "No hay un personaje archivado con ese id.")
        cuenta = valor
        ranura = entero(ranura, "la ranura", 1, _ranuras_max())
        eid = archivo["enenos_id"]
        if eid is None:
            raise GestionError(409, "Ese personaje no es de Cuenta Eñeños: no tiene una ranura a la que volver.")
        creation = bytes(archivo["creation"])
        if self.characters.account_by_name(creation[:20]) is not None:
            raise GestionError(409, f"El nombre «{archivo['nombre']}» ya lo usa otro personaje.")
        if self.characters.get(cuenta) is not None:
            raise GestionError(409, "Esa cuenta ya tiene un personaje.")
        actual = self._slots(eid).get(ranura)
        if actual is not None:
            if self.characters.get(actual) is not None:
                raise GestionError(409, f"La ranura {ranura} está ocupada por otro personaje: archívelo primero o elija otra ranura.")
            if actual in self.server.online:
                raise GestionError(409, f"Alguien está conectado con la ranura {ranura}: espere a que salga.")
        try:
            self.accounts.unarchive_account(cuenta, archivo["cuenta_antes"], eid, ranura, actual,
                                            f"reemplazada al restaurar la cuenta {cuenta}")
        except ValueError as error:
            raise GestionError(409, str(error)) from None
        from servidor.gestion.auditoria import limpio
        con = self.characters.connection
        with con:
            con.execute("INSERT INTO characters(account, creation) VALUES (?, ?)", (cuenta, creation))
            con.execute("UPDATE personajes_archivados SET restaurado = ?, restaurado_por = ?, ranura_restaurada = ? WHERE id = ?",
                        (self.clock(), limpio(quien) or "desconocido", ranura, archivo["archivo"]))
        self.auditoria.anotar(quien, origen, "restaurar", cuenta, f"personaje «{archivo['nombre']}» restaurado en la ranura {ranura} (Eñeños ID {eid})",
                              enenos_id=eid, ranura=ranura, reemplazada=actual)
        return {"ok": True, "id": cuenta, "ranura": ranura}
