"""Misiones diarias (quests): el icono de misiones del lobby, paquetes 294/295/297 (documentacion/BONOS.md).

El cliente trae las misiones y sus premios en sus tablas (dailyquest_info, quest_info y quest_reward, MediaPath/PARAM) y
decide él solo si se cumplió la condición de cada una (canción, BPM, cuerpos de la sala, recolectar WOW...). El servidor
elige las del día, cuenta los avances que manda el cliente, avisa al completar y entrega el premio. `R` = leído en el exe
(LoveRitmo.exe original, base 0x400000); `I` = inferido.

Paquetes (los tres son FF existentes, packet_contracts.json):
- 294 C->S (CS_REQ_QUEST), primer byte = sub:
  `00` lista normal (0x5f47a3) y `01` lista diaria (0x5e43e7): los pide al entrar en el lobby, en la sala y tras cobrar.
  `0C | u32 patrón | u8 diaria | u32 id` (10 B): «avanzó una vez», una petición por misión y por partida (0x860f2e,
  0x881746). En recolectar (patrón 5) lleva además `u32 x | u32 cantidad` (18 B, 0x5e3070); x se acepta y no se usa.
  `05 | u8 diaria | u32 id` renunciar (0x5f3a10) y `06 | u8 diaria | u32 id` cobrar (0x5f5118).
- 295 S->C (SC_SEND_QUEST): la respuesta. Lo escuchan a la vez los componentes con una petición pendiente y cada uno
  filtra por sub, patrón y diaria: si nada coincide, ese componente se queda esperando toda la sesión y descarta los
  avances nuevos de su tipo (0x5e3060). Por eso los 01, 0C, 05 y 06 se contestan **siempre**.
  `00 | u16 n | n × 22 B` normal (0x5f4424). `01 | u16 n | n × (u32 id | u32 c0..c3 | u8 a | u8 hecha | u16 b)`
  diaria (0x5e4096). `0C | u32 patrón | u8 diaria | u8 res | u32 id | u32 c0..c3` (27 B; con res 0 pone los
  contadores, 0x5e332b). `05 | u8 res | u8 diaria | u32 id` (0x5f3893). `06 | u8 res | u8 diaria | u32 id`
  (0x5f4f67): con res 0 el cliente vuelve a pedir la lista.
- 297 S->C (SC_NOTIFY_QUEST), siempre escucha (0x5da0a2) y no se cierra con un sub que no conoce (0x5da665):
  `03 | u16 n | n × u32 id` lista diaria nueva con todo a 0 (el cambio de las 05:00, 0x5da0d9);
  `04 | u8 diaria | u32 id` misión completada: hecha = 1 y el cartel «¡Quest terminado!» (0x5da592);
  `0E | u16 n | n × (u32 id | u32 c | 12 B | u8 a | u8 hecha | u16 b)` lista diaria con progreso (0x5da2d9).
- a y b de cada entrada no tienen lector conocido (I): van a 0. number_count es 1 en todas: solo cuenta c0/number0.

Reglas (decididas por el dueño del proyecto):
- 5 al día (daily_quests_count), sorteadas entre las de dailyquest_info con una semilla de personaje y día: reconectar o
  cambiar de canal da las mismas, y quedan guardadas. Cambian a las 05:00 en la zona del horario de bonos (el texto
  QUEST_RESET_INFO del cliente) y las no terminadas desaparecen.
- Fuera del sorteo (MOTIVOS): figuras de 8 cuerpos, emociones que no se venden en ninguna forma, la de pareja (su único
  disparador en este servidor es el aviso de ruptura, 273 sub 0A), canciones que el servidor no tiene, y filas sin
  premio o sin meta.
- Antitrampas: el servidor solo cuenta. Como mucho un avance por misión y por canción terminada (que el servidor vio
  terminar, con premio: rooms.MIN_REWARD_S) o, en las de emoción, por emoción reenviada en la sala; en recolectar, la cantidad que mande con tope de lo que falta y de
  RECOLECTAR_MAX. Tiene que ser una misión de hoy, sin renunciar, sin terminar y con el patrón de la tabla.
- Renunciar la quita de la lista y no se repone ese día. Cobrar la quita también (el cliente vuelve a pedir la lista).
- Premio al inventario, una sola vez y en una transacción (PREMIOS_CAJA): 214 = EXP, 215 = Beat, 216 = una emoción,
  217 = un objeto general y 218 = una prenda de 7 días del género del jugador. Los «al azar» son objetos que la tienda
  vende de verdad. EXP (101) y Beat (0) sueltos se suman directos; el cupón (15) va al inventario.

Las tablas se generan en cada PC (shop_catalog.build -> data/misiones.json, o LR_TABLAS) y no van en git. Sin ellas
las listas van vacías y todo lo demás se contesta con res != 0.
"""
import hashlib
import json
import random
import sqlite3
import struct
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from servidor.comun.sylk import rows
from servidor.juego.bonus_schedule import UTC_OFFSET_H

