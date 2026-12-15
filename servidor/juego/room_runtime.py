"""Estado de sala local recuperado de los receptores del cliente original.

Ver evidence/room-reconstruction-functions.json y room-reconstruction-findings.md.
Incluye puntuacion, chat y enlace con el historial local de resultados.
"""
import json
import secrets
import random
import time
import struct
import uuid
from pathlib import Path

GAMEINFO = struct.Struct("<BBI6BHHBBI")
# Modos con los botones de dos equipos (rojo 1 y azul 2, tabla 0x00d5d084): batalla en equipos (2),
# trampas en equipo (7), supervivencia (8), batalla de puntaje (12), baile 1:1 (16), escalera (21),
# Batalla Fam (22) y Equipo Pang Pang (25).
TEAM_MODES = (2, 7, 8, 12, 16, 21, 22, 25)
LADDER_TEAM_MAX = 4      # escalera del destino: como mucho 4 por equipo (0x0054023a)
# Modos cuyo 186 lleva el Beat ganado por el cliente (se suma al Beat del 81, con los topes de abajo).
BONUS_BEAT_MODES = (13, 15, 21, 25)
# Reglas propias de la segunda tanda (el servidor original las decidia y el cliente no las trae):
NPC_JUDGES, NPC_WEIGHTS = (4, 3, 2, 1, 0), (40, 30, 18, 8, 4)   # Torneo (27): juicios del rival y su probabilidad
TOURNAMENT_MULT = {4: 1.0, 3: 0.75, 2: 0.5, 1: 0.25, 0: 0.0}      # factor por juicio para empatar en WOW vs WOW
BALANCE_STEP = 2         # la barra se mueve 2 por cada punto de juicio de diferencia (sin KO: entre 1 y 100)
TOURNAMENT_WAIT_S = 1.0  # Torneo (27): espera a los que faltan por contestar una nota antes de que juegue el rival
STARS_START = 100        # Capturar WOW (23): cada jugador (humano o bot) empieza con 100 estrellas
# Estrellas que el WOW le quita a cada rival sin WOW: 1, o 2 si quien lo saca esta en locura (Fever). La locura es el
# ultimo byte del 186 (etapa+0x115: 1 en "mi Fever activado", 0x008d4b32; 0 al acabar, 0x00911e6a). El 2 lo pidio el
# equipo y encaja con el cliente: en locura solo hay estrellas rojas pares, BONE_RSTAR_2..14 = 2 por cada uno de los
# 7 rivales posibles, y fuera de ella amarillas BONE_YSTAR_1..7.
WOW_STEAL, WOW_STEAL_FEVER = 1, 2
WOW_SAME_NOTE_S = 0.4    # dos juicios a menos de esto son de la misma nota (regla propia; un compas a 200 BPM dura 1,2 s)
TITLE_COUNT = 189        # Titulo arriba (14): ids de titletable
BOMB_PASS_S = 8.0        # Revientate bomba (4): sin nota del portador en este tiempo la bomba pasa
BOMB_RESPAWN_S = 2.0     # tras explotar, la bomba vuelve a salir pasado este tiempo
BOMB_PENALTY = 0.2       # la explosion quita el 20 % de la puntuacion
SURVIVAL_MISSES = 10     # Sobrevivencia (8): Miss seguidos para quedar eliminado
# Ultimo byte de cada registro del 180 (8, 0x008b83a7) y del 187 sub 3 (22, 0x008d2fd5): con 1 el cliente escribe
# "생존" (sigue vivo) y dibuja el juicio; con 2, "탈락" (eliminado), lo tumba y dibuja el juicio de esa nota. Con
# cualquier otro valor NO dibuja el juicio de nadie, ni el propio.
SURVIVAL_ALIVE, SURVIVAL_OUT = 1, 2
# Tercera tanda (reglas propias):
DUEL_NOTES = 4           # Batalla de puntaje (12): frases/compases de los duelistas por cruce (~5-6 s)
BPP_BEAT_WOWS = 3        # Mucho Beat (13): WOW seguidos para activar Hora Beat; cualquier otro juicio la corta
# Mucho Beat (13): Beat por cada WOW en Hora Beat, al azar entre estos dos (ambos incluidos), con el generador de la
# sala. Lo pidio el equipo (antes el Beat lo decia el cliente con su formula, unos pocos por nota). Se cambian
# con beat_reward_min / beat_reward_max de server.json o LR_BEAT_MIN / LR_BEAT_MAX.
BEAT_REWARD_MIN = 10
BEAT_REWARD_MAX = 29
FIGHT_NOTES = 30         # Baile 1:1 (16): notas del luchador que dura cada pelea
# Rodolfo (20), PARAM\EventModeRoundCount.slk: TOTAL_ROUND = 4 y ROUNDRATE_1..4. La barra de cada ronda se
# llena con los WOW de todos; su objetivo es max(1, (compases - 2) * ROUNDRATE * jugadores / 100) (0x0086d697).
# Sin parar (17) y Sin parar de locura (18), CGameController_Classic: los puntos de cada nota pasan por la
# regla del modo (0x0086d9ec). La del 17 (5) es puntos * (ronda + 1) (0x009030b7): el 186 ya llega con x1/x2/x3.
# La del 18 (6) los deja igual (0x009030b0) aunque el 18 dibuja siempre "x3" (0x008a75fa), y su contador propio
# solo cambia con el total del 187 (0x008a8664): el x3 lo pone el servidor (inferido).
NONSTOP_FACTOR = {17: 1, 18: 3}
ROUND_TOTAL = 4
ROUND_RATES = (30, 30, 40, 40)
MONSTER_HP = 250000      # Monstruo (30): vida por jugador y nivel (ninguna tabla del cliente la trae)
MONSTER_IDS = range(1, 5)        # MonsterInfo.slk: 4 jefes
MONSTER_LEVELS = range(1, 4)
MONSTER_CARD_BEAT = (50, 100, 200, 300)   # Beat de cada carta de premio
MONSTER_COST = {1: 100, 2: 500, 3: 1000}  # MonsterInfo.slk Cost_Easy/Normal/Hard (Beat por jugador)
MONSTER_HEARTS = 5                        # MonsterInfo.slk Cost_Heart: segunda carta sin ser el 1.º
# Ataques del jefe (regla propia): cada cuantas notas de la sala ataca segun su vida (>= 70 %,
# 30-70 %, < 30 %). El tipo es el del jefe (1 bomba, 2 notas, 3 caos, 4 oso polar).
MONSTER_ATTACK_EVERY = (40, 25, 15)
LADDER_BOXES = (10, 30, 50, 100)          # Escalera (21): Beat de las cajas de premio
LADDER_RUNG_BEATS = (5, 10, 15, 20)       # Escalera (21): Beat extra al colocar un peldano con el lapiz (regla propia)
LADDER_RUNGS = 72                          # 24 filas de 3 (constructor 0x0089baca)
FAM_ROUNDS = 3           # Batalla Fam: 3 rondas, gana quien llega a 2 victorias
# Modos con parejas (Fiesta de parejas = 3; el cliente muestra los cuatro botones de color en 3, 9, 15
# y 19, tabla 0x00d5d0a8). Cada pareja es un "equipo" 1..4 del byte +0xc del jugador (112 [slot][equipo])
# y el dueño solo puede empezar si cada pareja tiene exactamente dos jugadores (0x0053fe0f).
PAIR_MODES = (3, 9, 15, 19)
# Solo Fiesta de parejas (3) y Escenario amistoso (9) juegan con el 147 -> 148: son las unicas fabricas
# que registran el 148 (0x0085d80f y 0x0085da8c); 15 y 19 usan el 186.
COUPLE_JUDGE_MODES = (3, 9)
# Modos donde los bots juegan (tick_bots): en los demas se quedan quietos en la sala.
BOT_MODES = (1, 2, 6, 7, 8, 12, 13, 14, 20, 21, 23, 27, 28, 29, 30)
# Modos donde un bot sentado estorba y por eso sale de la sala: en los de parejas quedaria sin pareja; en el Baile 1:1
# (16) el cliente lo pone a pelear cuando le toca y, como no contesta, la pelea no avanza; en Revientate bomba (4) el
# cliente espera la nota de cada puesto para cerrar la ronda (0x0087dfa5).
NO_BOT_MODES = (*PAIR_MODES, 4, 16)
PAIR_TEAMS = (1, 2, 3, 4)
# Medidor de corazon de cada pareja (0..100): puntos por juicio del 147. El cliente no trae la tabla
# (la calculaba el servidor original): propuesta, ajustable. Al llegar a 100 la pareja gana un corazon.
GAUGE_POINTS = {4: 3, 3: 2, 2: 1}
# Parejas al ataque (15) y Salta salta (19) envian 186 y esperan un 187 con la pareja junta: el
# combo de WOW de pareja (15) y el salto sincronizado (19) solo salen si los dos van en el mismo 187.
# Si la jugada del compañero no llega en este tiempo se envia la que haya.
PAIR_FLUSH_S = 0.3
# Estado de la pareja en el 15 (0 normal, 1 tiempo de Beat, 2 tiempo de Beat especial). Lo decidia el
# servidor original y el cliente no trae la regla: propuesta, ajustable.
BEAT_TIME_WOWS = 7          # WOW de la pareja para entrar en tiempo de Beat (el medidor del cliente se llena con 7)
BEAT_TIME_NOTES = 16        # notas que dura
SPECIAL_PAIR_WOWS = 3       # WOW de los dos en la misma nota, seguidos, para el especial
BEAT_PER_PACKET_MAX = 20    # Beat que el cliente dice haber ganado en una nota (lo calcula el)
BONUS_BEAT_MAX = 500        # Beat extra por canción como mucho
# Salta salta: puntos por salto con exito (propuesta) y saltos seguidos para la fiebre (doble).
JUMP_POINTS = 100
JUMP_FEVER = 6


def encode_chat(body, character_name, slot=0, group=0):
    # 0x0040d222: tipo, grupo, slot, nombre fijo de 20 bytes, largo y texto. El slot elige sobre que
    # personaje sale el bocadillo: con 0 todo lo decia el dueño de la sala.
    if len(body) < 2 or body[0] not in (0, 1) or not 1 <= body[1] <= 120 or len(body) != body[1] + 2:
        raise ValueError("Chat invalido: tipo, longitud o texto fuera de rango")
    name = character_name.split(b"\0", 1)[0][:19].ljust(20, b"\0")
    return bytes((body[0], group, slot)) + name + body[1:]


