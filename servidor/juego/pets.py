"""Mascotas: persistencia en SQLite y manejo de CS_GENERIC_PET (288) / SC_GENERIC_PET (289).

Mascotas evolutivas (pet_evolution_info y pet_evolution_step del cliente). R = leido del exe, I = inferido:
- El diario muestra el paso (1 a 4), la EXP del tramo, el cumpleaños (val_d, AAAAMMDD) y los segundos de comida que
  quedan (val_e), que el cliente descuenta solo (R 0x684e19, 0x68534a). Paso fuera de 1..4 = cierre (R 0x956833).
- La EXP la decide el servidor: el cliente suma el u32 en 74 del registro del 81 a la mascota puesta (R 0x8606cb).
  Regla propia: gana la EXP base de la cancion; sin comida da el bono pero no crece (74 = 0).
- Evolucionar es manual (288 sub=6): exige la EXP del paso siguiente y gasta una «Evolucion de mascota» (SN 754).
- Comer (288 sub=7): opcion 1, 2 o 3 = 1, 7 o 30 dias (regla propia), a los corazones de Heart_Day/Week/Month.
"""

import sqlite3
import struct
import time

from servidor.juego.shop import PET_EVOLUTION_SN, _consume_general_row, _consumed_packets, owned_items
from servidor.juego.shop_catalog import catalog, key

SC_GENERIC_PET = 289
PET_KIND = 7
PET_PART = "Pet"
DAY = 86400
DEFAULT_PET_ENERGY = 30 * DAY  # DEFAULT_PET_ENERGY del cliente: 30 dias, lo mismo que pone al evolucionar (R 0x69cfc5)
DEFAULT_PET_STEP = 1
DEFAULT_PET_STATE = 1
# pet_evolution_step: EXP acumulada con que empieza cada paso, del 1 al 4 (R).
PET_STEP_EXP = (0, 2500, 10000, 27500)
PET_MAX_STEP = len(PET_STEP_EXP)
# La EXP no pasa del umbral del ultimo paso: ahi el diario ya enseña la barra llena (R 0x685423).
PET_MAX_EXP = PET_STEP_EXP[-1]
# 288 sub=7: opcion de la ventana de comida (R 0x69de74/a9/de) -> dias de comida (regla propia).
FOOD_DAYS = {1: 1, 2: 7, 3: 30}
# Corazones de cada opcion si el catalogo no los trae: Heart_Day/Week/Month valen esto en todas las filas de la tabla.
FOOD_HEARTS = (24, 48, 96)
U32_MAX = 0xFFFFFFFF

_PET_ENTRY_STRUCT = struct.Struct("<QI20sBBIII")
_SUB1_HEADER = struct.Struct("<BIB")
_EVOLVE = struct.Struct("<BBIQIB")   # 289 sub=6: 6, resultado, cuenta, uid, SN, paso nuevo (R 0x5d6722)
_FEED = struct.Struct("<BBQBII")     # 289 sub=7: 7, resultado, uid, paso, segundos de comida, corazones (R 0x5d6a3a)


def _now(now=None):
    return int(time.time() if now is None else now)


def clamp_step(step):
    """Paso que se puede mandar: el cliente lee la tabla del paso sin comprobar nada (R 0x956833)."""
    return min(PET_MAX_STEP, max(1, int(step or 1)))


def birthday(moment):
    """Cumpleaños como lo enseña el diario («%d»): AAAAMMDD."""
    local = time.localtime(moment)
    return local.tm_year * 10000 + local.tm_mon * 100 + local.tm_mday


def ensure_table(connection, now=None):
    connection.execute(
        "CREATE TABLE IF NOT EXISTS character_pets ("
        "uid INTEGER PRIMARY KEY, "
        "account INTEGER NOT NULL, "
        "item_sn INTEGER NOT NULL, "
        "name BLOB NOT NULL DEFAULT X'', "
        "step INTEGER NOT NULL DEFAULT 1, "
        "state INTEGER NOT NULL DEFAULT 1, "
        "exp INTEGER NOT NULL DEFAULT 0, "
        "val_d INTEGER NOT NULL DEFAULT 0, "
        "val_e INTEGER NOT NULL DEFAULT 2592000, "
        "food_until INTEGER NOT NULL DEFAULT 0)"
    )
    if "food_until" not in {row[1] for row in connection.execute("PRAGMA table_info(character_pets)")}:
        _migrate(connection, _now(now))