CS_REQ_QUEST, SC_SEND_QUEST, SC_NOTIFY_QUEST = 294, 295, 297
NORMAL_LIST, DAILY_LIST, DELETE, REWARD, PROGRESS = 0x00, 0x01, 0x05, 0x06, 0x0C
NEW_DAILY, COMPLETED, DAILY_PROGRESS = 0x03, 0x04, 0x0E
OK, FAILED = 0, 1
DAILY = 1
MUSIC, EMOTION, COUPLE, FIGURE, USER, COLLECT = range(6)
DATA_FILE = "misiones.json"
DEFAULTS = {"enabled": True, "count": 5, "exp_box": 1000, "beat_box": 500}
RESET_HOUR = 5              # «Las misiones diarias cambian siempre a las 05:00 Hrs.» (QUEST_RESET_INFO)
ZONE = timezone(timedelta(hours=UTC_OFFSET_H))   # la del horario de bonos

# --- quién queda fuera del sorteo -----------------------------------------------------------------------------------
FIGURE_MAX_BODIES = 7       # patrón 3: t1 + t3 cuerpos en la sala; 8 = la sala llena de gente con esos cuerpos
OUT_PATTERNS = {COUPLE: "pareja"}
# Recolectar: lo más que cuenta una canción (WOW, Beats, globos estrella o combos), además del tope de la meta.
COLLECT_MAX = 5000

# --- premios --------------------------------------------------------------------------------------------------------
BEAT, CLOTHES, GENERAL, COUPON, EXP = 0, 1, 8, 15, 101
# Cupones retirados (20-dic): el cupón de un premio (el 195 de quest_reward) se da como SP_Corazón x10, el mismo
# reemplazo que en la asistencia, los sellos y las cajas (shop.RETIRED_GENERAL_SNS). La ventana muestra su tabla.
EN_LUGAR_DEL_CUPON = 336
BOX_EXP, BOX_BEAT, BOX_EMOTION, BOX_GENERAL, BOX_CLOTHES = 214, 215, 216, 217, 218
# eRelavieType de generalitemtable de cada sorpresa. Emoción: las de uno y las de a dos (las de pareja no: piden
# pareja). General: solo cosas de ver (fondo, skin y pose del perfil, imagen de mensaje y salas VIP); nada que se use
# y cambie la cuenta (restaurar nivel, cambiar ID, galletas...), ni cuerpos, cajas, Fam, pareja o bodas.
EMOTION_TYPES = ("SoloEmotion", "DualEmotion", "DualEmotion_NotAdultKid", "EffectEmotion")
GENERAL_TYPES = ("UserInfoBkg", "UserInfoSkin", "UserInfoPose", "InstantMessageImage", "Premiumroom")
CLOTHES_PARTS = ("Head", "Face", "Tunic", "Pants", "Shoes")
PRIZE_DURATION = 2          # opción de la tienda «semana» = 7 días (la prenda de 218; también emociones y generales)
INVENTORY_MAX = 250
CURRENCY = "mision"         # columna currency de character_shop_items: de dónde salió


def game_day(now):
    """Día de juego: empieza a las 05:00 de la zona del horario de bonos."""
    return (datetime.fromtimestamp(now, ZONE) - timedelta(hours=RESET_HOUR)).date().isoformat()


# --- tablas -------------------------------------------------------------------------------------------------------
def _records(text):
    table = rows(text) if text else []
    if not table:
        return []
    header = table[0]
    return [{label: row.get(column, "") for column, label in header.items()} for row in table[1:]]


