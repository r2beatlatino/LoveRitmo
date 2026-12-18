"""Tiempo conectado: la barra de tiempo del lobby (TIMEGAGE, paquetes 774/775 y 2018/2019).

El cliente no cuenta nada ni trae premios: enseña el nivel (1 a 5) y los segundos que le manda el servidor, y al
cobrar dice «Revisa tu bandeja de mensajes». El tiempo lo cuenta el servidor con el personaje conectado, en cualquier
pantalla, y el premio llega por correo: 100 Beat por nivel alcanzado (cobrar en el nivel 3 = 300 Beat), hasta 5
regalos al dia. Al cobrar se vuelve al nivel 1 con el tiempo a 0. Todo se cambia en server.json o con LR_TIEMPO_*.

Paquetes (leidos del exe):
- 774 C->S `01`: una vez por proceso del juego, justo antes de CS_ENTER_LOBBY (0x5ce8af). No espera respuesta.
- 775 S->C `01 | u32 X | u8 Y` (receptor 0x46998b): enciende el evento y crea el boton del lobby. Busca el
  CLobbyMainMenu sin comprobarlo (0x84afe9 -> 0x51b0b6): si llega sin lobby, el juego se cierra. Por eso se manda
  con el lobby ya abierto (main.py, «gauge_offer»).
- 2018 C->S `u32 X | u8 Y | u8 sub` (eco del 775): 0 abrir, 1 cobrar («present»), 2 subir («try»). El boton queda
  bloqueado hasta el 2019 (0x5f8f21): siempre se contesta.
- 2019 S->C `u8 sub | u8 res | ...` (0x5f8af3). res 1: sub 0 `u8 nivel | u32 segundos`, sub 1 `u8 nivel cobrado`,
  sub 2 `u8 nivel nuevo`. Errores: 0 sistema, 3 «No es tiempo del evento», 4 «El evento del dia ya esta completado»,
  5 «Te falta tiempo para este nivel», 6 «No puedes participar del nivel maximo».
- Nivel > 5 lee fuera de sus tablas (0x5bc6df, 0x5bce90) y segundos >= 2^31 se leen con signo: siempre 1..5 y
  0..segundos de un nivel.
"""
import sqlite3
import struct
import time
from datetime import datetime, timedelta, timezone

from servidor.juego import mail as mail_module
from servidor.juego.bonus_schedule import UTC_OFFSET_H

CS_SEND_TIMEGAGE, SC_SEND_TIMEGAGE = 774, 775
CS_REQ_USER_TIMEGAGE, SC_REQ_USER_TIMEGAGE = 2018, 2019
# X e Y del 775: el cliente los devuelve en cada 2018. Y es el eventsn de timegage_event_info (la unica fila es 1).
EVENT_ID, EVENT_SN = 1, 1
OFFER = struct.pack("<BIB", 1, EVENT_ID, EVENT_SN)
OPEN, PRESENT, TRY = 0, 1, 2
OK = 1
ERROR, NOT_EVENT_TIME, DAY_DONE, NEED_TIME, MAX_LEVEL = 0, 3, 4, 5, 6
LEVELS = 5
# Segundos de un nivel en la tabla del cliente (timegage_event_info): con ellos calcula los minutos que faltan y solo
# enciende «present» y «try» al llegar a 0. Si el servidor usa otra duracion, los segundos se le mandan a esa escala.
CLIENT_LEVEL_S = 1200
DEFAULTS = {"enabled": True, "level_seconds": 1200, "beat_per_level": 100, "gifts_per_day": 5}
# Espera tras el ultimo paquete de la carga (2020 -> 2021) o tras volver de una sala (30 -> 31) antes del 775: el
# cliente cambia de pantalla al terminar la cadena de carga y crea entonces el lobby (CGameStage_Lobby_Renewal,
# 0x517e7d -> CLobbyMainMenu). Ningun paquete del cliente avisa de que ya existe.
LOBBY_DELAY_S = 5.0
MAIL_TITLE = "Premio del tiempo conectado".encode("cp1252")
ZONE = timezone(timedelta(hours=UTC_OFFSET_H))   # la del horario de bonos


