"""La ropa (cosmeticos) desde el panel: lo que hacia la seccion «Cosmeticos» de la pestaña Perfiles del
lanzador, pero con el servidor en marcha y para cualquier personaje. Ver documentacion/PANEL.md.

Que es cada cosa (las mismas tablas que usa el juego):
  - catalogo: shop-items.json (tienda) tipos 1 (ropa: Head, Face, Tunic, Pants, Shoes), 7 (accesorios) y 9
    (conjuntos completos); la ropa ademas tiene que estar en avatar-items.json. Cada tipo tiene su propio
    espacio de numeros (el mismo SN puede ser una prenda y un accesorio distintos), asi que el panel usa un
    numero propio, `item_sn`: la ropa con su SN tal cual, los accesorios 7 000 000 + SN y los conjuntos
    9 000 000 + SN (numero_panel / desde_numero). El Coordinador solo devuelve el item_sn de la fila.
  - inventario: las cinco prendas de creacion (uid cuenta*1000000+2..6), la ropa basica de los cuerpos
    comprados (cuenta*1000000+100..), las compras viejas (character_purchases) y los objetos de la tienda
    (character_shop_items, tipos 1, 7 y 9).
  - lo puesto: character_equipped (5 uids) y character_equipment_extra (cuerpo, conjunto, accesorios), lo mismo
    que guarda el 109 del juego. Vestir pasa por avatar_inventory.change_composition: se acepta exactamente lo
    que el juego aceptaria.

Cambios en vivo (jugador conectado):
  - dar: el 2006 (NetComponent_ListenAddInventoryItem, receptor global 0x005d72a6, el mismo que entrega los
    anillos) mete el objeto en su inventario al momento.
  - quitar algo que no tiene puesto: el 128 (SC_ITEM_DELETE <1,1,tipo,uid>, receptor 0x0046ab46, el mismo
    camino de borrado que la venta) lo saca al momento.
  - quitar algo puesto, vestir y cambiar de cuerpo: no hay paquete conocido que le cambie la ropa puesta al
    propio jugador; queda guardado y se ve al volver a entrar (cambiar de cuerpo exige que este desconectado).
"""
import struct
import time

from servidor.juego import shop
from servidor.juego.rings import date_fields

KIND_ROPA, KIND_ACCESORIO, KIND_CONJUNTO, KIND_GENERAL = 1, 7, 9, 8
PARTES_ROPA = ("Head", "Face", "Tunic", "Pants", "Shoes")   # = avatar_inventory.SLOT_PARTS
PARTES = PARTES_ROPA + ("Fullset", "Accesorio")
KIND_DE_PARTE = {**{p: KIND_ROPA for p in PARTES_ROPA}, "Fullset": KIND_CONJUNTO, "Accesorio": KIND_ACCESORIO}
NOMBRE_PARTE = {"Head": "pelo", "Face": "rostro", "Tunic": "torso", "Pants": "pantalón", "Shoes": "calzado",
                "Fullset": "conjunto", "Accesorio": "accesorio"}
TOPE_CATALOGO = 50
TOPE_INVENTARIO = 250          # como la tienda (contador uint8 del inventario del cliente)
TOPE_ACCESORIOS = 50           # como el 109 del juego
DIAS_MAX = 3650
SIN_OBJETO = 0xFFFFFFFF
DESPLAZAMIENTO = 1000000      # item_sn del panel = tipo * 1 000 000 + SN (salvo la ropa: el SN tal cual)
SC_ITEM_DELETE = 128
SC_ADD_INVENTORY_ITEM = 2006
NOTA = "Quedó guardado: se verá al volver a entrar."


def _catalogo():
    from servidor.juego.shop_catalog import catalog
    return catalog()


def _ropa():
    from servidor.juego.avatar_inventory import avatar_items
    return avatar_items()


