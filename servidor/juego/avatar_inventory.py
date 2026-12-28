"""Inventario mínimo persistente y perfil completo del personaje local.

Receptores originales: 0x005e801f (24), 0x005e0e12 (554).
Los cuerpos 2..5 proceden de GeneralItemTable, no son identificadores de ropa.
"""
from functools import lru_cache
import json
from pathlib import Path
import struct
import time
from typing import NamedTuple

from servidor.comun.protocol import NO_ITEM, decode_equip_composition, encode_msn_charinfo_not_found

EVENT_ITEM = struct.Struct("<IIQBBIH5B")
# Receptores diferentes: 005e8bdb lee dos uint64 (33 bytes por accesorio),
# 005e8546 no lee cantidad ni fecha de compra (25 bytes por conjunto).
ACCESSORY_ITEM = struct.Struct('<IIQBBQH5B')
SET_ITEM = struct.Struct('<IIQBBH5B')
BODY_ITEMS = {"Form_00_Male": 2, "Form_00_Female": 3,
              "Form_01_Male": 4, "Form_01_Female": 5,
              "Form_02_Male": 71, "Form_02_Female": 72,
              "Form_03_Male": 162, "Form_03_Female": 163}


@lru_cache(maxsize=1)
def avatar_items():
    from servidor.comun.rutas import tabla
    path = tabla("avatar-items.json")
    if not path.is_file():
        # Sin el juego (GitHub, pruebas) no hay catalogo de ropa: ninguna prenda se reconoce, el
        # cuerpo sale como chico y lo que no es ropa (corazones, objetos generales) sigue funcionando.
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


SLOT_PARTS = ("Head", "Face", "Tunic", "Pants", "Shoes")  # orden de la apariencia y de CS_CHANGE_EQUIPCOMPOSITION


def character_form(appearance):
    forms={avatar_items()[str(sn)]['class'] for sn in appearance if str(sn) in avatar_items()}
    return next(iter(forms)) if len(forms)==1 else None


@lru_cache(maxsize=1)
def basic_body_clothing():
    """Cinco prendas Basic del catalogo local por clase de cuerpo."""
    from servidor.juego.shop_catalog import catalog
    result = {}
    for form in BODY_ITEMS:
        parts = {}
        for item in sorted(catalog().values(), key=lambda e: e['sn']):
            if item['kind'] == 1 and item['avatar_class'] == form and item['condition'] == 'Basic':
                parts.setdefault(item['part'], item['sn'])
        if all(part in parts for part in SLOT_PARTS):
            result[form] = tuple(parts[part] for part in SLOT_PARTS)
    return result


def complete_outfit(items):
    """Las cinco prendas sin huecos: donde el SN no es una prenda de esa ranura (0, 0xFFFFFFFF, borrada o
    de otra parte) va la basica del mismo cuerpo. El cliente no comprueba el SN (0x006d0214): uno que no
    existe cae en la fila 0 de ItemTable, que es una cara, y el personaje sale sin pelo."""
    items, clothing = list(items), avatar_items()
    if not clothing:
        return items
    entries = [clothing.get(str(sn)) or {} for sn in items]
    good = [entry.get('part') == part for entry, part in zip(entries, SLOT_PARTS)]
    if all(good):
        return items
    forms = [entry.get('class') for entry, ok in zip(entries, good) if ok]
    form = max(forms, key=forms.count) if forms else 'Form_00_Male'
    basic = basic_body_clothing().get(form) or items
    return [sn if ok else spare for sn, ok, spare in zip(items, good, basic)]


def creation_form(store, account=1):
    """Cuerpo con el que se creo el personaje."""
    return character_form(store.base_outfit(account))


def owned_body_forms(store, account=1):
    from servidor.juego.shop import owned_items
    reverse = {sn: form for form, sn in BODY_ITEMS.items()}
    forms = {creation_form(store, account)}
    forms.update(reverse[sn] for _, sn, *_ in owned_items(store, 8, account) if sn in reverse)
    return forms - {None}