def _migrate(connection, now):
    """Bases de antes de la comida: val_e eran los segundos (fijos) y val_d valia 0. La comida pasa a ser una fecha
    limite (food_until) y el cumpleaños, la fecha de compra (o hoy, si no se sabe)."""
    with connection:
        connection.execute("ALTER TABLE character_pets ADD COLUMN food_until INTEGER NOT NULL DEFAULT 0")
        connection.execute("UPDATE character_pets SET food_until = ? + MAX(0, val_e), step = MIN(?, MAX(1, step))",
                           (now, PET_MAX_STEP))
        try:
            rows = connection.execute(
                "SELECT p.uid, COALESCE(MAX(s.purchased), 0) FROM character_pets p "
                "LEFT JOIN character_shop_items s ON s.uid = p.uid WHERE p.val_d = 0 GROUP BY p.uid").fetchall()
        except sqlite3.OperationalError:
            rows = connection.execute("SELECT uid, 0 FROM character_pets WHERE val_d = 0").fetchall()
        connection.executemany("UPDATE character_pets SET val_d = ? WHERE uid = ?",
                               [(birthday(purchased if purchased > 0 else now), uid) for uid, purchased in rows])


def _pad_name20(value):
    if isinstance(value, str):
        raw = value.encode("cp1252", errors="replace")
    else:
        raw = bytes(value or b"")
    raw = raw.split(b"\x00", 1)[0][:20]
    return raw + b"\x00" * (20 - len(raw))


def _extract_valid_name(raw20):
    trimmed = bytes(raw20[:20]).split(b"\x00", 1)[0]
    if not trimmed:
        return None
    if any(b < 0x20 or b == 0x7F for b in trimmed):
        return None
    return trimmed


def is_pet_sn(item_sn, items=None):
    shop_items = items if items is not None else catalog()
    entry = shop_items.get(key(PET_KIND, item_sn))
    return bool(entry and entry.get("part") == PET_PART)


def evolution(item_sn, items=None):
    """[EXP, Beat, Amor, Fam] en % de los pasos 1 a 4 de una mascota evolutiva (shop_catalog), o None si no lo es."""
    shop_items = items if items is not None else catalog()
    rows = shop_items.get(key(PET_KIND, item_sn), {}).get("evolution")
    return rows if rows and len(rows) >= PET_MAX_STEP else None


def register_pet(store, account, uid, item_sn, *, name=b"", step=DEFAULT_PET_STEP,
                 state=DEFAULT_PET_STATE, exp=0, val_d=0, val_e=DEFAULT_PET_ENERGY, items=None, now=None):
    """Registra una mascota si existe en el catalogo y aun no tiene fila. val_e: segundos de comida con que empieza."""
    if not uid or not is_pet_sn(item_sn, items):
        return False
    now = _now(now)
    ensure_table(store.connection, now)
    clean_name = _extract_valid_name(name) or b"" if name else b""
    store.connection.execute(
        "INSERT OR IGNORE INTO character_pets(uid, account, item_sn, name, step, state, exp, val_d, val_e, food_until) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (int(uid), int(account), int(item_sn), clean_name, clamp_step(step), int(state), int(exp),
         int(val_d) or birthday(now), int(val_e), now + max(0, int(val_e))),
    )
    store.connection.commit()
    return True


def sync_owned_pets(store, account=1, now=None):
    """Sincroniza `character_pets` con las mascotas compradas o reclamadas de la cuenta."""
    now = _now(now)
    ensure_table(store.connection, now)
    items = catalog()
    pets = [(row[0], row[1]) for row in owned_items(store, PET_KIND, account) if is_pet_sn(row[1], items)]
    owned_uids = {uid for uid, _sn in pets}
    for uid, sn in pets:
        store.connection.execute(
            "INSERT OR IGNORE INTO character_pets(uid, account, item_sn, name, step, state, exp, val_d, val_e, food_until) "
            "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
            (uid, account, sn, b"", DEFAULT_PET_STEP, DEFAULT_PET_STATE, birthday(now), DEFAULT_PET_ENERGY,
             now + DEFAULT_PET_ENERGY),
        )
    existing = [
        r[0]
        for r in store.connection.execute(
            "SELECT uid FROM character_pets WHERE account=?", (account,)
        ).fetchall()
    ]
    stale = [uid for uid in existing if uid not in owned_uids]
    if stale:
        placeholders = ",".join("?" for _ in stale)
        store.connection.execute(
            f"DELETE FROM character_pets WHERE account=? AND uid IN ({placeholders})",
            (account, *stale),
        )
    store.connection.commit()