def _int(value, default=0):
    value = str(value).strip()
    return int(value) if value.lstrip("-").isdecimal() else default


def parse(daily_text, reward_text, general_text=""):
    """SYLK de dailyquest_info, quest_reward y generalitemtable -> lo que se guarda en misiones.json.

    dailyquest_info: index, NAME, info, precede0..2, TYPE, pattern, target0..9, number_count, number0..3, reward, ENABLE.
    quest_reward: index, man_count, woman_count y 4 × (itemtype, itemseq, itemowner) por sexo (la ventana elige por
    sexo, R 0x6ab4cf). generalitemtable: solo el eRelavieType de las emociones y generales que pueden salir de premio.
    """
    daily = {}
    for record in _records(daily_text):
        index = _int(record.get("index"))
        if index <= 0:
            continue
        daily[str(index)] = dict(patron=_int(record.get("pattern"), -1),
                                 objetivos=[_int(record.get(f"target{n}")) for n in range(10)],
                                 meta=_int(record.get("number0")), premio=_int(record.get("reward")),
                                 activa=_int(record.get("ENABLE")) == 1)
    wanted = {quest["premio"] for quest in daily.values()}
    prizes = {}
    for record in _records(reward_text):
        index = _int(record.get("index"))
        if index not in wanted:
            continue
        found = {}
        for gender, prefix in (("Male", "man"), ("Female", "woman")):
            count = max(0, min(4, _int(record.get(f"{prefix}_count"))))
            found[gender] = [[_int(record.get(f"{prefix}_itemtype{n}")), _int(record.get(f"{prefix}_itemseq{n}")),
                              _int(record.get(f"{prefix}_itemowner{n}"))] for n in range(count)]
        prizes[str(index)] = found
    generals = {}
    for record in _records(general_text):
        kind = record.get("eRelavieType", "")
        if record.get("iItemSN", "").isdecimal() and kind in EMOTION_TYPES + GENERAL_TYPES:
            generals[record["iItemSN"]] = kind
    return {"diarias": daily, "premios": prizes, "generales": generals}


def build(game, decode_table):
    """Lee las tablas de una instalación del juego. La que falte queda vacía."""
    texts = []
    for name in ("dailyquest_info", "quest_reward", "generalitemtable"):
        source = game / "MediaPath/PARAM" / f"{name}.slk.spak"
        texts.append(decode_table(source, game / "LoveRitmo.exe") if source.is_file() else "")
    return parse(*texts)