def body_starter_items(store, account=1):
    # UIDs reservados, estables y separados de prendas iniciales/compras. Son el
    # equipo basico del cuerpo adquirido, no compras ni cargos adicionales.
    original = creation_form(store, account)
    forms = owned_body_forms(store, account) - {original}
    defaults = basic_body_clothing()
    return [(account * 1000000 + 100 + index * 5 + slot, sn)
            for index, form in enumerate(BODY_ITEMS) if form in forms
            for slot, sn in enumerate(defaults[form])]


def selected_form(store, account=1):
    row=store.connection.execute('SELECT body_uid FROM character_equipment_extra WHERE account=?',(account,)).fetchone()
    if row and row[0]!=account*1000000+1:
        from servidor.juego.shop_catalog import catalog,key
        owned=store.connection.execute('SELECT item_sn FROM character_shop_items WHERE uid=? AND account=? AND item_type=8 AND (expires=0 OR expires>?)',(row[0],account,int(time.time()))).fetchone()
        if owned:
            return catalog().get(key(8,owned[0]),{}).get('avatar_class')
    return creation_form(store, account)


def item_form_id(item_sn, catalog=None):
    """Indice 1..8 de la clase de cuerpo (0x005e8260 / 0x007fd385) para ropa del inventario."""
    items = avatar_items() if catalog is None else catalog
    form = items.get(str(item_sn), {}).get("class")
    return AVATAR_FORMS.index(form) + 1 if form in AVATAR_FORMS else 1


def inventory_record(uid,sn,expires=0,selected=0,duration=0,quantity=1,key64=None):
    from datetime import datetime
    expiry=datetime.fromtimestamp(expires) if expires else None
    date=(expiry.year,expiry.month,expiry.day,expiry.hour,expiry.minute,expiry.second) if expiry else (0,)*6
    return EVENT_ITEM.pack(uid,sn,expires if key64 is None else key64,selected,duration,quantity,*date)


