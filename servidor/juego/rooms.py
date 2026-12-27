"""Salas multijugador del game server.

Cada sala envuelve un RoomSession (reglas de juego recuperadas del cliente) y reparte sus
respuestas entre los jugadores sentados: al que envio la peticion, a todos o a los demas.
Cada asiento guarda la funcion de envio de SU conexion (con su propio cifrado RC4).

Lista de salas del lobby (recuperada del cliente, sin captura del servidor original): el cliente
envia 91 al entrar en el lobby; 95 vacia su lista y despues cada 96 inserta o actualiza una sala por
numero y 97 la quita. El filtro por modo y las paginas son del cliente. 92 deja de escuchar (93).
27 pide entrar (numero de sala y clave) y 29 responde con un codigo de un byte.
"""
import asyncio
import random
import struct
import time
from dataclasses import dataclass, field

from servidor.comun.protocol import CREATE_ROOM_PASSWORD_SIZE, ROOM_SLOT_BYTES, SC_SEND_CHANGEEQUIP, encode_change_equip, encode_room_info, encode_room_master, encode_room_player, normalize_room_password
from servidor.comun.diagnostico import MatchTrace
from servidor.comun.transport import write_packets
from servidor.juego import lucky_box
from servidor.juego.avatar_inventory import character_gender
from servidor.juego.room_runtime import BOT_MODES, MONSTER_COST, NONSTOP_FACTOR, NO_BOT_MODES, PAIR_FLUSH_S, TEAM_MODES, encode_chat

CS_JOIN_ROOM = 27
SC_JOIN_ROOM_RESULT = 29
SC_BROADCAST_LEAVE_ROOM = 35
# 36 CS_TOGGLE_PLAYER_WATCHER (cuerpo vacio, 0x0053ca3e) -> 37 de 5 bytes.
CS_TOGGLE_PLAYER_WATCHER, SC_TOGGLE_PLAYER_WATCHER = 36, 37
# 108 <puesto, grupo> del dueño (OnWaitingRoomPlayerPopup_KickOut, 0x00532c50). Al expulsado, 31 con 02:
# "Usted fue expulsado de la sala de espera." (0x0053cd59); nunca su propio 35 (lo lee sin comprobar nulo).
CS_REQ_BAN, SC_LEAVE_ROOM, LEAVE_KICKED = 108, 31, 2
# Emocion de dos: 58 <B, emocion> de A -> 59 <A, emocion> a B -> 60 <A, respuesta, emocion> de B ->
# 61 <resultado, B, emocion> a A; con 1, A manda el 66 y llega a toda la sala como 67 (0x00541xxx).
CS_DUAL_EMOTION, SC_DUAL_EMOTION_ASK, CS_DUAL_EMOTION_ANSWER, SC_DUAL_EMOTION_RESULT = 58, 59, 60, 61
CS_MULTI_EMOTION, SC_MULTI_EMOTION = 66, 67
EMOTION_NOT_FOUND, EMOTION_WATCHER = 3, 4
# Arranque de la cancion: cada cliente manda al terminar de cargar su latencia de ida en ms (45, 0x00858896) y no
# empieza hasta recibir el 46 (OnRecv_EndSync, 0x0085956d) con un uint32 de ms; entonces espera ese valor menos su
# propia latencia (0x0087f5e7). Con la latencia mas alta de la sala, mandada a todos a la vez, suena igual para todos.
CS_SEND_LATENCY, SC_LATENCY = 45, 46
CS_ROOMLIST_LISTEN = 91
CS_ROOMLIST_STOP = 92
SC_ROOMLIST_STOP = 93
SC_ROOMLIST_RENEW = 95
SC_ROOMLIST_INFO = 96
SC_ROOMLIST_DELETE = 97
# Codigos de SC_JOIN_ROOM (ventana 0x005c9ab3): 1 entra; el resto muestra el mensaje de error.
JOIN_OK, JOIN_MISSING, JOIN_PLAYING, JOIN_PASSWORD, JOIN_FULL, JOIN_ERROR = 1, 2, 3, 4, 5, 6
# Las salas 301 y 302 son salas especiales del cliente (16 plazas, 0x00511d5a): nunca se asignan.
CLUB_ROOMS = frozenset((301, 302))
# Iconos de plaza de la lista (0x00512fe4): 0 carita azul (chico), 1 rosa (chica), 2 gris (plaza libre); con otro
# valor no se dibuja nada, y asi se ven las cerradas. Visto en el juego el 2026-12-21: con el 2 en las cerradas y
# nada en las libres, la lista del lobby parecia no tener asientos.
ICON_BOY, ICON_GIRL, ICON_OPEN, ICON_CLOSED = 0, 1, 2, 3
# Estado de cada puesto en la sala (87 CS_REQ_SLOT / 88 SC_BROADCAST_SLOT, receptor 0x00531738):
# [puesto][bloque de 8, 0 en salas normales][estado]. El cliente solo cuenta como libres (por ejemplo
# "Cantidad posible de invitacion", 0x00401441) los puestos con estado 2; sin el 88 eran 0.
CS_REQ_SLOT, SC_BROADCAST_SLOT = 87, 88
CS_REQ_MASTERPOWER = 175
# Detalles de una sala de la lista (196 <I sala> -> 197, receptor 0x0052a03b): cabecera de 49 bytes,
# registros de 24 bytes (puesto, genero, dueño, nivel, nombre) y la lista de espectadores.
CS_REQ_VIEWROOM_DETAIL, SC_SEND_VIEWROOM_DETAIL = 196, 197
SLOT_OPEN, SLOT_CLOSED = 2, 3
LIST_SLOTS = 8

MAX_ROOMS = 999
SEND_TIMEOUT_S = 2.0
FINISH_GRACE_S = 15.0
# Desde el primer jugador que termino de cargar se espera a los demas como mucho este tiempo; el que falte empieza
# solo, en cuanto cargue. El tope de latencia evita que un valor absurdo retrase a toda la sala (reglas propias).
START_WAIT_S = 20.0
MAX_START_LATENCY_MS = 1000
# Titulo arriba (14): tras el primer fin de votacion se espera a los demas como mucho este tiempo (regla propia;
# los clientes que ya terminaron esperan el 187 sub 4 en su pantalla de votacion).
TITLE_VOTE_GRACE_S = 6.0
# Las partidas mas cortas no dan experiencia de pareja ni puntos de amigo secreto: empezar y
# terminar al instante no puede servir para acumularlos.
from servidor.juego.rewards import MIN_REWARD_S  # noqa: E402  (un solo umbral para todos los premios)
# Quien toco una nota en este tiempo sigue jugando: no se le reinicia la partida.
PLAYING_IDLE_S = 30.0
# En Sin parar (17 y 18) el marcador de cada cliente se redibuja cuando llegaron los puntos de todos (0x008a3c5c): si uno
# se cuelga sin salir, a los demas se les queda quieto hasta el final (prod, 2026-12-24). A quien lleva este tiempo
# callado mientras otro sigue tocando se le repite su total.
SILENT_S = 4.0
BOT_TICK_S = 0.05

# Listo: 40 <1> lo pone (0x005377d0) y 40 <2> lo quita (0x00533184); el cliente elige segun la marca que
# tiene y queda a la espera del 41. El 41 con resultado 1 NO lleva el estado: invierte la marca (info+0xa) de
# ese puesto (0x00537ee2). Por eso solo se manda cuando cambia, y quien entra la recibe en el 34 (byte 8).
CS_REQ_READY, SC_BROADCAST_READY = 40, 41
# Donde esta cada jugador. El 44 hace que el cliente, al volver a montar la sala de espera, borre las marcas de
# listo de los ocho puestos (0x005465a8): lo que llegue antes se pierde. Se sabe que ya volvio por su primer
# paquete de la sala de espera; si no manda ninguno, RETURN_SETTLE_S despues de cerrar los resultados (84)
# (regla propia: en los registros vuelve en 0,2-2,4 s).
PRESENT, PLAYING, LEAVING = 0, 1, 2
RETURN_SETTLE_S = 5.0
# Mientras vuelve (LEAVING) no se sabe si su cliente ya monto la sala: quien entra, sale o cambia de puesto se le retiene
# y le llega una sola vez al ponerlo al dia (Room.settle). Un 35 repetido lo cierra: WaitingRoomPlayer_Leave no
# comprueba nulo (0x0058823b; en prod el 2026-12-24 salio uno tras los resultados y se cerro el juego de toda la sala).
# Lo demas que nombre un puesto (chat, emociones, equipo, mini tienda) espera detras.
AFTER_ROSTER = {48, SC_MULTI_EMOTION, 112, 2010}
WAITING_ROOM_PACKETS = {CS_REQ_READY, 36, 42, 49, 56, 58, 60, 66, 68, 87, 108, 111, 175, 2004}

# Respuestas que ven todos los jugadores de la sala (incluido quien hizo la peticion).
TO_ALL = {42, 47, 49, 56, 68, 111, 149}
# Juicios: la respuesta lleva el slot del jugador; los demas la reciben igual para ver su puntuacion.
SCORES = {72, 74, 134, 153, 163, 179, 186}
# Fiesta de encuentros (5): orden de cada genero (161 -> 162) y elecciones de pareja (165 -> 166).
CS_MEETING_ORDER, SC_MEETING_ORDER, CS_MEETING_CHOICE, SC_MEETING_PAIRS = 161, 162, 165, 166
# Derrota al monstruo: jefe y nivel (receptor del 2025 en 0x0053c365).
CS_REQ_MONSTERHUNT, SC_ANS_MONSTERHUNT = 2024, 2025
# Solo el dueño de la sala puede empezar la partida o cambiar cancion y modo.
MASTER_ONLY = {42, 68}


def decode_join_request(body):
    """CS_JOIN_ROOM (27), emisor 0x005d6f6a: uint32 de sala y contraseña de 8 bytes con ceros."""
    if len(body) != 4 + CREATE_ROOM_PASSWORD_SIZE:
        raise ValueError("Peticion de entrada a sala con longitud inesperada")
    return struct.unpack_from("<I", body)[0], body[4:]