class RoomSession:
    def __init__(self, catalog, mode=1, songs_path=None, character_name=b"Jugador", level=1, results=None, experience=1, room_name=b"Sala local", password=bytes(8), theme_id=0, bot_count=0, bot_profiles=None, account=1, beat_reward=None):
        self.account = account
        low, high = beat_reward or (BEAT_REWARD_MIN, BEAT_REWARD_MAX)
        if not 0 <= low <= high:
            raise ValueError("Beat por evento: el minimo no puede ser mayor que el maximo")
        self.beat_reward = (low, high)
        from servidor.comun.rutas import tabla
        path = songs_path or tabla("songs.json")
        songs = json.loads(path.read_text(encoding="utf-8"))
        from servidor.juego.bots import validate_settings
        # En los modos de parejas no juegan bots (set_bots tampoco los deja): quedarian en el equipo 0, que el
        # cliente cuenta al comprobar las parejas del Escenario amistoso (0x005401b2) y la sala no empezaria.
        if mode in NO_BOT_MODES:
            bot_count = 0
        settings = validate_settings({"count": bot_count, **({"profiles": bot_profiles} if bot_profiles is not None else {})})
        self.bot_count = settings["count"]
        self.bots = {slot: profile for slot, profile in enumerate(settings["profiles"][:self.bot_count], 1)}
        self.teams = dict.fromkeys(range(self.bot_count + 1), 0)
        self.rng = random.Random(secrets.randbits(64))
        self.bot_clock = None
        self.bot_step = 0
        self.bot_combos = dict.fromkeys(self.bots, 0)
        self.bot_wows = dict.fromkeys(self.bots, 0)
        self.bot_scores = {slot: 0 for slot in range(1, self.bot_count + 1)}
        self.songs = {int(song["ID"]): song for song in songs
                      if catalog and f"0:{song['ID']}" in catalog.entries}
        self.song_id = 2124 if 2124 in self.songs else next(iter(self.songs), None)
        self.seed = secrets.randbelow(0x7ffffffe) + 1
        self.started = False
        from servidor.comun.protocol import normalize_room_password
        self.room_mode = mode
        self.room_name = room_name.split(b"\0", 1)[0][:19]
        self.password = normalize_room_password(password)
        self.theme_id = theme_id
        self.mode = mode
        self.request = None
        self.character_name = character_name
        self.level = level
        self.experience = experience
        self.results = results
        # Jugadores humanos por slot. El creador ocupa el 0; los bots, 1..bot_count; quien se une
        # en multijugador recibe el primer slot libre.
        self.humans = {0: {"account": account, "name": character_name, "level": level, "experience": experience}}
        self.scores = {0: 0}
        self.human_combos = {0: 0}
        self.judgement_counts = {0: 0}
        if mode in PAIR_MODES:
            self.teams[0] = 1
        # Estado de cada pareja durante la partida: {equipo: {"gauge": 0..100, "hearts": n, ...}}.
        self.pair_state = {}
        # Jugadas de los modos 15/19 a la espera del compañero: {equipo: {"key", "records", "since"}}.
        self.pending = {}
        self.pair_beat = {}
        self.round_state = {}
        # Estado propio de cada modo durante la partida (estrellas, bomba, rival, votos...).
        self.mode_state = {}
        # Jefe elegido por el dueño para Derrota al monstruo (2024/2025): (id, nivel).
        self.monster = (1, 1)
        # Paquetes de la ultima peticion que solo debe recibir quien la hizo (los reparte rooms.py).
        self.only_sender = []
        # Corazones que cobrar (puesto, cantidad): los cobra rooms.py con el monedero del servidor.
        self.heart_charges = []
        # Beat que abonar ya (puesto, cantidad): las cartas del jefe (30). Lo abona rooms.py con un 136.
        self.beat_grants = []
        # Paquetes que van antes del 81 (por ejemplo el ganador del titulo).
        self.result_extras = []
        self.match_id = None
        self.final_result = None
        self.started_at = None
        self.played_s = 0.0
        self.rewards = {}
        # Exp de la cancion sin bonos y Exp de pareja del superpoder, por puesto (las usa couple_results).
        self.base_exp = {}
        self.couple_power = {}
        # Dobladores y superpoderes (servidor/juego/bonuses.py); None = sin bonos por objeto.
        self.bonuses = None
        # SN del superpoder encendido en la sala (0 = ninguno) y si ya se gasto en la ultima cancion.
        self.power_sn = 0
        self.power_spent = False
        # Bono del horario (bonus_schedule.py) con que empezo la cancion: cuenta la hora de inicio.
        self.song_event = None
        if self.song_id is not None:
            # 18 bytes del emisor 0x00531e78; selector 0 = cancion concreta.
            self.request = struct.pack("<BBI6BHHBB", mode, 1, self.song_id,
                                       1, 1, 1, 0, 0, 0, 70, 310, 0, 0)

    # 8 plazas, como las listas del cliente (arrays de 8 por puesto; 4 parejas en los modos de pareja).
    CAPACITY = 8

    @property
    def score(self):
        return self.scores.get(0, 0)

    @property
    def judgements(self):
        return self.judgement_counts.get(0, 0)

    def occupied(self):
        return set(self.humans) | set(self.bots)

    def free_slot(self):
        return next((slot for slot in range(self.CAPACITY) if slot not in self.occupied()), None)

    def add_human(self, slot, account, name, level, experience):
        if slot in self.occupied() or not 0 <= slot < self.CAPACITY:
            raise ValueError("Slot ocupado o fuera de la sala")
        if self.started:
            raise ValueError("La partida ya empezó")
        self.humans[slot] = {"account": account, "name": name, "level": level, "experience": experience}
        self.scores[slot] = 0
        self.human_combos[slot] = 0
        self.judgement_counts[slot] = 0
        # En los modos por equipos quien entra va al equipo con menos gente.
        members = [team for team in self.teams.values() if team]
        if self.mode in PAIR_MODES:
            self.teams[slot] = self.free_pair(slot)
        else:
            self.teams[slot] = (1 if members.count(1) <= members.count(2) else 2) if self.mode in TEAM_MODES else 0

    def pair_members(self, team, exclude=None):
        return [s for s in self.humans if s != exclude and self.teams.get(s) == team]

    def free_pair(self, slot):
        """Primero completa una pareja a medias; si no hay, la primera vacia (0 si estan todas)."""
        sizes = {team: len(self.pair_members(team, slot)) for team in PAIR_TEAMS}
        return next((t for t in PAIR_TEAMS if sizes[t] == 1), next((t for t in PAIR_TEAMS if sizes[t] == 0), 0))

    def assign_pairs(self):
        """Al pasar a un modo con parejas: de dos en dos por orden de puesto. Los bots quedan fuera (0)."""
        for index, slot in enumerate(sorted(self.humans)):
            self.teams[slot] = PAIR_TEAMS[index // 2] if index // 2 < len(PAIR_TEAMS) else 0
        for slot in self.bots:
            self.teams[slot] = 0
        return [(112, bytes((slot, self.teams[slot]))) for slot in sorted(self.humans)]

    def pairs_ready(self):
        teams = [self.teams.get(slot, 0) for slot in self.humans]
        if self.mode == 19:
            # Salta salta se puede jugar solo y con equipos de uno; el juego comprueba que una pareja
            # sea chico y chica antes de enviar el 42 (JUMPJUMP_START_ERRMSG, 0x005402c2).
            return bool(teams) and 0 not in teams and all(teams.count(team) <= 2 for team in teams)
        return len(teams) >= 2 and 0 not in teams and all(teams.count(team) == 2 for team in set(teams))

    def remove_human(self, slot):
        if self.started and self.mode == 27 and slot in self.humans:
            # Torneo: el equipo son todos los jugadores; lo que sumo quien se va sigue contando contra el rival.
            self.mode_state["left"] += self.scores.get(slot, 0)
        self.humans.pop(slot, None)
        self.scores.pop(slot, None)
        self.human_combos.pop(slot, None)
        self.judgement_counts.pop(slot, None)
        self.teams.pop(slot, None)

    def slot_score(self, slot):
        return self.scores[slot] if slot in self.humans else self.bot_scores.get(slot, 0)

    def info(self):
        if self.request is None:
            return None
        # El receptor 0x0054438b lee 18 bytes de configuracion y un uint32 adicional.
        # La cola corresponde a una opcion de sala no implementada; 0 toma su rama normal.
        return self.request + struct.pack("<I", 0)

    def change(self, body):
        if len(body) != 18:
            raise ValueError("CS_SEND_GAMEINFO debe contener 18 bytes")
        if self.request is None:
            raise ValueError("No hay canciones jugables con cabecera recuperada")
        if self.started:
            raise ValueError("No se puede cambiar la canción durante la partida")
        requested_song = struct.unpack_from("<I", body, 2)[0]
        data = bytearray(body)
        # 0/1 son selectores de la interfaz, no claves validas de MusicTable.
        if requested_song in (0, 1, 0xffffffff):
            requested_song = secrets.choice(tuple(self.songs))
        if requested_song not in self.songs:
            raise ValueError(f"Cancion no disponible en el catalogo local: {requested_song}")
        struct.pack_into("<I", data, 2, requested_song)
        self.request = bytes(data)
        self.song_id = requested_song
        self.mode = body[0]
        return self.info()

    def start(self):
        if self.song_id is None:
            return [(43, b"\x02")]
        if self.started:
            raise ValueError("La partida ya empezó")
        if self.mode in PAIR_MODES and not self.pairs_ready():
            # El cliente ya lo comprueba antes de enviar el 42 (WAITROOM_COUPLE_NOT_READY).
            return [(43, b"\x02")]
        sides, chosen = [], dict(self.teams)
        if self.mode in TEAM_MODES:
            for s in sorted(self.occupied()):
                if self.teams.get(s, 0) not in (1, 2):
                    occupied = self.occupied()
                    t1 = sum(1 for k in occupied if self.teams.get(k) == 1)
                    t2 = sum(1 for k in occupied if self.teams.get(k) == 2)
                    self.teams[s] = 1 if t1 <= t2 else 2
                    # Los clientes forman los equipos con su propio dato (+0xc, 0x008bfb61): sin este 112 seguiria
                    # en el equipo 0 y sus puntos no se verian en ningun marcador.
                    sides.append((112, bytes((s, self.teams[s]))))
        if self.mode in (12, 16) and not all(self.team_lists()):
            # Duelos rojo contra azul: hace falta al menos uno en cada equipo (un equipo vacio deja al
            # luchador en 0xFF en el cliente). No se empieza: los equipos quedan como los ve la sala.
            self.teams = chosen
            return [(43, b"\x02")]
        self.pair_state = ({team: {"gauge": 0, "hearts": 0, "state": 0, "wows": 0, "left": 0, "together": 0, "streak": 0}
                            for team in set(self.teams[s] for s in self.humans)} if self.mode in PAIR_MODES else {})
        self.pending = {}
        self.pair_beat = {}
        # Estado de los modos con rondas o con un final propio (20 y 22).
        self.round_state = {"ready": set(), "done": set(), "points": {1: 0, 2: 0}, "wins": {1: 0, 2: 0},
                            "round": 0, "finale": False}
        self.mode_state = self.new_mode_state()
        self.result_extras = []
        extra = []
        if self.mode == 30:
            # Vida del jefe: solo la escribe el 2025 sub 3 (0x0053c3c4); sin el queda sin iniciar.
            extra = [(2025, struct.pack("<BII", 3, self.mode_state["hp"], 0))]
        self.seed = secrets.randbelow(0x7ffffffe) + 1
        self.bot_scores = dict.fromkeys(self.bot_scores, 0)
        self.bot_clock = None
        self.bot_step = 0
        self.bot_combos = dict.fromkeys(self.bots, 0)
        self.bot_wows = dict.fromkeys(self.bots, 0)
        self.started = True
        self.scores = dict.fromkeys(self.humans, 0)
        self.human_combos = dict.fromkeys(self.humans, 0)
        self.judgement_counts = dict.fromkeys(self.humans, 0)
        self.match_id = uuid.uuid4().hex
        self.final_result = None
        self.power_spent = False
        self.song_event = self.bonuses.event() if self.bonuses is not None else None
        self.started_at = time.monotonic()
        # 0x00538116 confirma; 0x0053e3ed comienza la carga con la cancion sincronizada.
        return [*sides, (43, b"\x01"), *extra, (44, b"")]

    def abandon(self):
        """Partida que nadie termino: vuelve a la sala de espera sin guardar resultados."""
        self.started = False
        self.pending = {}
        self.started_at = None

    def add_score(self, slot, delta, judged=True):
        self.scores[slot] = min(0xffffffff, self.scores[slot] + delta)
        self.judgement_counts[slot] += int(judged)
        return self.scores[slot]

    def judgement(self, body, bonus=False, slot=0):
        expected = 5 if bonus else 18
        if len(body) != expected or not self.started:
            raise ValueError("Puntuacion fuera de una partida o con longitud invalida")
        # 0x00802606 asigna el total recibido; el cliente envia incrementos. El primer byte es el
        # slot del jugador, como en los juicios de los bots.
        total = self.add_score(slot, struct.unpack_from("<I", body)[0], not bonus)
        return bytes((slot,)) + struct.pack("<I", total) + body[4:]

    def finish(self):
        if self.final_result is not None:
            return self.final_result
        if not self.started:
            raise ValueError("No hay partida iniciada para terminar")
        # Receptor 0x00860284: cabecera 27 bytes y un registro de jugador de 78 bytes: slot en 0,
        # puntuacion en 1, Exp ganada (int16) en 5 y Beat ganado (int16) en 7. El byte 69 es una pieza
        # de puzzle y el uint32 en 70 puntos de gremio: a cero, o el cliente muestra premios falsos.
        from servidor.juego.bonus_schedule import result_fields
        from servidor.juego.rewards import FIELD_MAX, MIN_REWARD_S, song_rewards
        self.played_s = time.monotonic() - self.started_at if self.started_at is not None else 0.0
        header = bytearray(27)
        header[26] = len(self.humans) + self.bot_count
        everyone = [self.scores[slot] for slot in self.humans] + list(self.bot_scores.values())
        self.rewards = {}
        base = {}
        if self.played_s >= MIN_REWARD_S:
            base = {slot: song_rewards(self.scores[slot], 1 + sum(score > self.scores[slot] for score in everyone), len(self.humans))
                    for slot in self.humans}
        self.base_exp = {slot: exp for slot, (exp, _) in base.items()}
        power = self.song_power(header)
        event_flags = result_fields(header, self.song_event) if any(self.base_exp.values()) else 0
        players = bytearray()
        for slot, human in sorted(self.humans.items()):
            player = bytearray(78)
            player[0] = slot
            struct.pack_into("<I", player, 1, self.scores[slot])
            if self.played_s >= MIN_REWARD_S:
                (experience, beat), (power_exp, power_beat) = self.with_bonuses(human["account"], base[slot], power)
                if self.mode in BONUS_BEAT_MODES and self.pair_beat.get(slot):
                    # Beat de los tiempos de Beat: el cliente lo suma a su saldo con el resto del 81.
                    beat = min(FIELD_MAX, beat + self.pair_beat[slot])
                self.rewards[slot] = (experience, beat)
                # El cliente suma al nivel la Exp de 5 mas la de 29 (0x008067d0), pero al saldo solo el Beat de 7
                # (0x008607bb): la Exp del superpoder va aparte y el Beat de 25 solo se muestra.
                struct.pack_into("<hh", player, 5, experience - power_exp, beat)
                struct.pack_into("<I", player, 21, event_flags if any(base[slot]) else 0)
                struct.pack_into("<III", player, 25, power_beat, power_exp, self.couple_power.get(slot, 0))
            players.extend(player)
        for slot, score in self.bot_scores.items():
            record = bytearray(78)
            record[0] = slot
            struct.pack_into("<I", record, 1, score)
            players.extend(record)
        self.final_result = bytes(header + players)
        if self.mode == 14 and not self.mode_state.get("winner_sent"):
            # Respaldo: si nadie cerro la votacion, el ganador va antes del 81 (0x008c4952; 255 = nadie).
            self.result_extras = self.title_close()
        if self.results is not None:
            for slot, human in self.humans.items():
                match = self.match_id if slot == 0 else f"{self.match_id}-{slot}"
                self.results.save(match, self.song_id, self.mode, self.scores[slot], self.judgement_counts[slot], human["account"])
        self.started = False
        if self.mode == 27:
            self.pending = {}
        return self.final_result

    def song_power(self, header):
        """Superpoder de la sala para esta cancion: (% Exp, % Beat). Se gasta si la cancion da premio; si no, sigue
        encendido. Escribe su SN en la cabecera del 81 (u32 en 12: sin el, el cliente no enseña el panel)."""
        from servidor.juego.bonuses import SUPERPOWERS, power_bonus
        self.couple_power = {}
        if self.bonuses is None or self.power_sn not in SUPERPOWERS or not any(self.base_exp.values()):
            return 0, 0
        experience, beat, love = power_bonus(SUPERPOWERS[self.power_sn], self.bonuses.power_percent)
        if love:
            slots = {human["account"]: slot for slot, human in self.humans.items()}
            for account, slot in slots.items():
                partner = slots.get(self.bonuses.partner(account))
                if partner is not None:
                    amount = self.bonuses.couple_exp(self.base_exp.get(slot, 0) + self.base_exp.get(partner, 0))
                    self.couple_power[slot] = amount * love // 100
        struct.pack_into("<I", header, 12, self.power_sn)
        self.power_sn, self.power_spent = 0, True
        return experience, beat

    def with_bonuses(self, account, base, power):
        """((Exp, Beat) con sus bonos, (Exp, Beat) que pone el superpoder). Gasta una cancion de cada doblador."""
        from servidor.juego.bonuses import boost
        from servidor.juego.rewards import FIELD_MAX
        if self.bonuses is None or not any(base):
            return base, (0, 0)
        caps = self.bonuses.exp_cap, self.bonuses.beat_cap
        doubles = self.bonuses.spend_doublers(account)
        event = (self.song_event["exp"], self.song_event["beat"]) if self.song_event else (0, 0)
        totals = tuple(min(FIELD_MAX, boost(amount, extra + percent, cap, double))
                       for amount, extra, percent, cap, double in zip(base, event, power, caps, doubles))
        plain = tuple(min(FIELD_MAX, boost(*values)) for values in zip(base, event, caps, doubles))
        return totals, tuple(total - without for total, without in zip(totals, plain))

    def bot_join_packets(self, appearance):
        from servidor.comun.protocol import encode_room_player
        packets = []
        from servidor.juego.progression import LEVEL_XP
        for slot, profile in self.bots.items():
            packets.append((34, encode_room_player(1000 + slot, profile["name"].encode("cp1252"), profile["appearance"], slot=slot, level=profile["level"], experience=LEVEL_XP[profile["level"]])))
            packets.append((41, struct.pack("<BBI", 1, slot, 1000 + slot)))
        return packets

    def add_bot(self, slot, profile):
        """Sienta un bot en un puesto libre de la sala de espera (GM o panel). Devuelve sus 34/41 (y su
        equipo, 112, en los modos por equipos): los mismos paquetes que ve la sala cuando entra alguien."""
        from servidor.comun.protocol import encode_room_player
        from servidor.juego.progression import LEVEL_XP
        if self.started:
            raise ValueError("La partida ya empezó")
        if slot in self.occupied() or not 0 <= slot < self.CAPACITY:
            raise ValueError("Slot ocupado o fuera de la sala")
        members = [team for team in self.teams.values() if team]
        self.bots[slot] = dict(profile)
        self.bot_count = len(self.bots)
        self.bot_scores[slot] = self.bot_combos[slot] = self.bot_wows[slot] = 0
        self.teams[slot] = (1 if members.count(1) <= members.count(2) else 2) if self.mode in TEAM_MODES else 0
        packets = [(34, encode_room_player(1000 + slot, profile["name"].encode("cp1252"), profile["appearance"], slot=slot,
                                           level=profile["level"], experience=LEVEL_XP[profile["level"]])),
                   (41, struct.pack("<BBI", 1, slot, 1000 + slot))]
        if self.teams[slot]:
            packets.append((112, bytes((slot, self.teams[slot]))))
        return packets

    def remove_bot(self, slot):
        """Saca el bot de ese puesto (solo en la sala de espera)."""
        if self.started:
            raise ValueError("La partida ya empezó")
        if slot not in self.bots:
            raise ValueError("En ese puesto no hay un bot")
        del self.bots[slot]
        for table in (self.bot_scores, self.bot_combos, self.bot_wows, self.teams):
            table.pop(slot, None)
        self.bot_count = len(self.bots)

    def couple_judgement(self, slot, body):
        """147 [u16 nota][u32 puntos][u16 carril][u8 juicio][f32] -> cuerpo del 148 (receptor 0x00884bfe):
        u16 nota | u8 n1 | n1 x (u8 pareja, u32 puntos de la pareja, u16 medidor 0..100, i16 corazones)
        | u8 n2 | n2 x (u8 slot, u32 TOTAL, u16 carril, u8 juicio, f32). El cliente asigna el total
        (0x00802606): en estos modos su propia puntuacion solo cambia con el 148."""
        if len(body) != 13 or not self.started:
            raise ValueError("Juicio de pareja fuera de una partida o con longitud invalida")
        if self.mode not in COUPLE_JUDGE_MODES:
            raise ValueError(f"El 147 no es de este modo: {self.mode}")
        note, value = struct.unpack_from("<HI", body)
        if note == 0:
            # El receptor lee [tabla + nota*4 - 4] sin comprobar (0x00884c5a, 0x0087b64e): el cliente manda
            # indice + 1, y una nota 0 haria leer fuera de la tabla a toda la sala.
            raise ValueError("Juicio de pareja con nota 0")
        total = self.add_score(slot, value)
        pairs = b""
        team = self.teams.get(slot, 0)
        state = self.pair_state.get(team)
        if state is not None:
            points = min(0xffffffff, sum(self.scores.get(s, 0) for s in self.pair_members(team)))
            state["gauge"] = min(100, state["gauge"] + GAUGE_POINTS.get(body[8], 0))
            # Con 100 el cliente lanza el baile del corazon; despues el medidor vuelve a empezar.
            pairs = struct.pack("<BIHh", team, points, state["gauge"], min(state["hearts"], 0x7fff))
            if state["gauge"] >= 100:
                state["hearts"] += 1
                state["gauge"] = 0
        return (struct.pack("<HB", note, 1 if pairs else 0) + pairs + bytes((1, slot))
                + struct.pack("<I", total) + body[6:])

    def score_packets(self, body, bonus=False, slot=0):
        packet = 75 if bonus else 73
        replies = [(packet, self.judgement(body, bonus=bonus, slot=slot))]
        return replies

    def assign_teams(self):
        slots = list(self.teams)
        self.rng.shuffle(slots)
        first = self.rng.choice((1, 2))
        self.teams = {slot: 1 + ((index + first - 1) % 2) for index, slot in enumerate(slots)}
        return [(112, bytes((slot, self.teams[slot]))) for slot in sorted(self.teams)]

    def team_score(self, slot, score, tail, mark=0):
        # 0x8b4b63 (29 bytes): slot | u32 total | u16 x | i16 carril | u16 | u8 juicio | f32 | u32 puntos rojo
        # | u32 puntos azul | u16 combo rojo | u16 combo azul | u8 marca (la trampa en el modo 7, 0x8cdc3d).
        totals = [sum(self.slot_score(s) for s, team in self.teams.items() if team == t) for t in (1, 2)]
        combos = [min(65535, sum(self.human_combos.get(s, 0) + self.bot_combos.get(s, 0)
                                 for s, team in self.teams.items() if team == t)) for t in (1, 2)]
        return bytes((slot,)) + struct.pack("<I", score) + tail[:11] + struct.pack("<IIHHB", *[min(0xffffffff,t) for t in totals], *combos, mark)

    def monster_score(self, slot, score, dance, judge, moment, flag=0):
        # SC_SEND_GAMEMODE: uint16 modo, subcomando 1, cantidad, registros de 32 bytes (+ m puestos
        # atacados, aqui 0); receptor 0x8f11fe. El cliente toma la vida de cada registro: daño en 22 y
        # vida maxima en 26 (vida = maxima - daño, 0x008f12ea). Con vida 0 al acabar la cancion gana.
        hp = self.mode_state.get("hp", 0) if self.mode == 30 else 0
        damage = min(hp, sum(self.scores.get(s, 0) for s in self.humans))
        attack, targets, combo = 0, (), 0
        if self.mode == 30:
            attack, targets, combo = self.monster_turn(judge, dance, hp - damage)
        record = bytearray(32)
        record[0] = slot
        struct.pack_into("<I", record, 1, score)
        struct.pack_into("<h", record, 8, dance)
        record[12] = judge
        struct.pack_into("<f", record, 13, moment)
        record[20] = flag
        struct.pack_into("<II", record, 22, damage, hp)
        # 21 racha de WOW de la sala (multiplo de 5 = ataque combinado contra el jefe), 30 ataque del
        # jefe y 31 cuantos puestos ataca, seguidos de esos puestos (0x008f130a).
        record[21] = combo % 256
        record[30] = attack
        record[31] = len(targets)
        return struct.pack("<HBB", 30, 1, 1) + record + bytes(targets)

    def monster_turn(self, judge, dance, left):
        """Racha de WOW de la sala y ataque del jefe. El cliente solo aplica el ataque en un registro con
        baile distinto de -1: si la nota no lo trae, el ataque espera a la siguiente."""
        state = self.mode_state
        state["combo"] = state.get("combo", 0) + 1 if judge == 4 else 0
        hp = state.get("hp", 0)
        if hp <= 0 or left <= 0:
            state["pending"] = None
            return 0, (), state["combo"]
        phase = 0 if left >= 0.7 * hp else 1 if left >= 0.3 * hp else 2
        state["notes"] = state.get("notes", 0) + 1
        if state.get("pending") is None and state["notes"] >= MONSTER_ATTACK_EVERY[phase]:
            state["notes"] = 0
            humans = sorted(self.humans)
            # Enfadado o normal: un jugador al azar; loco: todos.
            targets = tuple(humans) if phase == 2 else (self.rng.choice(humans),)
            state["pending"] = (self.monster[0], targets)
        if state.get("pending") is None or dance == -1:
            return 0, (), state["combo"]
        attack, targets = state["pending"]
        state["pending"] = None
        return attack, targets, state["combo"]

    def monster_request(self, body, slot, master):
        """2024 -> 2025: datos del jefe (sub 1, solo a quien pregunta) o eleccion del dueño (sub 2, a todos)."""
        if body == b"\x01":
            return [(2025, struct.pack("<BHB", 1, *self.monster))]
        if len(body) == 4 and body[0] == 2 and slot == master and not self.started:
            monster, level = struct.unpack_from("<HB", body, 1)
            if monster in MONSTER_IDS and level in MONSTER_LEVELS:
                self.monster = (monster, level)
                return [(2025, struct.pack("<BBHB", 2, 1, monster, level))]
        raise ValueError("Petición de monstruo inválida")

    def monster_card(self, sub, body, slot):
        """186 {30, 4|5, carta} -> 187: carta de premio. El cliente lee lista[carta - 1] sin comprobar
        (0x007a3097): la carta siempre 1..8. Sub 4 = primera carta, sub 5 = segunda."""
        state = self.mode_state
        if state.get("hp") is None or sum(self.scores.get(s, 0) for s in self.humans) < state["hp"]:
            raise ValueError("Cartas de premio sin haber vencido al jefe")
        taken = state["cards"].setdefault(sub, {})
        if slot not in taken:
            free = [card for card in range(1, 9) if card not in taken.values()]
            card = body[3] if body[3] in free else free[0]
            beat = self.rng.choice(MONSTER_CARD_BEAT)
            if sub == 5 and any(self.scores.get(s, 0) > self.scores.get(slot, 0) for s in self.humans):
                # Segunda carta: gratis para el 1.º; los demas pagan corazones (0x008f25fa).
                self.heart_charges.append((slot, MONSTER_HEARTS))
            taken[slot] = card
            state["prizes"][(sub, slot)] = beat
            # Se abona al elegir la carta (no con el 81): el cliente no lo suma por su cuenta (0x008f24bf solo
            # dibuja la carta) y asi no se pierde si el jugador se va antes de los resultados.
            self.beat_grants.append((slot, beat))
        card = taken[slot]
        # u8 ok | u8 puesto | u32 premio | u8 carta | u8 tipo (1 = Beat, propuesta).
        return [(187, struct.pack("<HBBBIBB", 30, sub, 1, slot, state["prizes"][(sub, slot)], card, 1))]

    def mode_score(self, body, slot=0):
        if len(body) < 3 or not self.started:
            raise ValueError("Puntuación de modo fuera de partida")
        mode, = struct.unpack_from("<H", body)
        sub = body[2]
        if mode != self.mode:
            raise ValueError(f"Modo distinto del de la sala: {mode}")
        if mode in (13, 17, 18, 20, 21, 22):
            return self.round_mode_score(mode, sub, body, slot)
        handler = {12: self.ace_score, 14: self.title_score, 16: self.dance_fighter_score, 23: self.wow_fighter_score,
                   25: self.team_pang_score, 27: self.tournament_score}.get(mode)
        if handler is not None:
            return handler(sub, body, slot)
        if mode == 30 and sub in (4, 5) and len(body) == 4:
            # 0x008eeee5/0x008eefb2 -> 187 sub 4/5: u8 ok | u8 puesto | u32 | u8 carta | u8 tipo (0x008f252c).
            return self.monster_card(sub, body, slot)
        if sub != 1:
            raise ValueError(f"Subcomando de modo no implementado: {mode}/{sub}")
        if mode == 29:
            # 0x8ea3e8 copia el registro de 21 bytes: insertar slot en +3.
            if len(body) != 20:
                raise ValueError("Juicio WOW debe tener 20 bytes")
            delta, = struct.unpack_from("<I",body,7)
            total = self.add_score(slot, delta)
            response = bytearray(body[:3] + bytes((slot,)) + body[3:])
            struct.pack_into("<I",response,8,total)
            return [(187,bytes(response))]
        if mode == 30:
            if len(body) != 20:
                raise ValueError("Juicio Monster debe tener 20 bytes")
            delta, = struct.unpack_from("<I",body,3)
            dance, = struct.unpack_from("<h",body,10)
            judge, moment = body[14], struct.unpack_from("<f",body,15)[0]
            if judge not in (0,1,2,3,4,255):
                raise ValueError("Juicio Monster inválido")
            total = self.add_score(slot, delta)
            return [(187,self.monster_score(slot,total,dance,judge,moment,body[19]))]
        if mode == 15:
            # 0x0088f369: u16 15 | u8 1 | u32 puntos | u16 A | u16 carril | u16 nota | u8 juicio | f32 | u16 Beat nuevo
            if len(body) != 20 or body[13] not in (0, 1, 2, 3, 4, 255):
                raise ValueError("Juicio de Parejas al ataque inválido")
            value, = struct.unpack_from("<I", body, 3)
            note, beat = struct.unpack_from("<H", body, 11)[0], struct.unpack_from("<H", body, 18)[0]
            self.add_score(slot, value)
            self.pair_beat[slot] = min(BONUS_BEAT_MAX, self.pair_beat.get(slot, 0) + min(beat, BEAT_PER_PACKET_MAX))
            return self.queue_pair(slot, note, (body[7:11], body[13], body[14:18]))
        if mode == 19:
            # 0x00888cf3: u16 19 | u8 1 | u16 movimiento | u16 0 | u8 exito | f32 0 | u8 ronda 1..3
            if len(body) != 13 or body[7] not in (0, 1) or body[12] not in (1, 2, 3):
                raise ValueError("Salto inválido")
            return self.queue_pair(slot, None, (struct.unpack_from("<H", body, 3)[0], body[7]))
        raise ValueError(f"Puntuación aún no reconstruida para modo {mode}")

    def round_mode_score(self, mode, sub, body, slot):
        """Modos cuyo 187 es el 186 con el puesto delante y el total en lugar de los puntos de la nota
        (el cliente asigna ese total, 0x00802606), mas sus mensajes de carga, rondas y final."""
        def relay(size, extra=b""):
            # u16 modo | u8 sub | u8 puesto | u32 total | lo que sigue a los puntos en el 186.
            if len(body) < size:
                raise ValueError(f"Juicio del modo {mode} demasiado corto")
            total = self.add_score(slot, struct.unpack_from("<I", body, 3)[0])
            return body[:3] + bytes((slot,)) + struct.pack("<I", total) + body[7:size] + extra
        if mode in (17, 18):
            # Sin parar (0x008a2f7b): sub 1 de 16 bytes; 187 sub 1 de 20 con 12 ceros (0x008a3c21).
            if sub == 1 and len(body) == 16:
                # Puntos de un tramo de notas, con el bono de combo (0x009029b7); el combo sigue entre rondas.
                value = struct.unpack_from("<I", body, 3)[0] * NONSTOP_FACTOR[mode]
                total = self.add_score(slot, value)
                return [(187, struct.pack("<HBBI", mode, 1, slot, total) + bytes(12))]
            if sub == 2 and len(body) == 5:
                # Combo maximo de toda la cadena (0x008a533f), para los resultados (0x008a3d49). El cliente lo lee
                # con signo (i16): se guarda el mayor visto y se manda hasta 32767.
                best = self.mode_state.setdefault("max_combo", {})
                best[slot] = max(best.get(slot, 0), struct.unpack_from("<H", body, 3)[0])
                return [(187, struct.pack("<HBBH", mode, 2, slot, min(best[slot], 0x7fff)))]
        elif mode == 13:
            if sub == 1 and len(body) == 3:
                # Al cargar: cuantos jugadores hay (0x00873c39; si es 1, el cliente da 0 Beat en 0x00873145).
                return [(187, struct.pack("<HBB", 13, 1, len(self.occupied())))]
            if sub == 2 and len(body) == 20 and body[13] in (0, 1, 2, 3, 4, 255):
                # 0x00876af3 (22 bytes): ... | u8 tiempo de Beat (1 activo, 0 inactivo) | u16 Beat acumulado.
                beat, = struct.unpack_from("<H", body, 18)
                beat_time = self.bpp_step(body[13], slot)
                self.bpp_add_beat(slot, body[13], beat_time, beat)
                return [(187, relay(18, bytes((beat_time,)) + struct.pack("<H", self.pair_beat.get(slot, 0))))]
        elif mode == 20:
            if sub == 1 and len(body) == 18:
                return self.rodolfo_note(body, slot, relay(18))
            if sub == 2 and len(body) == 4:
                return self.rodolfo_verdict(body[3])
            if sub == 3 and len(body) == 3:
                return [(187, struct.pack("<HBB", 20, 3, 0))]
            if sub == 5 and len(body) == 3:
                # Secuencia final: una sola vez por partida, para todos.
                if self.round_state.get("finale"):
                    return []
                self.round_state["finale"] = True
                return [(187, struct.pack("<HB", 20, 5))]
        elif mode == 21:
            if sub == 1 and len(body) == 3:
                return self.ladder_intro(slot)
            if sub == 5 and len(body) >= 18:
                if body[13] == 4:
                    self.mode_state["wows"][slot] = self.mode_state["wows"].get(slot, 0) + 1
                return [(187, relay(18))]
            if sub == 2 and len(body) == 8:
                return self.ladder_rung(body, slot)
            if sub == 4 and len(body) == 3:
                return self.ladder_result(slot)
            if sub == 6 and len(body) == 3:
                # Empieza la ronda 2: el cliente no espera respuesta.
                return []
        elif mode == 22:
            return self.fam_score(sub, body, slot)
        raise ValueError(f"Subcomando de modo no implementado: {mode}/{sub}")

    def ladder_places(self):
        """Casillas de la escalera: rojo a la izquierda (0..3) y azul a la derecha (4..7), al azar."""
        places = {}
        for team, start in ((1, 0), (2, 4)):
            members = sorted(s for s in self.occupied() if self.teams.get(s) == team)[:4]
            for slot, place in zip(members, self.rng.sample(range(start, start + 4), len(members))):
                places[slot] = place
        return places

    def ladder_intro(self, slot):
        """187 sub 1 (0x0089a3c9): casillas de todos. Crea los avatares cada vez: una vez por cliente."""
        state = self.mode_state
        if slot in state["intro"]:
            return []
        state["intro"].add(slot)
        places = sorted(state["places"].items())
        return [(187, struct.pack("<HBB", 21, 1, len(places)) + b"".join(bytes(p) for p in places))]

    def ladder_rung(self, body, slot):
        """186 {21, 2, op, a, b, c, d}: poner (op 0) o quitar (op 1) un peldaño gastando un WOW. El cliente
        queda bloqueado hasta el 187 sub 2 (solo a quien lo pidio); el 187 sub 3 lo ven todos."""
        state = self.mode_state
        op, a, b, c, d = body[3:8]
        refuse = [(187, struct.pack("<HBB", 21, 2, 0))]
        row, odd = divmod(a - 1 - b, 2)
        team = self.teams.get(slot)
        # Peldaño i: fila r = i // 3, columna b = i % 3, a = c = 2r + 1 + b, d = b + 1 (0x0089bba3).
        valid = (op in (0, 1) and c == a and d == b + 1 and 0 <= b <= 2 and not odd and 0 <= row < 24
                 and (team == 1 and row < 12 or team == 2 and row >= 12) and state["wows"].get(slot, 0) > 0)
        index = row * 3 + b
        if not valid or state["rungs"][index] == (op == 0):
            self.only_sender = refuse
            return []
        state["rungs"][index] = op == 0
        state["wows"][slot] -= 1
        bonus_type = 1 if op == 0 else 0
        bonus_value = self.rng.choice(LADDER_RUNG_BEATS) if bonus_type else 0
        if bonus_value:
            self.pair_beat[slot] = min(BONUS_BEAT_MAX, self.pair_beat.get(slot, 0) + bonus_value)
        self.only_sender = [(187, struct.pack("<HBB", 21, 2, 1))]
        # puesto | desconectado | a b c d | tipo de bonus (1 = Beat, 0x89a1fc) | u16 valor
        return [(187, struct.pack("<HBBB", 21, 3, slot, op) + bytes((a, b, c, d, bonus_type)) + struct.pack("<H", bonus_value))]

    def ladder_paths(self):
        """Recorrido de la escalera: de cada casilla izquierda (carril p) a la derecha (4 + carril)."""
        state = self.mode_state
        by_a = {}
        for index, on in enumerate(state["rungs"]):
            if on:
                row, col = divmod(index, 3)
                by_a.setdefault(2 * row + 1 + col, []).append(col)
        paths = []
        for start in range(4):
            lane = start
            for a in range(1, 50):
                for col in by_a.get(a, ()):
                    if lane in (col, col + 1):
                        lane = col + 1 if lane == col else col
                        break
            paths.append((start, 4 + lane))
        return paths

    def ladder_result(self, slot):
        """186 {21, 4} -> 187 sub 4 (0x00899bc3), una vez por cliente: el cliente suma el bonus cada vez."""
        state = self.mode_state
        if slot in state["shown"]:
            return []
        state["shown"].add(slot)
        if state["result"] is None:
            owner = {place: s for s, place in state["places"].items()}
            records = []
            for start, end in self.ladder_paths():
                kinds = [1 if place in owner else 2 for place in (start, end)]
                bonus = 0
                if sorted(kinds) == [1, 2]:
                    player, box = (start, end) if kinds[0] == 1 else (end, start)
                    bonus = state["boxes"][box]
                    winner = owner[player]
                    self.pair_beat[winner] = min(BONUS_BEAT_MAX, self.pair_beat.get(winner, 0) + bonus)
                records.append(bytes((start, kinds[0], end, kinds[1], bonus)))
            state["result"] = struct.pack("<HBB", 21, 4, len(records)) + b"".join(records)
        self.only_sender = [(187, state["result"])]
        return []

    def bpp_step(self, judge, slot=0):
        """Hora Beat en Mucho Beat (13): entra con BPP_BEAT_WOWS WOW seguidos y sale ante cualquier no-WOW."""
        state = self.mode_state
        if not state:
            return 0
        if judge == 255:
            return state["beat_time"].get(slot, 0)
        if judge == 4:
            wows = state["wows"].get(slot, 0) + 1
            state["wows"][slot] = wows
            beat_time = 1 if wows >= BPP_BEAT_WOWS else 0
        else:
            state["wows"][slot] = 0
            beat_time = 0
        state["beat_time"][slot] = beat_time
        return beat_time

    def bpp_add_beat(self, slot, judge, beat_time, client_beat=0):
        """Beat de un evento de Hora Beat (un WOW con Hora Beat activa): al azar entre beat_reward (ambos incluidos).
        Lo decide el servidor: el cliente asigna el acumulado del 187 sub 2 (0x00876bd3) y muestra la diferencia
        (0x008754c2), asi que el u16 que manda el cliente no se usa. Fuera de Hora Beat no hay Beat (el cliente
        tampoco gana: 0x00873d85)."""
        gained = self.rng.randint(*self.beat_reward) if beat_time and judge == 4 else 0
        if gained:
            self.pair_beat[slot] = min(BONUS_BEAT_MAX, self.pair_beat.get(slot, 0) + gained)
        return gained

    def team_total(self, team):
        """Puntaje acumulado de un equipo (humanos y bots), con el tope de un u32."""
        return min(0xffffffff, sum(self.slot_score(s) for s, t in self.teams.items() if t == team))

    def team_lists(self):
        """Puestos de rojo (1) y azul (2) por orden, como los ordena el cliente; como mucho 4 por equipo."""
        return [sorted(s for s in self.occupied() if self.teams.get(s) == team)[:4] for team in (1, 2)]

    def new_mode_state(self):
        if self.mode == 30:
            monster, level = self.monster
            return {"hp": MONSTER_HP * level * max(1, len(self.humans)), "cards": {}, "prizes": {},
                    "combo": 0, "notes": 0, "pending": None}
        if self.mode == 21:
            places = self.ladder_places()
            boxes = {place: self.rng.choice(LADDER_BOXES) for place in range(8) if place not in places.values()}
            return {"places": places, "boxes": boxes, "rungs": [False] * LADDER_RUNGS, "wows": {},
                    "intro": set(), "shown": set(), "result": None}
        if self.mode == 13:
            return {"beat_time": {}, "wows": {}}
        if self.mode == 12:
            red, blue = self.team_lists()
            return {"red": red, "blue": blue, "duel": 0, "notes": 0, "points": {1: 0, 2: 0}, "wins": {1: 0, 2: 0},
                    "combo": {}, "cycles": 1, "rostered": False, "clock_synced": False, "client_round": 0,
                    "wait_for_round": None, "wait_deadline": 0.0}
        if self.mode == 16:
            return {"notes": 0, "points": {1: 0, 2: 0}}
        if self.mode == 27:
            # notes: (puntos, juicio, base de respaldo) de la nota en curso; left: puntos de quienes se fueron;
            # dances: ultimo baile visto con cada juicio, para los bots.
            return {"npc": 0, "balance": 50, "last_npc": 2, "last_base": 5000, "notes": [], "left": 0, "dances": {}}
        if self.mode == 25:
            return {team: {"state": 0, "wows": 0, "left": 0, "streak": 0} for team in (1, 2)}
        if self.mode == 23:
            return {
                "stars": {slot: STARS_START for slot in self.occupied()},
                "last_judge": {},
                "charged": {},
                "credit": {},
                "bot_gauge": {},
                "bot_fever": {},
                "steal": {},
                "played": {},
                "last": {},
                "intro": set(),
            }
        if self.mode == 14:
            # votes: bolas recibidas por puesto; thrown: bolas lanzadas por puesto; closing: quien ya termino de votar.
            return {"title": self.rng.randint(1, TITLE_COUNT), "votes": {}, "wows": {}, "thrown": {}, "closing": set()}
        if self.mode == 4:
            return {"carrier": None, "since": time.monotonic(), "exploded": None}
        if self.mode == 8:
            return {"misses": {}, "out": set(), "wows": {}}
        if self.mode == 5:
            return {"choices": {}, "sent": False}
        return {}

    def ace_roster_packet(self, cumulative=False):
        state = self.mode_state
        pairs = [(s, i + 1) for team in (state["red"], state["blue"]) for i, s in enumerate(team)]
        totals = (
            [min(0xffffffff, sum(self.slot_score(s) for s in team)) for team in (state["red"], state["blue"])]
            if cumulative
            else [min(0xffffffff, state["points"][1]), min(0xffffffff, state["points"][2])]
        )
        return (187, struct.pack("<HBIIB", 12, 1, *totals, len(pairs)) + b"".join(bytes(p) for p in pairs))

    def _ace_cycle_slots(self):
        state = self.mode_state
        cycle_len = max(len(state["red"]), len(state["blue"]))
        if not cycle_len:
            return 0, None, None
        idx = state["duel"] % cycle_len
        # Con equipos desiguales el equipo corto repite duelista (rota) para que nadie duele sin rival.
        return (
            cycle_len,
            state["red"][idx % len(state["red"])] if state["red"] else None,
            state["blue"][idx % len(state["blue"])] if state["blue"] else None,
        )

    def _close_ace_duel(self, wait_client=False, next_duel=None):
        state = self.mode_state
        red, blue = state["points"][1], state["points"][2]
        result = 1 if red > blue else 2 if blue > red else 0
        if result:
            state["wins"][result] += 1
        duel = state["duel"] + 1 if next_duel is None else next_duel
        state.update(duel=duel, notes=0, points={1: 0, 2: 0})
        if wait_client and state.get("client_round", 0) >= 1:
            song = self.songs.get(self.song_id) or {}
            interval = 240.0 / max(1.0, float(song.get("BPM", 120)))
            start = max(0.0, float(song.get("StartDelayTime", 0)))
            now_mono = time.monotonic()
            base = now_mono if (self.bot_clock is None or abs(now_mono - self.bot_clock) < 300.0) else (
                self.bot_clock + start + self.bot_step * interval
            )
            state["wait_for_round"] = duel + 1
            state["wait_deadline"] = base + max(8.0, 6.0 * interval)
        packets = [(187, struct.pack("<HBBII", 12, 3, result, state["wins"][1], state["wins"][2]))]
        cycle_len = max(len(state["red"]), len(state["blue"]))
        if cycle_len and duel >= state["cycles"] * cycle_len:
            state["cycles"] += 1
            packets.append(self.ace_roster_packet())
        return packets

    def ace_note(self, slot, before, total, judge, moment_bytes):
        state = self.mode_state
        cycle_len, red_slot, blue_slot = self._ace_cycle_slots()
        combo = state["combo"][slot] = state["combo"].get(slot, 0) + 1 if judge in (2, 3, 4) else 0
        packets = [(187, struct.pack("<HBBIIB", 12, 2, slot, total, min(combo, 0x7fff), judge) + moment_bytes)]
        if cycle_len and slot in (red_slot, blue_slot) and not state.get("wait_for_round"):
            # Con wait_for_round el cliente aun no ha pasado de ronda: no se cuenta para el duelo siguiente.
            team = 1 if slot == red_slot else 2
            state["points"][team] += total - before
            state["notes"] += 1
            if state["notes"] >= DUEL_NOTES:
                # Gana el duelo quien mas puntos hizo en el (regla propia); 0 = empate.
                packets.extend(self._close_ace_duel(wait_client=True))
        return packets

    def ace_score(self, sub, body, slot):
        """Batalla de puntaje (12): duelos rojo contra azul por orden (el 1.º rojo contra el 1.º azul...).
        187 sub 1 cruces (0x0087205c), sub 2 por nota (0x0086f66a, 17 bytes) y sub 3 fin de duelo
        (0x0086f9d5). Un sub de 4 o mas salta a basura en el cliente: solo se envian 1, 2 y 3."""
        state = self.mode_state
        if sub == 1 and len(body) == 3:
            # orden 1..4 dentro de cada equipo (sin comprobar en 0x00871f94: nunca 0 ni mas de 4).
            if state.get("rostered"):
                return []
            state["rostered"] = True
            return [self.ace_roster_packet(cumulative=True)]
        if sub == 2 and len(body) == 16:
            value, client_round, judge = (
                struct.unpack_from("<I", body, 3)[0],
                struct.unpack_from("<H", body, 9)[0],
                body[11],
            )
            moment = struct.unpack_from("<f", body, 12)[0]
            packets = []
            if moment > 0 and not state.get("clock_synced"):
                state["clock_synced"] = True
                now_mono = time.monotonic()
                if self.bot_clock is not None and abs(now_mono - self.bot_clock) < 300.0:
                    song = self.songs.get(self.song_id) or {}
                    interval = 240.0 / max(1.0, float(song.get("BPM", 120)))
                    start = max(0.0, float(song.get("StartDelayTime", 0)))
                    self.bot_clock = now_mono - moment
                    self.bot_step = max(self.bot_step, max(0, int((moment - start) // interval)))
            if client_round >= 1:
                state["client_round"] = max(state.get("client_round", 0), client_round)
                target_duel = client_round - 1
                if target_duel > state["duel"]:
                    packets.extend(self._close_ace_duel(wait_client=False, next_duel=target_duel))
                if state.get("wait_for_round") and client_round >= state["wait_for_round"]:
                    state["wait_for_round"] = None
                cycle_len = max(len(state["red"]), len(state["blue"]))
                if cycle_len >= 2 and client_round >= state["cycles"] * cycle_len:
                    state["cycles"] += 1
                    packets.append(self.ace_roster_packet())
            before = self.scores.get(slot, 0)
            total = self.add_score(slot, value)
            return [*packets, *self.ace_note(slot, before, total, judge, body[12:16])]
        raise ValueError(f"Subcomando de Batalla de puntaje no implementado: {sub}")

    def dance_fighter_score(self, sub, body, slot):
        """Baile en equipos 1:1 (16). El cliente rota a los luchadores y solo envia el que pelea; el
        servidor decide el final de cada pelea (187 sub 2, 0x008c02d0). Sin el la primera no acaba."""
        state = self.mode_state
        if sub == 3 and len(body) == 3:
            return []
        if sub == 4 and len(body) == 3:
            # Saltar la intro: lo cierra para todos (0x008b8ef0).
            return [(187, struct.pack("<HBB", 16, 4, 0))]
        if sub == 1 and len(body) == 16:
            value = struct.unpack_from("<I", body, 3)[0]
            before = self.scores.get(slot, 0)
            total = self.add_score(slot, value)
            # El juicio indexa una tabla de 5 (0x008c1bf0): fuera de 0..4 se manda como Miss.
            judge = body[11] if body[11] <= 4 else 0
            packets = [(187, struct.pack("<HBBI", 16, 1, slot, total) + body[7:11] + bytes((judge,)) + body[12:16])]
            team = self.teams.get(slot, 0)
            if team in (1, 2):
                state["points"][team] += total - before
                state["notes"] += 1
                if state["notes"] >= FIGHT_NOTES:
                    red, blue = state["points"][1], state["points"][2]
                    winner = 1 if red > blue else 2 if blue > red else 0
                    # ganador 0..2 (sin comprobar en 0x008c0340) | puntos de la pelea (el cliente no los lee)
                    # | puntaje acumulado de rojo y azul. Esos dos van al marcador CRndTeamDanceFighterScore
                    # (+0x107, 0x0077508d desde 0x008c052a), que solo llena este paquete; al final de la
                    # partida desempata cuando los dos equipos tienen los mismos puntos de victoria
                    # (CRndTeamDanceFighterPoint, +2 por pelea ganada que suma el cliente; 0x008c1d8c).
                    packets.append((187, struct.pack("<HBBIIII", 16, 2, winner, red, blue,
                                                     self.team_total(1), self.team_total(2))))
                    state.update(notes=0, points={1: 0, 2: 0})
            return packets
        raise ValueError(f"Subcomando de Baile 1:1 no implementado: {sub}")

    @staticmethod
    def _clamp_tournament_balance(balance, players, npc):
        """Mantiene 1..100 y el lado de la barra acorde al marcador total (0x008e48c7 cierra si es 0)."""
        balance = max(1, min(100, balance))
        if players > npc:
            return max(51, balance)
        if npc > players:
            return min(49, balance)
        return balance

    def tournament_packet(self, slot, total, tail, npc_judge):
        """Paquete 187 sub 1 de Torneo de batalla (28 B, 0x008e43fa)."""
        state = self.mode_state
        players = min(0xffffffff, state["left"] + sum(self.slot_score(s) for s in self.occupied()))
        # Solo el valor enviado: la barra guardada sigue moviendose por juicios.
        shown = self._clamp_tournament_balance(state["balance"], players, state["npc"])
        return (
            struct.pack("<HBIBIBB", 27, 1, players, shown, state["npc"], npc_judge, 1)
            + bytes((slot,)) + struct.pack("<I", total) + tail[:9]
        )

    def tournament_score(self, sub, body, slot):
        """Torneo de batalla (27). 186 de 16/18 bytes (0x008e3caf pone 0x12=18) -> 187 de 28 (0x008e43fa):
        puntos de los jugadores | barra 0..100 | puntos del rival | juicio del rival | 1 | puesto, total y el resto.

        El rival juega UNA vez por nota, no una por jugador (R):
        - Cada 187 hace bailar al rival (0x008e480d -> 0x008e3d9f): su baile sale de la misma tabla que el de los
          jugadores (mision y juicio) y de un generador propio (etapa+0x90) sembrado con la misma semilla que el de los
          jugadores (etapa+0x84): 0x008e2362 y 0x008e2386. Con un 187 por nota los dos generadores van a la par y, con
          el mismo juicio, rival y jugadores hacen el mismo baile. Un 187 por jugador adelantaba el del rival y lo
          hacia bailar varias veces por nota.
        - La etapa tambien registra el 73 (0x008e0e3, receptor 0x008e324f): total, juicio y baile de un jugador sin
          tocar al rival. Con el sale al instante cada nota menos la ultima, que cierra la ronda con el 187."""
        if sub != 1 or len(body) not in (16, 18):
            raise ValueError("Juicio de Torneo inválido")
        value, = struct.unpack_from("<I", body, 3)
        dance, mision, judge = struct.unpack_from("<hHB", body, 7)
        if judge not in (0, 1, 2, 3, 4, 255):
            # Indexa sin comprobar las tablas del receptor (0x008e4618).
            raise ValueError("Juicio de Torneo inválido")
        state, tail = self.mode_state, body[7:16]
        total = self.add_score(slot, value)
        if judge == 255:
            # Sin nota que juzgar: solo el total, sin gastar el turno del rival.
            return [(73, self.tournament_note(slot, total, tail))]
        packets = []
        pending = self.pending.get(0)
        if pending is not None and (pending["key"] != mision or slot in pending["records"]):
            # Empieza otra nota y alguien no contesto la anterior: el rival juega la que quedo abierta.
            packets += self.tournament_close()
            pending = None
        if pending is None:
            pending = self.pending[0] = {"key": mision, "records": {}, "since": time.monotonic(), "wait": TOURNAMENT_WAIT_S}
            if dance != -1:
                state["dances"][judge] = dance
            packets += self.tournament_bots(dance, mision, tail[5:9])
        pending["records"][slot] = tail
        state["notes"].append((value, judge, total / max(1, self.judgement_counts.get(slot, 1))))
        if set(pending["records"]) >= set(self.humans):
            return packets + self.tournament_close(slot, total, tail)
        return [*packets, (73, self.tournament_note(slot, total, tail))]

    @staticmethod
    def tournament_note(slot, total, tail):
        """73 (19 bytes, 0x008e324f): puesto | total | u16 | u8 | baile, mision, juicio y tiempo | u16."""
        return bytes((slot,)) + struct.pack("<I", total) + bytes(3) + tail[:9] + bytes(2)

    def tournament_bots(self, dance, mision, moment):
        """Los bots contestan la misma nota que las personas, con un baile que ya uso alguien con ese juicio (el
        indice vale para la tabla del cliente) o, si aun no hay, con el de esta nota."""
        state, packets = self.mode_state, []
        for slot, profile in self.bots.items():
            judge, points = self.bot_judge(slot, profile)
            state["notes"].append((points, judge, points))
            tail = struct.pack("<hHB", state["dances"].get(judge, dance), mision, judge) + moment
            packets.append((73, self.tournament_note(slot, self.bot_scores[slot], tail)))
        return packets

    def tournament_close(self, slot=None, total=0, tail=b""):
        """El rival juega la nota: un solo juicio para todos. Sin `slot` (faltaba alguien por contestar) el 187 repite
        a quien ya la jugo con juicio 255 y baile -1: el receptor solo fija su total (0x008e4576)."""
        pending = self.pending.pop(0, None)
        notes, self.mode_state["notes"] = self.mode_state["notes"], []
        if not self.started or pending is None or not notes:
            return []
        if slot is None:
            slot = next((s for s in pending["records"] if s in self.humans), next(iter(sorted(self.humans)), None))
            if slot is None:
                return []
            total = self.scores[slot]
            tail = struct.pack("<hHB", -1, pending["key"], 255) + next(iter(pending["records"].values()))[5:9]
        return [(187, self.tournament_packet(slot, total, tail, self.tournament_step(notes)))]

    def tournament_step(self, notes):
        """Una nota contra el rival: sortea su juicio, le suma lo que valdria ese juicio en la nota de cada jugador y
        mueve la barra segun la diferencia media de juicio."""
        state = self.mode_state
        npc = state["last_npc"] = self.rng.choices(NPC_JUDGES, NPC_WEIGHTS)[0]
        for value, judge, fallback_base in notes:
            mult = TOURNAMENT_MULT[judge]
            if mult > 0 and value > 0:
                base = state["last_base"] = value / mult
            else:
                base = state["last_base"] or fallback_base
            state["npc"] = min(0xffffffff, state["npc"] + int(round(base * TOURNAMENT_MULT[npc])))
        # Solo cambia la barra si hay diferencia de juicio: WOW vs WOW deja el mismo balance (choque modo 3),
        # WOW vs BIEN sube rojo y BIEN vs WOW baja hacia azul.
        gap = sum(judge for _, judge, _ in notes) / len(notes) - npc
        state["balance"] = max(1, min(100, state["balance"] + round(BALANCE_STEP * gap)))
        return npc

    def team_pang_score(self, sub, body, slot):
        """Equipo Pang Pang (25). 186 como el del 15 -> 187 sin subcomando (0x008e0bfc): puntos rojo y azul,
        estado de cada equipo (0 normal, 1 tiempo de Beat, 2 especial), medidor de cada equipo, barra de 3
        de cada equipo y el registro.

        Del cliente (R):
        - El medidor se dibuja recortado a su tope: 7 con hasta 4 puestos ocupados, 9 con 5 o 6 y 12 con 7 u 8
          (0x008e12c0). Al volver el estado a 0 el cliente vacia el medidor (0x008e03bc).
        - La barra de 3 cuenta los 187 seguidos de un equipo con su byte > 0 (hasta 3) y se vacia con 0
          (0x008e06b8). Aqui ese byte es el WOW de la nota (inferido).
        - El cliente no tiene temporizador: el principio y el fin del tiempo de Beat los decide el servidor.
        - El Beat que manda (u16 del 186) solo crece mientras su equipo esta en tiempo de Beat: 1..3 por juicio
          (0x008e05f7) y en el especial por 1.5, 2 o 3 segun el tope del medidor (0x008dd766). Fuera del tiempo
          de Beat del servidor no se acepta, y nunca mas de lo que puede dar una nota.
        Reglas propias (el cliente no las trae): se entra con el medidor lleno, el especial sale con la barra
        de 3 llena durante el tiempo de Beat, que dura BEAT_TIME_NOTES notas del equipo."""
        if sub != 1 or len(body) != 20 or body[13] not in (0, 1, 2, 3, 4, 255):
            raise ValueError("Juicio de Equipo Pang Pang inválido")
        value, beat = struct.unpack_from("<I", body, 3)[0], struct.unpack_from("<H", body, 18)[0]
        total = self.add_score(slot, value)
        players = len(self.occupied())
        cap = 12 if players > 6 else 9 if players > 4 else 7
        team = self.teams.get(slot, 0)
        state = self.mode_state.get(team)
        bar = {1: 0, 2: 0}
        if state is not None:
            before = state["state"]
            if before:
                # Beat de una nota del tiempo de Beat, con el tope que el cliente puede dar.
                mult = {7: 1.5, 9: 2.0, 12: 3.0}[cap] if before == 2 else 1.0
                gained = min(beat, int(3 * mult))
                self.pair_beat[slot] = min(BONUS_BEAT_MAX, self.pair_beat.get(slot, 0) + gained)
            if body[13] != 255:
                wow = body[13] == 4
                bar[team] = int(wow)
                state["streak"] = min(3, state["streak"] + 1) if wow else 0
                if before == 0:
                    state["wows"] = min(cap, state["wows"] + wow)
                    if state["wows"] >= cap:
                        state.update(state=1, left=BEAT_TIME_NOTES)
                else:
                    if before == 1 and state["streak"] >= 3:
                        state["state"] = 2
                    state["left"] -= 1
                    if state["left"] <= 0:
                        state.update(state=0, wows=0)
        points = [min(0xffffffff, sum(self.scores.get(s, 0) for s in self.humans if self.teams.get(s) == t)) for t in (1, 2)]
        states = [self.mode_state[t] for t in (1, 2)]
        return [(187, struct.pack("<HBIIBBBBBBB", 25, 1, *points, states[0]["state"], states[1]["state"],
                                  min(cap, states[0]["wows"]), min(cap, states[1]["wows"]), bar[1], bar[2], 1)
                 + bytes((slot,)) + struct.pack("<I", total) + body[7:11] + body[13:18]
                 + struct.pack("<H", min(0xffff, self.pair_beat.get(slot, 0))))]

    def rodolfo_note(self, body, slot, reply):
        """186 sub 1 de Rodolfo (20): `u32 puntos | u16 | i16 baile | u16 compas | u8 juicio | f32`. Con baile -1
        es una nota normal (0x00868649); con baile >= 0 es el fin del compas de baile k (0x0086a611). El 187
        sub 1 (0x0086b7c4) sube la barra con el WOW de cualquier puesto, y el compas se resuelve cuando todos
        mandaron su fin: el cliente lee el compas k sin comprobar el rango (0x0086bc16)."""
        judge = body[13]
        if judge not in (0, 1, 2, 3, 4, 255):
            raise ValueError("Juicio de Rodolfo invalido")
        state = self.round_state
        dance, bar = struct.unpack_from("<hH", body, 9)
        state["wows"] = state.get("wows", 0) + (judge == 4)
        packets = [(187, reply)]
        if dance >= 0:
            state.setdefault("bars", set()).add(bar)
            answered = state.setdefault("bot_bars", set())
            if bar not in answered:
                # Los bots dan su fin de compas con el compas k del humano, una vez por compas: un compas
                # propio de los bots (su reloj) podia no existir en el mapa y cerrar el juego a toda la sala.
                answered.add(bar)
                moment, = struct.unpack_from("<f", body, 14)
                for bot, profile in self.bots.items():
                    bot_judge = 4 if self.rng.randrange(100) < profile["accuracy"] else self.rng.randrange(4)
                    self.bot_scores[bot] = min(0xffffffff, self.bot_scores[bot] + (0, 300, 600, 850, 1000)[bot_judge])
                    state["wows"] += bot_judge == 4
                    packets.insert(0, (187, struct.pack("<HBBIHhHBf", 20, 1, bot, self.bot_scores[bot], 0, 1, bar,
                                                        bot_judge, moment)))
        return packets

    def rodolfo_verdict(self, round_number):
        """186 sub 2 del dueño al acabar una ronda -> 187 sub 2 `ronda | superada` a todos. El cliente usa la
        ronda como indice sin comprobar (0x00866a69): solo 1..TOTAL_ROUND y una vez por ronda. Superada si los
        WOW de la ronda llenan la barra del cliente (objetivo de 0x0086d697; que se supere al 100 % es inferido)."""
        state = self.round_state
        if not 1 <= round_number <= ROUND_TOTAL or round_number in state.setdefault("judged", set()):
            raise ValueError(f"Ronda de Rodolfo invalida o ya resuelta: {round_number}")
        state["judged"].add(round_number)
        wows, bars = state.pop("wows", 0), len(state.pop("bars", set()))
        players = len(self.occupied())
        target = max(1, bars * ROUND_RATES[round_number - 1] * players // 100)
        return [(187, struct.pack("<HBBB", 20, 2, round_number, int(wows >= target)))]

    def _wow_fighter_record(self, slot, star_delta=0, tail=None):
        """Registro de 24 bytes de Capturar WOW (0x008d7c2c): puesto | u32 total | 13 bytes | u16 estrellas HUD | i32 delta."""
        state = self.mode_state
        stars = state["stars"].setdefault(slot, STARS_START)
        if tail is None:
            tail = state["last"].get(slot) or struct.pack("<HBHHBfB", 0, 0, 0xFFFF, 0, 0xFF, 0.0, 0)
        # Cuando f (tail[12]) != 0, el cliente busca BONE_RSTAR_{N}_{S|L}, que solo existe para pares 2..14
        # (ej. impar 1 o 3 devuelve NULL y crashea en 0x008d6552). Para f == 0 existe BONE_YSTAR_1..7.
        if star_delta > 0:
            star_delta = min(14, star_delta + (star_delta % 2)) if tail[12] else min(7, star_delta)
        return bytes((slot,)) + struct.pack("<I", self.slot_score(slot)) + tail[:13] + struct.pack("<Hi", min(0xFFFF, max(0, stars)), star_delta)

    def wow_fighter_intro(self, slot):
        """Estrellas iniciales de todos los jugadores al entrar al escenario (89 -> 0x008069c8)."""
        state = self.mode_state
        if slot in state["intro"]:
            return []
        state["intro"].add(slot)
        slots = sorted(self.occupied())
        idle = struct.pack("<HBHHBfB", 0, 0, 0xFFFF, 0, 0xFF, 0.0, 0)
        records = [self._wow_fighter_record(s, 0, idle) for s in slots]
        return [(187, struct.pack("<HBB", 23, 1, len(records)) + b"".join(records))]

    def wow_fighter_step(self, slot, judge, tail):
        """Capturar WOW (23): un WOW le quita a cada rival sin WOW 1 estrella, o 2 si quien lo saca esta en locura
        (WOW_STEAL_FEVER). Se las lleva quien hizo el WOW. Cada nota paga una sola vez, aunque haya varios WOW, y nadie
        baja de 0: con 1 estrella paga 1."""
        state = self.mode_state
        state["last"][slot] = tail[:13]
        state["stars"].setdefault(slot, STARS_START)
        if judge not in (0, 1, 2, 3, 4):
            # 0xFF (255) es paquete de progreso/frase del cliente, no un UY/fallo real.
            return [(187, struct.pack("<HBB", 23, 1, 1) + self._wow_fighter_record(slot, 0, tail))]

        def victim_tail(v):
            prev = state["last"].get(v) or b"\0" * 13
            return struct.pack("<HBHHBfB", 0, prev[2], 0xFFFF, 0, 0xFF, 0.0, 0)

        def thief_tail(t, fever):
            # Quien ya mostro su WOW: solo cambian sus estrellas (del color de su locura). Repetir su juicio y su
            # baile los volveria a dibujar (0x008d7f3a y 0x008d7fae).
            prev = state["last"].get(t) or b"\0" * 13
            return struct.pack("<HBHHBfB", 0, prev[2], 0xFFFF, 0, 0xFF, 0.0, int(fever))

        rivals = [s for s in sorted(self.occupied()) if s != slot]
        steal = state.setdefault("steal", {})     # lo que cobra el WOW actual de cada ladron
        played = state.setdefault("played", {})   # momento de la cancion del ultimo juicio de cada uno
        moment, = struct.unpack_from("<f", tail, 8)
        played[slot] = moment

        def settle():
            # Con este juicio quedan saldados los WOW de esta nota y de las anteriores. Sin esto, dos WOW a la vez
            # dejaban deuda y el siguiente BIEN de uno pagaba el WOW viejo del otro.
            for r in rivals:
                if state["last_judge"].get(r) == 4 and played.get(r, moment) <= moment + WOW_SAME_NOTE_S:
                    credit.setdefault(r, set()).add(slot)

        # credit[ladron] = rivales que ya le pagaron por su WOW actual: un WOW cobra como mucho 1 a cada uno.
        credit = state.setdefault("credit", {})
        if judge == 4:
            state["last_judge"][slot] = 4
            state["charged"][slot] = False
            credit[slot] = set()
            steal[slot] = WOW_STEAL_FEVER if tail[12] else WOW_STEAL
            victims = [
                v for v in rivals
                if state["stars"].get(v, STARS_START) > 0
                and state["last_judge"].get(v) in (0, 1, 2, 3)
                and not state["charged"].get(v, False)
                # Una persona que aun no jugo esta nota no paga por la anterior: pagara con su juicio de esta.
                and (v in self.bots or played.get(v, moment) >= moment - WOW_SAME_NOTE_S)
            ]
            # Los que ya jugaron esta nota (tambien con WOW, o sin estrellas) no le deben nada a este WOW.
            credit[slot].update(v for v in rivals if abs(played.get(v, moment + 1) - moment) < WOW_SAME_NOTE_S)
            settle()
            if victims:
                paid = {v: min(steal[slot], state["stars"].get(v, STARS_START)) for v in victims}
                state["stars"][slot] = min(0xFFFF, state["stars"][slot] + sum(paid.values()))
                records = [self._wow_fighter_record(slot, sum(paid.values()), tail)]
                for v, amount in paid.items():
                    state["stars"][v] -= amount
                    state["charged"][v] = True
                    credit[slot].add(v)
                    records.append(self._wow_fighter_record(v, -amount, victim_tail(v)))
                return [(187, struct.pack("<HBB", 23, 1, len(records)) + b"".join(records))]
            return [(187, struct.pack("<HBB", 23, 1, 1) + self._wow_fighter_record(slot, 0, tail))]

        state["last_judge"][slot] = judge
        state["charged"][slot] = False
        wow_rivals = [r for r in rivals if state["last_judge"].get(r) == 4 and slot not in credit.get(r, set())]
        settle()
        if wow_rivals and state["stars"].get(slot, STARS_START) > 0:
            thief = wow_rivals[0]
            credit.setdefault(thief, set()).add(slot)
            state["stars"].setdefault(thief, STARS_START)
            fever = steal.get(thief, WOW_STEAL) == WOW_STEAL_FEVER
            paid = min(steal.get(thief, WOW_STEAL), state["stars"][slot])
            state["stars"][slot] -= paid
            state["stars"][thief] = min(0xFFFF, state["stars"][thief] + paid)
            state["charged"][slot] = True
            return [(187, struct.pack("<HBB", 23, 1, 2)
                     + self._wow_fighter_record(thief, paid, thief_tail(thief, fever))
                     + self._wow_fighter_record(slot, -paid, tail))]
        return [(187, struct.pack("<HBB", 23, 1, 1) + self._wow_fighter_record(slot, 0, tail))]

    def wow_fighter_score(self, sub, body, slot):
        """Capturar WOW (23). 186 de 20 bytes (0x008d74f7) -> 187 con registros de 24 (0x008d7c2c)."""
        if sub != 1 or len(body) != 20:
            raise ValueError("Juicio de Capturar WOW inválido")
        self.add_score(slot, struct.unpack_from("<I", body, 3)[0])
        return self.wow_fighter_step(slot, body[14], body[7:20])

    def title_score(self, sub, body, slot):
        """Titulo arriba (14). 187 con subcomando 1..4 (un 0 o mas de 4 cierra el cliente, 0x008c4404)."""
        state = self.mode_state
        if sub == 1 and len(body) == 3:
            return [(187, struct.pack("<HBI", 14, 1, state["title"]))]
        if sub == 2 and len(body) in (18, 20):
            # 0x008c4a6f/0x008c4b79 envian 20 bytes (18 utiles + 2 de relleno).
            # 187 sub 2 (0x008c5040, 22 bytes): ... | u8 marca (barra llena) | u16 valor (puntos por barras de 3 WOW).
            is_wow = body[13] == 4
            wows = state["wows"][slot] = state["wows"].get(slot, 0) + is_wow
            points = min(0xffff, wows // 3)
            marca = int(is_wow and wows > 0 and wows % 3 == 0)
            total = self.add_score(slot, struct.unpack_from("<I", body, 3)[0])
            return [(187, struct.pack("<HBBI", 14, 2, slot, total) + body[7:18] + bytes((marca,))
                     + struct.pack("<H", points))]
        if sub == 3 and len(body) == 4:
            # Bola lanzada (0x008c541f): cada jugador lanza tantas bolas como gano en la cancion (su valor, WOW // 3,
            # 0x008c5f76) y manda un 186 sub 3 por bola. El contador de cada puesto solo sube con el eco 187 sub 3
            # (0x008c4938, suma sin comprobar el puesto): sin eco, la bola no cuenta en ninguna pantalla.
            target = body[3]
            if (target not in self.occupied() or target == slot or state.get("winner_sent")
                    or state["thrown"].get(slot, 0) >= state["wows"].get(slot, 0) // 3):
                return []
            state["thrown"][slot] = state["thrown"].get(slot, 0) + 1
            state["votes"][target] = state["votes"].get(target, 0) + 1
            return [(187, struct.pack("<HBB", 14, 3, target))]
        if sub == 4 and len(body) == 3:
            # Fin de la votacion de este cliente (0x008c4ce0): el ganador sale cuando terminaron todos (o al
            # vencer el plazo que lleva rooms.py), no con el primero: si no, se perdian los votos de los demas.
            if state.get("winner_sent"):
                return []
            state["closing"].add(slot)
            return self.title_close() if self.title_ready() else []
        raise ValueError(f"Subcomando de Titulo no implementado: {sub}")

    def title_ready(self):
        """Todos los humanos que siguen en la sala terminaron de votar."""
        state = self.mode_state
        return self.mode == 14 and not state.get("winner_sent") and bool(state.get("closing")) and set(self.humans) <= state["closing"]

    def title_close(self):
        """187 sub 4 con el ganador, una sola vez por partida."""
        if self.mode_state.get("winner_sent"):
            return []
        self.mode_state["winner_sent"] = True
        return [(187, struct.pack("<HBB", 14, 4, self.title_winner()))]

    def title_winner(self):
        """Gana quien recibio mas bolas. Con empate el cliente pasa por ResultScore, que resalta a los empatados con
        su puntuacion (0x0076d68c, 0x0076c996), y despues muestra el premio del ganador que mande el servidor: se
        desempata por puntuacion (inferido) y, si sigue igual, por el puesto mas bajo. Sin bolas, 255 (nadie)."""
        occupied = self.occupied()
        votes = {s: n for s, n in self.mode_state.get("votes", {}).items() if s in occupied and n > 0}
        if not votes:
            return 0xFF
        return max(votes, key=lambda s: (votes[s], self.slot_score(s), -s))

    def fam_score(self, sub, body, slot):
        """Batalla Fam (22): 3 rondas de supervivencia por equipos. Receptor 187 en 0x008d3bd1."""
        state = self.round_state
        everyone = set(self.humans)
        if sub == 2 and len(body) == 3:
            # Listo para la ronda: la cancion solo arranca con el 187 sub 2 (0x008cfca9).
            state["ready"].add(slot)
            if not everyone <= state["ready"]:
                return []
            state["ready"].clear()
            return [(187, struct.pack("<HB", 22, 2))]
        if sub == 3 and len(body) == 18 and (body[13] <= 4 or body[9:11] == b"\xff\xff"):
            value, = struct.unpack_from("<I", body, 3)
            total = self.add_score(slot, value)
            team = self.teams.get(slot, 0)
            if team in (1, 2):
                state["points"][team] = min(0xffffffff, state["points"][team] + value)
            # 0x008d2cdc: ronda completa (0) | puntos rojo | puntos azul | victorias | n | registro de 17
            # bytes (puesto, total, combo, baile, mision, juicio, tiempo, 1 = vivo: sin el no se ve el juicio).
            return [(187, struct.pack("<HBBIIBBB", 22, 3, 0, state["points"][1], state["points"][2], state["wins"][1], state["wins"][2], 1)
                     + bytes((slot,)) + struct.pack("<I", total) + body[7:18] + bytes((SURVIVAL_ALIVE,)))]
        if sub == 4 and len(body) == 3:
            # Notas de la ronda terminadas. Cuando terminan todos gana la ronda el equipo con mas puntos
            # (regla propia). En la ultima ronda un empate se lo lleva quien tenga mas puntos en total.
            state["done"].add(slot)
            if not everyone <= state["done"]:
                return []
            state["done"].clear()
            state["round"] += 1
            red, blue = state["points"][1], state["points"][2]
            winner = 1 if red > blue else 2 if blue > red else 0
            if not winner and state["round"] >= FAM_ROUNDS:
                totals = {t: sum(self.scores.get(s, 0) for s in self.humans if self.teams.get(s) == t) for t in (1, 2)}
                winner = 2 if totals[2] > totals[1] else 1
            if winner:
                state["wins"][winner] += 1
            if state["round"] >= FAM_ROUNDS and max(state["wins"].values()) < 2:
                state["wins"][winner or 1] = 2
            state["points"] = {1: 0, 2: 0}
            return [(187, struct.pack("<HBBBB", 22, 4, winner, state["wins"][1], state["wins"][2]))]
        raise ValueError(f"Subcomando de Batalla Fam no implementado: {sub}")

    def queue_pair(self, slot, key, record):
        """Guarda la jugada hasta que llegue la del compañero (misma nota en el 15, siguiente salto en el 19)."""
        team = self.teams.get(slot, 0)
        if team not in self.pair_state:
            raise ValueError("Jugador sin pareja en esta partida")
        packets = []
        pending = self.pending.get(team)
        if pending is not None and (pending["key"] != key or slot in pending["records"]):
            packets.extend(self.flush_pair(team))
            pending = None
        if pending is None:
            pending = self.pending[team] = {"key": key, "records": {}, "since": time.monotonic()}
        pending["records"][slot] = record
        if set(pending["records"]) >= set(self.pair_members(team)):
            packets.extend(self.flush_pair(team))
        return packets

    def flush_stale(self, max_age=PAIR_FLUSH_S, now=None):
        now = time.monotonic() if now is None else now
        packets = []
        for team, pending in list(self.pending.items()):
            if now - pending["since"] >= pending.get("wait", max_age):
                packets.extend(self.flush_pair(team))
        return packets

    def flush_pair(self, team):
        """187 de una pareja. Solo puestos con jugador: un puesto vacio cierra el cliente."""
        if self.mode == 27:
            return self.tournament_close()
        pending = self.pending.pop(team, None)
        records = sorted((s, r) for s, r in (pending or {"records": {}})["records"].items() if s in self.humans)
        if not records:
            return []
        state = self.pair_state[team]
        if self.mode == 15:
            wows = sum(1 for _, (_, judge, _) in records if judge == 4)
            if state["state"] == 0:
                state["wows"] = min(BEAT_TIME_WOWS, state["wows"] + wows)
                if state["wows"] >= BEAT_TIME_WOWS:
                    state.update(state=1, left=BEAT_TIME_NOTES, together=0)
            else:
                state["together"] = state["together"] + 1 if wows >= 2 else 0
                if state["state"] == 1 and state["together"] >= SPECIAL_PAIR_WOWS:
                    state["state"] = 2
                state["left"] -= 1
                if state["left"] <= 0:
                    state.update(state=0, wows=0, together=0)
            points = min(0xffffffff, sum(self.scores.get(s, 0) for s in self.pair_members(team)))
            # Receptor 0x00893376: lista 1 de 6 bytes y lista 2 de 16 (Beat acumulado al final).
            body = struct.pack("<HBH", 15, 1, pending["key"]) + struct.pack("<BBIB", 1, team, points, state["state"])
            body += bytes((len(records),)) + b"".join(
                bytes((s,)) + struct.pack("<I", self.scores[s]) + lane + bytes((judge,)) + moment
                + struct.pack("<H", min(0xffff, self.pair_beat.get(s, 0))) for s, (lane, judge, moment) in records)
            return [(187, body)]
        # Salta salta. Receptor 0x0088ac2b: c = cuantos saltaron bien (2 = salto sincronizado).
        together = sum(ok for _, (_, ok) in records)
        state["streak"] = state["streak"] + 1 if together else 0
        factor = 2 if state["streak"] >= JUMP_FEVER else 1
        for s, (_, ok) in records:
            if ok:
                self.add_score(s, JUMP_POINTS * factor)
        points = min(0xffffffff, sum(self.scores.get(s, 0) for s in self.pair_members(team)))
        body = struct.pack("<HBH", 19, 1, 0) + struct.pack("<BBBIH", 1, team, together, points, min(0xffff, state["streak"]))
        body += bytes((len(records),)) + b"".join(bytes((s,)) + struct.pack("<H", move) + bytes(4) for s, (move, _) in records)
        return [(187, body)]

    def survival_wow(self, slot, judge):
        """Sobrevivencia (8): cuenta un WOW (juicio 4) de quien toco la nota. Se cuentan las mismas notas
        que suman puntos (humanos y bots, cada nota una sola vez)."""
        if self.mode == 8 and judge == 4:
            wows = self.mode_state["wows"]
            wows[slot] = wows.get(slot, 0) + 1

    def team_wows(self, team):
        """WOW de un equipo: los de sus jugadores, como team_total con los puntos (u8 en el 180)."""
        wows = self.mode_state.get("wows", {})
        return min(255, sum(wows.get(s, 0) for s, t in self.teams.items() if t == team))

    def survival_state(self, slot, judge):
        """SURVIVAL_OUT desde que un jugador queda eliminado (Miss seguidos, regla propia); si no, SURVIVAL_ALIVE."""
        state = self.mode_state
        if slot in state["out"]:
            return SURVIVAL_OUT
        if judge > 4:
            return SURVIVAL_ALIVE            # sin nota que juzgar: ni falla ni corta la racha de fallos
        state["misses"][slot] = state["misses"].get(slot, 0) + 1 if judge == 0 else 0
        if state["misses"][slot] < SURVIVAL_MISSES:
            return SURVIVAL_ALIVE
        state["out"].add(slot)
        return SURVIVAL_OUT

    def next_human(self, slot):
        humans = sorted(self.humans)
        return next((s for s in humans if s > slot), humans[0])

    def bomb_give(self, slot, previous):
        # 151 (0x0087e1dc): portador | anterior (0xFF = ninguno) | 0 | 5 bytes sin uso.
        self.mode_state.update(carrier=slot, since=time.monotonic(), exploded=None)
        return [(151, bytes((slot, previous if previous in self.humans else 0xFF, 0)) + bytes(5))]

    def bomb_step(self, slot, judge):
        """Quien lleva la bomba. Con un WOW la pasa al siguiente; con otro juicio el cliente ya la ve
        explotar con el 154 y aqui se le quita el BOMB_PENALTY de la puntuacion (reglas propias)."""
        state = self.mode_state
        if self.mode != 4 or not self.humans:
            return []
        carrier = state.get("carrier")
        now = time.monotonic()
        if carrier not in self.humans:
            return self.bomb_give(sorted(self.humans)[0] if carrier is None else self.next_human(carrier), carrier)
        if state["exploded"] is not None:
            return self.bomb_give(self.next_human(carrier), carrier) if now - state["exploded"] >= BOMB_RESPAWN_S else []
        if slot == carrier and judge != 255:
            if judge == 4:
                return self.bomb_give(self.next_human(carrier), carrier)
            self.scores[slot] = int(self.scores[slot] * (1 - BOMB_PENALTY))
            state["exploded"] = now
            return []
        if now - state["since"] >= BOMB_PASS_S:
            return self.bomb_give(self.next_human(carrier), carrier)
        return []

    def survival_score(self, slot, score, tail, alive_state=SURVIVAL_ALIVE):
        # 0x8b8133: cabecera 12 y registros de 17 bytes (máximo 8).
        # u8 0 | u32 puntos rojo | u32 puntos azul | u8 WOW rojo | u8 WOW azul | u8 registros. Los WOW van al
        # contador CRndTeamSurvival::TeamWow (0x00901ff3; lo lee 0x0075f286), el cliente lanza su efecto
        # cuando suben (0x008b81e1) y al terminar gana el equipo con mas WOW y, si empatan, el de mas
        # puntos (0x008b6c7f). Es un u8: se manda hasta 255.
        header = struct.pack("<BIIBBB", 0, self.team_total(1), self.team_total(2),
                             self.team_wows(1), self.team_wows(2), 1)
        return header + bytes((slot,)) + struct.pack("<I",score) + tail[:11] + bytes((alive_state,))

    def bot_judge(self, slot, profile):
        """Una nota de bot: sortea el juicio con su precision y suma combo, racha de WOW y puntos."""
        judge = 4 if self.rng.randrange(100) < profile["accuracy"] else self.rng.randrange(4)
        self.bot_combos[slot] = self.bot_combos[slot] + 1 if judge >= 2 else 0
        self.bot_wows[slot] = self.bot_wows.get(slot, 0) + 1 if judge == 4 else 0
        points = (0, 300, 600, 850, 1000)[judge]
        self.bot_scores[slot] = min(0xffffffff, self.bot_scores[slot] + points)
        return judge, points

    def tick_bots(self, now=None):
        if not self.started or self.bot_clock is None or not self.bots:
            return []
        if self.mode not in BOT_MODES or self.mode in (20, 27):
            # Rodolfo (20) y Torneo (27): los bots contestan a la vez que los humanos (rodolfo_note, tournament_bots).
            return []
        song = self.songs[self.song_id]
        elapsed = (time.monotonic() if now is None else now) - self.bot_clock
        interval = 240.0 / max(1, float(song["BPM"]))
        start = max(0, float(song.get("StartDelayTime", 0)))
        limit = min(elapsed, float(song.get("Second", 600)))
        packets = []
        # Programación propia por compases, independiente de las pulsaciones humanas.
        while start + (self.bot_step + 1) * interval <= limit:
            self.bot_step += 1
            moment = start + self.bot_step * interval
            for slot, profile in self.bots.items():
                if self.mode == 12:
                    state = self.mode_state
                    if state.get("wait_for_round"):
                        cur = time.monotonic() if now is None else now
                        if cur < state.get("wait_deadline", 0.0):
                            continue
                        state["wait_for_round"] = None
                    cycle_len, red_slot, blue_slot = self._ace_cycle_slots()
                    if not cycle_len or slot not in (red_slot, blue_slot):
                        continue
                before = self.bot_scores[slot]
                judge, points = self.bot_judge(slot, profile)
                # Dance 1 aparece en juicios capturados del cliente; en Batalla Grupal note_id es base 1 (0x008b4f75).
                tail = struct.pack("<HhhBf", 0, 1, 1 if self.mode in (2, 7) else 0, judge, moment)
                if self.mode == 30:
                    packets.append((187,self.monster_score(slot,self.bot_scores[slot],1,judge,moment)))
                elif self.mode == 29:
                    packets.append((187, struct.pack("<HBBfIIHHB", 29, 1, slot, moment,
                        self.bot_scores[slot], self.bot_wows[slot], 1, 0, judge)))
                elif self.mode == 14:
                    state = self.mode_state
                    add_wow = int(judge == 4 and self.bot_step % 4 == 0)
                    wows = state["wows"].get(slot, 0) + add_wow
                    state["wows"][slot] = wows
                    title_pts = min(0xffff, wows // 3)
                    marca = int(bool(add_wow) and wows > 0 and wows % 3 == 0)
                    packets.append((187, struct.pack("<HBBIHHHBfBH", 14, 2, slot, self.bot_scores[slot],
                        0, 1, 0, judge, moment, marca, title_pts)))
                elif self.mode == 13:
                    beat_time = self.bpp_step(judge, slot)
                    self.bpp_add_beat(slot, judge, beat_time)
                    packets.append((187, struct.pack("<HBBIHHHBfBH", 13, 2, slot, self.bot_scores[slot],
                        0, 1, 0, judge, moment, beat_time, self.pair_beat.get(slot, 0))))
                elif self.mode == 12:
                    packets.extend(self.ace_note(slot, before, self.bot_scores[slot], judge, struct.pack("<f", moment)))
                elif self.mode == 21:
                    if self.mode_state.get("result") is None:
                        packets.append((187, struct.pack("<HBBIHHHBf", 21, 5, slot, self.bot_scores[slot],
                            0, 0xFFFF, 0, judge, moment)))
                elif self.mode == 23:
                    state = self.mode_state
                    fever_left = state["bot_fever"].get(slot, 0)
                    if fever_left > 0:
                        state["bot_fever"][slot] = fever_left - 1
                        bot_gauge = 100 if fever_left > 1 else 0
                        if fever_left == 1:
                            state["bot_gauge"][slot] = 0
                    else:
                        g = state["bot_gauge"].get(slot, 0)
                        g = min(100, g + (5 if judge == 4 else 3 if judge == 3 else 0))
                        state["bot_gauge"][slot] = g
                        bot_gauge = g
                        if g >= 100:
                            state["bot_fever"][slot] = 5
                    # En locura (medidor lleno) su WOW cobra lo mismo que el de una persona.
                    bot_tail = struct.pack("<HBHHBfB", 0, bot_gauge, 0xFFFF, 1, judge, moment, int(fever_left > 0))
                    packets.extend(self.wow_fighter_step(slot, judge, bot_tail))
                elif self.mode == 8:
                    self.survival_wow(slot, judge)
                    packets.append((180, self.survival_score(slot, self.bot_scores[slot], tail)))
                elif self.mode in (2, 7):
                    packets.append((135, self.team_score(slot, self.bot_scores[slot], tail)))
                else:
                    packets.append((73, struct.pack("<BIHBhhBfH", slot, self.bot_scores[slot], 0,
                        min(255, self.bot_combos[slot]), 1, 0, judge, moment, 0)))
        return packets

    def room_info(self):
        from servidor.comun.protocol import encode_room_info
        return encode_room_info(1, self.room_name, int(any(self.password)), self.password, self.theme_id, map_id=self.power_sn)

    def update_room(self, body):
        # Emisores 0x0053289a, 0x00535ac1 y 0x005371fd: selector 2,
        # nombre fijo20, privado(0/1), clave8 y tema4. No es CREATE_ROOM variable.
        from servidor.comun.protocol import CREATE_ROOM_PASSWORD_SIZE, normalize_room_password
        if len(body) != 34 or body[0] != 2:
            raise ValueError("Edicion de sala: se esperan selector 2 y 34 bytes")
        name = body[1:21].split(b"\0", 1)[0]
        if not name or len(name) > 19 or body[21] not in (0, 1):
            raise ValueError("Nombre vacio/largo o estado de contraseña invalido")
        if self.started:
            raise ValueError("No se puede editar la sala durante la partida")
        self.room_name = name
        self.password = bytes(CREATE_ROOM_PASSWORD_SIZE) if body[21] == 0 else normalize_room_password(body[22:30])
        self.theme_id = struct.unpack_from("<I", body, 30)[0]
        return self.room_info()

    def handle(self, identifier, body, slot=0):
        self.only_sender = []
        if identifier == 186:
            return self.mode_score(body, slot)
        if identifier == 111:
            allowed = PAIR_TEAMS if self.mode in PAIR_MODES else (1, 2)
            if len(body) != 1 or body[0] not in allowed or self.started:
                raise ValueError("Cambio de equipo inválido o durante partida")
            if self.mode == 21 and sum(1 for s in self.humans if s != slot and self.teams.get(s) == body[0]) >= LADDER_TEAM_MAX:
                raise ValueError("Ese equipo ya tiene 4 jugadores")
            if self.mode in PAIR_MODES and len(self.pair_members(body[0], slot)) >= 2:
                raise ValueError("Esa pareja ya está completa")
            self.teams[slot] = body[0]
            return [(112, bytes((slot, body[0])))]
        if identifier == 179:
            # El juicio indexa sin comprobar las tablas del receptor (0x008b835f, 0x008b838a): solo 0..4, salvo con
            # baile -1, que el receptor no dibuja.
            if len(body) != 15 or not self.started or self.mode != 8 or (body[10] > 4 and body[6:8] != b"\xff\xff"):
                raise ValueError("Juicio de supervivencia inválido")
            total = self.add_score(slot, struct.unpack_from("<I",body)[0])
            self.survival_wow(slot, body[10])
            tail = body[4:]
            if slot in self.mode_state["out"]:
                # Ya eliminado: sigue mandando notas (0x008b612c no mira si esta vivo) pero su avatar se queda en la
                # animacion de derrota (CGameEvent_TeamSurvival_Suffer). Con baile -1 el receptor se salta el
                # registro entero (0x008b82f3): ni baila ni sale su juicio. Los puntos del equipo van en la cabecera.
                tail = tail[:2] + b"\xff\xff" + tail[4:]
            return [(180, self.survival_score(slot, total, tail, self.survival_state(slot, body[10])))]
        if identifier == 134:
            if len(body) != 17 or not self.started:
                raise ValueError("Juicio de equipo inválido")
            self.human_combos[slot] = body[6]
            total = self.add_score(slot, struct.unpack_from("<I", body)[0])
            # El 135 no lleva el u8 combo (byte 6) del 134: sin quitarlo todo queda corrido un byte y
            # el carril sale con basura (0x008b4d21 indexa con el sin comprobar).
            return [(135, self.team_score(slot, total, body[4:6] + body[7:16], body[16] if self.mode == 7 else 0))]
        if identifier == 149:
            # CBombEvent_ReqBombMission: pasada su espera, cada cliente manda el 149 vacio (0x009131a7) para pedir la
            # bomba. El primero que llega la reparte; los demas no cambian nada.
            if body or not self.started or self.mode != 4:
                raise ValueError("Peticion de bomba invalida")
            state, carrier = self.mode_state, self.mode_state.get("carrier")
            if not self.humans:
                return []
            if carrier is None:
                return self.bomb_give(sorted(self.humans)[0], None)
            if carrier not in self.humans or state["exploded"] is not None:
                return self.bomb_give(self.next_human(carrier), carrier)
            return []
        if identifier == 153:
            # Revientate bomba (0x0087e0f0): el 72 sin los tres ultimos bytes. 154 (16 bytes, 0x0087dd43):
            # puesto | u32 total | el resto. Quien lleva la bomba (151) lo decide bomb_step.
            if len(body) != 15 or not self.started or self.mode != 4:
                raise ValueError("Juicio de bomba inválido")
            lane, key, judge = struct.unpack_from("<HHB", body, 6)
            if judge != 255 and (judge > 4 or (lane != 0xFFFF and key == 0)):
                # El receptor indexa sin comprobar el juicio (0x0087dd6a) y la nota (key*4-4, 0x0087df82).
                raise ValueError("Juicio de bomba inválido")
            total = self.add_score(slot, struct.unpack_from("<I", body)[0])
            return [(154, bytes((slot,)) + struct.pack("<I", total) + body[4:15])] + self.bomb_step(slot, body[10])
        if identifier == 163:
            # Fiesta de encuentros (0x0089e090): 17 bytes. 164 (22, 0x0089fae5): puesto | total | el resto
            # | tipo 2 (asigna el total) | pareja 0xFF | u32 bonus 0. Las elecciones (165) van por la sala.
            if len(body) != 17 or not self.started or self.mode != 5:
                raise ValueError("Juicio de Fiesta de encuentros inválido")
            total = self.add_score(slot, struct.unpack_from("<I", body)[0])
            return [(164, bytes((slot,)) + struct.pack("<I", total) + body[4:15] + bytes((2, 0xFF)) + bytes(4))]
        if identifier == 38:
            if body == b"\x01":
                return [(39, self.room_info())]
            return [(39, self.update_room(body))]
        if identifier == 47:
            return [(48, encode_chat(body, self.character_name, slot))]
        if identifier == 72:
            return self.score_packets(body, slot=slot)
        if identifier == 74:
            return self.score_packets(body, bonus=True, slot=slot)
        if identifier == 80 and not body:
            return [(81, self.finish())]
        if identifier == 84 and not body and self.final_result is not None:
            # 0x00860089 registra 85 -> 0x00861a85. No lee el cuerpo;
            # cierra resultados y continua las tareas de regreso a la sala.
            return [(85, b"")]
        if identifier == 68:
            old_mode = self.mode
            packets = [(69, self.change(body))]
            if self.mode != old_mode and self.mode in PAIR_MODES:
                packets.extend(self.assign_pairs())
            elif self.mode != old_mode and self.mode in TEAM_MODES:
                packets.extend(self.assign_teams())
            return packets
        if identifier == 42 and not body:
            return self.start()
        if identifier == 70 and not body:
            return [(71, struct.pack("<I", self.seed))]
        if identifier == 89 and not body:
            # 0x00858af4 omite cuatro bytes y avanza el arranque del escenario.
            if self.started and self.bot_clock is None:
                self.bot_clock = time.monotonic()
            if self.started and self.mode == 21:
                return [(90, bytes(4)), *self.ladder_intro(slot)]
            if self.started and self.mode == 23:
                return [(90, bytes(4)), *self.wow_fighter_intro(slot)]
            return [(90, bytes(4))]
        if identifier == 45 and len(body) == 4:
            if (self.started and self.mode == 12 and self.bot_step == 0 and not self.mode_state.get("clock_synced")
                    and not self.mode_state.get("latency_shifted")):
                # Una sola vez: si cada 45 lo empujara, los bots no arrancarian hasta la primera nota humana.
                self.mode_state["latency_shifted"] = True
                self.bot_clock = time.monotonic() + 5.0
            return [(46, body)]
        if identifier == 201 and not body and self.started:
            # 0x00535be6: confirmacion sin cuerpo al terminar la carga de musica.
            return [(202, b"")]
        if identifier == 159 and len(body) == 1:
            # 0x00531807: grupo, slot y estado de carga/accion.
            # El propio estado y el de los bots; el de los demas humanos llega por su conexion.
            return [(160, bytes((0, s)) + body) for s in [slot, *sorted(self.bots)]]
        if identifier == 749 and len(body) == 3 and body[0] == 2:
            # 0x00531943: selector, tick, cantidad y pares (slot, ping).
            slots = sorted(self.occupied())
            return [(750, b"\x02" + body[1:3] + bytes((len(slots),)) + b"".join(struct.pack("<BH", s, 0) for s in slots))]
        if identifier == 40 and len(body) == 1:
            # 0x00537ee2: resultado, slot, identificador de personaje.
            return [(41, struct.pack("<BBI", 1, slot, self.humans[slot]["account"]))]
        if identifier == 56 and len(body) == 12:
            # Receptor 0x0054170d: dos bytes (grupo y slot) y los tres uint32 del original.
            return [(57, bytes((0, slot)) + body)]
        if identifier == 36 and not body:
            # Receptor 0x00542ee4: resultado distinto de 1 toma la rama de rechazo y no mueve
            # a nadie de slot, asi que no se corrompe la sala.
            return [(37, bytes(5))]
        # 0x005354c5: slot y grupo preceden los 20 bytes originales de movimiento.
        if identifier == 49 and len(body) == 20:
            # El receptor lee (grupo, puesto): el primer byte es el grupo (0x0053559c).
            return [(50, bytes((0, slot)) + body)]
        return None