def inventory_packets(records, limit=8188):
    # Contador uint8 del receptor y cuerpo de como mucho 8188 bytes (transporte): con registros de
    # 33 bytes caben 248, no 250.
    step = min(250, (limit - 1) // max(1, len(records[0]))) if records else 250
    return [bytes((len(records[i:i+step]),))+b''.join(records[i:i+step]) for i in range(0,len(records),step)] or [b'\0']


def creation_basic(entry):
    """Si el cliente ofrece esta prenda al crear el personaje.

    La pantalla de creacion (0x4f873b-0x4f88e4) recorre la ropa de SN mayor a menor y toma, por parte, las tres del
    genero y cuerpo del jugador con condicion 0 (Basic; el cargador 0x7fd2c6 da Basic = 0, Default = 1, New = 2). El
    parche Sin Cash de los lanzadores 3.0.5x deja en 0 las filas de Cash con Discount / Discount2 (cliente/sin_cash.py,
    sin_descuento), asi que esas prendas tambien salen al crear: hay que aceptarlas o el personaje nunca se crea."""
    from servidor.juego.shop import CASH_EN_BEAT
    if entry.get("condition") == "Basic":
        return True
    return (entry.get("condition") in ("Discount", "Discount2") and entry.get("currency") == "Cash"
            and entry.get("kind", 1) in CASH_EN_BEAT)


def creation_problem(body, items=None):
    """Motivo por el que la ropa de un personaje nuevo no vale, o None.

    La pantalla de creacion solo ofrece prendas Basic del mismo cuerpo, una por ranura y en el
    orden de SLOT_PARTS (comprobado con un personaje creado por el cliente real)."""
    if len(body) != 40:
        return "longitud"
    if items is None:
        from servidor.juego.shop_catalog import catalog
        items = catalog()
    entries = [items.get(f"1:{sn}") for sn in struct.unpack_from("<5I", body, 20)]
    if any(entry is None or not creation_basic(entry) for entry in entries):
        return "prenda_que_no_es_de_creacion"
    if [entry.get("part") for entry in entries] != list(SLOT_PARTS):
        return "ranuras_desordenadas"
    forms = {entry.get("avatar_class") for entry in entries}
    if len(forms) != 1 or not forms <= set(BODY_ITEMS):
        return "cuerpos_mezclados"
    return None


def purchased_inventory(store,kind,account=1):
    from servidor.juego.shop import owned_items
    from servidor.juego.shop_catalog import catalog, key
    shop_items=catalog()
    extra=store.connection.execute('SELECT fullset_uid,accessories FROM character_equipment_extra WHERE account=?',(account,)).fetchone()
    selected=({extra[0]}|set(struct.unpack(f'<{len(extra[1])//4}I',extra[1]))) if extra else set()
    from datetime import datetime
    rings={}
    if kind==7 and store.connection.execute("SELECT 1 FROM sqlite_master WHERE name='ring_couples'").fetchone():
        # Anillos de pareja (rings.py): primer u64 = clave del objeto (la del bloque de miembro de
        # 242/246) y segundo = id de la pareja de anillo; asi el cliente los asocia y los activa.
        rings={uid:ring for ring,a_uid,b_uid in store.connection.execute('SELECT id,a_uid,b_uid FROM ring_couples') for uid in (a_uid,b_uid)}
    records=[]
    from servidor.juego.shop import period
    for uid,sn,expires,duration,quantity in owned_items(store,kind,account):
        if shop_items and key(kind, sn) not in shop_items:
            # Evita enviar al cliente un SN fuera de su PARAM (.slk): 0x005e86d9/0x005e8bdb indexa sin cota.
            continue
        duration=period(duration,expires)
        expiry=datetime.fromtimestamp(expires) if expires else None
        date=(expiry.year,expiry.month,expiry.day,expiry.hour,expiry.minute,expiry.second) if expiry else (0,)*6
        if kind==7 and uid in rings:
            records.append(ACCESSORY_ITEM.pack(uid,sn,uid,int(uid in selected),duration,rings[uid],*date))
        elif kind==7:
            # En mascotas el primer u64 debe coincidir con uid (item+0x25/+0x29 en el cliente) para 288/289.
            # Fuera de ring_couples el segundo u64 debe ser 0 (couple_uid): cualquier valor != 0 hace
            # que 0x0046a55f trate el accesorio como item de pareja y muestre "No puede ser equipado."
            is_pet = (shop_items.get(key(7, sn)) or {}).get("part") == "Pet"
            records.append(ACCESSORY_ITEM.pack(uid,sn,uid if is_pet else expires,int(uid in selected),duration,0,*date))
        elif kind in (9, 15):
            records.append(SET_ITEM.pack(uid,sn,expires,int(uid in selected),duration,*date))
        else:
            raise ValueError('El serializador requiere tipo 7, 9 o 15')
    return inventory_packets(records)


def equipped_extra_uids(store,account=1):
    from servidor.juego.shop import owned_items
    from servidor.juego.shop_catalog import catalog, key
    row=store.connection.execute('SELECT fullset_uid,accessories FROM character_equipment_extra WHERE account=?',(account,)).fetchone()
    if not row:return 0xffffffff,[]
    shop_items=catalog()
    form=selected_form(store,account)
    def wearable(kind,sn):
        # Si vence el cuerpo comprado se vuelve al de creacion: un conjunto o accesorio de aquel cuerpo taparia
        # el pelo y la ropa de este sin dibujar nada en su lugar. Sigue guardado para cuando se recupere.
        cls=shop_items.get(key(kind,sn),{}).get('avatar_class') or ''
        return not shop_items or key(kind,sn) in shop_items and (not cls.startswith('Form_') or form is None or cls==form)
    sets={r[0]:r[1] for r in owned_items(store,9,account) if wearable(9,r[1])}
    accessories={r[0]:r[1] for r in owned_items(store,7,account) if wearable(7,r[1])}
    return sets.get(row[0],0xffffffff),[(accessories[uid],uid) for uid in struct.unpack(f'<{len(row[1])//4}I',row[1]) if uid in accessories]


def equipped_extra(store,account=1):
    fullset,pairs=equipped_extra_uids(store,account)
    return fullset,[sn for sn,_uid in pairs]


class Look(NamedTuple):
    """Todo lo que el cliente necesita para dibujar a un personaje, en el orden de los serializadores."""
    parts: list                  # cinco SN en el orden de SLOT_PARTS, sin huecos
    whole_set: int = NO_ITEM     # conjunto puesto: tapa las partes que marca ItemTable_Set
    accessories: tuple = ()      # SN de cada accesorio


def current_look(store, account=1):
    """Lo que lleva puesto la cuenta. Unica fuente de la ropa de 14, 34, 83, 273, 554 y 2010.

    El cliente vacia su lista de jugadores al entrar en una sala (0x005f7a09 -> 0x00806e98) y rehace tambien
    el personaje propio con el 34: un paquete sin el conjunto o sin los accesorios se los quita en pantalla."""
    whole_set, accessories = equipped_extra(store, account)
    return Look(store.current_appearance(account), whole_set, tuple(accessories))


# Indice de cuerpo que el cliente pasa a 0x407a1e (segundo argumento) junto con el genero (primero).
# Al crear personaje (0x5eb2e9) usa 1 si la cuenta es chico y 2 si es chica; el resto sigue el orden
# de las clases (sin comprobar en el juego para Form_01..03). Con 1 a una chica se le pone el
# esqueleto de chico y se deforman hombros, codos y manos.
AVATAR_FORMS = ("Form_00_Male", "Form_00_Female", "Form_01_Male", "Form_01_Female",
                "Form_02_Male", "Form_02_Female", "Form_03_Male", "Form_03_Female")


def avatar_body(appearance):
    """(genero 0 chico / 1 chica, indice de cuerpo 1..8) segun las prendas puestas."""
    try:
        form = character_form(appearance)
    except (OSError, ValueError, KeyError):
        form = None
    if form in AVATAR_FORMS:
        return int(form.endswith("Female")), AVATAR_FORMS.index(form) + 1
    return 0, 1


def character_gender(appearance):
    """Genero ("Male"/"Female") de las prendas con las que se creo el personaje; None si no se sabe."""
    form=character_form(appearance)
    return form.rsplit('_',1)[1] if form else None


def fits_gender(item_sn, gender):
    """False solo si el objeto es una prenda conocida de otro genero. Lo que no es prenda no se oculta."""
    entry = avatar_items().get(str(item_sn))
    return entry is None or gender is None or entry["gender"] == gender


def _save_equipped_composition(store, account, body_uid, part_uids, set_uid, acc_uids, detail):
    """Valida compatibilidad de cuerpo, prendas, accesorios y set completo y guarda el equipo."""
    if store.get(account) is None:
        return False, dict(detail, reason="sin_personaje")
    form = creation_form(store, account)
    if body_uid != account * 1000000 + 1:
        from servidor.juego.shop import owned_items
        from servidor.juego.shop_catalog import catalog as shop_catalog, key
        bodies = {uid: sn for uid, sn, *_ in owned_items(store, 8, account)}
        form = shop_catalog().get(key(8, bodies.get(body_uid, 0)), {}).get("avatar_class")
        if form not in BODY_ITEMS:
            return False, dict(detail, reason="cuerpo_distinto")
    gender = form.rsplit("_", 1)[-1] if form else None
    catalog = avatar_items()
    for slot, uid in enumerate(part_uids):
        item_sn = store.item_for_uid(uid, account)
        entry = catalog.get(str(item_sn)) if item_sn is not None else None
        if item_sn is None:
            return False, dict(detail, reason="uid_desconocido", slot=SLOT_PARTS[slot], uid=uid)
        if entry is None or entry["part"] != SLOT_PARTS[slot]:
            return False, dict(detail, reason="parte_incorrecta", slot=SLOT_PARTS[slot], item_sn=item_sn)
        if not fits_gender(item_sn, gender):
            return False, dict(detail, reason="otro_genero", slot=SLOT_PARTS[slot], item_sn=item_sn)
        if entry["class"] != form:
            return False, dict(detail, reason="otro_cuerpo", slot=SLOT_PARTS[slot], item_sn=item_sn)
    from servidor.juego.shop import owned_items
    from servidor.juego.shop_catalog import catalog as shop_catalog, key
    accessories = {uid: sn for uid, sn, *_ in owned_items(store, 7, account)}
    sets = {uid: sn for uid, sn, *_ in owned_items(store, 9, account)}
    chosen = list(acc_uids)
    if len(set(chosen)) != len(chosen) or any(uid not in accessories for uid in chosen):
        return False, dict(detail, reason="accesorio_no_poseido")
    for uid in chosen:
        entry = shop_catalog()[key(7, accessories[uid])]
        cls = entry["avatar_class"]
        if cls.startswith("Form_") and cls != form:
            return False, dict(detail, reason="accesorio_incompatible")
        if entry.get("gender") in ("Male", "Female") and (not form or not form.endswith("_" + entry["gender"])):
            return False, dict(detail, reason="accesorio_incompatible")
    if set_uid != 0xFFFFFFFF and (set_uid not in sets or shop_catalog()[key(9, sets[set_uid])]["avatar_class"] != form):
        return False, dict(detail, reason="conjunto_incompatible")
    with store.connection:
        store.connection.execute("INSERT INTO character_equipped VALUES (?,?) ON CONFLICT(account) DO UPDATE SET uids=excluded.uids", (account, struct.pack("<5I", *part_uids)))
        store.connection.execute("INSERT INTO character_equipment_extra VALUES (?,?,?,?) ON CONFLICT(account) DO UPDATE SET body_uid=excluded.body_uid,fullset_uid=excluded.fullset_uid,accessories=excluded.accessories", (account, body_uid, set_uid, struct.pack(f"<{len(chosen)}I", *chosen)))
    return True, dict(detail, reason="guardado", item_sns=store.current_appearance(account))


def change_composition(store, body, account=1):
    """Guarda el conjunto de CS_CHANGE_EQUIPCOMPOSITION (109). Devuelve (ok, detalle para el registro).

    Valida que el cuerpo sea el de la cuenta, que cada uid exista, que la prenda corresponda a su ranura
    (cabeza, cara, torso, pantalon, zapatos) y que sea del genero del personaje. Si algo falla no se guarda nada.
    """
    try:
        request = decode_equip_composition(body)
    except ValueError as error:
        return False, dict(reason="tamano", detail=str(error))
    detail = dict(uids=request["parts"], set=request["set"], tail=request["tail"].hex())
    return _save_equipped_composition(store, account, request["body"], request["parts"], request["set"], request.get("accessories", []), detail)


def encode_minishop_equip(account, appearance, whole_set=0xFFFFFFFF, accessories=()):
    """Serializa el selector 3 de 2009/2010 (equipar desde Mini tienda): <cabeza, cara, torso, pantalon, zapatos>.

    El emisor 0x005a07b9 escribe las partes 1 (Head) y 0 (Face) y el receptor 0x0054582e las guarda igual;
    Face = 0 y Head = 1 en la tabla de partes (0x007fd1f8 / 0x007fd207)."""
    head, face, top, bottom, shoes = appearance
    _gender, form = avatar_body(appearance)
    acc_list = tuple(accessories)[:52]
    return struct.pack("<10IB", 0, 3, account, form, head, face, top, bottom, shoes, whole_set, len(acc_list)) + b"".join(struct.pack("<I", sn) for sn in acc_list)


MINISHOP_PREVIEW_SIZE = 248   # 2009/2010 selector 2: <10I> (tag, 2, cuenta, cuerpo, cabeza, cara, top, pantalon, zapatos, set) + 52 acc


def minishop_preview_problem(body):
    """Motivo para no reenviar una vista previa (2009 selector 2) a la sala, o None si se puede.
    Los SN de la vista previa son prendas de la tienda que el jugador se prueba sin tenerlas: el servidor no
    puede exigir que sean suyas, pero si que existan en las tablas del juego. Se reenvian tal cual a toda la sala,
    y la busqueda de SN en el PARAM del cliente no comprueba el rango (0x005e86d9 / 0x005e8bdb, anotado en
    purchased_inventory; sin confirmar en el receptor del selector 2, 0x0054588e)."""
    if len(body) != MINISHOP_PREVIEW_SIZE:
        return "tamano"
    _tag, _sel, _account, body_form, *parts, whole_set = struct.unpack_from("<10I", body)
    accessories = struct.unpack_from("<52I", body, 40)
    if not 1 <= body_form <= len(AVATAR_FORMS):
        return "cuerpo"
    from servidor.juego.shop_catalog import catalog, key
    clothing, shop_items = avatar_items(), catalog()
    if clothing and any(str(sn) not in clothing for sn in parts):
        return "prenda_desconocida"
    if clothing and any(clothing[str(sn)].get("part", part) != part for sn, part in zip(parts, SLOT_PARTS)):
        return "parte_incorrecta"
    # Vacio es solo -1: con 0 el receptor lee la fila anterior a la tabla (0x00545970 / 0x00545a96).
    if shop_items and whole_set != NO_ITEM and key(9, whole_set) not in shop_items:
        return "set_desconocido"
    if shop_items and any(sn != NO_ITEM and key(7, sn) not in shop_items for sn in accessories):
        return "accesorio_desconocido"
    return None


def equip_minishop(store, body, account=1):
    """Resuelve los SN enviados por CUIContent_MiniShop (2009, selector 3) a UIDs propios y los equipa."""
    if len(body) < 41 or body[40] > 52 or len(body) != 41 + body[40] * 4:
        return False, dict(reason="tamano", length=len(body))
    tag, subcmd, req_account, body_form, head_sn, face_sn, top_sn, bottom_sn, shoes_sn, whole_set_sn = struct.unpack_from("<10I", body)
    acc_sns = [sn for sn in struct.unpack_from(f"<{body[40]}I", body, 41) if sn != 0xFFFFFFFF]
    part_sns = [head_sn, face_sn, top_sn, bottom_sn, shoes_sn]
    detail = dict(body_form=body_form, item_sns=part_sns, set_sn=whole_set_sn, acc_sns=acc_sns)
    if tag != 0 or subcmd != 3:
        return False, dict(detail, reason="selector")
    if req_account != account:
        return False, dict(detail, reason="otra_cuenta", req_account=req_account)
    if store.get(account) is None:
        return False, dict(detail, reason="sin_personaje")
    from servidor.juego.shop import owned_items
    from servidor.juego.shop_catalog import catalog as shop_catalog, key
    creation_appearance = store.base_outfit(account)
    original_form = character_form(creation_appearance)
    form = AVATAR_FORMS[body_form - 1] if 1 <= body_form <= len(AVATAR_FORMS) else selected_form(store, account)
    if form not in BODY_ITEMS:
        return False, dict(detail, reason="cuerpo_distinto")
    if form == original_form:
        body_uid = account * 1000000 + 1
    else:
        sc = shop_catalog()
        body_uid = next((uid for uid, sn, *_ in owned_items(store, 8, account) if sc.get(key(8, sn), {}).get("avatar_class") == form), None)
        if body_uid is None:
            return False, dict(detail, reason="cuerpo_distinto")
    # Prioriza UIDs ya equipados y luego compras, ropa inicial del cuerpo y prendas de creacion.
    sn_to_uid = {}
    for slot, sn in enumerate(creation_appearance):
        sn_to_uid[sn] = account * 1000000 + 2 + slot
    for uid, sn in body_starter_items(store, account):
        sn_to_uid[sn] = uid
    for uid, sn in store.purchases(account):
        sn_to_uid[sn] = uid
    for uid in store.equipped(account) or ():
        sn = store.item_for_uid(uid, account)
        if sn is not None:
            sn_to_uid[sn] = uid
    part_uids = []
    for slot, sn in enumerate(part_sns):
        uid = sn_to_uid.get(sn)
        if uid is None:
            return False, dict(detail, reason="prenda_no_poseida", slot=SLOT_PARTS[slot], item_sn=sn)
        part_uids.append(uid)
    extra = store.connection.execute("SELECT fullset_uid, accessories FROM character_equipment_extra WHERE account=?", (account,)).fetchone()
    set_uid = 0xFFFFFFFF
    if whole_set_sn != 0xFFFFFFFF:
        owned_sets = [(uid, sn) for uid, sn, *_ in owned_items(store, 9, account)]
        preferred_set = extra[0] if extra else None
        set_uid = next((uid for uid, sn in owned_sets if sn == whole_set_sn and uid == preferred_set), None)
        if set_uid is None:
            set_uid = next((uid for uid, sn in owned_sets if sn == whole_set_sn), None)
        if set_uid is None:
            return False, dict(detail, reason="conjunto_no_poseido", item_sn=whole_set_sn)
    owned_acc = [(uid, sn) for uid, sn, *_ in owned_items(store, 7, account)]
    preferred_acc = set(struct.unpack(f"<{len(extra[1]) // 4}I", extra[1])) if extra else set()
    used_acc = set()
    chosen_acc = []
    for sn in acc_sns:
        uid = next((u for u, s in owned_acc if s == sn and u in preferred_acc and u not in used_acc), None)
        if uid is None:
            uid = next((u for u, s in owned_acc if s == sn and u not in used_acc), None)
        if uid is None:
            return False, dict(detail, reason="accesorio_no_poseido", item_sn=sn)
        used_acc.add(uid)
        chosen_acc.append(uid)
    return _save_equipped_composition(store, account, body_uid, part_uids, set_uid, chosen_acc, detail)


def body_item(appearance):
    form=character_form(appearance)
    if form in BODY_ITEMS:return BODY_ITEMS[form]
    raise ValueError("La apariencia no contiene un tipo de cuerpo reconocido")


def event_inventory(store, account=1):
    if store.get(account) is None:
        return b"\0"
    selected = body_item(store.base_outfit(account))
    connection = store.connection
    with connection:
        connection.execute("CREATE TABLE IF NOT EXISTS character_event_inventory (account INTEGER PRIMARY KEY REFERENCES characters(account), uid INTEGER NOT NULL UNIQUE, item_sn INTEGER NOT NULL, selected INTEGER NOT NULL CHECK(selected = 1))")
        connection.execute("INSERT INTO character_event_inventory VALUES (?, ?, ?, 1) ON CONFLICT(account) DO UPDATE SET item_sn=excluded.item_sn",
                           (account, account * 1000000 + 1, selected))
    uid, item_sn, state = connection.execute("SELECT uid, item_sn, selected FROM character_event_inventory WHERE account = ?", (account,)).fetchone()
    # uid, GeneralItemSN, expiration64, equipped state, duration mode, quantity,
    # expiration year/month/day/hour/minute/second. Basic bodies are permanent.
    from servidor.juego.shop import consolidate_general_stacks, owned_items, period
    consolidate_general_stacks(store, account)
    extra=connection.execute('SELECT body_uid FROM character_equipment_extra WHERE account=?',(account,)).fetchone()
    general=owned_items(store,8,account)
    selected_uid=extra[0] if extra and extra[0] in {uid}|{row[0] for row in general} else uid
    records=[inventory_record(uid,item_sn,selected=int(uid==selected_uid),key64=uid)]
    records += [inventory_record(u,s,e,int(u==selected_uid),period(d,e),q,key64=u) for u,s,e,d,q in general]
    if len(records)>255:raise ValueError('Inventario general supera contador uint8')
    return bytes((len(records),))+b''.join(records)


def clothing_inventory(store, account=1):
    if store.get(account) is None:
        return b"\0"
    appearance = store.base_outfit(account)
    catalog = avatar_items()
    for identifier in appearance:
        if str(identifier) not in catalog:
            raise ValueError(f"Prenda no encontrada en los recursos: {identifier}")
    connection = store.connection
    with connection:
        connection.execute("CREATE TABLE IF NOT EXISTS character_clothing_inventory (account INTEGER NOT NULL REFERENCES characters(account), slot INTEGER NOT NULL, uid INTEGER NOT NULL UNIQUE, item_sn INTEGER NOT NULL, PRIMARY KEY(account, slot))")
        for slot, item_sn in enumerate(appearance):
            connection.execute("INSERT INTO character_clothing_inventory VALUES (?, ?, ?, ?) ON CONFLICT(account, slot) DO UPDATE SET item_sn=excluded.item_sn",
                               (account, slot, account * 1000000 + 2 + slot, item_sn))
    entries = connection.execute("SELECT uid, item_sn FROM character_clothing_inventory WHERE account=? ORDER BY slot", (account,)).fetchall()
    # Same 29-byte wire record as packet24; 0x005e8260 sets its internal
    # type=1 (ItemTable). State=1 fills all five equipped slots in 0x00809d15.
    # Los objetos comprados se envian sin equipar (estado 0) tras las cinco prendas puestas.
    bought = store.purchases(account)
    # Estado 1 = puesto: una prenda por ranura, las mismas que el 14 y el 34 (worn_parts). Los objetos de otro
    # genero que el personaje no se envian al inventario.
    owned_forms=owned_body_forms(store,account)
    worn = {uid for uid, _ in store.worn_parts(account)}
    # El receptor 0x005e8260 (17) guarda el cuarto u32 (offset +0x12) como indice de clase/cuerpo 1..8,
    # no como cantidad; 0x00488a56->0x004889d8 y 0x0048f8ca rechazan equipar si no coincide con el cuerpo.
    records = [inventory_record(uid,item_sn,selected=int(uid in worn),quantity=item_form_id(item_sn,catalog))
               for uid,item_sn in entries if catalog.get(str(item_sn),{}).get('class') in owned_forms]
    shop=__import__('servidor.juego.shop', fromlist=['owned_items'])
    typed={uid:(expires,shop.period(duration,expires),quantity) for uid,_,expires,duration,quantity in shop.owned_items(store,1,account)}
    records += [inventory_record(uid,item_sn,typed.get(uid,(0,0,1))[0],selected=int(uid in worn),
                                 duration=typed.get(uid,(0,0,1))[1],quantity=item_form_id(item_sn,catalog))
                for uid,item_sn in bought if catalog.get(str(item_sn),{}).get('class') in owned_forms]
    records += [inventory_record(uid, sn, selected=int(uid in worn), quantity=item_form_id(sn, catalog))
                for uid, sn in body_starter_items(store, account)]
    if len(records)>255:raise ValueError('Inventario de ropa supera contador uint8; dividir antes de enviar')
    return bytes((len(records),)) + b"".join(records)


def character_info(store, requested_name, account=1):
    creation = store.get(account)
    if creation is None or requested_name.split(b"\0", 1)[0].upper() != creation[:20].split(b"\0", 1)[0].upper():
        return encode_msn_charinfo_not_found(requested_name, account)
    profile = store.profile(account)
    # Header level at 53 also gates the receiver's successful path; zero is
    # not-found. Offset 54 is XP, not an unused field.
    appearance, whole, accessories = current_look(store, account)
    head, face, top, bottom, shoes = appearance
    accessories = accessories[:255]
    extra_bytes = 4 * len(accessories)
    packet = bytearray(413 + extra_bytes)
    struct.pack_into("<BI20sHBI20sBBI100s", packet, 0, 0, account, creation[:20],
                     0, 0, 0, b"", 0, profile["level"], profile["experience"], b"")
    # Additional optional profile strings and social information remain empty.
    packet[158:178] = creation[:20]
    # Receptor 0x005e11d4..0x005e12dc: cuerpo, cabeza (parte 1), cara (parte 0), torso, pantalon, zapatos,
    # conjunto; mismo orden que 14, 34 y 83.
    # El primer uint32 es el indice de cuerpo (0x0058b9c2 lee [0xd5bf1c + i*4]): 1 chico, 2 chica...
    # Con el numero de cuenta, cualquier cuenta distinta de 1 cerraba el juego al abrir la ficha.
    gender, form = avatar_body(appearance)
    packet[52] = gender  # primer argumento de 0x407a1e (genero); con 0 a una chica le falta la cara
    struct.pack_into("<7I", packet, 338, form, head, face, top, bottom, shoes, whole)
    packet[366] = len(accessories)
    base = 367 + extra_bytes
    if accessories:
        struct.pack_into(f"<{len(accessories)}I", packet, 367, *accessories)
    # Diario (0x5e13aa..0x5e1460 / CUIContent_CharacterInfo 0x63353f..0x6338e0):
    # base+12..base+36 llevan victorias, derrotas, empates, total combos, total wows, ace (6 u32) y space % (u8).
    from servidor.juego.match_results import MatchResults
    wins, losses, draws, all_combos, all_wows, aces, space_rate = MatchResults.stats(store.connection, account)
    struct.pack_into("<6IB", packet, base + 12, wins, losses, draws, all_combos, all_wows, aces, space_rate)
    packet[412 + extra_bytes] = 1  # appearance visible (model+0x95)
    return bytes(packet)