def pet_rows(store, account=1, now=None):
    """(uid, SN, nombre, paso, estado, EXP, cumpleaños, segundos de comida que quedan) de cada mascota de la cuenta.
    Las mascotas que no son evolutivas no comen: van siempre con DEFAULT_PET_ENERGY. Con 0 el cliente abriria la
    ventana de comida, que busca su coste en pet_evolution_info por SN y paso, y esas no tienen fila (R 0x5793c0)."""
    now = _now(now)
    sync_owned_pets(store, account, now)
    rows = store.connection.execute(
        "SELECT uid, item_sn, name, step, state, exp, val_d, MIN(?, MAX(0, food_until - ?)) "
        "FROM character_pets WHERE account=? ORDER BY uid",
        (U32_MAX, now, account),
    ).fetchall()
    items = catalog()
    return [row if evolution(row[1], items) is not None else (*row[:7], DEFAULT_PET_ENERGY) for row in rows]


def equipped_pet_info(store, account=1, accessories=None):
    """Devuelve (pet_flag, pet_step, pet_name_bytes) de la mascota equipada, o (0, 0, b'')."""
    if accessories is None:
        from servidor.juego.avatar_inventory import equipped_extra_uids
        _fullset, accessories = equipped_extra_uids(store, account)
    if not accessories:
        return 0, 0, b""
    items = catalog()
    rows = {r[0]: r for r in pet_rows(store, account)}
    for entry in accessories:
        if not isinstance(entry, (tuple, list)) or len(entry) < 2:
            continue
        sn, uid = int(entry[0]), int(entry[1])
        if uid in rows:
            _uid, _sn, name, step, _state, _exp, _val_d, _val_e = rows[uid]
            return 1, clamp_step(step), bytes(name or b"")[:20]
        if is_pet_sn(sn, items):
            return 1, DEFAULT_PET_STEP, b""
    return 0, 0, b""


def worn_pet(store, account=1, accessories=None):
    """(uid, SN, paso, EXP, comida hasta) de la mascota puesta, o None. Es el gancho BonusStore.pet (bonuses.py)."""
    if accessories is None:
        from servidor.juego.avatar_inventory import equipped_extra_uids
        _fullset, accessories = equipped_extra_uids(store, account)
    items = catalog()
    worn = [(int(entry[0]), int(entry[1])) for entry in accessories or ()
            if isinstance(entry, (tuple, list)) and len(entry) >= 2 and is_pet_sn(entry[0], items)]
    if not worn:
        return None
    ensure_table(store.connection)
    query = "SELECT uid, item_sn, step, exp, food_until FROM character_pets WHERE account=? AND uid=?"
    for _sn, uid in worn:
        row = store.connection.execute(query, (account, uid)).fetchone()
        if row is None:
            sync_owned_pets(store, account)
            row = store.connection.execute(query, (account, uid)).fetchone()
        if row is not None:
            return row[0], row[1], clamp_step(row[2]), row[3], row[4]
    return None


def song_exp_gain(exp, base_exp):
    """EXP que gana la mascota en una cancion: la EXP base de la cancion, sin pasar de PET_MAX_EXP."""
    return max(0, min(int(base_exp), PET_MAX_EXP - int(exp)))


def save_song_exp(store, gains):
    """Guarda la EXP de mascota de una cancion. gains: cuenta -> (uid, EXP), lo que el 81 puso en 74
    (RoomSession.pet_exp). No sube de paso: evolucionar es manual (288 sub=6)."""
    rows = [(PET_MAX_EXP, amount, account, uid) for account, (uid, amount) in gains.items() if amount > 0]
    if not rows:
        return
    ensure_table(store.connection)
    with store.connection:
        store.connection.executemany(
            "UPDATE character_pets SET exp = MIN(?, exp + ?) WHERE account=? AND uid=?", rows)