def parte_de(kind, entry):
    """La parte del panel (Head…Shoes, Fullset, Accesorio) de una entrada de la tienda, o None."""
    if entry is None:
        return None
    if kind == KIND_ROPA:
        ropa = _ropa().get(str(entry.get("sn")))
        parte = entry.get("part")
        return parte if parte in PARTES_ROPA and ropa is not None and ropa.get("part") == parte else None
    return {KIND_ACCESORIO: "Accesorio", KIND_CONJUNTO: "Fullset"}.get(kind)


def numero_panel(kind, sn):
    """item_sn del panel: unico entre ropa, accesorios y conjuntos."""
    return sn if kind == KIND_ROPA else kind * DESPLAZAMIENTO + sn


def desde_numero(numero):
    """(tipo, SN) de un item_sn del panel, o None si no es de ropa, accesorio ni conjunto."""
    if 0 < numero < DESPLAZAMIENTO:
        return KIND_ROPA, numero
    kind, sn = divmod(numero, DESPLAZAMIENTO)
    return (kind, sn) if kind in (KIND_ACCESORIO, KIND_CONJUNTO) and sn > 0 else None


def genero_de(entry):
    genero = (entry or {}).get("gender")
    return {"Male": "m", "Female": "f"}.get(genero)


def cuerpo_de(entry):
    clase = (entry or {}).get("avatar_class") or ""
    return clase if clase.startswith("Form_") else None


def le_queda(kind, entry, formas):
    """¿Lo puede usar un personaje con estos cuerpos (Form_xx_Male/Female)? Mismas reglas que la tienda y el 109."""
    if entry is None or not formas:
        return False
    clase = entry.get("avatar_class") or ""
    if kind in (KIND_ROPA, KIND_CONJUNTO):
        return clase in formas
    if clase.startswith("Form_") and clase not in formas:
        return False
    genero = entry.get("gender")
    return genero not in ("Male", "Female") or any(forma.endswith("_" + genero) for forma in formas)


def paquete_alta(kind, uid, sn, duracion, vence, comprado):
    """2006: [1][tipo][u32 uid][u32 SN][u8 puesto][u8 periodo][u64 caduca][u64 compra][fecha 7 B][u32 cantidad]."""
    return (struct.pack("<BBIIBBQQ", 1, kind, uid, sn, 0, shop.period(duracion, vence), vence, comprado)
            + struct.pack("<H5BI", *date_fields(vence), 1))