@lru_cache(maxsize=1)
def load():
    """misiones.json de las tablas generadas (LR_TABLAS o data/); {} si no está."""
    from servidor.comun.rutas import tabla
    try:
        return json.loads(tabla(DATA_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _sold(entry):
    """Lo que la tienda vende de verdad: a la venta, no agotado ni retirado, con precio y sin ser caja ni paquete."""
    from servidor.juego import random_boxes, shop
    kind, sn = entry.get("kind"), entry.get("sn")
    if not entry.get("sell") or entry.get("condition") == "SoldOut" or entry.get("currency") not in ("GMoney", "Cash"):
        return False
    if kind == GENERAL and (sn in shop.RETIRED_GENERAL_SNS or sn in shop.HEART_PACKS or sn in random_boxes.PACK_ITEMS
                            or random_boxes.is_shop_box(sn) or random_boxes.is_xmas_box(sn)
                            or random_boxes.is_package_box(sn) or random_boxes.is_attend_box(sn)):
        return False
    if entry.get("server_sn", sn) != sn:
        return False   # paquete: «Besitos(5)» da 5 del objeto 42
    return any(price > 0 for price in entry.get("prices") or ())


def _durations(entry):
    from servidor.juego import shop
    return {1} if entry.get("dates") == "NoneDateType" else shop.buy_durations(entry.get("dates", ""))


class Tables:
    """Misiones y premios en memoria, y quién entra en el sorteo."""

    def __init__(self, data=None):
        data = data or {}
        self.quests = {}
        for key, quest in (data.get("diarias") or {}).items():
            index = _int(key)
            if index > 0:
                targets = (list(quest.get("objetivos") or []) + [0] * 10)[:10]
                self.quests[index] = dict(quest, objetivos=targets)
        self.prizes = {_int(key): value for key, value in (data.get("premios") or {}).items()}
        self.generals = {_int(key): value for key, value in (data.get("generales") or {}).items()}

    def __bool__(self):
        return bool(self.quests)

    def reason(self, index, prices, has_song):
        """Por qué una misión queda fuera del sorteo, o None si entra."""
        quest = self.quests.get(index)
        if quest is None:
            return "no_existe"
        pattern, targets = quest.get("patron"), quest["objetivos"]
        if not quest.get("activa", True):
            return "apagada"
        if quest.get("meta", 0) <= 0:
            return "sin_meta"
        if quest.get("premio") not in self.prizes:
            return "sin_premio"
        if pattern in OUT_PATTERNS:
            return OUT_PATTERNS[pattern]
        if pattern not in (MUSIC, EMOTION, FIGURE, USER, COLLECT):
            return "patron_desconocido"
        if pattern == FIGURE and targets[1] + targets[3] > FIGURE_MAX_BODIES:
            return "figura_8_cuerpos"
        if pattern == EMOTION and not self.emotion_for_sale(targets[1], prices):
            return "emocion_que_no_se_vende"
        if pattern == MUSIC and targets[0] == 0 and not has_song(targets[1]):
            return "cancion_que_no_esta"
        return None

    @staticmethod
    def emotion_for_sale(sn, prices):
        """Si la emoción (o un paquete de ella) se vende en la tienda. Las de Cash entran: con el parche sin Cash se
        compran en Beat (documentacion/SIN_CASH.md). Así lo decidió el dueño del proyecto (2026-12-18)."""
        for entry in (prices or {}).values():
            if entry.get("kind") == GENERAL and sn in (entry.get("sn"), entry.get("server_sn")) and entry.get("sell") \
                    and entry.get("condition") != "SoldOut" and entry.get("currency") in ("GMoney", "Cash"):
                return True
        return False

    def pool(self, prices, has_song):
        return sorted(index for index in self.quests if self.reason(index, prices, has_song) is None)

    def excluded(self, prices, has_song):
        """{motivo: [misiones]} de las que quedan fuera (para el registro y la documentación)."""
        found = {}
        for index in sorted(self.quests):
            reason = self.reason(index, prices, has_song)
            if reason is not None:
                found.setdefault(reason, []).append(index)
        return found


# --- datos de cada personaje ----------------------------------------------------------------------------------------
COLUMNS = {"contador": "INTEGER NOT NULL DEFAULT 0", "hecha": "INTEGER NOT NULL DEFAULT 0",
           "cobrada": "INTEGER NOT NULL DEFAULT 0", "renunciada": "INTEGER NOT NULL DEFAULT 0",
           "partida": "REAL NOT NULL DEFAULT 0", "orden": "INTEGER NOT NULL DEFAULT 0"}


class _Rejected(Exception):
    """Cobro que no se puede hacer: se deshace todo."""


class DailyQuests:
    def __init__(self, connection, characters=None, prices=None, has_song=None, gender=None, tables=None,
                 clock=time.time, rng=None, enabled=True, count=5, exp_box=1000, beat_box=500):
        self.connection = connection
        self.characters = characters
        self.prices = prices or (lambda: {})
        self.has_song = has_song or (lambda song: False)
        self.gender = gender or (lambda account: "Male")
        self.tables = Tables(load() if tables is None else tables)
        self.clock = clock
        self.rng = rng or random.Random()
        self.enabled = enabled
        self.count = count
        self.exp_box = exp_box
        self.beat_box = beat_box
        # Cuenta -> momento en que el servidor vio terminar su última canción (con premio). Solo en memoria: tras
        # reiniciar no cuenta nada hasta la próxima canción, que es lo que el cliente manda justo después.
        self.songs = {}
        self.emotions = {}      # cuenta -> última emoción reenviada en la sala (misiones de emoción)
        self._pool = None       # (día, catálogo, grupo del sorteo): calcularlo recorre el catálogo entero
        self.day = None
        with connection:
            # Tabla nueva: en una base que ya existe se crea al arrancar, vacía; las columnas que falten se añaden.
            connection.execute("CREATE TABLE IF NOT EXISTS misiones_diarias (cuenta INTEGER NOT NULL, dia TEXT NOT NULL, "
                               "mision INTEGER NOT NULL, PRIMARY KEY (cuenta, dia, mision))")
            have = {row[1] for row in connection.execute("PRAGMA table_info(misiones_diarias)")}
            for column, kind in COLUMNS.items():
                if column not in have:
                    connection.execute(f"ALTER TABLE misiones_diarias ADD COLUMN {column} {kind}")

    @classmethod
    def from_config(cls, connection, config, **kwargs):
        """Opciones de server.json (daily_quests*); el laboratorio sin configuración usa las de fábrica."""
        return cls(connection, enabled=bool(config.get("daily_quests", 1)),
                   count=config.get("daily_quests_count", DEFAULTS["count"]),
                   exp_box=config.get("daily_quests_exp", DEFAULTS["exp_box"]),
                   beat_box=config.get("daily_quests_beat", DEFAULTS["beat_box"]), **kwargs)

    # --- sorteo -----------------------------------------------------------------------------------
    def today(self, now=None):
        return game_day(self.clock() if now is None else now)

    def draw(self, account, day):
        """Las del día: misma semilla por personaje y día, entre las que entran en el sorteo."""
        prices = self.prices()
        key = (day, id(prices), id(self.tables))
        if self._pool is None or self._pool[0] != key:
            self._pool = (key, self.tables.pool(prices, has_song=self.has_song))
        pool = self._pool[1]
        seed = int.from_bytes(hashlib.sha256(f"{account}:{day}".encode()).digest()[:8], "little")
        return random.Random(seed).sample(pool, min(max(0, self.count), len(pool)))

    def assigned(self, account, day=None):
        """Filas de hoy (asigna si no las hay): [(mision, contador, hecha, cobrada, renunciada, partida)] en su orden."""
        day = day or self.today()
        found = self.connection.execute(
            "SELECT mision, contador, hecha, cobrada, renunciada, partida FROM misiones_diarias WHERE cuenta = ? AND dia = ? "
            "ORDER BY orden", (account, day)).fetchall()
        if found or not self.enabled:
            return found
        chosen = self.draw(account, day)
        if not chosen:
            return []   # sin tablas: no se guarda nada, para sortear cuando las haya
        with self.connection:
            # Las de otros días desaparecen (las no terminadas también: QUEST_RESET_INFO).
            self.connection.execute("DELETE FROM misiones_diarias WHERE cuenta = ? AND dia != ?", (account, day))
            for order, index in enumerate(chosen):
                self.connection.execute("INSERT OR IGNORE INTO misiones_diarias (cuenta, dia, mision, orden) VALUES (?, ?, ?, ?)",
                                        (account, day, index, order))
        return self.assigned(account, day)

    def visible(self, account, day=None):
        """Las que ve el jugador: sin las renunciadas ni las cobradas."""
        return [row for row in self.assigned(account, day) if not row[3] and not row[4]]

    # --- paquetes ---------------------------------------------------------------------------------
    @staticmethod
    def entries(rows_):
        return b"".join(struct.pack("<5IBBH", index, count, 0, 0, 0, 0, done, 0) for index, count, done, *_ in rows_)

    def progress_packet(self, account):
        """297 0E: la lista diaria con su progreso, sin petición (tras renunciar)."""
        found = self.visible(account)
        return SC_NOTIFY_QUEST, struct.pack("<BH", DAILY_PROGRESS, len(found)) + self.entries(found)

    def new_day(self, account, now=None):
        """297 03 con las misiones del día nuevo (todo a 0), o None si no hay."""
        if not self.enabled:
            return None
        found = self.visible(account, self.today(now))
        if not found:
            return None
        return SC_NOTIFY_QUEST, struct.pack("<BH", NEW_DAILY, len(found)) + b"".join(struct.pack("<I", row[0]) for row in found)

    def rollover(self, now=None):
        """True la primera vez que se ve un día de juego nuevo (el arranque no cuenta)."""
        day = self.today(now)
        changed = self.day is not None and day != self.day
        self.day = day
        if changed:
            # Una canción o emoción de ayer no da avances en las misiones nuevas.
            self.songs.clear()
            self.emotions.clear()
        return changed and self.enabled

    def song_finished(self, accounts, now=None):
        moment = self.clock() if now is None else now
        for account in accounts:
            self.songs[account] = moment

    def emotion_used(self, accounts, now=None):
        """Emoción reenviada en la sala (Room.on_emotion): habilita un avance de las misiones de emoción."""
        moment = self.clock() if now is None else now
        for account in accounts:
            self.emotions[account] = moment

    def request(self, account, body):
        """294 -> ([paquetes], detalle para el registro), o None si no se entiende."""
        if not body:
            return None
        sub = body[0]
        if sub == NORMAL_LIST and len(body) == 1:
            # Las normales (quest_info) no entran todavía: la lista vacía de siempre.
            return [(SC_SEND_QUEST, b"\0\0\0")], dict(sub=sub, normales=0)
        if sub == DAILY_LIST and len(body) == 1:
            found = self.visible(account) if self.enabled else []
            packet = SC_SEND_QUEST, struct.pack("<BH", DAILY_LIST, len(found)) + self.entries(found)
            return [packet], dict(sub=sub, misiones=[row[0] for row in found])
        if sub == PROGRESS and len(body) >= 10:
            return self.progress(account, body)
        if sub in (DELETE, REWARD) and len(body) >= 6:
            return (self.delete if sub == DELETE else self.reward)(account, body)
        return None

    def _row(self, account, index):
        return next((row for row in self.assigned(account) if row[0] == index), None) if self.enabled else None

    def progress(self, account, body):
        pattern, daily, index = struct.unpack_from("<IBI", body, 1)
        detail = dict(sub=PROGRESS, patron=pattern, diaria=daily, mision=index)
        row = self._row(account, index) if daily == DAILY else None

        def reply(result, reason=None, counter=None):
            counter = (row[1] if row else 0) if counter is None else counter
            payload = struct.pack("<BIBBI4I", PROGRESS, pattern, daily, result, index, counter, 0, 0, 0)
            return [(SC_SEND_QUEST, payload)], dict(detail, res=result, **({"motivo": reason} if reason else {}))

        quest = self.tables.quests.get(index)
        if not self.enabled:
            return reply(FAILED, "apagado")
        if daily != DAILY:
            return reply(FAILED, "normal")
        if row is None or quest is None:
            return reply(FAILED, "no_asignada")
        _, counter, done, claimed, quit_, last = row
        if claimed or quit_:
            return reply(FAILED, "cerrada")
        if done:
            return reply(FAILED, "ya_hecha")
        if quest.get("patron") != pattern:
            return reply(FAILED, "otro_patron")
        # Un avance por cosa nueva que el servidor vio: una canción terminada con premio o, en las de emoción, una
        # emoción reenviada en la sala (el cliente las comprueba al mandarlas o recibirlas, R 0x539806, no al terminar
        # la canción).
        marks, missing = (self.emotions, "sin_emocion_nueva") if pattern == EMOTION else (self.songs, "sin_cancion_nueva")
        song = marks.get(account)
        if song is None or song <= last:
            return reply(FAILED, missing)
        goal = quest["meta"]
        if pattern == COLLECT:
            if len(body) < 18:
                return reply(FAILED, "largo")
            amount = struct.unpack_from("<I", body, 14)[0]
            step = min(amount, COLLECT_MAX, goal - counter)
            detail["cantidad"] = amount
        else:
            step = 1
        if step <= 0:
            return reply(FAILED, "cantidad")
        new = counter + step
        finished = int(new >= goal)
        with self.connection:
            changed = self.connection.execute(
                "UPDATE misiones_diarias SET contador = ?, hecha = ?, partida = ? WHERE cuenta = ? AND dia = ? AND mision = ? "
                "AND hecha = 0 AND cobrada = 0 AND renunciada = 0 AND contador = ? AND partida < ?",
                (new, finished, song, account, self.today(), index, counter, song)).rowcount
        if changed != 1:
            return reply(FAILED, "cambio")
        packets, detail = reply(OK, counter=new)
        if finished:
            packets.append((SC_NOTIFY_QUEST, struct.pack("<BBI", COMPLETED, DAILY, index)))
        return packets, dict(detail, contador=new, meta=goal, hecha=bool(finished))

    def delete(self, account, body):
        """05: renunciar. La misión sale de la lista y no se repone ese día."""
        daily, index = struct.unpack_from("<BI", body, 1)
        reply = lambda result: (SC_SEND_QUEST, struct.pack("<BBBI", DELETE, result, daily, index))
        detail = dict(sub=DELETE, diaria=daily, mision=index)
        row = self._row(account, index) if daily == DAILY else None
        if row is None or row[3] or row[4]:
            return [reply(FAILED)], dict(detail, res=FAILED)
        with self.connection:
            changed = self.connection.execute(
                "UPDATE misiones_diarias SET renunciada = 1 WHERE cuenta = ? AND dia = ? AND mision = ? AND renunciada = 0 "
                "AND cobrada = 0", (account, self.today(), index)).rowcount
        if changed != 1:
            return [reply(FAILED)], dict(detail, res=FAILED)
        # El 295 05 solo cierra la espera (el id no se lee, 0x5f3893): la lista nueva va en el 297 0E.
        return [reply(OK), self.progress_packet(account)], dict(detail, res=OK)

    # --- cobrar -----------------------------------------------------------------------------------
    def reward(self, account, body):
        """06: cobrar. En una transacción: queda cobrada y el premio entra al inventario."""
        daily, index = struct.unpack_from("<BI", body, 1)
        reply = lambda result: (SC_SEND_QUEST, struct.pack("<BBBI", REWARD, result, daily, index))
        detail = dict(sub=REWARD, diaria=daily, mision=index)
        row = self._row(account, index) if daily == DAILY else None
        if row is None or not row[2] or row[3] or row[4] or self.characters is None or self.characters.get(account) is None:
            return [reply(FAILED)], dict(detail, res=FAILED)
        quest = self.tables.quests.get(index) or {}
        gender = "Female" if self.gender(account) == "Female" else "Male"
        items = (self.tables.prizes.get(quest.get("premio")) or {}).get(gender) or []
        now = int(self.clock())
        try:
            with self.connection:
                if self.connection.execute(
                        "UPDATE misiones_diarias SET cobrada = 1 WHERE cuenta = ? AND dia = ? AND mision = ? AND hecha = 1 "
                        "AND cobrada = 0 AND renunciada = 0", (account, self.today(), index)).rowcount != 1:
                    raise _Rejected("ya_cobrada")
                given = self.give(account, items, gender, now)
        except (_Rejected, sqlite3.Error, ValueError, KeyError) as error:
            return [reply(FAILED)], dict(detail, res=FAILED, motivo=str(error))
        packets = [reply(OK)]
        if given["beat"]:
            packets.append((136, self.characters.economic(account)))
        packets.extend(given["packets"])
        return packets, dict(detail, res=OK, premio=quest.get("premio"), exp=given["exp"], beat=given["beat"],
                             objetos=given["items"])

    def give(self, account, items, gender, now):
        """Entrega dentro de la transacción abierta. Devuelve EXP, Beat, objetos y los 2006 para el inventario vivo."""
        from servidor.juego.rewards import grant_experience
        exp = beat = 0
        objects = []
        for kind, seq, owner in items:
            if kind == EXP:
                exp += max(0, seq)
            elif kind == BEAT:
                beat += max(0, seq)
            elif kind == GENERAL and seq == BOX_EXP:
                exp += self.exp_box
            elif kind == GENERAL and seq == BOX_BEAT:
                beat += self.beat_box
            elif kind == GENERAL and seq in (BOX_EMOTION, BOX_GENERAL, BOX_CLOTHES):
                picked = self.surprise(account, seq, gender)
                if picked is None:
                    beat += self.beat_box   # sin nada que dar (catálogo viejo o vacío): lo de la Sorpresa Beats
                else:
                    objects.append(picked)
            elif kind == COUPON:
                objects.append((GENERAL, EN_LUGAR_DEL_CUPON, PRIZE_DURATION))
            else:
                objects.append((kind, seq, PRIZE_DURATION))
        if exp:
            grant_experience(self.characters, account, exp)
        if beat:
            self.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (?)", (account,))
            self.connection.execute("UPDATE character_settings SET beat = MIN(2147483647, beat + ?) WHERE account = ?",
                                    (beat, account))
        packets = [self.store_item(account, kind, sn, duration, now) for kind, sn, duration in objects]
        return dict(exp=exp, beat=beat, items=[list(item) for item in objects], packets=[p for p in packets if p])

    def candidates(self, account, box, gender):
        """(tipo, sn, duración) que pueden salir de una sorpresa. Las listas: EMOTION_TYPES, GENERAL_TYPES, CLOTHES_PARTS."""
        prices = self.prices() or {}
        level = self.characters.level(account)
        found = []
        if box == BOX_CLOTHES:
            from servidor.juego.avatar_inventory import owned_body_forms
            forms = {form for form in owned_body_forms(self.characters, account) if form.endswith("_" + gender)}
            for entry in prices.values():
                if (entry.get("kind") == CLOTHES and entry.get("part") in CLOTHES_PARTS and entry.get("avatar_class") in forms
                        and _sold(entry) and PRIZE_DURATION in _durations(entry) and entry.get("minimum_level", 0) <= level):
                    found.append((CLOTHES, entry["sn"], PRIZE_DURATION))
        else:
            wanted = EMOTION_TYPES if box == BOX_EMOTION else GENERAL_TYPES
            for entry in prices.values():
                if (entry.get("kind") == GENERAL and self.tables.generals.get(entry.get("sn")) in wanted
                        and not str(entry.get("avatar_class", "")).startswith("Form_") and _sold(entry)
                        and entry.get("minimum_level", 0) <= level):
                    durations = _durations(entry)
                    found.append((GENERAL, entry["sn"], PRIZE_DURATION if PRIZE_DURATION in durations else min(durations or {1})))
        return sorted(found)

    def surprise(self, account, box, gender):
        found = self.candidates(account, box, gender)
        return self.rng.choice(found) if found else None

    def store_item(self, account, kind, sn, duration, now):
        """Mete el objeto en character_shop_items (sin commit: lo hace el cobro) y devuelve su 2006 o None."""
        from servidor.juego import shop
        from servidor.juego.rings import date_fields
        prices = self.prices() or {}
        entry = prices.get(shop.key(kind, sn))
        if entry is None:
            raise _Rejected(f"objeto_desconocido {kind}:{sn}")
        expires = shop.expiry(entry, duration, now)
        stackable = kind == GENERAL and expires == 0 and entry.get("dates") == "NoneDateType"
        existing = self.connection.execute(
            "SELECT uid, quantity FROM character_shop_items WHERE account = ? AND item_type = 8 AND item_sn = ? AND expires = 0 "
            "ORDER BY uid LIMIT 1", (account, sn)).fetchone() if stackable else None
        if existing is not None:
            uid, quantity = existing[0], min(65535, existing[1] + 1)
            self.connection.execute("UPDATE character_shop_items SET quantity = ?, purchased = ? WHERE uid = ? AND account = ?",
                                    (quantity, now, uid, account))
        else:
            if kind == CLOTHES:
                # Igual que la tienda (shop.buy): purchases() ya trae la ropa de character_shop_items.
                from servidor.juego.avatar_inventory import body_starter_items
                count = len(self.characters.purchases(account)) + 5 + len(body_starter_items(self.characters, account))
            else:
                count = len(shop.owned_items(self.characters, kind, account, now))
            if count >= INVENTORY_MAX:
                raise _Rejected("inventario_lleno")
            uid, quantity = shop.new_uid(self.connection), 1
            self.connection.execute("INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (uid, account, kind, sn, duration, expires, now, 0, CURRENCY, quantity))
        if kind == COUPON:
            return None   # el 2006 no mete cupones (tipo 15: 0x5d7933 no lo trata); se ve al volver a entrar
        # 2006 (NetComponent_ListenAddInventoryItem, 0x5d72a6): [1][tipo][u32 uid][u32 SN][u8 puesto][u8 periodo]
        # [u64 clave][u64 compra][fecha 7 B][u32]. Los generales van por uid (0x5d74e0, como el 105 y el 139) y la ropa
        # por caducidad; el u32 final es la cantidad, o el cuerpo de la prenda (como el inventario de la carga).
        from servidor.juego.avatar_inventory import item_form_id
        key = uid if kind == GENERAL else expires
        last = item_form_id(sn) if kind == CLOTHES else quantity
        return 2006, (struct.pack("<BBIIBBQQ", 1, kind, uid, sn, 0, shop.period(duration, expires), key, now)
                      + struct.pack("<H5BI", *date_fields(expires), last))