def encode_pet_list(store, account=1, now=None):
    """289 sub=1: lista completa de mascotas de la cuenta para el PetMgr del cliente."""
    rows = pet_rows(store, account, now)[:255]
    parts = [_SUB1_HEADER.pack(1, account, len(rows))]
    for uid, item_sn, name, step, state, exp, val_d, val_e in rows:
        parts.append(
            _PET_ENTRY_STRUCT.pack(
                uid, item_sn, _pad_name20(name), clamp_step(step), state, exp, val_d, val_e
            )
        )
    return SC_GENERIC_PET, b"".join(parts)


def _hearts(connection, account):
    row = connection.execute("SELECT hearts FROM character_settings WHERE account=?", (account,)).fetchone()
    return max(0, min(U32_MAX, row[0])) if row else 0


def _evolve(store, account, uid, now, room, seat):
    """288 sub=6: paso + 1 si tiene la EXP del paso siguiente y una «Evolucion de mascota» (SN 754), que se gasta.
    La EXP queda en el umbral del paso nuevo y la comida, en 30 dias: lo mismo que hace el cliente (R 0x69cfc5)."""
    sync_owned_pets(store, account, now)
    connection = store.connection
    row = connection.execute(
        "SELECT item_sn, step, exp FROM character_pets WHERE account=? AND uid=?", (account, uid)).fetchone()
    sn, step, exp = row if row else (0, DEFAULT_PET_STEP, 0)
    step = clamp_step(step)
    failed = ([(SC_GENERIC_PET, _EVOLVE.pack(6, 0, account, uid, sn, step))], [])
    if row is None or evolution(sn) is None or step >= PET_MAX_STEP or exp < PET_STEP_EXP[step]:
        return failed
    new_step = step + 1
    with connection:
        item = connection.execute(
            "SELECT uid, quantity FROM character_shop_items WHERE account=? AND item_type=8 AND item_sn=? AND quantity>0 "
            "AND (expires=0 OR expires>?) ORDER BY uid LIMIT 1", (account, PET_EVOLUTION_SN, now)).fetchone()
        if item is None:
            return failed
        _consume_general_row(connection, account, *item)
        # Al menos 30 dias de comida, como pone el cliente; la que ya estaba pagada y dura mas no se pierde.
        connection.execute("UPDATE character_pets SET step=?, exp=?, food_until=MAX(food_until, ?) WHERE account=? AND uid=?",
                           (new_step, PET_STEP_EXP[new_step - 1], now + DEFAULT_PET_ENERGY, account, uid))
    replies = _consumed_packets(store, account, *item)
    notice = (SC_GENERIC_PET, _EVOLVE.pack(6, 1, account, uid, sn, new_step))
    if room is None or seat is None:
        return replies + [notice], []
    # En la sala el mismo 289 pone el paso a los demas (avatar+0x95, CommonEvent). Solo a los de esta sala: a quien no
    # tiene esa cuenta en la suya se le cierra el juego (R 0x4674fe, 0x57d825). Al dueño le llega una sola vez.
    seat.wear(store)
    if not any(int(entry[1]) == uid for entry in seat.accessory_uids or ()):
        return replies + [notice], []
    room.look_changed(seat)  # quien vuelve de los resultados recibe el 83 con el paso nuevo (Room.settle)
    if any(other is seat for other in room.present()):
        return replies, [notice]
    return replies + [notice], [notice]


def _feed(store, account, body, now):
    """288 sub=7 <BQB> (7, uid, opcion): cobra los corazones de la opcion y suma sus dias de comida.
    Siempre contesta <BBQBII>: sin respuesta la ventana se queda esperando."""
    uid = struct.unpack_from("<Q", body, 1)[0]
    option = body[9] if len(body) >= 10 else 0
    sync_owned_pets(store, account, now)
    connection = store.connection
    row = connection.execute(
        "SELECT item_sn, step, food_until FROM character_pets WHERE account=? AND uid=?", (account, uid)).fetchone()
    sn, step, food_until = row if row else (0, DEFAULT_PET_STEP, now)
    paid = False
    if row is not None and evolution(sn) is None:
        # Solo comen las evolutivas: a las demas no se les cobra y siguen con comida (pet_rows).
        food_until = now + DEFAULT_PET_ENERGY
    elif row is not None and option in FOOD_DAYS:
        cost = int((catalog().get(key(PET_KIND, sn), {}).get("hearts") or FOOD_HEARTS)[option - 1])
        with connection:
            connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (?)", (account,))
            paid = bool(connection.execute(
                "UPDATE character_settings SET hearts = hearts - ? WHERE account=? AND hearts >= ?",
                (cost, account, cost)).rowcount)
            if paid:
                food_until = min(max(now, food_until) + FOOD_DAYS[option] * DAY, now + U32_MAX)
                connection.execute("UPDATE character_pets SET food_until=? WHERE account=? AND uid=?",
                                   (food_until, account, uid))
    left = max(0, food_until - now)
    return [(SC_GENERIC_PET, _FEED.pack(7, int(paid), uid, clamp_step(step), left, _hearts(connection, account)))], []