class Ropa:
    """Se mezcla con operaciones.Gestion (usa cuenta, con_personaje, conectado, auditoria y characters)."""

    # --- lo que tiene y lo que lleva puesto ------------------------------------------------------
    def _formas(self, cuenta):
        from servidor.juego.avatar_inventory import owned_body_forms
        try:
            return owned_body_forms(self.characters, cuenta)
        except (OSError, ValueError, KeyError):
            return set()

    def _forma_creacion(self, cuenta):
        from servidor.juego.avatar_inventory import character_form
        try:
            return character_form(self.characters.profile(cuenta)["appearance"])
        except (OSError, ValueError, KeyError):
            return None

    def _objetos(self, cuenta, ahora=None):
        """{uid: {kind, sn, origen, vence}} de todo lo que es ropa, accesorio o conjunto del personaje.
        origen: creacion, cuerpo (ropa basica de un cuerpo comprado), compra (vieja) o tienda."""
        from servidor.juego.avatar_inventory import body_starter_items
        store = self.characters
        ahora = int(self.clock() if ahora is None else ahora)
        base = cuenta * 1000000 + store.BASE_CLOTHING_UID
        objetos = {}
        for slot, sn in enumerate(store.profile(cuenta)["appearance"]):
            objetos[base + slot] = dict(kind=KIND_ROPA, sn=sn, origen="creacion", vence=0)
        try:
            for uid, sn in body_starter_items(store, cuenta):
                objetos[uid] = dict(kind=KIND_ROPA, sn=sn, origen="cuerpo", vence=0)
        except (OSError, ValueError, KeyError):
            pass
        for uid, sn in store.purchases(cuenta):
            if uid not in objetos:
                objetos[uid] = dict(kind=KIND_ROPA, sn=sn, origen="compra", vence=0)
        for kind in (KIND_ROPA, KIND_ACCESORIO, KIND_CONJUNTO):
            for uid, sn, vence, _duracion, _cantidad in shop.owned_items(store, kind, cuenta, ahora):
                objetos[uid] = dict(kind=kind, sn=sn, origen="tienda", vence=vence)
        return objetos

    def _puesto(self, cuenta):
        """(5 uids de ropa puestos o None si lleva la de creacion, cuerpo, conjunto, [accesorios])."""
        store = self.characters
        con = store.connection
        guardado = store.equipped(cuenta)
        if guardado is not None:
            from servidor.juego.avatar_inventory import selected_form
            ropa, forma = _ropa(), selected_form(store, cuenta)
            items = [store.item_for_uid(uid, cuenta) for uid in guardado]
            if not all((ropa.get(str(sn)) or {}).get("part") == parte and (ropa.get(str(sn)) or {}).get("class") == forma
                       for sn, parte in zip(items, PARTES_ROPA)):
                guardado = None   # el juego tampoco lo usa (current_appearance): lleva la de creacion
        fila = con.execute("SELECT body_uid, fullset_uid, accessories FROM character_equipment_extra WHERE account = ?",
                           (cuenta,)).fetchone()
        if fila is None:
            return guardado, cuenta * 1000000 + 1, SIN_OBJETO, []
        return guardado, fila[0], fila[1], list(struct.unpack(f"<{len(fila[2]) // 4}I", fila[2]))

    def _uids_puestos(self, cuenta):
        guardado, _cuerpo, conjunto, accesorios = self._puesto(cuenta)
        ropa = guardado or [cuenta * 1000000 + self.characters.BASE_CLOTHING_UID + slot for slot in range(5)]
        return set(ropa) | ({conjunto} - {SIN_OBJETO}) | set(accesorios)

    def inventario(self, cuenta):
        """Para la ficha: [{uid, item_sn, nombre, parte, puesto, vence?}] (ropa por parte, conjuntos y accesorios)."""
        catalogo = _catalogo()
        puestos = self._uids_puestos(cuenta)
        filas = []
        for uid, o in self._objetos(cuenta).items():
            entry = catalogo.get(shop.key(o["kind"], o["sn"]))
            parte = parte_de(o["kind"], entry) or {KIND_ACCESORIO: "Accesorio", KIND_CONJUNTO: "Fullset"}.get(o["kind"])
            if parte is None:
                parte = PARTES_ROPA[(uid - cuenta * 1000000 - 2) % 5] if o["origen"] == "creacion" else "?"
            fila = {"uid": uid, "item_sn": numero_panel(o["kind"], o["sn"]), "nombre": (entry or {}).get("name") or f"Objeto {o['sn']}",
                    "parte": parte, "puesto": uid in puestos}
            if o["vence"]:
                fila["vence"] = int(o["vence"])
            filas.append(fila)
        orden = {parte: i for i, parte in enumerate(PARTES)}
        filas.sort(key=lambda f: (orden.get(f["parte"], len(orden)), not f["puesto"], f["nombre"].casefold(), f["uid"]))
        return filas

    # --- catalogo -------------------------------------------------------------------------------------
    def _parte(self, parte):
        if parte is None or (isinstance(parte, str) and not parte.strip()):
            return None
        texto = str(parte).strip()
        elegida = next((p for p in PARTES if p.casefold() == texto.casefold()), None)
        if elegida is None:
            from servidor.gestion.operaciones import GestionError
            raise GestionError(400, "Parte no válida. Use " + ", ".join(PARTES) + ".")
        return elegida

    def catalogo(self, q, parte=None, valor=None):
        parte = self._parte(parte)
        formas = None
        if valor not in (None, ""):
            cuenta = self.cuenta(valor)
            self.con_personaje(cuenta)
            formas = self._formas(cuenta)
        texto = str(q or "").strip().casefold()
        numero = texto.lstrip("#")
        kinds = (KIND_DE_PARTE[parte],) if parte else (KIND_ROPA, KIND_CONJUNTO, KIND_ACCESORIO)
        filas = []
        for entry in _catalogo().values():
            kind = entry.get("kind")
            if kind not in kinds:
                continue
            p = parte_de(kind, entry)
            if p is None or (parte and p != parte):
                continue
            nombre = str(entry.get("name") or "")
            panel = numero_panel(kind, entry["sn"])
            exacto = numero.isdigit() and numero in (str(entry["sn"]), str(panel))
            if texto and not exacto and texto not in nombre.casefold():
                continue
            if formas is not None and not le_queda(kind, entry, formas):
                continue
            filas.append((not exacto, nombre.casefold(), PARTES.index(p), panel,
                          {"item_sn": panel, "nombre": nombre, "parte": p, "genero": genero_de(entry),
                           "cuerpo": cuerpo_de(entry)}))
        filas.sort(key=lambda f: f[:4])
        return {"filas": [f[4] for f in filas[:TOPE_CATALOGO]]}

    # --- dar ----------------------------------------------------------------------------------------
    async def item_dar(self, valor, item_sn, dias, quien, origen="panel"):
        from servidor.gestion.operaciones import GestionError, entero
        from servidor.juego.avatar_inventory import body_starter_items
        cuenta = self.cuenta(valor)
        self.con_personaje(cuenta)
        numero = entero(item_sn, "el número de objeto (item_sn)", 1, 0xFFFFFFFF)
        if dias is not None:
            dias = entero(dias, "la cantidad de días", 1, DIAS_MAX)
        tipo_sn = desde_numero(numero)
        kind, sn = tipo_sn if tipo_sn else (None, None)
        entry = _catalogo().get(shop.key(kind, sn)) if tipo_sn else None
        parte = parte_de(kind, entry)
        if parte is None:
            raise GestionError(400, "Ese objeto no existe en el catálogo de ropa, accesorios y conjuntos.")
        if not le_queda(kind, entry, self._formas(cuenta)):
            raise GestionError(400, "Ese objeto no es para el género o el cuerpo de este personaje.")
        store, con = self.characters, self.characters.connection
        ahora = int(self.clock())
        objetos = self._objetos(cuenta, ahora)
        if any(o["kind"] == kind and o["sn"] == sn and not o["vence"] for o in objetos.values()):
            raise GestionError(409, "El personaje ya tiene ese objeto para siempre.")
        if kind == KIND_ROPA:
            ocupados = len(store.purchases(cuenta)) + 5 + len(body_starter_items(store, cuenta))
        else:
            ocupados = len(shop.owned_items(store, kind, cuenta, ahora))
        if ocupados >= TOPE_INVENTARIO:
            clase = {KIND_ROPA: "ropa", KIND_ACCESORIO: "accesorios", KIND_CONJUNTO: "conjuntos"}[kind]
            raise GestionError(409, f"El inventario de {clase} del personaje está lleno ({TOPE_INVENTARIO}).")
        vence = ahora + dias * 86400 if dias else 0
        # duracion = la opcion de la tienda (1 dia, 2 semana, 3 mes, 4 permanente); el cliente solo distingue
        # permanente o con caducidad (shop.period).
        duracion = 4 if not dias else 1 if dias < 7 else 2 if dias < 30 else 3
        with con:
            uid = shop.new_uid(con)
            con.execute("INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (uid, cuenta, kind, sn, duracion, vence, ahora, 0, "panel", 1))
        en_vivo, nota = False, None
        if self.conectado(cuenta):
            en_vivo = await self.server.push(cuenta, SC_ADD_INVENTORY_ITEM, paquete_alta(kind, uid, sn, duracion, vence, ahora))
            if not en_vivo:
                nota = NOTA
        plazo = f"por {dias} días" if dias else "permanente"
        self.auditoria.anotar(quien, origen, "item/dar", cuenta, f"dar {NOMBRE_PARTE[parte]} «{entry.get('name', '')}» ({sn}) {plazo}, uid {uid}",
                              uid=uid, tipo=kind, item_sn=sn, parte=parte, dias=dias)
        respuesta = {"ok": True, "uid": uid, "en_vivo": bool(en_vivo)}
        if nota:
            respuesta["nota"] = nota
        return respuesta

    # --- quitar -------------------------------------------------------------------------------------
    def _ropa_base(self, cuenta, forma):
        """Los 5 uids de la ropa basica de un cuerpo: la de creacion o la del cuerpo comprado; None si no tiene."""
        from servidor.juego.avatar_inventory import BODY_ITEMS, body_starter_items
        if forma == self._forma_creacion(cuenta):
            return [cuenta * 1000000 + self.characters.BASE_CLOTHING_UID + slot for slot in range(5)]
        indice = list(BODY_ITEMS).index(forma) if forma in BODY_ITEMS else None
        tiene = {uid for uid, _ in body_starter_items(self.characters, cuenta)}
        uids = [cuenta * 1000000 + 100 + indice * 5 + slot for slot in range(5)] if indice is not None else []
        return uids if uids and all(uid in tiene for uid in uids) else None

    async def item_quitar(self, valor, uid, quien, origen="panel"):
        from servidor.gestion.operaciones import GestionError, entero
        from servidor.juego.avatar_inventory import selected_form
        cuenta = self.cuenta(valor)
        self.con_personaje(cuenta)
        uid = entero(uid, "el uid", 1, 0xFFFFFFFF)
        store, con = self.characters, self.characters.connection
        fila = con.execute("SELECT item_type, item_sn FROM character_shop_items WHERE uid = ? AND account = ?", (uid, cuenta)).fetchone()
        objeto = self._objetos(cuenta).get(uid)
        if fila is not None and fila[0] not in (KIND_ROPA, KIND_ACCESORIO, KIND_CONJUNTO):
            raise GestionError(400, "Por aquí solo se quitan ropa, accesorios y conjuntos.")
        if objeto is None and fila is None:
            raise GestionError(404, "El personaje no tiene ese objeto.")
        origen_objeto = objeto["origen"] if objeto else "tienda"
        if origen_objeto == "creacion":
            raise GestionError(409, "Es una prenda de creación: no se quita (es la que queda puesta cuando se quita otra).")
        if origen_objeto == "cuerpo":
            raise GestionError(409, "Es la ropa básica de un cuerpo comprado: no se quita.")
        kind, sn = (fila[0], fila[1]) if fila is not None else (KIND_ROPA, objeto["sn"])
        if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ring_couples'").fetchone() and \
                con.execute("SELECT 1 FROM ring_couples WHERE a_uid = ? OR b_uid = ?", (uid, uid)).fetchone():
            raise GestionError(409, "Es un anillo de pareja: se deshace desde el juego.")
        guardado, cuerpo, conjunto, accesorios = self._puesto(cuenta)
        guardado_crudo = store.equipped(cuenta)
        puesto = uid in (guardado or []) or uid == conjunto or uid in accesorios
        ropa_nueva = None
        if guardado_crudo is not None and uid in guardado_crudo:
            # Nunca sin una prenda de cada parte: en su lugar, la prenda basica de esa parte del cuerpo que lleva.
            base = self._ropa_base(cuenta, selected_form(store, cuenta))
            slot = guardado_crudo.index(uid)
            ropa_nueva = list(guardado_crudo)
            if base is not None:
                ropa_nueva[slot] = base[slot]
            else:
                ropa_nueva = None   # sin ropa basica de ese cuerpo: vuelve a la de creacion
        entry = _catalogo().get(shop.key(kind, sn))
        with con:
            if fila is not None:
                con.execute("DELETE FROM character_shop_items WHERE uid = ? AND account = ?", (uid, cuenta))
            else:
                con.execute("DELETE FROM character_purchases WHERE uid = ? AND account = ?", (uid - store.PURCHASE_UID_BASE, cuenta))
            if guardado_crudo is not None and uid in guardado_crudo:
                if ropa_nueva is not None:
                    con.execute("UPDATE character_equipped SET uids = ? WHERE account = ?", (struct.pack("<5I", *ropa_nueva), cuenta))
                else:
                    con.execute("DELETE FROM character_equipped WHERE account = ?", (cuenta,))
                    con.execute("UPDATE character_equipment_extra SET body_uid = ? WHERE account = ?", (cuenta * 1000000 + 1, cuenta))
            if uid == conjunto:
                con.execute("UPDATE character_equipment_extra SET fullset_uid = ? WHERE account = ?", (SIN_OBJETO, cuenta))
            if uid in accesorios:
                quedan = [a for a in accesorios if a != uid]
                con.execute("UPDATE character_equipment_extra SET accessories = ? WHERE account = ?",
                            (struct.pack(f"<{len(quedan)}I", *quedan), cuenta))
        en_vivo, nota = False, None
        if self.conectado(cuenta):
            if not puesto:
                en_vivo = await self.server.push(cuenta, SC_ITEM_DELETE, struct.pack("<BBBI", 1, 1, kind, uid))
            if not en_vivo:
                nota = NOTA
        parte = parte_de(kind, entry) or {KIND_ACCESORIO: "Accesorio", KIND_CONJUNTO: "Fullset"}.get(kind, "?")
        self.auditoria.anotar(quien, origen, "item/quitar", cuenta,
                              f"quitar {NOMBRE_PARTE.get(parte, 'objeto')} «{(entry or {}).get('name', sn)}» ({sn}), uid {uid}"
                              + (" (lo tenía puesto)" if puesto else ""), uid=uid, tipo=kind, item_sn=sn, puesto=puesto)
        respuesta = {"ok": True, "en_vivo": bool(en_vivo)}
        if nota:
            respuesta["nota"] = nota
        return respuesta

    # --- vestir -------------------------------------------------------------------------------------
    async def ropa_poner(self, valor, uids, quien, origen="panel"):
        """Viste con objetos que ya tiene. Cada prenda reemplaza la de su parte; un conjunto, al conjunto; un
        accesorio se suma (y reemplaza al de la misma ubicacion). Lo demas queda como estaba si sigue sirviendo."""
        from servidor.gestion.operaciones import GestionError, entero
        from servidor.juego.avatar_inventory import BODY_ITEMS, change_composition, selected_form
        cuenta = self.cuenta(valor)
        self.con_personaje(cuenta)
        if not isinstance(uids, list) or not uids or len(uids) > TOPE_ACCESORIOS + 6:
            raise GestionError(400, "Indique en «uids» la lista de objetos a poner.")
        uids = [entero(u, "cada uid", 1, 0xFFFFFFFF) for u in uids]
        if len(set(uids)) != len(uids):
            raise GestionError(400, "Hay objetos repetidos en «uids».")
        store = self.characters
        objetos, catalogo, ropa = self._objetos(cuenta), _catalogo(), _ropa()
        prendas, conjuntos, nuevos_acc = {}, [], []
        for uid in uids:
            o = objetos.get(uid)
            if o is None:
                raise GestionError(400, f"El personaje no tiene el objeto {uid} (o ya venció).")
            entry = catalogo.get(shop.key(o["kind"], o["sn"]))
            if o["kind"] == KIND_ROPA:
                datos = ropa.get(str(o["sn"]))
                if datos is None or datos.get("part") not in PARTES_ROPA:
                    raise GestionError(400, f"El objeto {uid} no está en el catálogo de ropa.")
                if datos["part"] in prendas:
                    raise GestionError(400, f"Hay dos prendas para la misma parte ({datos['part']}).")
                prendas[datos["part"]] = (uid, datos.get("class"))
            elif entry is None:
                raise GestionError(400, f"El objeto {uid} no está en el catálogo.")
            elif o["kind"] == KIND_CONJUNTO:
                conjuntos.append((uid, entry))
            else:
                nuevos_acc.append((uid, entry))
        if len(conjuntos) > 1:
            raise GestionError(400, "Solo se puede poner un conjunto completo.")
        formas_prendas = {clase for _, clase in prendas.values()}
        if len(formas_prendas) > 1:
            raise GestionError(400, "Las prendas son de cuerpos distintos.")
        actual = selected_form(store, cuenta)
        forma = next(iter(formas_prendas)) if formas_prendas else actual
        if forma not in self._formas(cuenta):
            raise GestionError(400, "Esas prendas no son para el género o el cuerpo de este personaje.")
        # El cuerpo: el de creacion o el comprado de esa forma.
        if forma == self._forma_creacion(cuenta):
            cuerpo = cuenta * 1000000 + 1
        else:
            cuerpos = [uid for uid, sn, *_ in shop.owned_items(store, KIND_GENERAL, cuenta) if sn == BODY_ITEMS.get(forma)]
            if not cuerpos:
                raise GestionError(400, "El personaje no tiene el cuerpo de esas prendas.")
            cuerpo = cuerpos[0]
        guardado, _cuerpo, conjunto, accesorios = self._puesto(cuenta)
        base = self._ropa_base(cuenta, forma)
        if guardado is not None and forma == actual:
            partes = list(guardado)
        elif base is not None:
            partes = list(base)
        else:
            raise GestionError(400, "El personaje no tiene la ropa básica de ese cuerpo.")
        for slot, parte in enumerate(PARTES_ROPA):
            if parte in prendas:
                partes[slot] = prendas[parte][0]
        # Conjunto y accesorios: los que ya tenia puestos siguen si todavia sirven con ese cuerpo.
        def sirve(uid, kind):
            o = objetos.get(uid)
            entry = catalogo.get(shop.key(kind, o["sn"])) if o and o["kind"] == kind else None
            return entry is not None and le_queda(kind, entry, {forma})
        if conjuntos:
            if not le_queda(KIND_CONJUNTO, conjuntos[0][1], {forma}):
                raise GestionError(400, "Ese conjunto no es para el cuerpo que va a llevar.")
            conjunto = conjuntos[0][0]
        elif conjunto != SIN_OBJETO and not sirve(conjunto, KIND_CONJUNTO):
            conjunto = SIN_OBJETO
        accesorios = [a for a in accesorios if sirve(a, KIND_ACCESORIO)]
        for uid, entry in nuevos_acc:
            if not le_queda(KIND_ACCESORIO, entry, {forma}):
                raise GestionError(400, f"El accesorio {uid} no es para el género o el cuerpo que va a llevar.")
            lugar = entry.get("part") or ""
            if lugar:
                accesorios = [a for a in accesorios
                              if (catalogo.get(shop.key(KIND_ACCESORIO, objetos[a]["sn"])) or {}).get("part") != lugar]
            if uid not in accesorios:
                accesorios.append(uid)
        if len(accesorios) > TOPE_ACCESORIOS:
            raise GestionError(400, f"Demasiados accesorios (como mucho {TOPE_ACCESORIOS}).")
        # El mismo 109 que manda el juego al guardar el conjunto: se acepta lo que el juego aceptaria.
        cuerpo_109 = (struct.pack("<7I", cuerpo, *partes, conjunto) + bytes(8) + bytes((len(accesorios),))
                      + struct.pack(f"<{len(accesorios)}I", *accesorios))
        antes = store.current_appearance(cuenta)
        ok, detalle = change_composition(store, cuerpo_109, cuenta)
        if not ok:
            raise GestionError(400, f"El juego no acepta esa combinación ({detalle.get('reason')}).")
        respuesta = {"ok": True, "puestos": sorted(self._uids_puestos(cuenta)), "en_vivo": False}
        if self.conectado(cuenta):
            respuesta["nota"] = NOTA
        self.auditoria.anotar(quien, origen, "ropa/poner", cuenta, f"vestir con {', '.join(map(str, uids))}: ropa {antes} → "
                              f"{store.current_appearance(cuenta)}", uids=uids, cuerpo=forma)
        return respuesta

    # --- genero y cuerpo ----------------------------------------------------------------------------
    async def cuerpo(self, valor, forma, quien, origen="panel"):
        """Cambia el genero y el cuerpo con los que se creo el personaje (como la pantalla de creacion: las cinco
        prendas basicas de ese cuerpo). Solo desconectado, sin pareja si cambia el genero, y sin objetos que con
        el cuerpo nuevo quedarian sin poder usarse (se quitan antes con item/quitar)."""
        from servidor.gestion.operaciones import GestionError
        from servidor.juego.avatar_inventory import BODY_ITEMS, basic_body_clothing
        cuenta = self.cuenta(valor)
        profile = self.con_personaje(cuenta)
        try:
            basicas = basic_body_clothing()
        except (OSError, ValueError, KeyError):
            basicas = {}
        forma = str(forma or "").strip()
        if forma not in basicas:
            validas = ", ".join(f for f in BODY_ITEMS if f in basicas) or "ninguna (falta el catálogo de ropa)"
            raise GestionError(400, f"Forma no válida. Use una de: {validas}.")
        antes = self._forma_creacion(cuenta)
        if forma == antes:
            return {"ok": True, "antes": antes, "despues": forma, "en_vivo": False}
        if self.conectado(cuenta) or cuenta in self.server.online:
            raise GestionError(409, "El jugador está conectado: desconéctelo primero.")
        con = self.characters.connection
        if antes is None or antes.rsplit("_", 1)[-1] != forma.rsplit("_", 1)[-1]:
            lazos = []
            if self.server.couples.couple_of(cuenta) is not None:
                lazos.append("una pareja")
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'ring_couples'").fetchone() and con.execute(
                    "SELECT 1 FROM ring_couples WHERE (a = ? OR b = ?) AND (expires = 0 OR expires > ?)",
                    (cuenta, cuenta, int(self.clock()))).fetchone():
                lazos.append("un anillo de pareja")
            if lazos:
                raise GestionError(409, "El personaje tiene " + " y ".join(lazos) + ": el género no se cambia con lazos de pareja.")
        # Cuerpos que tendria: el nuevo y los que compro (objetos generales).
        reverso = {sn: f for f, sn in BODY_ITEMS.items()}
        formas = {forma} | {reverso[sn] for _, sn, *_ in shop.owned_items(self.characters, KIND_GENERAL, cuenta) if sn in reverso}
        catalogo = _catalogo()
        no_sirven = [uid for uid, o in self._objetos(cuenta).items() if o["origen"] in ("tienda", "compra")
                     and not le_queda(o["kind"], catalogo.get(shop.key(o["kind"], o["sn"])) if o["kind"] != KIND_ROPA
                                      else {"avatar_class": (_ropa().get(str(o["sn"])) or {}).get("class")}, formas)]
        if no_sirven:
            raise GestionError(409, f"El personaje tiene {len(no_sirven)} objetos que con ese cuerpo no podría usar: "
                               "quíteselos antes con item/quitar (uids " + ", ".join(map(str, no_sirven[:20]))
                               + (", …" if len(no_sirven) > 20 else "") + ").")
        profile["appearance"] = list(basicas[forma])
        # update_profile borra lo puesto (character_equipped y los extras) al cambiar la ropa de creacion.
        self.characters.update_profile(profile, cuenta)
        self.auditoria.anotar(quien, origen, "cuerpo", cuenta, f"cuerpo {antes} → {forma}", antes=antes, despues=forma)
        return {"ok": True, "antes": antes, "despues": forma, "en_vivo": False}