def mail_text(level, beat):
    return f"Llegaste al nivel {level} de la barra de tiempo: {beat} Beat.".encode("cp1252")


class ConnectedTime:
    def __init__(self, connection, mail=None, clock=time.time, enabled=True, level_seconds=1200, beat_per_level=100,
                 gifts_per_day=5):
        self.connection = connection
        self.mail = mail
        self.clock = clock
        self.enabled = enabled
        self.level_seconds = level_seconds
        self.beat_per_level = beat_per_level
        self.gifts_per_day = gifts_per_day
        self.lobby_delay_s = LOBBY_DELAY_S
        # Un solo «conectado desde» por cuenta, aunque tenga dos conexiones (otro canal, reconectar).
        self.since = {}
        self.holders = {}
        with connection:
            connection.execute("CREATE TABLE IF NOT EXISTS tiempo_conectado (cuenta INTEGER PRIMARY KEY, dia TEXT NOT NULL, "
                               "nivel INTEGER NOT NULL, segundos INTEGER NOT NULL, regalos INTEGER NOT NULL)")

    @classmethod
    def from_config(cls, connection, config, mail=None, clock=time.time):
        """Opciones de server.json (connected_time*); el laboratorio sin configuracion usa las de fabrica."""
        return cls(connection, mail=mail, clock=clock, enabled=bool(config.get("connected_time", 1)),
                   level_seconds=config.get("connected_time_level_s", DEFAULTS["level_seconds"]),
                   beat_per_level=config.get("connected_time_beat", DEFAULTS["beat_per_level"]),
                   gifts_per_day=config.get("connected_time_gifts", DEFAULTS["gifts_per_day"]))

    # --- tiempo ---------------------------------------------------------------------------------
    @staticmethod
    def local(now):
        return datetime.fromtimestamp(now, ZONE)

    def day(self, now):
        return self.local(now).date().isoformat()

    def day_start(self, now):
        return self.local(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def start(self, account, holder):
        """El personaje entra (CS_ENTER_LOBBY). Otra conexion de la misma cuenta no vuelve a empezar la cuenta."""
        holders = self.holders.setdefault(account, set())
        if not holders:
            self.settle(account)   # al dia: si cambio el dia desde la ultima vez, empieza de cero
            self.since[account] = self.clock()
        holders.add(holder)

    def stop(self, account, holder):
        """Se cierra una conexion. Con la ultima se guarda lo contado: al volver sigue donde estaba."""
        holders = self.holders.get(account)
        if not holders or holder not in holders:
            return
        holders.discard(holder)
        if not holders:
            self.settle(account)
            self.since.pop(account, None)
            self.holders.pop(account, None)

    def row(self, account):
        return self.connection.execute("SELECT dia, nivel, segundos, regalos FROM tiempo_conectado WHERE cuenta = ?",
                                       (account,)).fetchone()

    def settle(self, account, now=None):
        """Suma el tiempo conectado hasta ahora y lo guarda. Devuelve (nivel, segundos, regalos de hoy)."""
        now = self.clock() if now is None else now
        today, row = self.day(now), self.row(account)
        if row is None or row[0] != today:
            level, seconds, gifts = 1, 0, 0   # dia nuevo
        else:
            level = min(LEVELS, max(1, row[1]))
            seconds = min(self.level_seconds, max(0, row[2]))
            gifts = max(0, row[3])
        begun = self.since.get(account)
        if begun is not None:
            # Lo de antes de la medianoche se queda en el dia anterior.
            begun = max(begun, self.day_start(now))
            elapsed = max(0, int(now - begun))
            seconds = min(self.level_seconds, seconds + elapsed)
            # Los decimales no se pierden; lo que pasa del tope si (hay que cobrar o subir de nivel).
            self.since[account] = now if seconds >= self.level_seconds else begun + elapsed
        with self.connection:
            self.connection.execute("INSERT OR REPLACE INTO tiempo_conectado VALUES (?, ?, ?, ?, ?)",
                                    (account, today, level, seconds, gifts))
        return level, seconds, gifts

    # --- paquetes -------------------------------------------------------------------------------
    def shown(self, seconds):
        """Segundos para la ventana del cliente, en la escala de sus 1200 s por nivel."""
        return min(CLIENT_LEVEL_S, int(seconds) * CLIENT_LEVEL_S // self.level_seconds)

    def offer(self):
        """775 que enciende el boton del lobby, o None si el evento esta apagado."""
        return (SC_SEND_TIMEGAGE, OFFER) if self.enabled else None

    def request(self, account, body):
        """2018. Devuelve (paquetes para el jugador, detalle para el registro). Siempre hay un 2019."""
        sub = body[5] if len(body) >= 6 else OPEN
        reply = lambda code, extra=b"": [(SC_REQ_USER_TIMEGAGE, bytes((sub, code)) + extra)]
        if not self.enabled:
            return reply(NOT_EVENT_TIME), {"sub": sub, "res": NOT_EVENT_TIME, "motivo": "apagado"}
        if len(body) != 6:
            return reply(ERROR), {"sub": sub, "res": ERROR, "motivo": "largo"}
        event_id, event_sn = struct.unpack_from("<IB", body)
        if (event_id, event_sn) != (EVENT_ID, EVENT_SN):
            return reply(NOT_EVENT_TIME), {"sub": sub, "res": NOT_EVENT_TIME, "motivo": "otro_evento"}
        if sub not in (OPEN, PRESENT, TRY):
            return reply(ERROR), {"sub": sub, "res": ERROR, "motivo": "sub"}
        try:
            level, seconds, gifts = self.settle(account)
        except sqlite3.Error as error:
            return reply(ERROR), {"sub": sub, "res": ERROR, "motivo": str(error)}
        detail = {"sub": sub, "nivel": level, "segundos": seconds, "regalos": gifts}
        if sub == OPEN:
            if gifts >= self.gifts_per_day:
                return reply(DAY_DONE), {**detail, "res": DAY_DONE}
            return reply(OK, struct.pack("<BI", level, self.shown(seconds))), {**detail, "res": OK}
        if seconds < self.level_seconds:
            return reply(NEED_TIME), {**detail, "res": NEED_TIME}
        if gifts >= self.gifts_per_day:
            return reply(DAY_DONE), {**detail, "res": DAY_DONE}
        if sub == TRY:
            if level >= LEVELS:
                return reply(MAX_LEVEL), {**detail, "res": MAX_LEVEL}
            try:
                with self.connection:
                    changed = self.connection.execute(
                        "UPDATE tiempo_conectado SET nivel = nivel + 1, segundos = 0 WHERE cuenta = ? AND nivel = ? AND segundos >= ?",
                        (account, level, self.level_seconds)).rowcount
            except sqlite3.Error:
                changed = 0
            if changed != 1:
                return reply(ERROR), {**detail, "res": ERROR, "motivo": "cambio"}
            if account in self.since:
                self.since[account] = self.clock()
            return reply(OK, bytes((level + 1,))), {**detail, "res": OK, "nivel_nuevo": level + 1}
        return self.claim(account, level, detail, reply)

    def claim(self, account, level, detail, reply):
        """Cobrar: en una sola transaccion se anota el regalo, se vuelve al nivel 1 con 0 s y se manda el correo."""
        beat = self.beat_per_level * level
        try:
            with self.connection:
                changed = self.connection.execute(
                    "UPDATE tiempo_conectado SET nivel = 1, segundos = 0, regalos = regalos + 1 "
                    "WHERE cuenta = ? AND nivel = ? AND segundos >= ? AND regalos < ?",
                    (account, level, self.level_seconds, self.gifts_per_day)).rowcount
                if changed != 1:
                    raise LookupError("cobro repetido")
                if self.mail is None:
                    raise LookupError("sin correo")
                # system_mail abre su propio «with»: el commit (o el rollback) es el de los dos.
                notice = self.mail.system_mail(account, MAIL_TITLE, mail_text(level, beat), mail_module.BEAT, beat, 0)
        except (LookupError, ValueError, OSError, sqlite3.Error) as error:
            return reply(ERROR), {**detail, "res": ERROR, "motivo": str(error)}
        if account in self.since:
            self.since[account] = self.clock()
        packets = reply(OK, bytes((level,)))
        if notice is not None:
            packets.append(notice)
        return packets, {**detail, "res": OK, "beat": beat}