def handle_packet(store, body, account=1, *, room=None, seat=None, now=None):
    """Procesa CS_GENERIC_PET (288) y devuelve (reply_packets, room_broadcast_packets)."""
    if not body:
        return [], []
    now = _now(now)
    sub = body[0]
    if sub == 1:
        target = struct.unpack_from("<I", body, 1)[0] if len(body) >= 5 else account
        return [encode_pet_list(store, target or account, now)], []

    if sub == 3:
        if len(body) >= 33:
            uid, raw_name = struct.unpack_from("<Q", body, 1)[0], body[13:33]
        elif len(body) >= 29:
            uid, raw_name = struct.unpack_from("<Q", body, 1)[0], body[9:29]
        else:
            return [encode_pet_list(store, account, now)], []
        sync_owned_pets(store, account, now)
        clean_name = _extract_valid_name(raw_name)
        row = store.connection.execute(
            "SELECT uid, name FROM character_pets WHERE account=? AND uid=?",
            (account, uid),
        ).fetchone()
        if row and clean_name is not None:
            store.connection.execute(
                "UPDATE character_pets SET name=? WHERE account=? AND uid=?",
                (clean_name, account, uid),
            )
            store.connection.commit()
            saved_name = _pad_name20(clean_name)
        else:
            saved_name = _pad_name20(row[1] if row else b"")
        replies = [
            (SC_GENERIC_PET, struct.pack("<BQ20s", 3, uid, saved_name)),
            encode_pet_list(store, account, now),
        ]
        room_packets = []
        if room is not None and seat is not None:
            seat.wear(store)
            room_packets.append(room.look_changed(seat))
        return replies, room_packets

    if sub == 6 and len(body) >= 9:
        return _evolve(store, account, struct.unpack_from("<Q", body, 1)[0], now, room, seat)

    if sub == 7 and len(body) >= 9:
        return _feed(store, account, body, now)

    if sub == 10 and len(body) >= 9:
        # 289 <BQI> (10, uid, segundos que quedan): con 0 el cliente avisa de que no tiene comida (R 0x5d6485).
        uid = struct.unpack_from("<Q", body, 1)[0]
        left = next((row[7] for row in pet_rows(store, account, now) if row[0] == uid), 0)
        return [(SC_GENERIC_PET, struct.pack("<BQI", 10, uid, left))], []

    if sub == 11 and len(body) >= 33:
        uid, sn = struct.unpack_from("<QI", body, 1)
        raw_name = body[13:33]
        register_pet(store, account, uid, sn, now=now)
        sync_owned_pets(store, account, now)
        clean_name = _extract_valid_name(raw_name)
        row = store.connection.execute(
            "SELECT item_sn, name FROM character_pets WHERE account=? AND uid=?",
            (account, uid),
        ).fetchone()
        if row and clean_name is not None:
            store.connection.execute(
                "UPDATE character_pets SET name=? WHERE account=? AND uid=?",
                (clean_name, account, uid),
            )
            store.connection.commit()
            saved_sn, saved_name, res = row[0], _pad_name20(clean_name), 1
        elif row:
            saved_sn, saved_name, res = row[0], _pad_name20(row[1]), 1
        else:
            saved_sn, saved_name, res = sn, _pad_name20(raw_name), 0
        replies = [
            (SC_GENERIC_PET, struct.pack("<BBIQI20s", 11, res, account, uid, saved_sn, saved_name)),
            encode_pet_list(store, account, now),
        ]
        room_packets = []
        if res == 1 and room is not None and seat is not None:
            seat.wear(store)
            room_packets.append(room.look_changed(seat))
        return replies, room_packets

    return [], []