def encode_join_result(code):
    """SC_JOIN_ROOM (29), receptor 0x005d6e31: un byte (JOIN_OK o un codigo de error)."""
    return bytes((code,))


class BotsRefused(Exception):
    """Por que no se pueden poner o sacar bots en la sala (texto para el GM o el panel)."""


class JoinRefused(Exception):
    """Motivo legible para el registro y codigo de SC_JOIN_ROOM para el cliente."""

    def __init__(self, reason, code=JOIN_ERROR):
        super().__init__(reason)
        self.code = code


@dataclass
class Seat:
    account: int
    slot: int
    send: object
    name: bytes
    appearance: list
    level: int
    experience: int
    # 0 = jugador, 1 = espectador. El cliente guarda la sala como 3 grupos x 8 puestos (clave grupo*8+puesto).
    group: int = 0
    # Confirmo que esta listo (40). Al entrar, al volver de una cancion o al cambiar de puesto, no.
    ready: bool = False
    # (marca, nombre) de su Fam o None: el 34 la muestra como «[Fam]».
    fam: tuple = None
    titles: tuple = (0, 0, 0)
    keep_title: int = 0
    # Pareja: el 34 la lleva en 97 (identificador), 101 (titulo), 158 (casado) y 159 (marca del titulo).
    couple: int = 0
    couple_title: int = 0
    couple_flag: int = 0
    married: int = 0
    wedding_ring: int = 0
    whole_set: int = 0xFFFFFFFF
    accessories: tuple = ()
    accessory_uids: tuple = ()
    pet: tuple = (0, 0, b"")
    # En la mini tienda (2009 sel 1, estado 4): el cliente no deja empezar al dueño mientras haya alguien.
    in_shop: bool = False
    # Los demas estan viendo lo que se prueba en la mini tienda (2010 sel 2), no lo que lleva guardado.
    previewing: bool = False
    # PRESENT en la sala de espera, PLAYING desde el 44 y LEAVING desde que cierra los resultados (84).
    away: int = 0
    # Quien estaba en cada puesto (grupo, puesto) y el dueño cuando se fue a jugar: lo que su cliente tiene montado.
    # Quien entre mientras juega (34) o el dueño nuevo (86) no le quedan; al volver se le manda la diferencia
    # (Room.settle). Quien sale (35) si: su puesto queda en None y no se le repite.
    known: dict | None = None
    known_master: tuple | None = None
    # Lo retenido mientras vuelve (LEAVING), en orden. Vacio hasta que alguien entra, sale o cambia de puesto.
    held: list = field(default_factory=list)

    def wear(self, store):
        """Lleva puesto lo que hay guardado: la misma ropa que ven el inventario, el 14 y el 34."""
        from servidor.juego.avatar_inventory import current_look, equipped_extra_uids
        from servidor.juego.pets import equipped_pet_info
        self.appearance, self.whole_set, self.accessories = current_look(store, self.account)
        _fullset, self.accessory_uids = equipped_extra_uids(store, self.account)
        self.pet = equipped_pet_info(store, self.account, self.accessory_uids)


# Salas donde el cliente fuerza el grupo 0 (0x0040cd9d): ahi no hay espectadores.
NO_WATCHER_ROOMS = (301, 302)


