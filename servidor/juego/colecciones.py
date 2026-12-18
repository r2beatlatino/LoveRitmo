"""Colecciones del Diario (pestaña Colección): álbumes de máscaras con un premio por tema (documentacion/BONOS.md).

El cliente lo trae todo menos los datos de cada jugador y el premio: pinta los temas y las casillas de sus tablas
(collectioninfo y collectionreward, MediaPath/PARAM) y pregunta al servidor qué tiene registrado cada personaje.
Un solo par de paquetes con selector en el primer byte (receptor de 2023: 0x5cf010, R):

- 2022 `01` (0x5cdb85, en la carga) -> 2023 `01 | u8 n | n × u8 tema`: los temas ya vistos. El cliente los quita
  de su lista de «nuevos» (0x84cb08); si queda alguno, el icono del lobby parpadea (0x52328c).
- 2022 `02 | u32 id` (0x84c030 el mío, 0x84c125 el de otro) -> 2023 `02 | u32 id | u8 n1 | n1 × (u8 tema, u8 orden)
  | u8 n2 | n2 × u8 tema`: casillas registradas y temas cobrados. El segundo contador va siempre (0x5cf2c2).
- 2022 `03 | u8 tema | u8 orden | u8 tipo | u32 sn` (0x84ddbe, al recibir un objeto de un tema activo) -> 2023
  `03 | u8 ok | u8 tema | u8 orden`. Con ok != 0 registra la casilla y, si el tema queda completo, sale el cartel
  COLLECTION_COMPLETE (0x84ebd0). Con ok = 0 no hace nada.
- 2022 `04 | u8 n | n × u8 tema` (0x84c37d): temas que el jugador ya vio. Aviso sin respuesta.
- 2022 `05 | u8 tema | u8 cantidad` (botón de recompensa, 0x67412c -> 0x84c215) -> 2023 `05 | u8 ok | u8 tema`. El
  cliente no da nada: el objeto lo manda el servidor por correo.

2, 3 y 5 dejan el gestor «ocupado» (`mgr+0x5c`) hasta que llega su 2023 (0x84be6b): siempre se contestan. 2 y 5
fuera de su petición cierran el juego (usan la UI sin comprobarla, 0x63606c / 0x637a29 / 0x67571e): solo se mandan
como respuesta. Un tema que no está en la tabla del cliente crearía un tema vacío (0x84eb2b): el ok del 3 solo va con
temas y órdenes de la tabla.

Reglas (decididas por el dueño del proyecto):
- Cuentan las máscaras que el jugador tiene en el inventario (sin caducar), aunque el cliente no las haya «registrado».
  Lo registrado se queda aunque la máscara caduque después.
- El premio de cada tema se da una sola vez por personaje, por correo del sistema, con el objeto del género del
  jugador y la duración de la tabla (columna owner: 4 sin caducidad, 3 = 30 días).
- Pendiente de decidir: los cuerpos M2 y F no tienen máscaras en la tabla, y el unicornio del tema 1 solo existe para
  M y F2. Se hace como el juego original: el objeto de la tabla según el género.

Las tablas se generan en cada PC (shop_catalog.build -> data/collections.json, o LR_TABLAS) y no van en git. Sin
ellas el servidor contesta listas vacías y ok = 0.
"""
import json
import sqlite3
import struct
import time
from functools import lru_cache

from servidor.comun.sylk import rows

CS_REQ_COLLECTION = 2022
SC_SEND_COLLECTION = 2023
LIST, DIARY, REGISTER, SEEN, REWARD = 1, 2, 3, 4, 5
DATA_FILE = "collections.json"
# claim() sin aviso 526 pero con el premio ya en el buzon.
NO_NOTICE = ()
# Duraciones del correo (las de la tienda): 1 un día, 2 siete, 3 treinta, 4 sin caducidad.
DURATIONS = (1, 2, 3, 4)
MAIL_TEXT = "¡Felicidades por completar las colecciones!"
MAX_LIST = 255   # los contadores son de un byte


def mail_title(theme):
    return f"Premio de la colección {theme}".encode("cp1252")


