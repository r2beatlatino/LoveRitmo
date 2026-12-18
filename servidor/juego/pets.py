"""Mascotas: persistencia en SQLite y manejo de CS_GENERIC_PET (288) / SC_GENERIC_PET (289)."""

import struct

from servidor.juego.shop import owned_items
from servidor.juego.shop_catalog import catalog, key

SC_GENERIC_PET = 289
PET_KIND = 7
PET_PART = "Pet"
DEFAULT_PET_ENERGY = 2592000  # ~30 dias activos (+0x3f=0 en el cliente)
DEFAULT_PET_STEP = 1
DEFAULT_PET_STATE = 1

_PET_ENTRY_STRUCT = struct.Struct("<QI20sBBIII")
_SUB1_HEADER = struct.Struct("<BIB")


def ensure_table(connection):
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
        "val_e INTEGER NOT NULL DEFAULT 2592000)"
    )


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


def register_pet(store, account, uid, item_sn, *, name=b"", step=DEFAULT_PET_STEP,
                 state=DEFAULT_PET_STATE, exp=0, val_d=0, val_e=DEFAULT_PET_ENERGY, items=None):
    """Registra una mascota si existe en el catalogo y aun no tiene fila."""
    if not uid or not is_pet_sn(item_sn, items):
        return False
    ensure_table(store.connection)
    clean_name = _extract_valid_name(name) or b"" if name else b""
    store.connection.execute(
        "INSERT OR IGNORE INTO character_pets(uid, account, item_sn, name, step, state, exp, val_d, val_e) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (int(uid), int(account), int(item_sn), clean_name, int(step), int(state), int(exp), int(val_d), int(val_e)),
    )
    store.connection.commit()
    return True


def sync_owned_pets(store, account=1):
    """Sincroniza `character_pets` con las mascotas compradas o reclamadas de la cuenta."""
    ensure_table(store.connection)
    items = catalog()
    pets = [(row[0], row[1]) for row in owned_items(store, PET_KIND, account) if is_pet_sn(row[1], items)]
    owned_uids = {uid for uid, _sn in pets}
    for uid, sn in pets:
        store.connection.execute(
            "INSERT OR IGNORE INTO character_pets(uid, account, item_sn, name, step, state, exp, val_d, val_e) "
            "VALUES (?, ?, ?, ?, ?, ?, 0, 0, ?)",
            (uid, account, sn, b"", DEFAULT_PET_STEP, DEFAULT_PET_STATE, DEFAULT_PET_ENERGY),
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


def pet_rows(store, account=1):
    sync_owned_pets(store, account)
    return store.connection.execute(
        "SELECT uid, item_sn, name, step, state, exp, val_d, val_e "
        "FROM character_pets WHERE account=? ORDER BY uid",
        (account,),
    ).fetchall()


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
            return 1, max(1, int(step)), bytes(name or b"")[:20]
        if is_pet_sn(sn, items):
            return 1, DEFAULT_PET_STEP, b""
    return 0, 0, b""


def encode_pet_list(store, account=1):
    """289 sub=1: lista completa de mascotas de la cuenta para el PetMgr del cliente."""
    rows = pet_rows(store, account)[:255]
    parts = [_SUB1_HEADER.pack(1, account, len(rows))]
    for uid, item_sn, name, step, state, exp, val_d, val_e in rows:
        parts.append(
            _PET_ENTRY_STRUCT.pack(
                uid, item_sn, _pad_name20(name), step, state, exp, val_d, val_e
            )
        )
    return SC_GENERIC_PET, b"".join(parts)


def handle_packet(store, body, account=1, *, room=None, seat=None):
    """Procesa CS_GENERIC_PET (288) y devuelve (reply_packets, room_broadcast_packets)."""
    if not body:
        return [], []
    sub = body[0]
    if sub == 1:
        target = struct.unpack_from("<I", body, 1)[0] if len(body) >= 5 else account
        return [encode_pet_list(store, target or account)], []

    if sub == 3:
        if len(body) >= 33:
            uid, raw_name = struct.unpack_from("<Q", body, 1)[0], body[13:33]
        elif len(body) >= 29:
            uid, raw_name = struct.unpack_from("<Q", body, 1)[0], body[9:29]
        else:
            return [encode_pet_list(store, account)], []
        sync_owned_pets(store, account)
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
            encode_pet_list(store, account),
        ]
        room_packets = []
        if room is not None and seat is not None:
            seat.wear(store)
            room_packets.append(room.look_changed(seat))
        return replies, room_packets

    if sub == 6 and len(body) >= 9:
        uid = struct.unpack_from("<Q", body, 1)[0]
        sync_owned_pets(store, account)
        row = store.connection.execute(
            "SELECT exp, step FROM character_pets WHERE account=? AND uid=?",
            (account, uid),
        ).fetchone()
        if not row:
            return [(SC_GENERIC_PET, struct.pack("<BBIQIB", 6, 0, account, uid, 0, 0))], []
        exp, step = row
        exp += 10
        new_step = max(step, 1 + min(2, exp // 100))
        store.connection.execute(
            "UPDATE character_pets SET exp=?, step=? WHERE account=? AND uid=?",
            (exp, new_step, account, uid),
        )
        store.connection.commit()
        replies = [
            (SC_GENERIC_PET, struct.pack("<BBIQIB", 6, 1, account, uid, exp, new_step)),
            encode_pet_list(store, account),
        ]
        return replies, []

    if sub == 7 and len(body) >= 9:
        uid = struct.unpack_from("<Q", body, 1)[0]
        sync_owned_pets(store, account)
        row = store.connection.execute(
            "SELECT step, exp, val_e FROM character_pets WHERE account=? AND uid=?",
            (account, uid),
        ).fetchone()
        if not row:
            return [(SC_GENERIC_PET, struct.pack("<BBQBII", 7, 0, uid, 0, 0, 0))], []
        step, exp, val_e = row
        val_e = DEFAULT_PET_ENERGY
        store.connection.execute(
            "UPDATE character_pets SET val_e=? WHERE account=? AND uid=?",
            (val_e, account, uid),
        )
        store.connection.commit()
        return [
            (SC_GENERIC_PET, struct.pack("<BBQBII", 7, 1, uid, step, exp, val_e)),
            encode_pet_list(store, account),
        ], []

    if sub == 10 and len(body) >= 9:
        uid = struct.unpack_from("<Q", body, 1)[0]
        sync_owned_pets(store, account)
        row = store.connection.execute(
            "SELECT val_e FROM character_pets WHERE account=? AND uid=?",
            (account, uid),
        ).fetchone()
        val_e = row[0] if row else DEFAULT_PET_ENERGY
        return [(SC_GENERIC_PET, struct.pack("<BQI", 10, uid, val_e))], []

    if sub == 11 and len(body) >= 33:
        uid, sn = struct.unpack_from("<QI", body, 1)
        raw_name = body[13:33]
        register_pet(store, account, uid, sn)
        sync_owned_pets(store, account)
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
            encode_pet_list(store, account),
        ]
        room_packets = []
        if res == 1 and room is not None and seat is not None:
            seat.wear(store)
            room_packets.append(room.look_changed(seat))
        return replies, room_packets

    return [], []