class Room:
    def __init__(self, room_id, session, owner, event=None):
        self.id = room_id
        self.session = session
        # Beat Lounge (301/302): siempre en la lista, aunque quede vacia; sin dueño hasta que entra alguien.
        self.permanent = owner is None
        if owner is not None:
            owner.slot = 0
        self.seats = {} if owner is None else {0: owner}
        # Espectadores (grupo 1), puestos 0..7 propios: reciben todo lo de la sala pero no juegan.
        self.watchers = {}
        # Cuentas expulsadas por el dueño: no pueden volver a esta sala.
        self.banned = set()
        # Emociones de dos pendientes: cuenta de B -> (cuenta de A, emocion).
        self.emotions = {}
        # Puestos cerrados: los que pasan de la capacidad, los que cierre el dueño, y observadores cerrados.
        self.closed = set(range(session.CAPACITY, LIST_SLOTS))
        self.closed_watchers = set()
        self.master = 0
        self.master_group = 0
        self.finished = set()
        self.result_sent = set()   # cuentas que ya recibieron el 81 de la ultima cancion
        self.finish_task = None
        # Envia las jugadas de los modos 15/19 cuyo compañero no respondio a tiempo.
        self.pair_task = None
        # Arranque comun de la cancion: cuenta -> latencia de quien ya cargo, si la cancion ya empezo y el plazo.
        self.start_waiting = {}
        self.song_live = False
        self.start_task = None
        # Ultimo juicio de cada jugador: los resultados esperan a quien sigue jugando.
        self.activity = {}
        self.event = event or (lambda *args, **kwargs: None)
        # Resumen de cada partida para diagnosticar (LR_DIAGNOSTICO, servidor/comun/diagnostico.py) o None.
        self.trace = None
        # Corrutina opcional on_results(room) tras enviar los resultados (amigo secreto).
        self.on_results = None
        # Funcion opcional on_song_end(room) al cerrar la cancion, antes del 81: el cliente manda los avances de sus
        # misiones al recibirlo (294 0C, servidor/juego/misiones_diarias.py) y tienen que encontrarla terminada.
        self.on_song_end = None
        # Funcion opcional on_emotion(cuentas) al reenviar una emocion de dos o de grupo: las misiones de emocion las
        # comprueba el cliente al mandarlas o recibirlas (servidor/juego/misiones_diarias.py).
        self.on_emotion = None
        # Corrutina opcional on_change(room) cuando cambia lo que muestra la lista del lobby.
        self.on_change = None
        # Callback opcional on_title_award(seat, title_id) -> bool al ganar titulo en modo 14.
        self.on_title_award = None
        # Validador opcional resolve_theme(cuenta, theme_id) -> int para salas VIP en el 38.
        self.resolve_theme = None
        # Monedero opcional del servidor: beat_of(cuenta) y charge(cuenta, beat, corazones) -> paquete
        # 136 con los saldos nuevos, o None si no le alcanza. Sin el no se cobra nada.
        self.wallet = None
        self.bot_task = asyncio.create_task(self._run_bots()) if session.bots else None
        # Caja de la suerte de la sala de espera (2004/2005); la saca start_lucky de vez en cuando.
        self.lucky = lucky_box.LuckyBox()
        # Partida rapida de Fam: equipo fijo de cada cuenta (1 la Fam del creador, 2 la otra).
        self.fixed_teams = {}
        self.lucky_task = None
        self.title_task = None
        # 83 de quien cambio de ropa mientras otros seguian en la cancion o en los resultados: cuenta -> cuerpo.
        self.looks = {}

    # --- consulta -------------------------------------------------------------------------------
    def seat_of(self, account):
        return next((seat for seat in self.members() if seat.account == account), None)

    def members(self):
        """Jugadores y espectadores: todo lo que se envia "a la sala"."""
        return [*self.seats.values(), *self.watchers.values()]

    def present(self):
        """Quienes tienen montada la sala de espera."""
        return [seat for seat in self.members() if seat.away == PRESENT]

    def free_watcher_slot(self):
        if self.id in NO_WATCHER_ROOMS:
            return None
        return next((slot for slot in range(LIST_SLOTS) if slot not in self.watchers and slot not in self.closed_watchers), None)

    def is_master(self, seat):
        return seat is not None and seat.slot == self.master and seat.group == self.master_group

    def master_seat(self):
        return (self.watchers if self.master_group == 1 else self.seats).get(self.master)

    def has_password(self):
        return any(self.session.password)

    def summary(self):
        return {"id": self.id, "name": self.session.room_name, "mode": self.session.room_mode,
                "players": len(self.seats), "watchers": len(self.watchers), "bots": self.session.bot_count, "capacity": self.session.CAPACITY,
                "password": self.has_password(), "started": self.session.started,
                "master": getattr(self.master_seat(), "account", None), "song": self.session.song_id}

    # --- paquetes -------------------------------------------------------------------------------
    def slot_bytes(self):
        """24 bytes de estado de puestos para SC_SEND_ROOMINFO (0..7 jugadores, 8..15 observadores)."""
        slots = bytearray(ROOM_SLOT_BYTES)
        for slot in self.player_slots():
            slots[slot] = SLOT_CLOSED if slot in self.closed else SLOT_OPEN
        if self.id not in NO_WATCHER_ROOMS:
            for slot in range(LIST_SLOTS):
                slots[LIST_SLOTS + slot] = SLOT_CLOSED if slot in self.closed_watchers else SLOT_OPEN
        return bytes(slots)

    def info_packet(self):
        # El uint32 de SC_SEND_ROOMINFO es el numero de sala (el cliente lo compara con 301/302).
        return 39, encode_room_info(self.id, self.session.room_name, int(self.has_password()),
                                    self.session.password, self.session.theme_id, slots=self.slot_bytes(),
                                    map_id=self.session.power_sn)

    def occupied(self):
        return set(self.session.occupied()) | set(self.seats)

    def player_slots(self):
        """Puestos de jugador: 0..7, o 0..15 en el Beat Lounge (grupo 0 forzado: sus claves 8..15 son puestos)."""
        return range(max(LIST_SLOTS, self.session.CAPACITY))

    def open_slot(self):
        """Primer puesto libre y abierto, o None si la sala esta llena."""
        return next((slot for slot in range(self.session.CAPACITY) if slot not in self.occupied() and slot not in self.closed), None)

    def open_count(self):
        return sum(1 for slot in range(self.session.CAPACITY) if slot not in self.closed)

    def slot_packets(self):
        """88 por cada puesto vacio: abierto o cerrado."""
        occupied = self.occupied()
        packets = [(SC_BROADCAST_SLOT, bytes((slot, 0, SLOT_CLOSED if slot in self.closed else SLOT_OPEN)))
                   for slot in self.player_slots() if slot not in occupied]
        if self.id not in NO_WATCHER_ROOMS:
            packets += [(SC_BROADCAST_SLOT, bytes((slot, 1, SLOT_CLOSED if slot in self.closed_watchers else SLOT_OPEN)))
                        for slot in range(LIST_SLOTS) if slot not in self.watchers]
        return packets

    def set_slot(self, seat, body):
        """87 del dueño: abre o cierra un puesto vacio (jugador o observador). Devuelve True si cambio."""
        if not self.is_master(seat) or len(body) != 3 or body[1] not in (0, 1) or body[2] not in (SLOT_OPEN, SLOT_CLOSED):
            return False
        slot, group = body[0], body[1]
        if group == 0:
            if not 0 <= slot < self.session.CAPACITY or slot in self.occupied():
                return False
            closed = self.closed
        else:
            if self.id in NO_WATCHER_ROOMS or not 0 <= slot < LIST_SLOTS or slot in self.watchers:
                return False
            closed = self.closed_watchers
        if body[2] == SLOT_CLOSED:
            closed.add(slot)
        else:
            closed.discard(slot)
        return True

    def detail_packet(self):
        """197: quien esta, la cancion y los puestos cerrados (panel de la lista del lobby)."""
        session = self.session
        records = []
        for slot, seat in sorted(self.seats.items()):
            try:
                gender = int(character_gender(seat.appearance) == "Female")
            except (OSError, ValueError, KeyError):
                gender = 0
            name = bytes(seat.name).split(b"\0", 1)[0][:19]
            records.append(struct.pack("<BBBB20s", slot, gender, int(slot == self.master and self.master_group == 0), min(max(seat.level, 0), 255), name))
        # Seleccion 0 = cancion concreta (el cliente la busca en su tabla sin comprobar: solo ids del
        # catalogo local); 1 = aleatoria, hasta que empieza y ya hay una de verdad.
        song = session.song_id or 0
        if session.random_song() and not session.started:
            song = 0
        bpm_min, bpm_max = 70, 310
        if session.request is not None and len(session.request) >= 16:
            bpm_min, bpm_max = struct.unpack_from("<HH", session.request, 12)
        playing = bool(session.started)
        # Hora de inicio para la cuenta atras; nunca en el futuro (el cliente ajustaria su reloj).
        elapsed = time.monotonic() - session.started_at if playing and session.started_at is not None else 0
        start = time.localtime(time.time() - max(0.0, elapsed))
        slots = bytes(SLOT_CLOSED if slot in self.closed else SLOT_OPEN for slot in range(LIST_SLOTS))
        body = struct.pack("<IBBBIBBHH6I8s", self.id, int(playing), len(records), 0 if song else 1, song, 0, 0, bpm_min, bpm_max,
                           start.tm_year, start.tm_mon, start.tm_mday, start.tm_hour, start.tm_min, start.tm_sec, slots)
        # La segunda lista son los espectadores ("Espectador N / 8"), con registros del mismo tamaño
        # (el cliente salta 4 bytes y lee el nombre, 0x0052a4a7).
        watchers = []
        for slot, seat in sorted(self.watchers.items()):
            try:
                gender = int(character_gender(seat.appearance) == "Female")
            except (OSError, ValueError, KeyError):
                gender = 0
            watchers.append(struct.pack("<BBBB20s", slot, gender, int(slot == self.master and self.master_group == 1), min(max(seat.level, 0), 255), bytes(seat.name).split(b"\0", 1)[0][:19]))
        if self.id in CLUB_ROOMS:
            # El panel del Beat Lounge (0x00529485) salta la primera lista y dibuja la segunda: puesto, genero, -, nivel y
            # nombre, en dos columnas por puesto (0x005296af). Sus 16 puestos van ahi y la primera queda vacia.
            body = body[:5] + b"\0" + body[6:]
            return SC_SEND_VIEWROOM_DETAIL, body + bytes((len(records),)) + b"".join(records)
        return SC_SEND_VIEWROOM_DETAIL, body + b"".join(records) + bytes((len(watchers),)) + b"".join(watchers)

    def master_packet(self):
        return 86, encode_room_master(self.master, self.master_group, self.master_seat().account)

    @staticmethod
    def player_packets(seat):
        return [(34, encode_room_player(seat.account, seat.name, seat.appearance, slot=seat.slot, level=seat.level,
                                        experience=seat.experience, group=seat.group, fam=seat.fam,
                                        titles=seat.titles, keep_title=seat.keep_title,
                                        whole_set=seat.whole_set, accessories=seat.accessory_uids or seat.accessories,
                                        ready=seat.ready, in_shop=seat.in_shop, pet=seat.pet,
                                        couple=seat.couple, couple_title=seat.couple_title,
                                        couple_flag=seat.couple_flag, married=seat.married,
                                        wedding_ring=seat.wedding_ring))]

    # --- listo ----------------------------------------------------------------------------------
    @staticmethod
    def ready_packet(seat):
        """41 que invierte la marca de ese puesto. Siempre es del grupo 0 y el cliente no comprueba nulo
        (0x00537fee): nunca de un espectador ni a quien no lo tiene en su sala."""
        return SC_BROADCAST_READY, bytes((1, seat.slot)) + seat.account.to_bytes(4, "little")

    def not_ready(self):
        """Jugadores que tienen que confirmar y no lo hicieron. No cuentan el dueño, los espectadores ni los bots."""
        return [seat for _slot, seat in sorted(self.seats.items()) if not seat.ready and not self.is_master(seat)]

    async def set_ready(self, seat, body):
        """40: deja al jugador listo (1) o no listo (2). Repetirlo no cambia nada para los demas."""
        if body not in (b"\x01", b"\x02") or seat.group != 0:
            return False
        packet = self.ready_packet(seat)
        if self.is_master(seat):
            # El dueño no confirma. Le llega si lo nombraron mientras pulsaba: dos 41 sueltan su espera sin dejar marca.
            await self.deliver([seat], [packet, packet])
            return True
        wanted = body == b"\x01"
        # Con la partida en curso tambien vale: solo se pulsa desde la sala de espera, asi que esa partida quedo colgada
        # y el 42 del dueño la va a soltar. Si se ignorara, su cliente enseñaria una marca que el servidor no tiene.
        if wanted == seat.ready:
            await self.deliver([seat], [packet])
            return True
        seat.ready = wanted
        await self.deliver([seat, *(other for other in self.present() if other is not seat)], [packet])
        return True

    @staticmethod
    def shop_look_packet(seat):
        """2010 sel 3 con lo que el jugador lleva guardado."""
        from servidor.juego.avatar_inventory import encode_minishop_equip
        seat.previewing = False
        return 2010, encode_minishop_equip(seat.account, seat.appearance, seat.whole_set, seat.accessories)

    def look_changed(self, seat):
        """Apunta la ropa nueva para quien aun no volvio a la sala de espera. Devuelve su 83."""
        packet = (SC_SEND_CHANGEEQUIP, encode_change_equip(seat.account, seat.name, seat.appearance, seat.whole_set, seat.accessory_uids or seat.accessories, pet=seat.pet))
        self.looks[seat.account] = packet
        return packet

    def leave_results(self, seat):
        seat.away = LEAVING
        asyncio.get_running_loop().call_later(RETURN_SETTLE_S, lambda: asyncio.ensure_future(self.settle(seat)))

    async def settle(self, seat):
        """El jugador volvio a la sala de espera: se le pone al dia quien esta listo y la ropa que cambio."""
        if seat.away == PRESENT or self.session.started or self.seat_of(seat.account) is not seat:
            return
        seat.away = PRESENT
        packets, fresh = self.catch_up(seat)
        held, seat.held = seat.held, []
        packets += self.release(held, fresh)
        # Quien llega en un 34 ya trae su marca de listo (byte 8): un 41 encima la invertiria.
        packets += [self.ready_packet(other) for _slot, other in sorted(self.seats.items())
                    if other.ready and other is not seat and other.account not in fresh]
        packets += self.session.bot_ready_packets()
        packets += [packet for account, packet in self.looks.items() if account != seat.account and account not in fresh]
        await self.deliver([seat], packets)

    def hold(self, seat, packets):
        """Lo que se le puede mandar ya a quien esta volviendo; el resto queda en seat.held."""
        now = []
        for packet in packets:
            identifier, body = packet
            if identifier in (34, SC_BROADCAST_READY):
                # Quien entra (persona o bot) lo repone catch_up, y las marcas de listo, settle. Un 41 antes que su 34
                # lo cerraria (0x00537fee).
                wait = True
            elif identifier in (SC_BROADCAST_LEAVE_ROOM, SC_BROADCAST_SLOT):
                conocido = ((body[1], body[0]) in seat.known
                            or any(other == 34 and held[4] == body[0] for other, held in seat.held))
                if not conocido and identifier == SC_BROADCAST_LEAVE_ROOM:
                    # Su cliente no tiene montado ese puesto: el 35 lo cerraria, porque
                    # WaitingRoomPlayer_Leave usa el jugador sin comprobar nulo (0x0058823b). Se tira en vez
                    # de retenerlo porque no hay nada que quitarle, y catch_up rehace su sala desde el censo
                    # al volver. Pasaba con quien cambia de grupo mientras los demas vuelven: move() le da
                    # (grupo, puesto) nuevos, asi que su 35 ya no nombra el puesto del censo y el 37 del
                    # cambio no lo tapa como el 34 de quien entra.
                    continue
                wait = conocido
            else:
                wait = identifier == SC_TOGGLE_PLAYER_WATCHER or bool(seat.held) and identifier in AFTER_ROSTER
            (seat.held if wait else now).append(packet)
        return now

    def release(self, held, fresh):
        """Lo retenido que no cubre catch_up (que ya comparo quien esta en cada puesto): datos nuevos de quien seguia en
        la sala, y lo que esperaba detras."""
        packets = []
        for account in dict.fromkeys(int.from_bytes(body[:4], "little") for identifier, body in held if identifier == 34):
            other = self.seat_of(account)
            if other is not None and account not in fresh:
                packets += self.player_packets(other)
                fresh.add(account)
        return packets + [packet for packet in held if packet[0] in AFTER_ROSTER]

    def roster(self):
        """Quien ocupa cada (grupo, puesto): la cuenta, o ("bot", nombre)."""
        return {(other.group, other.slot): other.account for other in self.members()} | {
            (0, slot): ("bot", profile["name"]) for slot, profile in self.session.bots.items()}

    def catch_up(self, seat):
        """35/88 de quien se fue y 34 de quien entro mientras el jugador estaba en la partida o en los resultados.

        El 34 le llega, pero su cliente no lo guarda: al volver monta la sala de espera con los puestos que tenia. El 35
        si: la cancion (0x00859120) y los resultados (0x0085fd29) borran el puesto, y repetirlo en la sala lo cierra
        (0x0057c559, prod, 2026-12-26: a uno se le corto la conexion en plena cancion). Un 41 de un puesto que no conoce
        tambien, porque el receptor no comprueba nulo (0x00537fee, prod, 2026-12-21: alguien entro a la sala durante los
        resultados y estaba listo). Devuelve (paquetes, cuentas que llegan en un 34)."""
        known, known_master = seat.known, seat.known_master
        seat.known = seat.known_master = None
        if known is None:
            return [], set()
        now = self.roster()
        packets, fresh = [], set()
        for (group, slot), account in sorted(known.items(), key=lambda item: item[0]):
            if account != seat.account and (account is None or now.get((group, slot)) != account):
                if account is not None:
                    packets.append((SC_BROADCAST_LEAVE_ROOM, bytes((slot, group))))
                if (group, slot) not in now:
                    closed = self.closed_watchers if group == 1 else self.closed
                    packets.append((SC_BROADCAST_SLOT, bytes((slot, group, SLOT_CLOSED if slot in closed else SLOT_OPEN))))
        for other in sorted(self.members(), key=lambda s: (s.group, s.slot)):
            if other is not seat and known.get((other.group, other.slot)) != other.account:
                packets += self.player_packets(other)
                fresh.add(other.account)
        for slot in sorted(self.session.bots):
            if known.get((0, slot)) != now[0, slot]:
                packets += self.session.bot_packets(slot)   # su 41 sale con el de los demas bots, en settle
        if self.master_seat() is not None and known_master != (self.master_group, self.master):
            packets.append(self.master_packet())
        return packets, fresh

    def begin(self):
        """Empezo la partida: para la siguiente hay que volver a confirmar."""
        self.looks.clear()
        roster, master = self.roster(), (self.master_group, self.master)
        for seat in self.members():
            seat.ready, seat.in_shop, seat.away, seat.held = False, False, PLAYING, []
            seat.known, seat.known_master = dict(roster), master

    def _apply_title_award(self, packets):
        """En Titulo arriba (14), guarda el titulo en BD y envia 34 antes del 187 sub 4."""
        if self.session.mode != 14 or not packets:
            return packets
        out = []
        title_id = self.session.mode_state.get("title", 0)
        for identifier, payload in packets:
            if identifier == 187 and len(payload) == 4 and payload[:3] == struct.pack("<HB", 14, 4):
                winner = payload[3]
                if winner != 0xFF and winner in self.seats and self.on_title_award is not None:
                    target = self.seats[winner]
                    # Sin hueco libre no se guarda, pero la sala sigue viendo al ganador real.
                    if self.on_title_award(target, title_id):
                        out.append(Room.player_packets(target)[0])
            out.append((identifier, payload))
        return out

    async def deliver(self, seats, whole):
        for seat in list(seats):
            packets = self.hold(seat, whole) if seat.away == LEAVING and seat.known is not None else whole
            if not packets:
                continue
            if seat.away == PLAYING and seat.known is not None:
                for identifier, body in packets:
                    if identifier == SC_BROADCAST_LEAVE_ROOM and (body[1], body[0]) in seat.known:
                        seat.known[body[1], body[0]] = None   # su cliente ya lo borro: al volver no se le repite
            try:
                # Un jugador lento o desconectado no detiene la sala de los demas.
                await write_packets(seat.send, packets, SEND_TIMEOUT_S)
            except (ConnectionError, RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.event("room_delivery_failed", room_id=self.id, account_id=seat.account, detail=type(error).__name__)
            else:
                if self.trace is not None and seat.group == 0:
                    self.trace.sent(seat, packets)

    def others(self, seat):
        return [s for s in self.members() if s is not seat]

    def list_entry(self):
        """SC_ROOMLIST_INFO (96), receptor 0x00516b8a: 73 bytes por sala."""
        # Jugadores (0-7) y espectadores (8-15); el tercer bloque de 8 no existe en estas salas.
        icons = bytearray([ICON_OPEN] * (2 * LIST_SLOTS) + [ICON_CLOSED] * LIST_SLOTS)
        for slot in self.closed:
            icons[slot] = ICON_CLOSED
        for slot in range(LIST_SLOTS) if self.id in NO_WATCHER_ROOMS else self.closed_watchers:
            icons[LIST_SLOTS + slot] = ICON_CLOSED
        occupied = self.occupied()
        for slot in occupied:
            icons[slot] = ICON_BOY
        for offset, seats in ((0, self.seats), (LIST_SLOTS, self.watchers)):
            for slot, seat in seats.items():
                try:
                    female = character_gender(seat.appearance) == "Female"
                except (OSError, ValueError, KeyError):
                    # Sin el catalogo de ropa del juego (por ejemplo en GitHub) la plaza sale como chico.
                    female = False
                icons[offset + slot] = ICON_GIRL if female else ICON_BOY
        if self.id in CLUB_ROOMS:
            # Las salas Club (Beat Lounge) dibujan las posiciones 8..23 (0x00512fc2): sus 16 puestos van ahi.
            icons = bytearray([ICON_CLOSED] * (3 * LIST_SLOTS))
            for slot in self.player_slots():
                icons[LIST_SLOTS + slot] = ICON_CLOSED if slot in self.closed else ICON_OPEN
            for slot, seat in self.seats.items():
                try:
                    female = character_gender(seat.appearance) == "Female"
                except (OSError, ValueError, KeyError):
                    female = False
                icons[LIST_SLOTS + slot] = ICON_GIRL if female else ICON_BOY
        name = bytes(self.session.room_name).split(b"\0", 1)[0][:19]
        return struct.pack("<IBB20sBIBB24sIIII", self.id, int(bool(self.session.started)), int(self.has_password()),
                           name, self.session.room_mode, self.session.theme_id, len(occupied), self.open_count(), bytes(icons),
                           self.session.power_sn, 0, 0, 0)   # SN del superpoder: su icono en la lista (0x00516c92)

    # --- entrar y salir ---------------------------------------------------------------------------
    def join(self, seat, password=bytes(CREATE_ROOM_PASSWORD_SIZE)):
        """Sienta a un jugador. Devuelve (paquetes para el, paquetes para los demas)."""
        if self.seat_of(seat.account) is not None:
            raise JoinRefused("ya_esta_en_la_sala")
        if self.session.started:
            raise JoinRefused("partida_en_curso", JOIN_PLAYING)
        if seat.account in self.banned:
            raise JoinRefused("expulsado", JOIN_ERROR)
        if self.has_password() and normalize_room_password(password) != normalize_room_password(self.session.password):
            raise JoinRefused("contrasena_incorrecta", JOIN_PASSWORD)
        empty = not self.members()
        slot = self.open_slot()
        if slot is not None:
            self.session.add_human(slot, seat.account, seat.name, seat.level, seat.experience)
            if seat.account in self.fixed_teams:
                self.session.teams[slot] = self.fixed_teams[seat.account]
            seat.slot, seat.group = slot, 0
            self.seats[slot] = seat
        else:
            # Sin puesto de jugador: entra a mirar si queda puesto de espectador.
            slot = self.free_watcher_slot()
            if slot is None:
                raise JoinRefused("sala_llena", JOIN_FULL)
            seat.slot, seat.group = slot, 1
            self.watchers[slot] = seat
        if empty:
            # Sala permanente vacia: quien entra queda como dueño (el 86 no comprueba nulo, 0x806c8e).
            self.master, self.master_group = seat.slot, seat.group
        newcomer = [self.info_packet()]
        for other in sorted(self.members(), key=lambda s: (s.group, s.slot)):
            newcomer.extend(self.player_packets(other))
        newcomer.extend(self.session.bot_join_packets(None))
        newcomer.extend(self.slot_packets())
        newcomer.append(self.master_packet())
        if self.session.info() is not None:
            # Dos sincronizaciones, como al crear la sala (cancion actual y anterior).
            newcomer.extend([(69, self.session.info())] * 2)
        newcomer.extend((112, bytes((s, team))) for s, team in sorted(self.session.teams.items()) if team)
        box = self.lucky.shown()
        if box is not None:
            newcomer.append(box)
        announcement = self.player_packets(seat)
        if seat.group == 0 and self.session.teams.get(slot):
            announcement.append((112, bytes((slot, self.session.teams[slot]))))
        return newcomer, announcement

    def leave(self, account):
        """Quita al jugador. Devuelve los paquetes para los que quedan (vacio si la sala queda vacia)."""
        seat = self.seat_of(account)
        if seat is None:
            return []
        was_master = self.is_master(seat)
        self.start_waiting.pop(account, None)
        self.looks.pop(account, None)
        if seat.group == 1:
            del self.watchers[seat.slot]
            if not self.members():
                self.close()
                self.reset_permanent()
                return []
            packets = [(SC_BROADCAST_LEAVE_ROOM, bytes((seat.slot, 1))),
                       (SC_BROADCAST_SLOT, bytes((seat.slot, 1, SLOT_CLOSED if seat.slot in self.closed_watchers else SLOT_OPEN)))]
            if was_master:
                if self.seats:
                    self.master, self.master_group = min(self.seats), 0
                else:
                    self.master, self.master_group = min(self.watchers), 1
                self.master_seat().ready = False   # el 86 tambien le borra la marca (0x00806c8e)
                packets.append(self.master_packet())
                self.event("room_master_changed", room_id=self.id, account_id=self.master_seat().account)
            return packets
        if self.trace is not None:
            self.trace.left(self, seat)
        del self.seats[seat.slot]
        self.session.remove_human(seat.slot)
        self.finished.discard(seat.slot)
        self.activity.pop(seat.slot, None)
        if self.trace is not None and not self.seats:
            self.trace.finish(self, "sin jugadores")
        if not self.members():
            self.close()
            self.reset_permanent()
            return []
        promoted = []
        if not self.seats:
            # Solo quedan espectadores: el primero pasa a jugador para que la sala siga teniendo alguien en pista.
            if self.session.started:
                self.session.abandon()
                self.finished.clear()
                self.activity.clear()
                self.cancel_finish_timer()
                self.reset_start()
            promoted = self.move(self.watchers[min(self.watchers)], seat.slot)
        # SC_BROADCAST_LEAVE_ROOM (0x00542cf9): plaza y bloque de 8 plazas (siempre 0 en salas normales).
        packets = [(SC_BROADCAST_LEAVE_ROOM, bytes((seat.slot, 0))),
                   (SC_BROADCAST_SLOT, bytes((seat.slot, 0, SLOT_CLOSED if seat.slot in self.closed else SLOT_OPEN)))]
        packets += promoted
        if self.session.started and self.session.title_ready():
            # Se fue el ultimo que faltaba por votar: el ganador sale ya para los demas.
            packets += self._apply_title_award(self.session.title_close())
        if was_master:
            self.master, self.master_group = min(self.seats), 0
            self.master_seat().ready = False   # el 86 tambien le borra la marca (0x00806c8e)
            packets.append(self.master_packet())
            self.event("room_master_changed", room_id=self.id, account_id=self.master_seat().account)
        if self.session.started and self.finished and set(self.seats) <= self.finished:
            # Quien salio era el ultimo que faltaba por terminar la cancion. El plazo en marcha se cancela: si no,
            # al vencer daba por terminada la partida siguiente.
            self.cancel_finish_timer()
            self.finish_task = asyncio.create_task(self.publish_results())
        if self.start_ready():
            # Quien salio era el ultimo que faltaba por cargar: los demas empiezan ya.
            self.cancel_start_timer()
            self.start_task = asyncio.create_task(self.release_start())
        return packets

    def reset_permanent(self):
        """Beat Lounge que quedo vacio: sigue en la lista, sin dueño ni nada de la ultima partida."""
        if self.permanent:
            self.master, self.master_group = 0, 0
            self.finished.clear()
            self.activity.clear()
            self.looks.clear()
            self.start_waiting.clear()

    def close(self):
        for task in (self.bot_task, self.finish_task, self.pair_task, self.lucky_task, self.start_task):
            if task is not None and task is not asyncio.current_task():
                task.cancel()

    # --- peticiones durante la sala -----------------------------------------------------------
    async def handle(self, seat, identifier, body):
        """Procesa una peticion de un jugador sentado. Devuelve False si se rechazo."""
        if seat.away != PRESENT and identifier in WAITING_ROOM_PACKETS:
            await self.settle(seat)
        if identifier == CS_REQ_READY:
            return await self.set_ready(seat, body)
        if identifier == lucky_box.CS_LUCKY_BOX:
            return await self.lucky_request(seat, body)
        if identifier in MASTER_ONLY and not self.is_master(seat):
            self.event("room_request_rejected", room_id=self.id, identifier=identifier, detail="solo_el_dueño")
            if identifier == 68 and self.session.info() is not None:
                await self.deliver([seat], [(69, self.session.info())])
            return False
        if identifier == 42 and not self.session.started:
            for other in self.members():
                if other.away == LEAVING:
                    await self.settle(other)   # con lo retenido puesto: si no, entraria a la partida con quien ya se fue
        if identifier in (42, 68) and self.session.started:
            # Empezar o cambiar de cancion a mitad de partida le borraria la puntuacion a quien sigue
            # jugando. Si nadie mas toca notas, la partida quedo abandonada y se puede seguir.
            now = asyncio.get_running_loop().time()
            if any(now - moment < PLAYING_IDLE_S for slot, moment in self.activity.items() if slot != seat.slot):
                raise ValueError("Partida en curso: otros jugadores siguen jugando")
            self.event("room_game_abandoned", room_id=self.id)
            if self.trace is not None:
                self.trace.finish(self, "abandonada")
            self.session.abandon()
            self.finished.clear()
            self.activity.clear()
            self.cancel_finish_timer()
            self.reset_start()
        if identifier == 42 and not self.session.started:
            waiting = self.not_ready()
            if waiting:
                # 43 <2>: el cliente suelta la espera del 42 y dice que faltan jugadores por confirmar (0x00538116).
                self.event("room_start_refused", room_id=self.id, reason="faltan_listos", accounts=[s.account for s in waiting])
                await self.deliver([seat], [(43, b"\x02")])
                return True
            if not self.seats and not self.session.bots:
                await self.deliver([seat], [(43, b"\x02")])
                return True
            # Se empieza la partida: la caja que quede se va (si no, volveria al acabar).
            gone = self.lucky.vanish()
            if gone is not None:
                await self.deliver(self.members(), [gone])
        if identifier == CS_SEND_LATENCY and len(body) == 4 and self.session.started:
            await self.sync_start(seat, struct.unpack("<I", body)[0])
            return True
        if seat.group == 1 and not (self.is_master(seat) and identifier in (38, 42, 68, CS_REQ_SLOT, CS_REQ_BAN, CS_REQ_MASTERPOWER, CS_REQ_MONSTERHUNT)):
            return await self.handle_watcher(seat, identifier, body)
        if identifier == CS_TOGGLE_PLAYER_WATCHER and not body:
            return await self.toggle_watcher(seat, seat)
        if identifier == CS_REQ_BAN and len(body) == 2:
            return await self.kick(seat, body[0], body[1])
        if identifier in (CS_DUAL_EMOTION, CS_DUAL_EMOTION_ANSWER, CS_MULTI_EMOTION):
            return await self.dual_emotion(seat, identifier, body)
        if identifier == 80 and not body:
            await self.finish_request(seat)
            return True
        if (identifier == 42 and self.session.mode == 30 and self.wallet is not None and not self.session.started
                and self.session.song_id is not None):
            # Derrota al monstruo cuesta Beat a cada jugador (MonsterInfo.slk). Si a alguien no le alcanza,
            # el 2025 sub 4 lo dice con sus nombres (BATTLETOURNAMENT_BEAT_ERROR) y no se empieza.
            cost = MONSTER_COST[self.session.monster[1]]
            poor = [slot for slot, human in sorted(self.session.humans.items()) if self.wallet.beat_of(human["account"]) < cost]
            if poor:
                await self.deliver(self.members(), [(SC_ANS_MONSTERHUNT, bytes((4, len(poor), *poor)))])
                await self.deliver([seat], [(43, b"\x02")])
                return True
        if identifier == 47:
            await self.deliver(self.members(), [(48, encode_chat(body, seat.name, seat.slot, seat.group))])
            return True
        if identifier == CS_REQ_MASTERPOWER and len(body) == 3 and body[0] == 2:
            # 175 <2, puesto, grupo> del dueño: pasar a alguien a espectador o devolverlo (SetWatch/SetJoin,
            # 0x00532d3b y 0x00532e36). El 176 no hace nada en el cliente: se responde con el 37.
            if not self.is_master(seat):
                return False
            target = {0: self.seats, 1: self.watchers}.get(body[2], {}).get(body[1])
            return await self.toggle_watcher(seat, target)
        if identifier == CS_REQ_MASTERPOWER:
            # 175 <BBB selector, puesto, grupo>: 1 = nombrar master (0x00532b55).
            # El cliente solo cambia de master con el 86 (0x005356f1); el 176 no hace nada.
            if len(body) != 3 or not self.is_master(seat) or body[0] != 1 or body[2] not in (0, 1):
                return False
            slot, group = body[1], body[2]
            pool = self.watchers if group == 1 else self.seats
            if slot not in pool or (slot == self.master and group == self.master_group):
                return False
            self.master, self.master_group = slot, group
            self.master_seat().ready = False   # el 86 tambien le borra la marca (0x00806c8e)
            self.event("room_master_changed", room_id=self.id, account_id=self.master_seat().account)
            await self.deliver(self.members(), [self.master_packet()])
            if self.on_change is not None:
                await self.on_change(self)
            return True
        if identifier == CS_REQ_SLOT:
            if not self.set_slot(seat, body):
                return False
            await self.deliver(self.members(), [(SC_BROADCAST_SLOT, bytes(body))])
            if self.on_change is not None:
                await self.on_change(self)
            return True
        if identifier == 38 and body != b"\x01":
            if not self.is_master(seat):
                await self.deliver([seat], [self.info_packet()])
                return False
            previous_theme = self.session.theme_id
            self.session.update_room(body)
            if self.resolve_theme is not None and self.session.theme_id != previous_theme:
                self.session.theme_id = self.resolve_theme(seat.account, self.session.theme_id)
            await self.deliver(self.members(), [self.info_packet()])
            return True
        if identifier == 38:
            await self.deliver([seat], [self.info_packet()])
            return True
        if identifier in (CS_MEETING_ORDER, CS_MEETING_CHOICE):
            return await self.meeting(seat, identifier, body)
        if identifier == CS_REQ_MONSTERHUNT:
            # Datos del jefe solo a quien pregunta; la eleccion del dueño, a toda la sala.
            replies = self.session.monster_request(body, seat.slot, self.master)
            await self.deliver(self.seats.values() if body[:1] == b"\x02" else [seat], replies)
            return True
        if identifier == 111 and seat.ready:
            # El cliente tampoco deja cambiar de equipo estando listo (WAITROOM_READYTEAM).
            return False
        if (identifier == 186 and self.session.mode == 30 and body[2:3] == b"\x05" and self.wallet is not None
                and self.wallet.hearts_of(seat.account) < self.session.monster_card_cost(seat.slot)):
            # Segunda carta del jefe sin corazones para pagarla: no hay carta.
            self.event("monster_card_refused", room_id=self.id, account_id=seat.account)
            return True
        try:
            replies = self.session.handle(identifier, body, seat.slot)
        except (ValueError, LookupError, struct.error):
            if self.trace is not None:
                self.trace.received(seat, identifier, body, None)
            raise
        if self.trace is not None:
            if identifier == 42 and self.session.started:
                self.trace.start(self.session)
            self.trace.received(seat, identifier, body, None if replies is None else bool(replies or self.session.only_sender))
        if replies is None:
            return False
        if identifier == 84:
            self.leave_results(seat)
        # Las cartas se cobran y se guardan antes de contestar: si el jugador se cae al recibirla, ya es suya.
        paid = self.pay_cards()
        if identifier == 68 and self.session.mode in NO_BOT_MODES and self.session.bots:
            # Paso a un modo donde los bots estorban: salen de la sala, como al crearla (set_bots no los deja).
            replies = replies + self.set_bots(0, [])
            if self.session.mode in TEAM_MODES:
                # El reparto del 68 contaba con los bots: sin ellos podia quedar un equipo vacio.
                replies = replies + self.session.assign_teams()
        replies = self._apply_title_award(replies)
        if (identifier == 186 and self.session.mode == 14 and body[2:3] == b"\x04" and not replies
                and self.session.started and not self.session.mode_state.get("winner_sent")
                and (self.title_task is None or self.title_task.done())):
            self.title_task = asyncio.create_task(self._close_title_later(self.session.mode_state))
        if identifier in SCORES:
            replies = replies + self.silent_totals(seat.slot)
            self.note_activity(seat.slot)
        if identifier == 42:
            # Antes de repartir el 44: el 45 de quien cargue primero puede llegar mientras se manda.
            self.reset_start()
        if identifier == 42 and replies == [(43, b"\x02")]:
            # No se pudo empezar (sin cancion o parejas incompletas): solo lo ve quien pulso empezar.
            await self.deliver([seat], replies)
            return True
        if self.session.only_sender:
            # Respuestas que solo debe ver quien pidio (escalera: casillas, desbloqueo y resultado).
            await self.deliver([seat], self.session.only_sender)
        if identifier == 42 and self.session.started:
            self.begin()
        if identifier in TO_ALL:
            await self.deliver(self.members(), replies)
        elif identifier in SCORES:
            await self.deliver([seat], replies)
            await self.deliver(self.others(seat), replies)
            if self.session.pending and (self.pair_task is None or self.pair_task.done()):
                self.pair_task = asyncio.create_task(self._flush_pairs())
        elif identifier == 749:
            # La latencia que acaba de reportar va a toda la sala de espera: el receptor del 750 (0x00531943) queda
            # registrado al montarla (0x0054602e) y cada cliente solo pregunta al entrar, asi que sin esto nadie
            # veia cambiar la barrita de los demas.
            await self.deliver([seat, *(other for other in self.present() if other is not seat)], replies)
        elif identifier == 159:
            # El propio estado de carga va a todos; los estados de los bots solo a quien pregunta.
            await self.deliver([seat], replies)
            await self.deliver(self.others(seat), replies[:1])
        else:
            await self.deliver([seat], replies)
        if identifier == 42:
            self.finished.clear()
            self.activity.clear()
            self.cancel_finish_timer()
            self.session.genders = self.genders()
            if self.session.started and self.session.mode == 30 and self.wallet is not None:
                await self.charge_all(MONSTER_COST[self.session.monster[1]])
        for target, packets in paid:
            await self.deliver([target], packets)
        return True

    # --- bots que pone un GM o el panel ----------------------------------------------------------
    def set_bots(self, count, profiles, accuracy=None):
        """Deja la sala de espera con `count` bots (agrega o saca; los que ya estaban se quedan).
        `profiles`: las fichas de bots.json. `accuracy` (0-100): la precision de todos. Devuelve los
        paquetes para la sala. Solo en la sala de espera, en los modos donde los bots juegan y en
        puestos libres y abiertos."""
        session = self.session
        if session.started:
            raise BotsRefused("La partida ya empezó: los bots solo se ponen o se sacan en la sala de espera.")
        if count and session.mode not in BOT_MODES:
            raise BotsRefused("En este modo de juego los bots no juegan.")
        current = sorted(session.bots)
        packets = []
        if count > len(current):
            need = count - len(current)
            free = [slot for slot in range(session.CAPACITY) if slot not in self.occupied() and slot not in self.closed]
            if len(free) < need:
                raise BotsRefused(f"No hay lugar: quedan {len(free)} puestos libres en la sala.")
            taken = {profile["name"].casefold() for profile in session.bots.values()}
            available = [profile for profile in profiles if profile["name"].casefold() not in taken]
            if len(available) < need:
                raise BotsRefused(f"Hay {len(current) + len(available)} bots como mucho por sala.")
            for slot, profile in zip(free[:need], available[:need]):
                packets += session.add_bot(slot, profile)
        else:
            for slot in current[count:]:
                session.remove_bot(slot)
                packets += [(SC_BROADCAST_LEAVE_ROOM, bytes((slot, 0))),
                            (SC_BROADCAST_SLOT, bytes((slot, 0, SLOT_CLOSED if slot in self.closed else SLOT_OPEN)))]
        if accuracy is not None:
            for profile in session.bots.values():
                profile["accuracy"] = accuracy
        if session.bots and (self.bot_task is None or self.bot_task.done()):
            self.bot_task = asyncio.create_task(self._run_bots())
        return packets

    # --- expulsar y emociones de dos -----------------------------------------------------------
    async def kick(self, seat, slot, group):
        """108 del dueño en la sala de espera: el expulsado recibe 31 <02> y vuelve a la lista de salas;
        los demas, 35 y 88 como en una salida normal. No puede volver a entrar."""
        target = {0: self.seats, 1: self.watchers}.get(group, {}).get(slot)
        if not self.is_master(seat) or self.session.started or target is None or target is seat:
            self.event("room_request_rejected", room_id=self.id, identifier=CS_REQ_BAN, detail="expulsion_no_valida")
            return False
        self.banned.add(target.account)
        packets = self.leave(target.account)
        await self.deliver([target], [(SC_LEAVE_ROOM, bytes((LEAVE_KICKED,)))])
        await self.deliver(self.members(), packets)
        self.event("room_kicked", room_id=self.id, account_id=target.account)
        if self.on_change is not None:
            await self.on_change(self)
        return True

    async def dual_emotion(self, seat, identifier, body):
        if identifier == CS_DUAL_EMOTION and len(body) == 8:
            other, emotion = struct.unpack("<II", body)
            target = self.seat_of(other)
            if target is None or target is seat:
                await self.deliver([seat], [(SC_DUAL_EMOTION_RESULT, struct.pack("<BII", EMOTION_NOT_FOUND, other, emotion))])
            elif seat.group or target.group:
                await self.deliver([seat], [(SC_DUAL_EMOTION_RESULT, struct.pack("<BII", EMOTION_WATCHER, other, emotion))])
            else:
                self.emotions[other] = (seat.account, emotion)
                await self.deliver([target], [(SC_DUAL_EMOTION_ASK, struct.pack("<II", seat.account, emotion))])
            return True
        if identifier == CS_DUAL_EMOTION_ANSWER and len(body) == 9:
            asker, answer, emotion = struct.unpack("<IBI", body)
            source = self.seat_of(asker)
            # El 61 con 1 o 2 busca a B sin comprobar nulo: solo si los dos siguen y la peticion existe.
            if self.emotions.pop(seat.account, None) != (asker, emotion) or source is None:
                return False
            await self.deliver([source], [(SC_DUAL_EMOTION_RESULT, struct.pack("<BII", answer, seat.account, emotion))])
            self.emotion_used((asker, seat.account))
            return True
        if identifier == CS_MULTI_EMOTION and len(body) == 45 and body[4] == 2:
            accounts = struct.unpack_from("<I16xI", body, 5)
            if accounts[0] != seat.account or any(self.seat_of(a) is None for a in accounts):
                return False
            await self.deliver(self.members(), [(SC_MULTI_EMOTION, bytes(body))])
            self.emotion_used(accounts)
            return True
        return False

    def emotion_used(self, accounts):
        if self.on_emotion is not None:
            try:
                self.on_emotion(set(accounts))
            except Exception as error:
                self.event("room_emotion_hook_failed", room_id=self.id, detail=str(error))

    # --- espectadores -------------------------------------------------------------------------
    async def handle_watcher(self, seat, identifier, body):
        """Lo poco que hace un espectador: charlar, moverse por la sala, volver a jugar y cargar la partida."""
        if identifier == CS_TOGGLE_PLAYER_WATCHER and not body:
            return await self.toggle_watcher(seat, seat)
        if identifier == 47:
            await self.deliver(self.members(), [(48, encode_chat(body, seat.name, seat.slot, 1))])
            return True
        if identifier == 38 and body == b"\x01":
            await self.deliver([seat], [self.info_packet()])
            return True
        # Movimiento (49 -> 50), emocion (56 -> 57) y estado de carga (159 -> 160): (grupo, puesto) delante.
        replies = {49: (50, 20), 56: (57, 12), 159: (160, 1)}
        if identifier in replies and len(body) == replies[identifier][1]:
            await self.deliver(self.members(), [(replies[identifier][0], bytes((1, seat.slot)) + bytes(body))])
            return True
        if identifier == CS_DUAL_EMOTION and len(body) == 8:
            # Un espectador no hace emociones de dos (texto 541).
            await self.deliver([seat], [(SC_DUAL_EMOTION_RESULT, struct.pack("<BII", EMOTION_WATCHER, *struct.unpack("<II", body)))])
            return True
        if identifier == 80 and not body:
            # Fin de cancion de quien solo miraba: los resultados dependen de los jugadores.
            return True
        # Carga y arranque del escenario para quien observa durante una partida (mismos acuses que un jugador).
        # Y el cierre de los resultados (84), que tambien recibe: sin el 85 no volveria a la sala de espera.
        # Su propia clave y no el puesto 0: lo que va una vez por cliente (la intro de los modos 21 y 23) se lo quitaba
        # al jugador de ese puesto.
        viewer = ("espectador", seat.account)
        if identifier == 186 and self.session.mode == 21 and body in (b"\x15\x00\x01", b"\x15\x00\x04"):
            # Escalera: el que mira tambien pide las casillas al cargar (0x00896369) y el resultado (0x00897b7a).
            self.session.handle(identifier, body, slot=viewer)
            await self.deliver([seat], self.session.only_sender)
            return True
        if identifier in (45, 70, 84, 89, 201, 749):
            direct = self.session.handle(identifier, body, slot=viewer)
            if direct is not None:
                if identifier == 84:
                    self.leave_results(seat)
                await self.deliver([seat], direct)
                return True
        self.event("room_request_rejected", room_id=self.id, identifier=identifier, detail="espectador")
        return False

    def move(self, seat, slot=None):
        """Pasa a seat al otro grupo (en el puesto dado o el primero libre). Devuelve los paquetes para la sala."""
        was_master = self.is_master(seat)
        old_slot, old_group = seat.slot, seat.group
        if old_group == 0:
            slot = self.free_watcher_slot() if slot is None else slot
            del self.seats[old_slot]
            self.session.remove_human(old_slot)
            self.finished.discard(old_slot)
            self.activity.pop(old_slot, None)
            seat.slot, seat.group = slot, 1
            self.watchers[slot] = seat
        else:
            slot = self.open_slot() if slot is None else slot
            self.session.add_human(slot, seat.account, seat.name, seat.level, seat.experience)
            del self.watchers[old_slot]
            seat.slot, seat.group = slot, 0
            self.seats[slot] = seat
        if was_master:
            self.master, self.master_group = seat.slot, seat.group
        # 37: resultado, puesto y grupo viejos, puesto y grupo nuevos (0x00542ee4). Actualiza a cualquier miembro.
        packets = [(SC_TOGGLE_PLAYER_WATCHER, bytes((1, old_slot, old_group, slot, seat.group)))]
        if seat.group == 0 and self.session.teams.get(slot):
            packets.append((112, bytes((slot, self.session.teams[slot]))))
        return packets

    async def toggle_watcher(self, requester, target):
        """36 (uno mismo) o 175 sub 2 (el dueño a otro): jugador <-> espectador, solo en la sala de espera."""
        allowed = (target is not None and not self.session.started and self.id not in NO_WATCHER_ROOMS
                   and (self.free_watcher_slot() if target.group == 0 else self.open_slot()) is not None)
        if not allowed:
            # Resultado != 1: el cliente dice que no hay puesto (WAITROOM_NOSLOT) y no mueve a nadie.
            await self.deliver([requester], [(SC_TOGGLE_PLAYER_WATCHER, bytes(5))])
            return False
        if target.ready:
            # El 37 conserva la marca al mover de puesto: se quita antes.
            target.ready = False
            await self.deliver(self.present(), [self.ready_packet(target)])
        packets = self.move(target)
        self.event("room_watcher_toggled", room_id=self.id, account_id=target.account, group=target.group)
        await self.deliver(self.members(), packets)
        if self.on_change is not None:
            await self.on_change(self)
        return True

    async def charge(self, slot, beat, hearts):
        human, target = self.session.humans.get(slot), self.seats.get(slot)
        if human is None:
            return
        packet = self.wallet.charge(human["account"], beat, hearts)
        if packet is None:
            self.event("room_charge_failed", room_id=self.id, account_id=human["account"], beat=beat, hearts=hearts)
        elif target is not None:
            # Saldos absolutos: da igual si el cliente ya lo habia descontado por su cuenta.
            await self.deliver([target], [packet])

    def pay_cards(self):
        """Cobra los corazones y guarda el premio de las cartas del jefe recien elegidas. Devuelve lo que hay que
        mandar a cada uno despues de la carta: el 136 con sus saldos y, si va por correo, el aviso."""
        from servidor.juego import monster_prizes as prizes
        if self.wallet is None:
            return []
        chosen, self.session.card_prizes = self.session.card_prizes, []
        result = []
        for slot, cost, prize in chosen:
            human, target = self.session.humans[slot], self.seats.get(slot)
            account, kind, value, packets = human["account"], prize["kind"], prize["value"], []
            if cost and self.wallet.charge(account, 0, cost) is None:
                self.event("room_charge_failed", room_id=self.id, account_id=account, beat=0, hearts=cost)
            beat, hearts = value * (kind == prizes.BEAT), value * (kind == prizes.HEARTS)
            if kind == prizes.EXP:
                # El cliente la suma con el 81 (session.finish la añade ahi); la cuenta, ya.
                self.wallet.give_experience(account, value)
                human["level"], human["experience"] = self.wallet.level_of(account)
                card_exp = self.session.mode_state["card_exp"]
                card_exp[slot] = card_exp.get(slot, 0) + value
            elif kind in (prizes.GEM, prizes.ITEM):
                notice = self.wallet.give_monster_item(account, kind, value, prize["duration"])
                if notice is not None:
                    packets.append(notice)
            packets.append(self.wallet.give(account, beat, hearts))
            self.event("monster_card", room_id=self.id, account_id=account, kind=kind, value=value, hearts_paid=cost)
            if target is not None:
                result.append((target, packets))
        return result

    def fix_teams(self, teams):
        """Partida rapida de Fam: cada Fam en su equipo. Devuelve los 112 de quien ya estaba sentado."""
        self.fixed_teams = dict(teams)
        packets = []
        for slot, seat in sorted(self.seats.items()):
            team = self.fixed_teams.get(seat.account)
            if team and self.session.teams.get(slot) != team:
                self.session.teams[slot] = team
                packets.append((112, bytes((slot, team))))
        return packets

    # --- caja de la suerte ------------------------------------------------------------------------
    def start_lucky(self):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        self.lucky_task = asyncio.create_task(self._lucky_loop())

    async def _lucky_loop(self):
        while True:
            await asyncio.sleep(random.uniform(lucky_box.LUCKY_MIN_S, lucky_box.LUCKY_MAX_S))
            if self.session.started or not self.seats:
                continue
            await self.deliver(self.members(), [self.lucky.appear()])
            self.event("lucky_box_appeared", room_id=self.id, box=dict(self.lucky.box))
            await asyncio.sleep(lucky_box.LUCKY_LIFE_S)
            gone = self.lucky.vanish()
            if gone is not None:
                await self.deliver(self.members(), [gone])

    async def lucky_request(self, seat, body):
        """2004 <3> pulsar la caja (el primero gana) y 2004 <4, caja> del ganador para cobrar el premio."""
        if body == bytes((lucky_box.CLICK,)):
            packet = self.lucky.click(seat.account)
            if packet is None:
                return False
            await self.deliver(self.members(), [packet])
            return True
        if len(body) == 2 and body[0] == lucky_box.OPEN:
            opened = self.lucky.open(seat.account, body[1])
            if opened is None:
                return False
            (beat, hearts, experience, item), mine, gone = opened
            packets = [mine]
            if self.wallet is not None:
                if experience:
                    packets.insert(0, self.wallet.give_experience(seat.account, experience))
                    human = self.session.humans.get(seat.slot) if seat.group == 0 else None
                    if human is not None:
                        # La siguiente partida parte de la experiencia nueva, como tras una cancion.
                        human["level"], human["experience"] = self.wallet.level_of(seat.account)
                if beat or hearts:
                    packets.insert(0, self.wallet.give(seat.account, beat, hearts))
                if item is not None and hasattr(self.wallet, "give_lucky_item"):
                    mail_packet = self.wallet.give_lucky_item(seat.account, *item)
                    if mail_packet is not None:
                        packets.insert(0, mail_packet)
            self.event("lucky_box_opened", room_id=self.id, account_id=seat.account, beat=beat, hearts=hearts, experience=experience, item=item)
            await self.deliver([seat], packets)
            await self.deliver(self.members(), [gone])
            return True
        return False

    async def charge_all(self, beat):
        for slot in sorted(self.session.humans):
            await self.charge(slot, beat, 0)

    async def _flush_pairs(self):
        while self.session.pending:
            # Hasta que venza la jugada mas antigua: con un ritmo fijo, una podia esperar casi el doble.
            due = min(pending["since"] + pending.get("wait", PAIR_FLUSH_S) for pending in self.session.pending.values())
            await asyncio.sleep(max(0.01, due - time.monotonic()))
            # Margen para la resolucion del reloj de Windows (unos 15 ms).
            packets = self.session.flush_stale(PAIR_FLUSH_S * 0.9)
            if packets:
                await self.deliver(self.members(), packets)

    def genders(self):
        """{puesto: 0 chico / 1 chica} segun la ropa con la que se creo el personaje."""
        result = {}
        for slot, seat in self.seats.items():
            try:
                result[slot] = int(character_gender(seat.appearance) == "Female")
            except (OSError, ValueError, KeyError):
                result[slot] = 0
        return result

    async def meeting(self, seat, identifier, body):
        session = self.session
        if session.mode != 5 or not session.started:
            return False
        genders = self.genders()
        if identifier == CS_MEETING_ORDER and not body:
            # 162 (0x0089cdb8): n | (puesto, orden dentro de su genero 0..3).
            records = []
            for gender in (0, 1):
                records += [(slot, index) for index, slot in enumerate(sorted(s for s, g in genders.items() if g == gender))]
            await self.deliver(self.members(), [(SC_MEETING_ORDER, bytes((len(records),)) + b"".join(bytes(r) for r in sorted(records)))])
            return True
        if identifier == CS_MEETING_CHOICE and len(body) == 1:
            choice = body[0]
            if choice != 0xFF and (choice not in genders or genders[choice] == genders[seat.slot]):
                return False
            state = session.mode_state
            state["choices"][seat.slot] = choice
            if state["sent"] or not set(self.seats) <= set(state["choices"]):
                return True
            # Todos eligieron: 166 (0x0089e3c7) con las parejas mutuas y los demas solos (regla propia).
            state["sent"] = True
            chosen, pairs = set(), []
            for a in sorted(self.seats):
                b = state["choices"].get(a)
                if a in chosen or b in chosen or b not in self.seats or state["choices"].get(b) != a:
                    continue
                chosen.update((a, b))
                pairs.append((a, b))
            pairs += [(s, 0xFF) for s in sorted(self.seats) if s not in chosen]
            await self.deliver(self.members(), [(SC_MEETING_PAIRS, bytes((len(pairs),)) + b"".join(bytes(p) for p in pairs))])
            return True
        return False

    # --- arranque comun de la cancion --------------------------------------------------------------
    async def sync_start(self, seat, latency):
        """45 de quien termino de cargar: el 46 sale para todos a la vez cuando ya estan todos los jugadores."""
        if self.song_live:
            # Llego despues del arranque: con su propia latencia el cliente empieza en el acto.
            await self.deliver([seat], [(SC_LATENCY, struct.pack("<I", latency))])
            return
        self.start_waiting[seat.account] = latency
        if self.start_ready():
            await self.release_start()
        elif self.start_task is None or self.start_task.done():
            self.start_task = asyncio.create_task(self._start_later())

    def start_ready(self):
        # Los espectadores esperan a los jugadores, pero nadie espera a un espectador.
        return (self.session.started and not self.song_live and bool(self.seats)
                and all(seat.account in self.start_waiting for seat in self.seats.values()))

    async def release_start(self):
        if self.song_live or not self.start_waiting or not self.session.started:
            return
        self.song_live = True
        self.cancel_start_timer()
        waiting, self.start_waiting = self.start_waiting, {}
        lead = min(max(waiting.values()), MAX_START_LATENCY_MS)
        self.session.song_started(lead / 1000)
        missing = [seat.account for seat in self.seats.values() if seat.account not in waiting]
        await self.deliver([seat for seat in self.members() if seat.account in waiting], [(SC_LATENCY, struct.pack("<I", lead))])
        self.event("room_song_started", room_id=self.id, lead_ms=lead, latencies_ms=waiting, missing=missing)

    async def _start_later(self):
        await asyncio.sleep(START_WAIT_S)
        await self.release_start()

    def cancel_start_timer(self):
        if self.start_task is not None and self.start_task is not asyncio.current_task():
            self.start_task.cancel()
        self.start_task = None

    def reset_start(self):
        self.song_live = False
        self.start_waiting = {}
        self.cancel_start_timer()

    def silent_totals(self, slot):
        """El total de quien dejo de mandar notas mientras `slot` seguia. Se mide hasta la nota anterior de `slot`: una
        pausa de la cancion no cuenta. Quien sale de la sala no hace falta: su 35 ya lo descuenta (0x008a44db)."""
        if self.session.mode not in NONSTOP_FACTOR or slot not in self.activity:
            return []
        first = min(self.activity.values())   # de quien no llego a mandar ninguna
        return [self.session.nonstop_total(other) for other in sorted(self.seats)
                if other != slot and self.activity[slot] - self.activity.get(other, first) > SILENT_S]

    def note_activity(self, slot):
        self.activity[slot] = asyncio.get_running_loop().time()

    async def finish_request(self, seat):
        """Resultados cuando todos terminaron, o tras FINISH_GRACE_S para no esperar a nadie colgado."""
        if self.session.final_result is not None:
            # Un 80 repetido no vuelve a traer el 81: el cliente suma su Exp y su Beat cada vez que lo recibe (0x008607bb).
            if seat.account not in self.result_sent:
                self.result_sent.add(seat.account)
                await self.deliver([seat], [(81, self.session.result_for(seat.account))])
            return
        if not self.session.started:
            return
        self.finished.add(seat.slot)
        if set(self.seats) <= self.finished:
            await self.publish_results()
        elif self.finish_task is None or self.finish_task.done():
            self.finish_task = asyncio.create_task(self._finish_later())

    async def publish_results(self):
        if not self.session.started:
            return   # ya publicados: volver a hacerlo pagaria los premios otra vez
        result = self.session.finish()
        if self.on_song_end is not None:
            try:
                self.on_song_end(self)
            except Exception as error:
                self.event("room_song_end_hook_failed", room_id=self.id, detail=str(error))
        self.result_sent = {seat.account for seat in self.members()}
        self.finished.clear()
        self.cancel_finish_timer()
        self.reset_start()
        self.event("room_results", room_id=self.id, players=len(self.seats), song=self.session.song_id)
        extras = self._apply_title_award(self.session.result_extras)
        # Cada jugador con su 81: la cabecera lleva los % de sus accesorios (RoomSession.result_for).
        for seat in self.members():
            await self.deliver([seat], extras + [(81, self.session.result_for(seat.account))])
        if self.trace is not None:
            self.trace.finish(self, "resultados")
        if self.on_change is not None:
            await self.on_change(self)
        if self.on_results is not None:
            try:
                await self.on_results(self)
            except Exception as error:
                self.event("room_results_hook_failed", room_id=self.id, detail=str(error))

    async def _close_title_later(self, state):
        """Cierra la votacion del titulo si alguien no la termina (se colgo o tarda)."""
        await asyncio.sleep(TITLE_VOTE_GRACE_S)
        if self.session.mode_state is state and self.session.mode == 14 and not state.get("winner_sent"):
            await self.deliver(self.members(), self._apply_title_award(self.session.title_close()))

    def cancel_finish_timer(self):
        if self.finish_task is not None and self.finish_task is not asyncio.current_task():
            self.finish_task.cancel()
        self.finish_task = None

    async def _finish_later(self):
        # Se espera FINISH_GRACE_S desde el primer fin de cancion y desde el ultimo juicio de cada
        # jugador que aun no termino: quien sigue tocando notas no se queda sin terminar.
        loop = asyncio.get_running_loop()
        since = loop.time()
        while True:
            pending = set(self.seats) - self.finished
            last = max([since, *(self.activity.get(slot, since) for slot in pending)])
            remaining = last + FINISH_GRACE_S - loop.time()
            if remaining <= 0:
                break
            await asyncio.sleep(remaining)
        if self.session.final_result is None and self.session.started:
            await self.publish_results()

    async def _run_bots(self):
        try:
            while True:
                await asyncio.sleep(BOT_TICK_S)
                if self.session.started:
                    packets = self.session.tick_bots()
                    if packets:
                        await self.deliver(self.members(), packets)
        except asyncio.CancelledError:
            pass
        except Exception as error:
            self.event("bots_error", room_id=self.id, detail=str(error))


class RoomRegistry:
    on_results = None
    on_song_end = None
    on_emotion = None
    on_title_award = None
    on_voice_change = None
    resolve_theme = None
    wallet = None
    diagnostics = False   # LR_DIAGNOSTICO: resumen de cada partida en el registro

    def __init__(self, event=None):
        self.rooms = {}
        self.event = event or (lambda *args, **kwargs: None)
        # Jugadores del lobby que reciben la lista de salas (cuenta -> funcion de envio).
        self.listeners = {}
        self.entries = {}

    def create(self, session, owner, room_id=None):
        # El identificador mas bajo libre: en modo local la sala siempre es la 1, como antes.
        if room_id is None:
            room_id = next((n for n in range(1, MAX_ROOMS + 1) if n not in self.rooms and n not in CLUB_ROOMS), None)
        if room_id is None:
            raise ValueError("No hay salas libres en el servidor")
        room = Room(room_id, session, owner, self.event)
        room.on_results = self.on_results
        room.on_song_end = self.on_song_end
        room.on_emotion = self.on_emotion
        room.on_change = self.refresh
        room.on_title_award = self.on_title_award
        room.resolve_theme = self.resolve_theme
        room.wallet = self.wallet
        room.trace = MatchTrace(self.event) if self.diagnostics else None
        session.bonuses = getattr(self.wallet, "bonuses", None)
        room.start_lucky()
        self.rooms[room_id] = room
        return room

    # --- lista del lobby --------------------------------------------------------------------------
    async def listen(self, account, send):
        """CS_ROOMLIST_LISTEN: 95 vacia la lista del cliente y cada 96 añade una sala."""
        self.listeners[account] = send
        packets = [(SC_ROOMLIST_RENEW, b"")]
        packets += [(SC_ROOMLIST_INFO, room.list_entry()) for room in sorted(self.rooms.values(), key=lambda r: r.id)]
        await self._push({account: send}, packets)

    def stop(self, account, send=None):
        if account in self.listeners and (send is None or self.listeners[account] is send):
            del self.listeners[account]

    async def refresh(self, room):
        """Envia a quien mira la lista el cambio de una sala (96) o su cierre (97)."""
        if self.on_voice_change is not None:
            self.on_voice_change(room.id)
        if self.rooms.get(room.id) is room:
            entry = room.list_entry()
            if self.entries.get(room.id) == entry:
                return
            self.entries[room.id] = entry
            packet = (SC_ROOMLIST_INFO, entry)
        elif self.entries.pop(room.id, None) is not None:
            packet = (SC_ROOMLIST_DELETE, struct.pack("<I", room.id))
        else:
            return
        await self._push(dict(self.listeners), [packet])

    async def _push(self, targets, packets):
        for account, send in targets.items():
            try:
                await write_packets(send, packets, SEND_TIMEOUT_S)
            except (ConnectionError, RuntimeError, OSError, asyncio.TimeoutError) as error:
                self.stop(account, send)
                self.event("roomlist_delivery_failed", account_id=account, detail=type(error).__name__)

    def get(self, room_id):
        return self.rooms.get(room_id)

    def room_of(self, account):
        return next((room for room in self.rooms.values() if room.seat_of(account) is not None), None)

    def leave(self, room, account):
        packets = room.leave(account)
        if not room.members() and not room.permanent:
            self.rooms.pop(room.id, None)
        if self.on_voice_change is not None:
            self.on_voice_change(room.id)
        return packets

    def listing(self):
        return [room.summary() for room in sorted(self.rooms.values(), key=lambda r: r.id)]