# --- tablas -------------------------------------------------------------------------------------------------------
def _records(table):
    if not table:
        return []
    header = table[0]
    return [{label: row.get(column, "") for column, label in header.items()} for row in table[1:]]


def _int(value, default=0):
    value = str(value).strip()
    return int(value) if value.lstrip("-").isdecimal() else default


def parse(info_text, reward_text):
    """SYLK de collectioninfo y collectionreward -> {"temas": {tema: {...}}} (lo que se guarda en collections.json).

    collectioninfo: id, theme, order, item_type, man1..4_sn, woman1..4_sn, icon, gray icon, get (0x84e957).
    collectionreward: id, theme, enable, text, icon, sender, message, item_m_type/sn/owner, item_f_type/sn/owner,
    receive (0x84e7cb lee tema, enable, texto, icono y tipo/SN; sender, message y owner son del servidor).
    """
    themes = {}
    for record in _records(rows(info_text)) if info_text else ():
        theme, order, kind = _int(record.get("theme")), _int(record.get("order")), _int(record.get("item_type"))
        if not (1 <= theme <= 255 and 1 <= order <= 255 and kind > 0):
            continue
        sns = sorted({_int(record.get(f"{who}{n}_sn")) for who in ("man", "woman") for n in range(1, 5)} - {0})
        if sns:
            themes.setdefault(str(theme), {"activo": False, "casillas": {}})["casillas"][str(order)] = [kind, sns]
    for record in _records(rows(reward_text)) if reward_text else ():
        theme = str(_int(record.get("theme")))
        if theme not in themes:
            continue
        prizes = {}
        for gender, prefix in (("Male", "item_m"), ("Female", "item_f")):
            kind, sn = _int(record.get(f"{prefix}_type")), _int(record.get(f"{prefix}_sn"))
            duration = _int(record.get(f"{prefix}_owner"), 4)
            if kind > 0 and sn > 0:
                prizes[gender] = [kind, sn, duration if duration in DURATIONS else 4]
        themes[theme].update(activo=record.get("enable", "").strip().lower() == "yes" and bool(prizes),
                             remitente=record.get("sender", ""), mensaje=record.get("message", ""), premio=prizes)
    return {"temas": themes}


def build(game, decode_table):
    """Lee las dos tablas de una instalación del juego. Sin ellas, ningún tema."""
    texts = []
    for name in ("collectioninfo", "collectionreward"):
        source = game / "MediaPath/PARAM" / f"{name}.slk.spak"
        texts.append(decode_table(source, game / "LoveRitmo.exe") if source.is_file() else "")
    return parse(*texts)


@lru_cache(maxsize=1)
def load():
    """collections.json de las tablas generadas (LR_TABLAS o data/); {} si no está."""
    from servidor.comun.rutas import tabla
    try:
        return json.loads(tabla(DATA_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class Tables:
    """Temas en memoria: casillas por tema, índice (tipo, sn) -> casillas y premio por género."""

    def __init__(self, data=None):
        self.themes = {}
        for key, theme in ((data or {}).get("temas") or {}).items():
            number = _int(key)
            slots = {_int(order): (int(kind), frozenset(int(sn) for sn in sns))
                     for order, (kind, sns) in (theme.get("casillas") or {}).items() if 1 <= _int(order) <= 255}
            if 1 <= number <= 255 and slots:
                self.themes[number] = dict(theme, casillas=slots)

    def __bool__(self):
        return bool(self.themes)

    def active(self, theme):
        return bool(self.themes.get(theme, {}).get("activo"))

    def slots(self, theme):
        return self.themes.get(theme, {}).get("casillas", {})

    def matches(self, theme, order, kind, sn):
        slot = self.slots(theme).get(order)
        return slot is not None and slot[0] == kind and sn in slot[1]

    def slots_of(self, kind, sn):
        """Casillas (tema, orden) de temas activos donde cuenta ese objeto."""
        return [(theme, order) for theme in self.themes if self.active(theme)
                for order, (slot_kind, sns) in self.themes[theme]["casillas"].items() if slot_kind == kind and sn in sns]

    def prize(self, theme, gender):
        prizes = self.themes.get(theme, {}).get("premio") or {}
        # Solo el objeto de su genero: si la tabla no lo trae, no hay premio (no se le manda el del otro).
        return prizes.get("Female" if gender == "Female" else "Male")


# --- datos de cada personaje ----------------------------------------------------------------------------------------
class Colecciones:
    def __init__(self, connection, mail=None, gender=None, tables=None, clock=time.time):
        self.connection = connection
        self.mail = mail
        self.gender = gender or (lambda account: None)
        self.tables = Tables(load() if tables is None else tables)
        self.clock = clock
        with connection:
            # Tablas nuevas: en una base que ya existe se crean al arrancar, vacías.
            connection.execute("CREATE TABLE IF NOT EXISTS coleccion_casillas (cuenta INTEGER NOT NULL, tema INTEGER NOT NULL, "
                               "orden INTEGER NOT NULL, tipo INTEGER NOT NULL, sn INTEGER NOT NULL, fecha INTEGER NOT NULL, "
                               "PRIMARY KEY (cuenta, tema, orden))")
            connection.execute("CREATE TABLE IF NOT EXISTS coleccion_premios (cuenta INTEGER NOT NULL, tema INTEGER NOT NULL, "
                               "fecha INTEGER NOT NULL, PRIMARY KEY (cuenta, tema))")
            connection.execute("CREATE TABLE IF NOT EXISTS coleccion_vistos (cuenta INTEGER NOT NULL, tema INTEGER NOT NULL, "
                               "PRIMARY KEY (cuenta, tema))")

    # --- consultas --------------------------------------------------------------------------------
    def registered(self, account):
        """{(tema, orden)} registradas que siguen en la tabla."""
        found = self.connection.execute("SELECT tema, orden FROM coleccion_casillas WHERE cuenta = ?", (account,)).fetchall()
        return {(theme, order) for theme, order in found if order in self.tables.slots(theme)}

    def claimed(self, account):
        found = self.connection.execute("SELECT tema FROM coleccion_premios WHERE cuenta = ?", (account,)).fetchall()
        return {theme for theme, in found if theme in self.tables.themes}

    def seen(self, account):
        found = self.connection.execute("SELECT tema FROM coleccion_vistos WHERE cuenta = ?", (account,)).fetchall()
        return {theme for theme, in found if theme in self.tables.themes}

    def complete(self, account, theme):
        slots, registered = self.tables.slots(theme), self.registered(account)
        return bool(slots) and all((theme, order) in registered for order in slots)

    def had(self, account, kind, sn):
        """True si el objeto está o estuvo en el inventario (las filas caducadas no se borran)."""
        return self.connection.execute("SELECT 1 FROM character_shop_items WHERE account = ? AND item_type = ? AND item_sn = ?",
                                       (account, kind, sn)).fetchone() is not None

    # --- cambios ----------------------------------------------------------------------------------
    def sync(self, account):
        """Registra las casillas de lo que el jugador tiene en el inventario (sin caducar). Devuelve cuántas son nuevas.
        Las filas caducadas no se borran, pero no cuentan: la regla es «las que ya tiene»."""
        if not self.tables:
            return 0
        now, added = int(self.clock()), 0
        owned = self.connection.execute("SELECT DISTINCT item_type, item_sn FROM character_shop_items WHERE account = ? "
                                        "AND (expires = 0 OR expires > ?)", (account, now)).fetchall()
        with self.connection:
            for kind, sn in owned:
                for theme, order in self.tables.slots_of(kind, sn):
                    added += self.connection.execute("INSERT OR IGNORE INTO coleccion_casillas VALUES (?, ?, ?, ?, ?, ?)",
                                                     (account, theme, order, kind, sn, now)).rowcount
        return added

    def register(self, account, theme, order, kind, sn):
        """2022 sel 3. True si la casilla queda registrada ahora (no si ya lo estaba)."""
        if not (self.tables.active(theme) and self.tables.matches(theme, order, kind, sn) and self.had(account, kind, sn)):
            return False
        with self.connection:
            return self.connection.execute("INSERT OR IGNORE INTO coleccion_casillas VALUES (?, ?, ?, ?, ?, ?)",
                                           (account, theme, order, kind, sn, int(self.clock()))).rowcount == 1

    def mark_seen(self, account, themes):
        with self.connection:
            for theme in themes:
                if theme in self.tables.themes:
                    self.connection.execute("INSERT OR IGNORE INTO coleccion_vistos VALUES (?, ?)", (account, theme))

    def claim(self, account, theme):
        """2022 sel 5. En una transacción: el tema queda cobrado y sale el correo. Devuelve el 526 o None."""
        if self.mail is None or not self.tables.active(theme):
            return None
        self.sync(account)   # lo que tenga en el inventario cuenta aunque el cliente no lo haya mandado
        if not self.complete(account, theme):
            return None
        prize = self.tables.prize(theme, self.gender(account))
        if prize is None:
            return None
        kind, sn, duration = prize
        text = (self.tables.themes[theme].get("mensaje") or MAIL_TEXT).encode("cp1252", errors="replace")
        try:
            with self.connection:
                if self.connection.execute("INSERT OR IGNORE INTO coleccion_premios VALUES (?, ?, ?)",
                                           (account, theme, int(self.clock()))).rowcount != 1:
                    return None   # ya cobrado
                # deliver usa la misma conexión y hace su propio commit, que guarda tambien el cobro: si falla antes de
                # ese commit se deshace todo (ok = 0).
                notice = self.mail.system_mail(account, mail_title(theme), text, kind, sn, duration)
        except Exception:
            notice = None
        # Si el cobro quedo guardado, el correo salio con el: ok = 1 aunque no haya aviso. Asi el boton no queda
        # pidiendo otra vez un premio que ya esta en el buzon.
        if theme not in self.claimed(account):
            return None
        return notice if notice is not None else NO_NOTICE

    # --- paquetes ---------------------------------------------------------------------------------
    def request(self, account, body):
        """2022 -> ([(2023, cuerpo)...], detalle para el registro), o None si no se entiende."""
        if not body:
            return None
        selector = body[0]
        if selector == LIST and len(body) == 1:
            added = self.sync(account)
            themes = sorted(self.seen(account))[:MAX_LIST]
            return [(SC_SEND_COLLECTION, bytes((LIST, len(themes), *themes)))], dict(sel=LIST, seen=themes, synced=added)
        if selector == DIARY and len(body) >= 5:
            target = struct.unpack_from("<I", body, 1)[0]
            added = self.sync(target)
            slots = sorted(self.registered(target))[:MAX_LIST]
            claimed = sorted(self.claimed(target))[:MAX_LIST]
            payload = (struct.pack("<BIB", DIARY, target, len(slots)) + b"".join(bytes(slot) for slot in slots)
                       + bytes((len(claimed), *claimed)))
            return [(SC_SEND_COLLECTION, payload)], dict(sel=DIARY, target=target, own=target == account,
                                                         slots=len(slots), claimed=claimed, synced=added)
        if selector == REGISTER and len(body) >= 3:
            theme, order = body[1], body[2]
            kind, sn = (body[3], struct.unpack_from("<I", body, 4)[0]) if len(body) >= 8 else (0, 0)
            ok = self.register(account, theme, order, kind, sn)
            return [(SC_SEND_COLLECTION, bytes((REGISTER, int(ok), theme, order)))], dict(
                sel=REGISTER, theme=theme, order=order, item_type=kind, item_sn=sn, ok=ok,
                complete=ok and self.complete(account, theme))
        if selector == SEEN and len(body) >= 2:
            themes = sorted(set(body[2:2 + body[1]]))
            self.mark_seen(account, themes)
            return [], dict(sel=SEEN, themes=themes)
        if selector == REWARD and len(body) >= 2:
            theme = body[1]
            notice = self.claim(account, theme)
            packets = [(SC_SEND_COLLECTION, bytes((REWARD, int(notice is not None), theme)))]
            if notice:
                packets.append(notice)
            return packets, dict(sel=REWARD, theme=theme, ok=notice is not None)
        return None
