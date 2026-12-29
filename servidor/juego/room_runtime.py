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

from servidor.juego import scoring, semilla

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
SURVIVAL_WAIT_S = 1.0    # Sobrevivencia (8): espera a los de pie que faltan por mandar la secuencia
# Ultimo byte de cada registro del 180 (8, 0x008b83a7) y del 187 sub 3 (22, 0x008d2fd5): con 1 el cliente escribe
# "생존" (sigue vivo) y dibuja el juicio; con 2, "탈락" (eliminado), lo tumba y dibuja el juicio de esa nota. Con
# cualquier otro valor NO dibuja el juicio de nadie, ni el propio.
SURVIVAL_ALIVE, SURVIVAL_OUT = 1, 2
# Tercera tanda (reglas propias):
DUEL_NOTES = 4           # Batalla de puntaje (12): frases/compases de los duelistas por cruce (~5-6 s)
BPP_BEAT_WOWS = 3        # Mucho Beat (13): WOW que llenan la barra y activan Hora Beat (0x0095b4fa)
# Mucho Beat (13): Beat de cada WOW y de cada BIEN, al azar entre los dos valores (ambos incluidos), con el generador
# de la sala, y tope de Beat por cancion. Solo se gana en Hora Beat, como en el cliente (0x00873d43); las cantidades son
# regla pedida por el equipo. Se cambian en server.json o con LR_BEAT_* (servidor/comun/server_config.py).
BEAT_REWARD_MIN = 20
BEAT_REWARD_MAX = 30
BEAT_GOOD_MIN = 10
BEAT_GOOD_MAX = 15
# Baile 1:1 (16): secuencias que dura cada pelea. Todos mandan un juicio por secuencia, peleen o no (0x00904d0a), y solo
# cuentan los de los dos luchadores. Inferido, el cliente no trae la regla: el marcador de los equipos solo se llena al
# cerrar la pelea (0x008c052a), el cierre deja un juicio pendiente por puesto (0x008c02ff) y el empate no enseña nada y
# siguen los mismos. Tras cada victoria el cliente gasta una secuencia sin notas en cambiar de sitio (0x008c02eb): con una
# secuencia por pelea, media cancion quedaria sin notas; con 4, como mucho una de cada cinco.
FIGHT_SEQUENCES = 4
FIGHT_WAIT_S = 1.0       # espera a los que faltan por juzgar: entre el juicio y la secuencia siguiente hay 1,45 s o mas
# Rodolfo (20), PARAM\EventModeRoundCount.slk: TOTAL_ROUND = 4 y ROUNDRATE_1..4. La barra de cada ronda se
# llena con los WOW de todos; su objetivo es max(1, (compases - 2) * ROUNDRATE * jugadores / 100) (0x0086d697).
# Sin parar (17) y Sin parar de locura (18), CGameController_Classic: los puntos de cada nota pasan por la
# regla del modo (0x0086d9ec). La del 17 (5) es puntos * (ronda + 1) (0x009030b7): el 186 ya llega con x1/x2/x3.
# La del 18 (6) los deja igual (0x009030b0) aunque el 18 dibuja siempre "x3" (0x008a75fa), y su contador propio
# solo cambia con el total del 187 (0x008a8664): el x3 lo pone el servidor (inferido). Sobre cada flecha el cliente
# dibuja sus puntos seguidos de "x3" (0x008a6dbc, 0x00779533), igual que en el 17, donde si los multiplica. En el 17
# el bono de combo queda fuera del multiplicador (se suma despues, 0x00903216); en el 18 llega junto y va dentro. El
# cartel «Puntajes x3» que sale un momento en cada parte es solo una imagen (0x008a7311): el x3 vale toda la partida.
NONSTOP_FACTOR = {17: 1, 18: 3}
ROUND_TOTAL = 4
ROUND_RATES = (30, 30, 40, 40)
# Monstruo (30). Un juicio por jugador y secuencia; las secuencias son las de songs.json ("Length"), 24 en una
# cancion normal. Ninguna tabla del cliente trae la vida ni el daño: reglas propias, ajustables aqui.
MONSTER_HP = {1: 8000, 2: 11000, 3: 14000}   # vida por nivel, por cada jugador y secuencia de la cancion
MONSTER_DAMAGE = {0: 0, 1: 2000, 2: 6000, 3: 10000, 4: 20000}  # UY, MAL, NORMAL, BIEN, WOW
MONSTER_SEQUENCES = 24                       # si la cancion no dice cuantas tiene
# Combo del grupo al cerrar una secuencia: todos WOW suma 1; si solo algunos sacan WOW suma esto (0 = se
# mantiene, regla pedida); si nadie saca WOW vuelve a 0.
MONSTER_COMBO_MIXED = 0
MONSTER_IDS = range(1, 5)        # MonsterInfo.slk: 4 jefes
MONSTER_LEVELS = range(1, 4)
MONSTER_COST = {1: 100, 2: 500, 3: 1000}  # MonsterInfo.slk Cost_Easy/Normal/Hard (Beat por jugador)
MONSTER_HEARTS = 5                        # MonsterInfo.slk Cost_Heart: segunda carta sin ser el 1.º
# Juicios que provocan el ataque del jefe contra quien los saca (regla pedida): UY y MAL. El arma es la de cada
# jefe (MonsterInfo.slk: 1 Oveja bomba, 2 Trampa de Arhi, 3 Lalabit del Caos, 4 Oso polar).
MONSTER_ATTACK_JUDGES = (0, 1)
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
# Escenario amistoso (9): la estrella de cada pareja se dibuja con medidor / 100 (0x007616dd). Se llena con 6 WOW de
# la pareja (regla pedida); los demas juicios la dejan igual. Llena, da el tiempo de amistad y vuelve a empezar.
FRIENDSHIP_WOWS = 6
# Parejas al ataque (15) y Salta salta (19) envian 186 y esperan un 187 con la pareja junta: el corazon de la
# pareja (15) y el salto sincronizado (19) solo salen si los dos van en el mismo 187.
# Lo que espera una jugada a las demas de la misma secuencia. En las capturas dos clientes iban separados 1,3 s y
# entre juicios pasan 4 s o mas. En el 15 solo espera el WOW, que es lo unico que puede hacer crecer el corazon; en el
# 19 no se nota: el personaje salta mas tarde, en un momento fijo de la secuencia (0x008882cb, 0x0088a7d8).
PAIR_FLUSH_S = 2.0
# Segundos que el escenario de estos modos espera de mas entre el 46 y la cancion (su presentacion):
# Titulo arriba 0x008c441c y Escalera del destino 0x00899267.
SONG_LEAD_S = {14: 11.0, 21: 10.0}
# El corazon de la pareja tiene 3 tamaños en el cliente (0x0089285d).
PAIR_HEART_MAX = 3
# Estado de la pareja en el 15 (0 normal, 1 tiempo de Beat, 2 tiempo de Beat especial). Lo decidia el
# servidor original y el cliente no trae la regla: propuesta, ajustable.
BEAT_TIME_WOWS = 7          # WOW de la pareja para entrar en tiempo de Beat (el medidor del cliente se llena con 7)
BEAT_TIME_NOTES = 16        # notas que dura en Equipo Pang Pang (25)
PAIR_BEAT_SEQUENCES = 8     # secuencias que dura en Parejas al ataque (15)
BEAT_PER_PACKET_MAX = 20    # Beat que el cliente dice haber ganado en una nota (lo calcula el)
BONUS_BEAT_MAX = 500        # Beat extra por canción como mucho
# Salta salta: puntos de cada salto con exito segun la mision. Las pantallas de mision del cliente lo dicen: en la 1 y
# la 2, "ganaste 1, ganaron 2"; en la 3, 2 y 4; y en el tiempo combo se duplica. El marcador solo sabe dibujar
# ganancias de 1, 2, 4 y 8 (0x0077e467). El tiempo combo empieza con 6 saltos seguidos (0x0088acec).
JUMP_POINTS = {1: 1, 2: 1, 3: 2}
JUMP_FEVER = 6
# El 186 del 19 no dice de que salto es. Entre dos saltos pasa una secuencia entera: uno que llega antes de esto es el
# mismo repetido.
JUMP_MIN_S = 1.0


def encode_chat(body, character_name, slot=0, group=0):
    # 0x0040d222: tipo, grupo, slot, nombre fijo de 20 bytes, largo y texto. El slot elige sobre que
    # personaje sale el bocadillo: con 0 todo lo decia el dueño de la sala.
    if len(body) < 2 or body[0] not in (0, 1) or not 1 <= body[1] <= 120 or len(body) != body[1] + 2:
        raise ValueError("Chat invalido: tipo, longitud o texto fuera de rango")
    name = character_name.split(b"\0", 1)[0][:19].ljust(20, b"\0")
    return bytes((body[0], group, slot)) + name + body[1:]


# Eleccion de cancion del 68/69 (byte 9): 0 = concreta (0x005447cf), 1 = al azar entre todas (0x0053d856).
SONG_RANDOM_ALL = 1
# BPM que pone el cliente cuando no se elige (0x0053d663); su maximo, 310, se lee como 500 (0x0053d894).
BPM_ALL, BPM_OPEN = (70, 310), 500


def star_groups(level):
    """Valores del byte 10 (filtro de estrellas) en los que entra una cancion, como 0x00407d4e: 0 = todas, 1..10 =
    esa dificultad y 11..14 = de dos en dos desde 3-4."""
    groups = {0}
    if 1 <= level <= 10:
        groups.add(level)
        if level >= 3:
            groups.add(11 + (level - 3) // 2)
    return groups


PING_SCALE_MS = 500


def room_ping_reply(body, pings):
    """750 sub 2: la latencia de cada puesto, para sus barritas de senal (PingState/net01..05).

    Cada cliente manda en su 749 [2][u16] su propia latencia en ms (en prod: 78, 88, 100, 188...). Receptor 0x00531943:
    [2][u16 escala][n] y n pares (puesto, latencia); la entrada i se aplica al puesto i del grupo 0 (0x806ce4(0, i)) solo
    si su byte de puesto es i, asi que van los ocho en orden (los vacios el cliente los salta). Guarda la latencia en
    +0x11 y la escala en +0x13. 0x00549a2a dibuja k barras (1 roja .. 5 verdes) con la primera k tal que
    latencia >= escala - k * (escala // 5), o ninguna. Con escala 500: 5 barras por debajo de 100 ms, 4 hasta 199,
    3 hasta 299, 2 hasta 399 y 1 desde 400. Antes iba latencia 0 con la escala del pedido (104 en prod): no salia
    ninguna barra. Mas de la escala lo trata aparte 0x00540601 (aviso de red al empezar): se corta en la escala. El
    cliente acepta hasta 28 bytes (ocho puestos): en el Beat Lounge los puestos 8..15 no tienen barrita."""
    return b"\x02" + struct.pack("<HB", PING_SCALE_MS, 8) + b"".join(
        struct.pack("<BH", s, min(int(pings.get(s, 0)), PING_SCALE_MS)) for s in range(8))


class RoomSession:
    def __init__(self, catalog, mode=1, songs_path=None, character_name=b"Jugador", level=1, results=None, experience=1, room_name=b"Sala local", password=bytes(8), theme_id=0, bot_count=0, bot_profiles=None, account=1, beat_reward=None, score_config=None, beat_good=None, beat_cap=None):
        self.account = account
        self.scoring = score_config or scoring.NEUTRAL
        self.beat_reward = tuple(beat_reward or (BEAT_REWARD_MIN, BEAT_REWARD_MAX))
        self.beat_good = tuple(beat_good or (BEAT_GOOD_MIN, BEAT_GOOD_MAX))
        if not all(0 <= low <= high for low, high in (self.beat_reward, self.beat_good)):
            raise ValueError("Beat por evento: el minimo no puede ser mayor que el maximo")
        self.beat_cap = BONUS_BEAT_MAX if beat_cap is None else beat_cap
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
        # Entrada elegida en la lista de canciones: 0 = una concreta, 1 = al azar entre todas, 2 o mas = al azar
        # dentro de la lista n-2. La sala nace al azar entre todas, con una cancion real ya sorteada.
        self.song_id = self.draw_song()
        self.song_drawn = True
        self.seed = semilla.nueva()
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
        self.judge_tally = {}   # {slot: {juicio: cantidad}}: el desempeño que paga el Beat (rewards.performance)
        self.reset_scoring()
        if mode in PAIR_MODES:
            self.teams[0] = 1
        # Estado de cada pareja durante la partida: {equipo: {"gauge": 0..100, "hearts": n, ...}}.
        self.pair_state = {}
        # Jugadas a la espera de las demas: {equipo (15) o 0, toda la sala (19): {"key", "records", "since"}}.
        self.pending = {}
        # Salta salta: saltos dados por cada puesto, cuando dio el ultimo y lo enviado del ultimo salto:
        # {puesto: (movimiento, exito, mision)}.
        self.jumps = {}
        self.jump_times = {}
        self.jump_sent = {"key": None, "records": {}}
        self.pair_beat = {}
        self.round_state = {}
        # Estado propio de cada modo durante la partida (estrellas, bomba, rival, votos...).
        self.mode_state = {}
        # Jefe elegido por el dueño para Derrota al monstruo (2024/2025): (id, nivel).
        self.monster = (1, 1)
        # Paquetes de la ultima peticion que solo debe recibir quien la hizo (los reparte rooms.py).
        self.only_sender = []
        # Cartas del jefe (30) recien elegidas: (puesto, corazones que cuesta, premio). Las cobra y entrega
        # rooms.py con el monedero del servidor antes de contestar.
        self.card_prizes = []
        # Genero de cada puesto (0 chico, 1 chica) para las gemas del jefe: lo pone rooms.py al empezar.
        self.genders = {}
        # Paquetes que van antes del 81 (por ejemplo el ganador del titulo).
        self.result_extras = []
        self.match_id = None
        self.final_result = None
        self.started_at = None
        self.played_s = 0.0
        self.rewards = {}
        self.reward_accounts = {}
        self.grade_recorded = set()
        # Exp de la cancion sin bonos y Exp de pareja del superpoder, por puesto (las usa couple_results).
        self.base_exp = {}
        self.ranks = {}
        self.couple_power = {}
        self.power_love = 0
        # Bonos de sala, accesorios, Fam y joya de la ultima cancion, por puesto (team_bonuses); la Exp de pareja y los
        # puntos de Fam que ganaron (los guardan couple_results y fam_results) y el 81 de cada uno (result_for).
        self.team = {}
        self.couple_gain = {}
        self.fam_points = {}
        self.header_extra = {}
        # EXP que gana la mascota evolutiva puesta, por cuenta: (uid, EXP). Va en 74 del 81 y la guarda pets.save_song_exp.
        self.pet_exp = {}
        # Dobladores y superpoderes (servidor/juego/bonuses.py); None = sin bonos por objeto.
        self.bonuses = None
        # SN del superpoder encendido en la sala (0 = ninguno) y si ya se gasto en la ultima cancion.
        self.power_sn = 0
        self.power_spent = False
        # Bono del horario (bonus_schedule.py) con que empezo la cancion: cuenta la hora de inicio.
        self.song_event = None
        if self.song_id is not None:
            # 18 bytes del emisor 0x00531e78. Selector 1, estrellas 0 (todas) y BPM 70..310: «al azar entre
            # todas», los mismos valores que pone el cliente por su cuenta en 0x0053dd7f.
            self.request = struct.pack("<BBI6BHHBB", mode, 1, self.song_id,
                                       1, 1, 1, SONG_RANDOM_ALL, 0, 0, *BPM_ALL, 0, 0)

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
        self.forget_scoring(slot)
        self.human_combos[slot] = 0
        self.judgement_counts[slot] = 0
        self.judge_tally[slot] = {}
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
        if self.started and self.mode == 16 and slot in self.humans:
            self.dance_leave(slot)
        self.humans.pop(slot, None)
        self.scores.pop(slot, None)
        self.forget_scoring(slot)
        self.human_combos.pop(slot, None)
        self.judgement_counts.pop(slot, None)
        self.judge_tally.pop(slot, None)
        self.teams.pop(slot, None)

    def slot_score(self, slot):
        return self.scores[slot] if slot in self.humans else self.bot_scores.get(slot, 0)

    def base_score(self, slot):
        """Puntos de la cancion sin el aumento de scoring.py: los que cuentan para la Exp, el Beat y el daño al jefe."""
        score = self.scores.get(slot, 0) if slot in self.humans else self.bot_scores.get(slot, 0)
        return max(0, score - self.score_boost.get(slot, 0))

    def reset_scoring(self):
        # score_boost: parte del total que puso el aumento; score_rest: resto de la division (sin el, cada nota
        # perderia decimales); note: (puesto, juicio, locura) del paquete que se esta atendiendo.
        self.score_boost, self.score_rest = {}, {}
        self.score_streak, self.fever_level, self.in_fever = {}, {}, {}
        self.note = None

    def forget_scoring(self, slot):
        for table in (self.score_boost, self.score_rest, self.score_streak, self.fever_level, self.in_fever):
            table.pop(slot, None)

    def info(self):
        if self.request is None:
            return None
        # El receptor 0x0054438b lee 18 bytes de configuracion y un uint32 adicional.
        # La cola corresponde a una opcion de sala no implementada; 0 toma su rama normal.
        return self.request + struct.pack("<I", 0)

    def random_song(self):
        """La eleccion de la sala es al azar (el cliente enseña «aleatoria» y no el titulo)."""
        return self.request is not None and self.request[9] != 0

    def draw_song(self, request=None):
        """Sortea una cancion del servidor con las reglas del cliente (0x0053d856): estrellas y BPM elegidos, y
        sin repetir la anterior si hay otra. Las listas (selector 2 o mas) solo las conoce el cliente."""
        stars, low, high = 0, *BPM_ALL
        if request is not None:
            stars = request[10]
            low, high = struct.unpack_from("<HH", request, 12)
        if high == BPM_ALL[1]:
            high = BPM_OPEN
        pool = [key for key, song in self.songs.items()
                if low <= float(song.get("BPM", 120)) <= high and stars in star_groups(int(song.get("Difficulty", 0)))]
        pool = pool or list(self.songs)
        others = [key for key in pool if key != getattr(self, "song_id", None)]
        return secrets.choice(others or pool) if pool else None

    def change(self, body):
        if len(body) != 18:
            raise ValueError("CS_SEND_GAMEINFO debe contener 18 bytes")
        if self.request is None:
            raise ValueError("No hay canciones jugables con cabecera recuperada")
        if self.started:
            raise ValueError("No se puede cambiar la canción durante la partida")
        requested_song = struct.unpack_from("<I", body, 2)[0]
        data = bytearray(body)
        # 0/1 son selectores de la interfaz, no claves validas de MusicTable. Al azar, el cliente del dueño sortea
        # y manda la cancion real antes del 42; si el servidor no la tiene, sortea otra.
        if requested_song in (0, 1, 0xffffffff) or (data[9] and requested_song not in self.songs):
            requested_song = self.draw_song(body)
        if requested_song not in self.songs:
            raise ValueError(f"Cancion no disponible en el catalogo local: {requested_song}")
        self.song_drawn = True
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
        # Antes que el estado del modo: la vida del jefe (30) depende de las secuencias de la cancion.
        drawn = []
        if self.random_song():
            if not self.song_drawn:
                # Nadie sorteo para esta partida: se sortea aqui y la sala la recibe antes del 43 y el 44.
                self.song_id = self.draw_song(self.request)
                self.request = self.request[:2] + struct.pack("<I", self.song_id) + self.request[6:]
                drawn = [(69, self.info())]
            self.song_drawn = False
        self.pair_state = ({team: {"gauge": 0, "hearts": 0, "state": 0, "wows": 0, "left": 0, "together": 0, "streak": 0,
                                   "played": {}, "note": None}
                            for team in set(self.teams[s] for s in self.humans)} if self.mode in PAIR_MODES else {})
        self.pending = {}
        self.jumps = dict.fromkeys(self.humans, 0)
        self.jump_times = {}
        self.jump_sent = {"key": None, "records": {}}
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
        self.seed = semilla.nueva()
        self.bot_scores = dict.fromkeys(self.bot_scores, 0)
        self.bot_clock = None
        self.bot_step = 0
        self.bot_combos = dict.fromkeys(self.bots, 0)
        self.bot_wows = dict.fromkeys(self.bots, 0)
        self.started = True
        self.scores = dict.fromkeys(self.humans, 0)
        self.reset_scoring()
        self.human_combos = dict.fromkeys(self.humans, 0)
        self.judgement_counts = dict.fromkeys(self.humans, 0)
        self.judge_tally = {slot: {} for slot in self.humans}
        self.match_id = uuid.uuid4().hex
        self.final_result = None
        self.power_spent = False
        self.grade_recorded = set()
        self.song_event = self.bonuses.event() if self.bonuses is not None else None
        self.started_at = time.monotonic()
        # 0x00538116 confirma; 0x0053e3ed comienza la carga con la cancion sincronizada.
        return [*sides, *drawn, (43, b"\x01"), *extra, (44, b"")]

    def abandon(self):
        """Partida que nadie termino: vuelve a la sala de espera sin guardar resultados."""
        self.started = False
        self.pending = {}
        self.started_at = None

    def add_score(self, slot, delta, judged=True):
        """Suma los puntos de una nota y devuelve el total que se enseña. Es el unico sitio que aplica el aumento de
        scoring.py: los modos no multiplican por su cuenta. judged=False son los puntos sin juicio (74)."""
        judge, fever = self.note[1:] if self.note is not None and self.note[0] == slot else (None, False)
        self.judgement_counts[slot] += int(judged)
        if judged and judge is not None and 0 <= judge <= 4:
            tally = self.judge_tally.setdefault(slot, {})
            tally[judge] = tally.get(judge, 0) + 1
        return self.count_points(self.scores, slot, delta, judge, fever, bonus=not judged)

    def add_bot_score(self, slot, delta, judge):
        """Como add_score, para un bot: el mismo aumento que los jugadores, para no cambiar la competencia."""
        return self.count_points(self.bot_scores, slot, delta, judge)

    def count_points(self, table, slot, delta, judge=None, fever=False, bonus=False):
        if judge is not None and judge <= 4:
            self.score_streak[slot] = self.score_streak.get(slot, 0) + 1 if judge >= scoring.COMBO_JUDGE else 0
        base = min(scoring.U32, self.base_score(slot) + delta)
        points = self.scoring.points(delta, judge, self.score_streak.get(slot, 0), fever, bonus)
        gained, self.score_rest[slot] = divmod(points * self.scoring.rate(self.mode) + self.score_rest.get(slot, 0), 10000)
        table[slot] = min(scoring.U32, table[slot] + gained)
        self.score_boost[slot] = table[slot] - base
        return table[slot]

    def cut_score(self, slot, fraction):
        """Quita una parte de los puntos (la bomba del 4), del total que se enseña y de los de los premios."""
        base = int(self.base_score(slot) * (1 - fraction))
        self.scores[slot] = int(self.scores[slot] * (1 - fraction))
        self.score_boost[slot] = self.scores[slot] - base

    def read_note(self, identifier, body, slot):
        """Juicio y locura del paquete, para los bonos opcionales de scoring.py. La locura esta activa desde que el
        nivel cae a 0 hasta que vuelve a subir: mientras dura, el cliente no lo carga (0x009031be)."""
        judge, level = scoring.read_note(identifier, body)
        if level is not None:
            if level:
                self.in_fever[slot] = False
            elif self.fever_level.get(slot, 0):
                self.in_fever[slot] = True
            self.fever_level[slot] = level
        self.note = (slot, judge, level is not None and self.in_fever.get(slot, False))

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
        # Lo que esperaba a un compañero cuenta y se ve: va antes del 81.
        self.result_extras = [packet for team in list(self.pending) for packet in self.flush_pair(team)] + self.result_extras
        if self.mode == 16:
            # La cancion acaba a mitad de una pelea: se cierra, para que cuente y el marcador final sea el de verdad.
            self.result_extras = self.dance_close(final=True) + self.result_extras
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
        # De quien es cada premio: se guarda despues de repartir el 81, y mientras alguien puede salir o sentarse.
        self.reward_accounts = {slot: human["account"] for slot, human in self.humans.items()}
        base = {}
        # El puesto de cada uno, que ademas da los puntos de amor (couple.song_amor).
        self.ranks = {slot: 1 + sum(score > self.scores[slot] for score in everyone) for slot in self.humans}
        if self.played_s >= MIN_REWARD_S:
            # Los premios salen de los puntos sin aumentar; el puesto, del marcador que ven todos.
            base = {slot: song_rewards(self.base_score(slot), self.ranks[slot], len(self.humans), self.mode,
                                       self.judge_tally.get(slot))
                    for slot in self.humans}
        self.base_exp = {slot: exp for slot, (exp, _) in base.items()}
        power = self.song_power(header)
        event_flags = result_fields(header, self.song_event) if any(self.base_exp.values()) else 0
        self.team_bonuses(power)
        players = bytearray()
        for slot, human in sorted(self.humans.items()):
            player = bytearray(78)
            player[0] = slot
            struct.pack_into("<I", player, 1, self.scores[slot])
            if self.played_s >= MIN_REWARD_S:
                team = self.team.get(slot, {})
                (experience, beat), (power_exp, power_beat) = self.with_bonuses(human["account"], base[slot], power, team)
                if self.mode in BONUS_BEAT_MODES and self.pair_beat.get(slot):
                    # Beat de los tiempos de Beat: el cliente lo suma a su saldo con el resto del 81.
                    beat = min(FIELD_MAX, beat + self.pair_beat[slot])
                self.rewards[slot] = (experience, beat)
                # El cliente suma al nivel la Exp de 5 mas la de 29 (0x008067d0), pero al saldo solo el Beat de 7
                # (0x008607bb): la Exp del superpoder va aparte y el Beat de 25 solo se muestra.
                # La Exp de las cartas del jefe (30) ya esta guardada: aqui solo la ve el cliente para su nivel.
                card_exp = self.mode_state.get("card_exp", {}).get(slot, 0)
                struct.pack_into("<hh", player, 5, min(FIELD_MAX, experience - power_exp + card_exp), beat)
                struct.pack_into("<I", player, 21, event_flags if any(base[slot]) else 0)
                struct.pack_into("<III", player, 25, power_beat, power_exp, self.couple_power.get(slot, 0))
                self.team_fields(slot, player)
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
            outcomes, aces = self.match_outcomes() if self.played_s >= MIN_REWARD_S else ({}, set())
            for slot, human in self.humans.items():
                match = self.match_id if slot == 0 else f"{self.match_id}-{slot}"
                self.results.save(match, self.song_id, self.mode, self.scores[slot], self.judgement_counts[slot], human["account"])
                if self.played_s >= MIN_REWARD_S:
                    self.results.record_match(human["account"], outcomes.get(slot), ace=(slot in aces))
        self.started = False
        if self.mode == 27:
            self.pending = {}
        return self.final_result

    def match_outcomes(self):
        """(resultado por puesto humano: 'win'|'loss'|'draw'|None, puestos con Ace) al terminar una cancion."""
        everyone = {**{slot: self.scores[slot] for slot in self.humans}, **self.bot_scores}
        if not everyone or not any(score > 0 for score in everyone.values()):
            return {}, set()
        top_score = max(everyone.values())
        top_slots = {slot for slot, score in everyone.items() if score == top_score}
        aces = top_slots if len(everyone) >= 2 and len(top_slots) == 1 and top_score > 0 else set()

        if self.mode == 30:
            won = self.mode_state.get("hp", 1) <= 0
            return {slot: ("win" if won else "loss") for slot in self.humans}, aces

        if self.mode == 27:
            players = self.mode_state.get("left", 0) + sum(everyone.values())
            npc = self.mode_state.get("npc", 0)
            outcome = "win" if players > npc else "loss" if players < npc else "draw"
            return {slot: outcome for slot in self.humans}, aces

        if self.mode in TEAM_MODES:
            if not any(self.teams.get(s) == 1 for s in everyone) or not any(self.teams.get(s) == 2 for s in everyone):
                return {}, set()
            if self.mode in (16, 22):
                wins = (self.round_state if self.mode == 22 else self.mode_state).get("wins", {})
                red, blue = (wins.get(1, 0), self.team_total(1)), (wins.get(2, 0), self.team_total(2))
            elif self.mode == 12:
                wins, pts = self.mode_state.get("wins", {}), self.mode_state.get("points", {})
                red = (wins.get(1, 0), pts.get(1, 0), self.team_total(1))
                blue = (wins.get(2, 0), pts.get(2, 0), self.team_total(2))
            elif self.mode == 8:
                rounds = self.mode_state.get("rounds", {})
                red, blue = (rounds.get(1, 0), self.team_total(1)), (rounds.get(2, 0), self.team_total(2))
            else:
                red, blue = self.team_total(1), self.team_total(2)
            winner = 1 if red > blue else 2 if blue > red else 0
            return {slot: ("draw" if winner == 0 else "win" if self.teams.get(slot) == winner else "loss")
                    for slot in self.humans}, aces

        if self.mode in PAIR_MODES:
            groups = {}
            for slot, score in everyone.items():
                team = self.teams.get(slot, 0)
                if team > 0:
                    groups[team] = groups.get(team, 0) + score
            if len(groups) < 2:
                return {}, set()
            top_pair = max(groups.values())
            tied = sum(1 for value in groups.values() if value == top_pair) > 1
            return {slot: ("draw" if tied else "win" if groups.get(self.teams.get(slot, 0)) == top_pair else "loss")
                    for slot in self.humans if self.teams.get(slot, 0) in groups}, aces

        if len(everyone) < 2:
            return {}, set()
        tied = len(top_slots) > 1
        return {slot: ("draw" if tied else "win") if slot in top_slots else "loss" for slot in self.humans}, aces

    def record_song_grade(self, account, grade, spacebar):
        """Anota all_combo / all_wow / Space % del 225 una vez por jugador y partida valida."""
        if self.results is None or account in self.grade_recorded:
            return False
        if self.started:
            elapsed = time.monotonic() - self.started_at if self.started_at is not None else 0.0
            in_match = any(human["account"] == account for human in self.humans.values())
        else:
            elapsed = self.played_s
            in_match = account in self.reward_accounts.values()
        from servidor.juego.rewards import MIN_REWARD_S
        if not in_match or elapsed < MIN_REWARD_S:
            return False
        self.grade_recorded.add(account)
        self.results.record_grade(account, grade, spacebar)
        return True

    def song_power(self, header):
        """Superpoder de la sala para esta cancion: (% Exp, % Beat). Se gasta si la cancion da premio; si no, sigue
        encendido. Escribe su SN en la cabecera del 81 (u32 en 12: sin el, el cliente no enseña el panel)."""
        from servidor.juego.bonuses import SUPERPOWERS, power_bonus
        self.couple_power, self.power_love = {}, 0
        if self.bonuses is None or self.power_sn not in SUPERPOWERS or not any(self.base_exp.values()):
            return 0, 0
        experience, beat, love = power_bonus(SUPERPOWERS[self.power_sn], self.bonuses.power_percent)
        self.power_love = love
        if love:
            slots = {human["account"]: slot for slot, human in self.humans.items()}
            for account, slot in slots.items():
                partner = slots.get(self.bonuses.partner(account))
                if partner is not None:
                    amount = self.bonuses.couple_exp(self.ranks.get(slot, 1), self.ranks.get(partner, 1), len(self.humans))
                    self.couple_power[slot] = amount * love // 100
        struct.pack_into("<I", header, 12, self.power_sn)
        self.power_sn, self.power_spent = 0, True
        return experience, beat

    def team_bonuses(self, power=(0, 0)):
        """Bonos de sala VIP, accesorios, nivel de Fam y joya de cada puesto para esta cancion (documentacion/BONOS.md).
        power: % de EXP y Beat del superpoder de la sala. Deja en self.team (por puesto) los % y lo que va al 81, y en
        couple_gain y fam_points (por cuenta) lo que ganan la pareja y la Fam. Sin premio no hay bonos."""
        from collections import Counter
        from servidor.juego.bonuses import (ACC_BEAT, ACC_EXP, ACC_FAM, ACC_LOVE, ACC_SUPER, ACC_VIP, COUPLE_JEWELS,
                                            FAM_BEAT, FAM_EXP, FAM_MIN_PLAYERS, VIP_ROOMS)
        from servidor.juego import couple
        from servidor.juego.fam import SONG_POINTS
        from servidor.juego.rewards import FIELD_MAX
        from servidor.juego.pets import song_exp_gain
        self.team, self.couple_gain, self.fam_points, self.header_extra, self.pet_exp = {}, {}, {}, {}, {}
        if self.bonuses is None or not any(self.base_exp.values()):
            return
        store = self.bonuses
        slots = {human["account"]: slot for slot, human in self.humans.items()}
        # El cliente enseña el bono de la sala a todos, sin mirar quien es el dueño (0x717441).
        room = VIP_ROOMS.get(self.theme_id)
        fams = {slot: store.fam(account) for account, slot in slots.items()}
        together = Counter(found[0] for found in fams.values() if found)
        for account, slot in slots.items():
            worn, rare = store.accessory_bonus(account)
            partner = slots.get(store.partner(account))
            fam = fams[slot]
            fam_ok = fam is not None and together[fam[0]] >= FAM_MIN_PLAYERS
            level = min(max(fam[1], 1), len(FAM_EXP)) - 1 if fam_ok else None
            # «Sala VIP +%» solo dentro de una sala VIP y «Superpoder +%» solo con un superpoder que suba EXP o Beat
            # (0x718035, 0x718043): con el de pareja (351) no se pagaria, asi que tampoco se enseña.
            vip = worn[ACC_VIP] if room else 0
            extra = worn[ACC_SUPER] if any(power) else 0
            jewel = store.jewel(account) if partner is not None else 0
            # Mascota evolutiva: sus % (SN y paso) cuentan como los de un accesorio. Crece con la EXP base de la cancion
            # si tiene comida; sin comida el bono sigue y el 74 va a 0 (regla propia).
            pet = store.pet_bonus(account)
            pet_exp, pet_love, pet_fam = 0, 0, 0
            if pet is not None:
                pet_exp = song_exp_gain(pet["exp"], self.base_exp.get(slot, 0)) if pet["fed"] else 0
                pet_love, pet_fam = pet["bonuses"][2], pet["bonuses"][3]
                self.pet_exp[account] = (pet["uid"], pet_exp)
            exp = worn[ACC_EXP] + (room[0] + vip if room else 0) + (FAM_EXP[level] if fam_ok else 0) + COUPLE_JEWELS.get(jewel, 0)
            beat = worn[ACC_BEAT] + (room[1] + vip if room else 0) + (FAM_BEAT[level] if fam_ok else 0)
            if pet is not None:
                exp, beat = exp + pet["bonuses"][0], beat + pet["bonuses"][1]
            love = worn[ACC_LOVE] + pet_love + (room[2] if room else 0)
            self.team[slot] = dict(exp=exp, beat=beat, love=love, power=extra, partner=partner, jewel=jewel,
                                   fam_ok=fam_ok, rare=rare if partner is not None else rare[:2] + [0] + rare[3:],
                                   pet_exp=pet_exp)
            if vip or extra:
                self.header_extra[account] = (vip, extra)
            # Puntos de Fam de la cancion. El Bonus_Fam es un PORCENTAJE, como las demas columnas de la tabla de
            # evoluciones donde vive (ahi Bonus_Fam va de 10 a 45 y Bonus_Exp, que es porcentaje sin discusion, de
            # 15 a 50). Lo que fallaba era la base: con SONG_POINTS = 1 la division entera se comia el bono entero
            # y todo accesorio de Fam valia lo mismo que no llevar ninguno. Con base 100 suma los puntos que dice.
            # Solo cuenta con otro de la Fam en la sala.
            self.fam_points[account] = SONG_POINTS * (100 + (worn[ACC_FAM] + pet_fam if fam_ok else 0)) // 100
        accounts = {slot: account for account, slot in slots.items()}
        for slot, team in self.team.items():
            partner = team["partner"]
            if partner is None or accounts[slot] in self.couple_gain:
                continue
            # Exp de pareja: la de jugar juntos con el Amor de la sala (una vez), el de los accesorios de los dos y el
            # del superpoder de pareja, todo dentro del tope de EXP. Lo que se guarda es lo que enseña el 81 (i16).
            love = min(team["love"] + self.team[partner]["love"] - (room[2] if room else 0) + self.power_love,
                       store.exp_cap)
            amount = min(couple.AMOR_TOPE,
                         store.couple_exp(self.ranks.get(slot, 1), self.ranks.get(partner, 1), len(self.humans))
                         * (100 + love) // 100)
            for member in (slot, partner):
                self.couple_gain[accounts[member]] = min(FIELD_MAX, amount)

    def team_fields(self, slot, player):
        """Campos del registro del 81 con los bonos de team_bonuses: joya y Exp de pareja (11 y 13), puntos de Fam
        (17), % de los accesorios raros (53, 57 y 61) y EXP de la mascota evolutiva (74: el cliente la suma a la suya y
        enseña el panel GrowPetExp si no es 0, 0x8606cb y 0x718920). Lo demas el cliente lo calcula con lo que lleva puesto."""
        team = self.team.get(slot)
        if team is None:
            return
        if team["partner"] is not None and team["jewel"]:
            # Con el 13 sale el panel de la joya (0x717710); el cliente busca el SN en su tabla (0x734e59).
            struct.pack_into("<hI", player, 11, self.couple_gain.get(self.reward_accounts[slot], 0), team["jewel"])
        if team["fam_ok"]:
            # Con el 17 sale el panel de Fam y su nivel (0x7356c2): a 0 si no hay otro de la misma Fam.
            struct.pack_into("<I", player, 17, self.fam_points.get(self.reward_accounts[slot], 0))
        struct.pack_into("<III", player, 53, *team["rare"][:3])
        struct.pack_into("<I", player, 74, team.get("pet_exp", 0))

    def result_for(self, account):
        """El 81 de una cuenta: la cabecera lleva el «Sala VIP +%» y el «Superpoder +%» de sus accesorios (16 y 20).
        Va por cuenta: quien se siente en el puesto de otro durante los resultados no recibe la de aquel."""
        result = self.final_result
        extra = self.header_extra.get(account)
        if result is None or extra is None:
            return result
        result = bytearray(result)
        struct.pack_into("<II", result, 16, *extra)
        return bytes(result)

    def with_bonuses(self, account, base, power, team=None):
        """((Exp, Beat) con sus bonos, (Exp, Beat) que pone el superpoder). Gasta una cancion de cada doblador.
        team: los % de sala, accesorios, Fam y joya de este jugador (team_bonuses), que se suman a los del horario."""
        from servidor.juego.bonuses import boost
        from servidor.juego.rewards import FIELD_MAX
        if self.bonuses is None or not any(base):
            return base, (0, 0)
        team = team or {}
        caps = self.bonuses.exp_cap, self.bonuses.beat_cap
        doubles = self.bonuses.spend_doublers(account)
        event = (self.song_event["exp"], self.song_event["beat"]) if self.song_event else (0, 0)
        event = (event[0] + team.get("exp", 0), event[1] + team.get("beat", 0))
        power = tuple(percent + team.get("power", 0) if percent else 0 for percent in power)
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
        if self.started:
            raise ValueError("La partida ya empezó")
        if slot in self.occupied() or not 0 <= slot < self.CAPACITY:
            raise ValueError("Slot ocupado o fuera de la sala")
        members = [team for team in self.teams.values() if team]
        self.bots[slot] = dict(profile)
        self.bot_count = len(self.bots)
        self.bot_scores[slot] = self.bot_combos[slot] = self.bot_wows[slot] = 0
        self.teams[slot] = (1 if members.count(1) <= members.count(2) else 2) if self.mode in TEAM_MODES else 0
        packets = self.bot_packets(slot)
        return [packets[0], (41, struct.pack("<BBI", 1, slot, 1000 + slot)), *packets[1:]]

    def bot_packets(self, slot):
        """34 de un bot sentado y su equipo (112). Sin su marca de listo, que es un 41 y se invierte."""
        from servidor.comun.protocol import encode_room_player
        from servidor.juego.progression import LEVEL_XP
        profile = self.bots[slot]
        packets = [(34, encode_room_player(1000 + slot, profile["name"].encode("cp1252"), profile["appearance"], slot=slot,
                                           level=profile["level"], experience=LEVEL_XP[profile["level"]]))]
        if self.teams.get(slot):
            packets.append((112, bytes((slot, self.teams[slot]))))
        return packets

    def bot_ready_packets(self):
        """41 de cada bot: siempre estan listos. Invierte la marca, asi que solo sirve con ella quitada."""
        return [(41, struct.pack("<BBI", 1, slot, 1000 + slot)) for slot in sorted(self.bots)]

    def remove_bot(self, slot):
        """Saca el bot de ese puesto (solo en la sala de espera)."""
        if self.started:
            raise ValueError("La partida ya empezó")
        if slot not in self.bots:
            raise ValueError("En ese puesto no hay un bot")
        del self.bots[slot]
        for table in (self.bot_scores, self.bot_combos, self.bot_wows, self.teams):
            table.pop(slot, None)
        self.forget_scoring(slot)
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
        self.read_note(147, body, slot)
        team = self.teams.get(slot, 0)
        state = self.pair_state.get(team)
        judge = body[8]
        if state is not None and judge != 255:
            # El mismo juicio otra vez (misma nota y mismo momento) no suma puntos ni medidor.
            if state["played"].get(slot) == (note, body[9:]):
                value, judge = 0, None
                self.note = None
            else:
                state["played"][slot] = (note, body[9:])
        total = self.add_score(slot, value)
        pairs = b""
        if state is not None:
            points = min(0xffffffff, sum(self.scores.get(s, 0) for s in self.pair_members(team)))
            if self.mode == 9:
                state["wows"] += judge == 4
                state["gauge"] = min(100, round(100 * state["wows"] / FRIENDSHIP_WOWS))
            else:
                state["gauge"] = min(100, state["gauge"] + GAUGE_POINTS.get(judge, 0))
            # Con 100 el cliente lanza el baile del corazon o el tiempo de amistad; despues vuelve a empezar.
            pairs = struct.pack("<BIHh", team, points, state["gauge"], min(state["hearts"], 0x7fff))
            if state["gauge"] >= 100:
                state["hearts"] += 1
                state["gauge"] = state["wows"] = 0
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
        # | u32 puntos azul | u16 locura rojo | u16 locura azul | u8 marca (la trampa en el modo 7, 0x8cdc3d).
        totals = [sum(self.slot_score(s) for s, team in self.teams.items() if team == t) for t in (1, 2)]
        # La locura es el nivel que manda cada cliente (byte 6 del 134). Los bots no tienen: sumar aqui su racha hacia
        # retroceder la barra del equipo cada vez que fallaban (0x00759019).
        combos = [min(65535, sum(self.human_combos.get(s, 0) for s, team in self.teams.items() if team == t)) for t in (1, 2)]
        return bytes((slot,)) + struct.pack("<I", score) + tail[:11] + struct.pack("<IIHHB", *[min(0xffffffff,t) for t in totals], *combos, mark)

    def monster_score(self, slot, score, dance, judge, moment, flag=0):
        # SC_SEND_GAMEMODE: uint16 modo, subcomando 1, cantidad, registros de 32 bytes (+ m puestos
        # atacados); receptor 0x8f11fe. El cliente toma la vida y el combo de cada registro (daño en 22 y
        # vida maxima en 26, vida = maxima - daño, 0x008f12ea), pero no los dibuja hasta que todos han dado su
        # juicio de la secuencia (0x008f2384): valen los del ultimo. Con vida 0 al acabar la cancion gana.
        state = self.mode_state if self.mode == 30 else {}
        hp, damage, combo = state.get("hp", 0), state.get("damage", 0), state.get("combo", 0)
        attack, targets = self.monster_attack(dance) if self.mode == 30 else (0, ())
        record = bytearray(32)
        record[0] = slot
        struct.pack_into("<I", record, 1, score)
        struct.pack_into("<h", record, 8, dance)
        record[12] = judge
        struct.pack_into("<f", record, 13, moment)
        record[20] = flag
        struct.pack_into("<II", record, 22, damage, hp)
        # 21 combo del grupo (multiplo de 5 = ataque combinado contra el jefe), 30 ataque del
        # jefe y 31 cuantos puestos ataca, seguidos de esos puestos (0x008f130a).
        record[21] = combo % 256
        record[30] = attack
        record[31] = len(targets)
        return struct.pack("<HBB", 30, 1, 1) + record + bytes(targets)

    def monster_note(self, slot, sequence, judge, moment):
        """Juicio de un jugador contra el jefe: daño al momento y, cuando todos han dado el de esa secuencia, combo
        del grupo. Devuelve False si es el mismo juicio repetido (no vuelve a contar)."""
        state = self.mode_state
        last = state["last"].get(slot)
        if last is not None and last[1:] == (sequence, moment):
            return False
        # Cada jugador manda un juicio por secuencia y en orden; el grupo es el de la secuencia, no el de llegada.
        group = sequence if last is None else max(sequence, last[0] + 1)
        state["last"][slot] = (group, sequence, moment)
        state["groups"].setdefault(group, {})[slot] = judge
        state["damage"] = min(state["hp"], state["damage"] + MONSTER_DAMAGE[judge])
        if judge in MONSTER_ATTACK_JUDGES:
            state["attacked"].add(slot)
        self.monster_combo()
        return True

    def monster_combo(self):
        """Cierra, en orden, las secuencias en las que ya no falta nadie (quien se fue no cuenta)."""
        state = self.mode_state
        while state["groups"]:
            group = min(state["groups"])
            judges = state["groups"][group]
            if any(s not in judges and state["last"].get(s, (-1,))[0] < group for s in self.humans):
                return
            del state["groups"][group]
            if all(judge == 4 for judge in judges.values()):
                state["combo"] += 1
            elif 4 in judges.values():
                state["combo"] += MONSTER_COMBO_MIXED
            else:
                state["combo"] = 0

    def monster_attack(self, dance):
        """Ataque del jefe contra quien acaba de sacar UY o MAL. El cliente solo lo aplica en un registro con baile
        distinto de -1 (0x008f1316): si no lo trae, espera al siguiente. Jefe muerto: no ataca."""
        state = self.mode_state
        if state["damage"] >= state["hp"]:
            state["attacked"].clear()
        if dance == -1:
            return 0, ()
        targets = tuple(sorted(state["attacked"] & set(self.humans)))
        state["attacked"].clear()
        return (self.monster[0], targets) if targets else (0, ())

    def monster_hit_points(self):
        """Vida del jefe: depende del nivel, de los jugadores y de las secuencias de la cancion."""
        lengths = str((self.songs.get(self.song_id) or {}).get("Length") or "")
        sequences = sum(1 for part in lengths.split(",") if part.strip()) or MONSTER_SEQUENCES
        return MONSTER_HP[self.monster[1]] * sequences * max(1, len(self.humans))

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

    def monster_ace(self, slot):
        """Primero de la clasificacion, como la cuenta el cliente: con los bots (0x008f2590)."""
        return self.scores.get(slot, 0) >= max([*self.scores.values(), *self.bot_scores.values()])

    def monster_card_cost(self, slot):
        """Corazones que cuesta la segunda carta: 0 para el primero o si ya la eligio."""
        taken = self.mode_state.get("cards", {}).get(5, {})
        return 0 if slot in taken or self.monster_ace(slot) else MONSTER_HEARTS

    def monster_card(self, sub, body, slot):
        """186 {30, 4|5, carta} -> 187: carta de premio. El cliente lee lista[carta - 1] sin comprobar
        (0x007a3097): la carta siempre 1..8. Sub 4 = primera carta, sub 5 = segunda."""
        from servidor.juego.monster_prizes import draw
        state = self.mode_state
        if state.get("hp") is None or state["damage"] < state["hp"]:
            raise ValueError("Cartas de premio sin haber vencido al jefe")
        taken = state["cards"].setdefault(sub, {})
        if slot not in taken:
            free = [card for card in range(1, 9) if card not in taken.values()]
            card = body[3] if body[3] in free else free[0]
            # Segunda carta: gratis para el 1.º; los demas pagan corazones (0x008f25fa).
            cost = self.monster_card_cost(slot) if sub == 5 else 0
            prize = draw(state["table"], self.rng, *self.monster, state["players"], self.genders.get(slot, 0),
                         self.monster_ace(slot))
            taken[slot] = card
            state["prizes"][(sub, slot)] = prize
            # Se abona al elegir la carta (no con el 81): el cliente no lo suma por su cuenta (0x008f24bf solo
            # dibuja la carta) y asi no se pierde si el jugador se va antes de los resultados.
            self.card_prizes.append((slot, cost, prize))
        prize = state["prizes"][(sub, slot)]
        # u8 ok | u8 puesto | u32 premio (cantidad o SN) | u8 carta | u8 tipo, que elige el icono (0x007a1056).
        return [(187, struct.pack("<HBBBIBB", 30, sub, 1, slot, prize["value"], taken[slot], prize["kind"]))]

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
            # 12: indice de la secuencia (0x008f0f89 lo usa para buscar el baile del juicio).
            repeated = judge != 255 and not self.monster_note(slot, struct.unpack_from("<H",body,12)[0], judge, body[15:19])
            total = self.scores[slot] if repeated else self.add_score(slot, delta)
            return [(187,self.monster_score(slot,total,dance,judge,moment,body[19]))]
        if mode == 15:
            # 0x0088f369: u16 15 | u8 1 | u32 puntos | u16 A | u16 carril | u16 nota | u8 juicio | f32 | u16 Beat nuevo
            if len(body) != 20 or body[13] not in (0, 1, 2, 3, 4, 255):
                raise ValueError("Juicio de Parejas al ataque inválido")
            value, = struct.unpack_from("<I", body, 3)
            note, beat = struct.unpack_from("<H", body, 11)[0], struct.unpack_from("<H", body, 18)[0]
            return self.pair_note(slot, note, value, beat, (body[7:11], body[13], body[14:18]))
        if mode == 19:
            # 0x00888cf3: u16 19 | u8 1 | u16 movimiento | u16 0 | u8 exito | f32 0 | u8 ronda 1..3
            if len(body) != 13 or body[7] not in (0, 1) or body[12] not in (1, 2, 3):
                raise ValueError("Salto inválido")
            return self.queue_jump(slot, struct.unpack_from("<H", body, 3)[0], body[7], body[12])
        raise ValueError(f"Puntuación aún no reconstruida para modo {mode}")

    def nonstop_total(self, slot):
        """187 de Sin parar con el total de un puesto."""
        return 187, struct.pack("<HBBI", self.mode, 1, slot, self.scores[slot]) + bytes(12)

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
                self.add_score(slot, value)
                return [self.nonstop_total(slot)]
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
                # Primero el Beat: cuenta la Hora Beat con la que se jugo la frase, no la que deja su juicio.
                self.bpp_add_beat(slot, body[13])
                beat_time = self.bpp_step(body[13], slot)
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
                # Lo manda cada cliente al cargar (0x00896369). El 186 se reparte a toda la sala, y una segunda intro
                # cierra el juego: solo para quien la pide.
                self.only_sender = self.ladder_intro(slot)
                return []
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
        """187 sub 1 (0x0089a3c9): casillas de todos, exactamente una vez por cliente (`slot`: puesto del jugador o
        clave del espectador). Cada una añade 8 ranuras (0x00782df8 y 0x00782ec8) y solo hay 8 animaciones (0x007829a9):
        con dos, 0x007822c4 lee la novena y se cierra. Sin ninguna, se cierra con el primer WOW (0x00899ad7)."""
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
        """186 {21, 4} -> 187 sub 4 (0x00899bc3), una vez por cliente (`slot` como en ladder_intro): suma el bonus cada
        vez que lo recibe."""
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
        """Barra de WOW y Hora Beat de Mucho Beat (13), con la regla del cliente. La barra la dibuja el solo: sube un
        tercio con cada WOW y los demas juicios no la bajan (0x0092b258, 0x0095b675); llena, empieza Hora Beat en esa
        misma nota; durante Hora Beat el primer juicio que no sea WOW la apaga y vacia la barra (0x0076943b)."""
        state = self.mode_state
        if not state:
            return 0
        if judge == 255:
            return state["beat_time"].get(slot, 0)
        if judge == 4:
            state["wows"][slot] = state["wows"].get(slot, 0) + 1
        elif state["beat_time"].get(slot, 0):
            state["wows"][slot] = 0
        beat_time = int(state["wows"].get(slot, 0) >= BPP_BEAT_WOWS)
        state["beat_time"][slot] = beat_time
        return beat_time

    def bpp_add_beat(self, slot, judge):
        """Beat de una frase de Mucho Beat (13): un WOW da beat_reward y un BIEN beat_good, solo si la frase se jugo en
        Hora Beat. Por eso va antes de bpp_step, en el orden del cliente (0x0095b48b): el WOW que llena la barra no
        suma y el juicio que apaga Hora Beat si. Al apagarse se conserva lo juntado, y la siguiente sigue desde ahi.
        El cliente asigna el acumulado del 187 sub 2 (0x00876bd3) y enseña la diferencia sobre cada puesto sin mirar
        si hay Hora Beat (0x008754ce). El u16 que manda (lo que habria ganado el, 0x00873d43) no se usa."""
        if not self.mode_state["beat_time"].get(slot, 0):
            return 0
        low_high = {4: self.beat_reward, 3: self.beat_good}.get(judge)
        gained = self.rng.randint(*low_high) if low_high else 0
        if gained:
            self.pair_beat[slot] = min(self.beat_cap, self.pair_beat.get(slot, 0) + gained)
        return gained

    def team_total(self, team):
        """Puntaje acumulado de un equipo (humanos y bots), con el tope de un u32."""
        return min(0xffffffff, sum(self.slot_score(s) for s, t in self.teams.items() if t == team))

    def team_lists(self):
        """Puestos de rojo (1) y azul (2) por orden, como los ordena el cliente; como mucho 4 por equipo."""
        return [sorted(s for s in self.occupied() if self.teams.get(s) == team)[:4] for team in (1, 2)]

    def new_mode_state(self):
        if self.mode == 30:
            # last: {puesto: (grupo, secuencia, momento)} de su ultimo juicio; groups: juicios de cada secuencia sin
            # cerrar; attacked: puestos que el jefe atacara en el proximo registro.
            from servidor.juego.monster_prizes import load
            return {"hp": self.monster_hit_points(), "damage": 0, "cards": {}, "prizes": {}, "card_exp": {},
                    "table": load(), "players": len(self.humans),
                    "combo": 0, "last": {}, "groups": {}, "attacked": set()}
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
            # fighters: puesto que pelea por cada equipo (None si se fue); place: lugar que dejo quien se fue;
            # closed: ultima secuencia que ya no abre pelea; marks: calificacion sumada de cada luchador.
            return {"fighters": {team: self.dance_team(team)[0] for team in (1, 2)}, "place": {1: 0, 2: 0},
                    "closed": -1, "played": 0, "points": {1: 0, 2: 0}, "marks": {1: 0, 2: 0}, "wins": {1: 0, 2: 0}}
        if self.mode == 27:
            # notes: (puntos, juicio, base de respaldo) de la nota en curso; left: puntos de quienes se fueron;
            # dances: ultimo baile visto con cada juicio, para los bots.
            return {"npc": 0, "balance": 50, "last_npc": 2, "last_base": self.scoring.scale(5000, self.mode), "notes": [], "left": 0, "dances": {}}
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
            # seated: sentados de la ronda; rounds: rondas ganadas (el u8 de cada equipo en el 180); tails: ultimo
            # 179 de cada jugador; closed: ultima secuencia decidida.
            return {"seated": set(), "rounds": {1: 0, 2: 0}, "tails": {}, "closed": -1}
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
                    # `moment` no incluye StartDelayTime (0x007f5e42).
                    self.bot_clock = now_mono - start - moment
                    self.bot_step = max(self.bot_step, int(moment // interval))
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
        """Baile en equipos 1:1 (16). En cada secuencia mandan su juicio todos los jugadores, peleen o no; el servidor
        decide el final de cada pelea (187 sub 2, 0x008c02d0). Sin el no hay marcador, victorias ni cambio de luchador."""
        state = self.mode_state
        if sub == 3 and len(body) == 3:
            return []
        if sub == 4 and len(body) == 3:
            # Saltar la intro: lo cierra para todos (0x008b8ef0).
            return [(187, struct.pack("<HBB", 16, 4, 0))]
        if sub == 1 and len(body) == 20:
            # 0x008bbc4c: u16 16 | u8 1 | u32 puntos | u16 baile | u16 secuencia | u8 juicio | f32 tiempo. El cliente
            # declara 20 bytes (0x008bbd1b) y solo escribe esos 16: los 4 ultimos son relleno sin valor fijo.
            value, = struct.unpack_from("<I", body, 3)
            sequence, = struct.unpack_from("<H", body, 9)
            before = self.scores.get(slot, 0)
            total = self.add_score(slot, value)
            # El juicio indexa una tabla de 5 (0x008c1bf0): fuera de 0..4 se manda como Miss.
            judge = body[11] if body[11] <= 4 else 0
            packets = [(187, struct.pack("<HBBI", 16, 1, slot, total) + body[7:11] + bytes((judge,)) + body[12:16])]
            pending = self.pending.get(0)
            if pending is not None and sequence > pending["key"]:
                # Alguien no contesto la secuencia anterior: su pelea se cierra antes de seguir.
                packets = self.dance_close(sequence) + packets
                pending = None
            if sequence <= state["closed"]:
                return packets
            if pending is None:
                pending = self.pending[0] = {"key": sequence, "records": {}, "judges": {},
                                             "since": time.monotonic(), "wait": FIGHT_WAIT_S}
            pending["records"].setdefault(slot, total - before)
            pending["judges"].setdefault(slot, judge)
            if set(pending["records"]) >= set(self.humans):
                packets += self.dance_close()
            return packets
        raise ValueError(f"Subcomando o longitud de Baile 1:1 no admitidos: {sub}, {len(body)} bytes")

    def dance_team(self, team):
        """Puestos de un equipo en el orden del cliente (0x008bfb4c: por puesto y sin tope)."""
        return sorted(s for s in self.occupied() if self.teams.get(s) == team)

    def dance_leave(self, slot):
        """Como el cliente cuando se va alguien (0x008bc736): guarda su lugar en la lista y, si peleaba, el equipo se
        queda sin luchador hasta el siguiente cambio."""
        state, team = self.mode_state, self.teams.get(slot)
        if team in (1, 2):
            state["place"][team] = self.dance_team(team).index(slot)
            if state["fighters"][team] == slot:
                state["fighters"][team] = None

    def dance_close(self, sequence=None, final=False):
        """Cierra la secuencia que espera y, si con ella acaba la pelea, manda el 187 sub 2. `sequence`: la que ya ha
        empezado, si se cierra tarde. `final`: acaba la cancion, y con ella la pelea aunque vaya a medias."""
        pending, state = self.pending.pop(0, None), self.mode_state
        if not self.started or pending is None and not (final and state["played"]):
            return []
        fighters, points, marks = state["fighters"], state["points"], state["marks"]
        if pending is not None:
            for team in (1, 2):
                points[team] += pending["records"].get(fighters[team], 0)
                # Quien no contesta la secuencia se queda con UY (0), el juicio mas bajo.
                marks[team] += pending["judges"].get(fighters[team], 0)
            state["played"] += 1
            state["closed"] = pending["key"]
        if not final and state["played"] < FIGHT_SEQUENCES and None not in fighters.values():
            return []
        red, blue = points[1], points[2]
        totals = self.team_total(1), self.team_total(2)
        if None in fighters.values() and fighters[1] != fighters[2]:
            # Sin luchador se pierde: el cliente solo busca al siguiente en el equipo que pierde (0x008c0340).
            winner = 2 if fighters[1] is None else 1
        elif fighters[1] is None:
            # Si se fueron los dos, decide el marcador: con un empate nadie volveria a pelear.
            first, second = totals
            winner = 1 if first > second else 2 if second > first else 0
        else:
            # Gana la calificacion, no los puntos (juicios: 0 UY, 1 MAL, 2 NORMAL, 3 BIEN, 4 WOW). Antes
            # decidian los puntos, y un BIEN con combo sumaba mas que un WOW y le ganaba la pelea. Con la
            # misma calificacion desempatan los puntos, como hace el cliente al acabar (0x008c1d8c).
            first, second = marks[1], marks[2]
            if first == second:
                first, second = red, blue
            winner = 1 if first > second else 2 if second > first else 0
        if winner:
            wins = state.setdefault("wins", {1: 0, 2: 0})
            wins[winner] = wins.get(winner, 0) + 1
            # La secuencia siguiente es la del cambio de sitio: nadie manda juicio (0x00903bfb, 0x008c065a).
            state["closed"] = (state["closed"] if sequence is None else sequence) + 1
            self.dance_rotate(3 - winner)
        state.update(played=0, points={1: 0, 2: 0}, marks={1: 0, 2: 0})
        # ganador 0..2 (sin comprobar en 0x008c0340) | puntos de la pelea (el cliente no los lee) | puntaje
        # acumulado de rojo y azul. Esos dos van al marcador CRndTeamDanceFighterScore (+0x107, 0x0077508d desde
        # 0x008c052a), que solo llena este paquete; al final de la partida desempata cuando los dos equipos tienen los
        # mismos puntos de victoria (CRndTeamDanceFighterPoint, +2 por pelea ganada que suma el cliente; 0x008c1d8c).
        return [(187, struct.pack("<HBBIIII", 16, 2, winner, red, blue, *totals))]

    def dance_rotate(self, team):
        """Cambia el luchador del equipo que perdio, igual que el cliente (0x008b8cd7 azul, 0x008b8d40 rojo): el
        siguiente por orden de puesto o, si se fue, quien quedo en su lugar."""
        state, members = self.mode_state, self.dance_team(team)
        if members:
            fighter = state["fighters"][team]
            place = state["place"][team] if fighter is None else members.index(fighter) + 1
            state["fighters"][team] = members[place if place < len(members) else 0]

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
        before = self.scores.get(slot, 0)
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
        # El rival suma segun lo que valio la nota del jugador: la misma escala que el marcador.
        state["notes"].append((total - before, judge, total / max(1, self.judgement_counts.get(slot, 1))))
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
            elif state["streak"]:
                # Tramo sin juicio: su 187 llevaria la barra a 0 y el cliente vaciaria la racha (0x008e0768). Sus
                # puntos van con el siguiente juicio, que lleva los totales.
                return []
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
                    self.add_bot_score(bot, (0, 300, 600, 850, 1000)[bot_judge], bot_judge)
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
            before = self.scores.get(slot, 0)
            total = self.add_score(slot, value)
            team = self.teams.get(slot, 0)
            if team in (1, 2):
                state["points"][team] = min(0xffffffff, state["points"][team] + total - before)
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

    def pair_of(self, slot):
        team = self.teams.get(slot, 0)
        if team not in self.pair_state:
            raise ValueError("Jugador sin pareja en esta partida")
        return team, self.pair_state[team]

    def pair_note(self, slot, note, value, beat, record):
        """Parejas al ataque (15). El corazon crece en el cliente cuando en un 187 hay mas de un WOW de la pareja, y
        cualquier otro 187 de la pareja lo vacia (0x0089280e): por eso el WOW espera al del compañero."""
        team, state = self.pair_of(slot)
        judge, moment = record[1], record[2]
        if judge != 255 and state["played"].get(slot) == (note, moment):
            return []   # el mismo juicio otra vez
        self.add_score(slot, value)
        self.pair_beat[slot] = min(BONUS_BEAT_MAX, self.pair_beat.get(slot, 0) + min(beat, BEAT_PER_PACKET_MAX))
        if judge == 255:
            # Tramo sin juicio: solo trae puntos, pero su 187 vaciaria el corazon. Si ha crecido o hay un WOW
            # esperando, esos puntos van con el siguiente juicio (el 187 lleva totales).
            if state["together"] or team in self.pending:
                return []
            return [self.pair_packet(team, note, [(slot, record)])]
        state["played"][slot] = (note, moment)
        packets = []
        pending = self.pending.get(team)
        if pending is not None and (pending["key"] != note or slot in pending["records"]):
            packets.extend(self.flush_pair(team))
            pending = None
        if pending is None:
            pending = self.pending[team] = {"key": note, "records": {}, "since": time.monotonic()}
        pending["records"][slot] = record
        played = all(state["played"].get(s, (-1,))[0] >= note for s in self.pair_members(team))
        if played or judge != 4:
            packets.extend(self.flush_pair(team))
        return packets

    def queue_jump(self, slot, move, ok, mission):
        """Salta salta (19). El cliente manda un 186 por secuencia (0x00905ba5). Cada 187 sustituye los movimientos de
        todos (0x0088ac56) y el personaje que no sale en el ultimo no se mueve (0x0088a809): se junta el mismo salto de
        toda la sala, no solo el de la pareja."""
        self.pair_of(slot)
        now = time.monotonic()
        if slot in self.jump_times and now - self.jump_times[slot] < JUMP_MIN_S:
            return []
        self.jump_times[slot] = now
        jump = self.jumps.get(slot, 0)
        self.jumps[slot] = jump + 1
        packets = []
        pending = self.pending.get(0)
        if pending is not None and jump > pending["key"]:
            packets.extend(self.flush_pair(0))
            pending = None
        record = (move, ok, mission)
        if pending is None and jump == self.jump_sent["key"]:
            return self.jump_packets(jump, {slot: record})   # llega cuando los demas ya salieron
        if pending is None and (self.jump_sent["key"] is None or jump > self.jump_sent["key"]):
            pending = self.pending[0] = {"key": jump, "records": {}, "since": now}
        if pending is None or jump < pending["key"]:
            # Un salto entero por detras: cuenta, pero moverlo ahora borraria el salto que toca.
            self.jump_points(slot, record)
            return packets
        pending["records"][slot] = record
        if all(self.jumps.get(s, 0) > jump for s in self.humans):
            packets.extend(self.flush_pair(0))
        return packets

    def flush_stale(self, max_age=PAIR_FLUSH_S, now=None):
        """Manda las jugadas que esperan desde hace max_age segundos o mas."""
        now = time.monotonic() if now is None else now
        packets = []
        for team, pending in list(self.pending.items()):
            if now - pending["since"] >= pending.get("wait", max_age):
                packets.extend(self.flush_pair(team))
        return packets

    def flush_pair(self, team):
        """187 con lo que esta esperando. Solo puestos con jugador: un puesto vacio cierra el cliente."""
        if self.mode == 27:
            return self.tournament_close()
        if self.mode == 16:
            return self.dance_close()
        if self.mode == 8:
            return self.survival_close()
        pending = self.pending.pop(team, None)
        records = {s: r for s, r in (pending or {"records": {}})["records"].items() if s in self.humans}
        if not records:
            return []
        if self.mode == 19:
            return self.jump_packets(pending["key"], records)
        self.pair_wows(team, pending["key"], [record[1] for record in records.values()])
        return [self.pair_packet(team, pending["key"], sorted(records.items()))]

    def pair_wows(self, team, note, judges):
        """Corazon, medidor y tiempo de Beat de la pareja (15) con los juicios de un mismo 187."""
        state = self.pair_state[team]
        wows = judges.count(4)
        # La misma cuenta que lleva el cliente para el tamaño del corazon.
        state["together"] = min(PAIR_HEART_MAX, state["together"] + 1) if wows > 1 else 0
        first = state["note"] != note
        state["note"] = note
        if state["state"] == 0:
            state["wows"] = min(BEAT_TIME_WOWS, state["wows"] + wows)
            if state["wows"] >= BEAT_TIME_WOWS:
                state.update(state=1, left=PAIR_BEAT_SEQUENCES)
            return
        if state["state"] == 1 and state["together"] >= PAIR_HEART_MAX:
            state["state"] = 2
        state["left"] -= first   # una secuencia cuenta una vez, aunque los dos juicios salgan por separado
        if state["left"] <= 0:
            state.update(state=0, wows=0)

    def pair_points(self, team):
        return min(0xffffffff, sum(self.scores.get(s, 0) for s in self.pair_members(team)))

    def pair_packet(self, team, note, records):
        # Receptor 0x00893376: lista 1 de 6 bytes y lista 2 de 16 (Beat acumulado al final).
        body = struct.pack("<HBH", 15, 1, note) + struct.pack("<BBIB", 1, team, self.pair_points(team), self.pair_state[team]["state"])
        body += bytes((len(records),)) + b"".join(
            bytes((s,)) + struct.pack("<I", self.scores[s]) + lane + bytes((judge,)) + moment
            + struct.pack("<H", min(0xffff, self.pair_beat.get(s, 0))) for s, (lane, judge, moment) in records)
        return 187, body

    def jump_points(self, slot, record):
        _, ok, mission = record
        if ok:
            self.add_score(slot, JUMP_POINTS[mission] * (2 if self.pair_of(slot)[1]["streak"] >= JUMP_FEVER else 1))

    def jump_packets(self, jump, records):
        """187 del 19 (receptor 0x0088ac2b) con todo lo que se sabe de un salto: por pareja, cuantos saltaron bien
        (2 = salto sincronizado), sus puntos y sus saltos seguidos; y el movimiento de cada puesto. Un equipo con
        movimiento tiene que estar en la primera lista (0x0088b03e lo lee sin comprobar)."""
        if self.jump_sent["key"] != jump:
            self.jump_sent = {"key": jump, "records": {}}
        sent = self.jump_sent["records"]
        for team in sorted({self.teams[s] for s in records}):
            state = self.pair_state[team]
            members = self.pair_members(team)
            before = [sent[s][1] for s in members if s in sent]
            hits = sum(before) + sum(records[s][1] for s in members if s in records)
            # Los dos bien, sube; uno de los dos, se mantiene; ninguno (o falla quien juega solo), vuelve a 0.
            # Cuenta una vez por salto, cuando ya han saltado los dos.
            if len(before) + sum(s in records for s in members) == len(members):
                state["streak"] = state["streak"] + 1 if hits == len(members) else state["streak"] if hits else 0
            for s in members:
                if s in records:
                    self.jump_points(s, records[s])
        sent.update(records)
        moves = {s: sent[s] for s in sorted(sent) if s in self.humans}
        teams = b""
        present = sorted({self.teams[s] for s in moves})
        for team in present:
            hits = sum(moves[s][1] for s in self.pair_members(team) if s in moves)
            teams += struct.pack("<BBIH", team, hits, self.pair_points(team), min(0xffff, self.pair_state[team]["streak"]))
        return [(187, struct.pack("<HBHB", 19, 1, 0, len(present)) + teams + bytes((len(moves),))
                 + b"".join(bytes((s,)) + struct.pack("<H", move) + bytes(4) for s, (move, _, _) in moves.items()))]

    # --- Sobrevivencia en equipo (8) -------------------------------------------------------------------------
    # La regla esta en el propio cliente, en la version de mision (CMissionTeamSurvivalLogic, 0x00940310); en red la
    # decide el servidor y el cliente solo aplica el 180. Por secuencia:
    # - Cuentan los WOW de los que siguen de pie. WOW grupal: todos los de pie de un equipo sacan WOW.
    # - Con WOW grupal de un equipo se sienta un rival: el de pie con menos puntos y, si empatan, el de puesto mas
    #   bajo (0x00940850-0x009408a8, puntos de 0x00929529).
    # - Si los dos lo hacen se sienta uno de cada equipo, salvo que a cada uno le quede uno de pie (0x00940824).
    # - Un equipo entero sentado pierde la ronda: h0 = 2 levanta a todos (ResetSurvivor) y el ganador suma 1 a su u8
    #   (0x00940c7b-0x00940d57). Al final gana quien tiene mas rondas y, si empatan, mas puntos (0x008b6c7f).
    def survival_standing(self, team):
        return sorted(s for s in self.occupied() if self.teams.get(s) == team and s not in self.mode_state["seated"])

    def survival_note(self, slot, body):
        """179: lo guarda en la secuencia que espera y, cuando la han mandado todos los de pie, la decide."""
        state = self.mode_state
        total = self.add_score(slot, struct.unpack_from("<I", body)[0])
        sequence, = struct.unpack_from("<H", body, 8)
        tail = body[4:]
        if slot in state["seated"]:
            # Sentado: sigue mandando notas (0x008b612c no mira si esta de pie) y no cuenta. Con baile -1 el receptor
            # se salta su registro (0x008b82f3) y no le corta la animacion de sentado.
            tail = tail[:2] + b"\xff\xff" + tail[4:]
        elif tail[2:4] != b"\xff\xff":
            state["tails"][slot] = tail
        packets = []
        pending = self.pending.get(0)
        seated = slot in state["seated"]
        if pending is not None and sequence > pending["key"] and not seated:
            packets += self.survival_close()      # alguien no mando la anterior: se decide sin el
            pending = None
        expected = pending["key"] if pending is not None else state["closed"] + 1
        if sequence <= state["closed"] or (seated and sequence != expected):
            # Llega tarde, o es de un sentado adelantado: se ve, pero no decide nada. Un sentado no cierra ni abre otra
            # secuencia que la que esperan los de pie (les faltaria su juicio y el WOW grupal).
            return packets + [(180, self.survival_packet([(slot, total, tail, SURVIVAL_ALIVE)]))]
        if pending is None:
            pending = self.pending[0] = {"key": sequence, "records": {}, "judges": {}, "since": time.monotonic(),
                                         "wait": SURVIVAL_WAIT_S}
        pending["records"][slot] = tail
        if slot not in state["seated"]:
            pending["judges"][slot] = body[10]
        if all(s in pending["judges"] for t in (1, 2) for s in self.survival_standing(t) if s in self.humans):
            packets += self.survival_close()
        return packets

    def survival_close(self):
        """Decide la secuencia que espera y manda un 180 con los juicios de todos y quien se sienta."""
        pending, state = self.pending.pop(0, None), self.mode_state
        if not self.started or pending is None:
            return []
        state["closed"] = pending["key"]
        seated, judges = state["seated"], dict(pending["judges"])
        for slot, profile in self.bots.items():
            if slot not in seated:
                # Los bots no mandan secuencias: su juicio sale de su precision, como el de sus notas.
                judges[slot] = 4 if self.rng.randrange(100) < profile["accuracy"] else 0
        standing = {team: self.survival_standing(team) for team in (1, 2)}
        group = {team: bool(standing[team]) and all(judges.get(s) == 4 for s in standing[team]) for team in (1, 2)}
        sit = []
        if not (group[1] and group[2] and len(standing[1]) == len(standing[2]) == 1):
            for team in (1, 2):
                if group[team] and standing[3 - team]:
                    sit.append(min(standing[3 - team], key=lambda s: (self.slot_score(s), s)))
        seated.update(sit)
        winner = next((3 - team for team in (1, 2) if any(self.teams.get(s) == team for s in self.occupied())
                       and not self.survival_standing(team)), 0)
        if winner:
            state["rounds"][winner] += 1
            seated.clear()                   # el cliente los levanta a todos con el h0 = 2
        records = {s: tail for s, tail in pending["records"].items() if s in self.humans}
        for slot in sit:
            if records.get(slot, b"\0\0\xff\xff")[2:4] == b"\xff\xff":
                # Con baile -1 el receptor se salta el registro y no lo sentaria (0x008b82f3): va su ultimo baile.
                records[slot] = state["tails"].get(slot) or struct.pack("<HhhBf", 0, 0, 0, 0, 0.0)
        entries = [(s, self.slot_score(s), records[s], SURVIVAL_OUT if s in sit else SURVIVAL_ALIVE)
                   for s in sorted(records)]
        return [(180, self.survival_packet(entries, 2 if winner else 0))] if entries else []

    def next_human(self, slot):
        humans = sorted(self.humans)
        return next((s for s in humans if s > slot), humans[0])

    def bomb_give(self, slot, previous):
        # 151 (0x0087e1dc): portador | anterior (0xFF = ninguno) | 0 | u32 sin uso. Son 7 bytes exactos (0x006b22bc):
        # con otro largo el cliente corta la conexion (PE_BADSIZE, 0x006aefe9).
        self.mode_state.update(carrier=slot, since=time.monotonic(), exploded=None)
        return [(151, bytes((slot, previous if previous in self.humans else 0xFF, 0)) + bytes(4))]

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
            self.cut_score(slot, BOMB_PENALTY)
            state["exploded"] = now
            return []
        if now - state["since"] >= BOMB_PASS_S:
            return self.bomb_give(self.next_human(carrier), carrier)
        return []

    def survival_packet(self, entries, h0=0):
        # 0x8b8133: cabecera de 12 bytes y registros de 17 (maximo 8). u8 h0 (2 = fin de ronda, 0x008b86e4) | u32
        # puntos rojo | u32 puntos azul | u8 rondas rojo | u8 rondas azul | u8 registros. Las rondas van al marcador
        # (0x00901ff3, lo lee 0x0075f286); con h0 = 2 gana la ronda el equipo cuyo u8 subio (0x008b81e1-0x008b8207).
        # Registro: puesto | u32 puntos | 11 bytes del 179 | estado (1 de pie, 2 se sienta). Los registros van antes
        # que el h0: el ultimo sentado y el fin de ronda caben en el mismo paquete.
        rounds = self.mode_state["rounds"]
        header = struct.pack("<BIIBBB", h0, self.team_total(1), self.team_total(2),
                             min(255, rounds[1]), min(255, rounds[2]), len(entries))
        return header + b"".join(bytes((slot,)) + struct.pack("<I", score) + tail[:11] + bytes((alive,))
                                 for slot, score, tail, alive in entries)

    def song_started(self, lead=0.0):
        """La cancion empieza a sonar dentro de `lead` segundos (el 46 de la sala): desde ahi cuentan los bots."""
        if self.bot_step == 0:
            self.bot_clock = time.monotonic() + lead + SONG_LEAD_S.get(self.mode, 0.0)

    def bot_judge(self, slot, profile):
        """Una nota de bot: sortea el juicio con su precision y suma combo, racha de WOW y puntos."""
        judge = 4 if self.rng.randrange(100) < profile["accuracy"] else self.rng.randrange(4)
        self.bot_combos[slot] = self.bot_combos[slot] + 1 if judge >= 2 else 0
        self.bot_wows[slot] = self.bot_wows.get(slot, 0) + 1 if judge == 4 else 0
        before = self.bot_scores[slot]
        total = self.add_bot_score(slot, (0, 300, 600, 850, 1000)[judge], judge)
        return judge, total - before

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
            # El instante de los juicios cuenta sin StartDelayTime (0x007f5e42), como el que mandan los clientes:
            # con el, el baile del bot se programaba StartDelayTime segundos tarde (0x006d9df8).
            moment = self.bot_step * interval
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
                    self.bpp_add_beat(slot, judge)
                    beat_time = self.bpp_step(judge, slot)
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
                    if slot in self.mode_state["seated"]:
                        tail = tail[:2] + b"\xff\xff" + tail[4:]
                    packets.append((180, self.survival_packet([(slot, self.bot_scores[slot], tail, SURVIVAL_ALIVE)])))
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
        self.read_note(identifier, body, slot)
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
            return self.survival_note(slot, body)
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
            if self.started and self.mode == 21:
                return [(90, bytes(4)), *self.ladder_intro(slot)]
            if self.started and self.mode == 23:
                return [(90, bytes(4)), *self.wow_fighter_intro(slot)]
            return [(90, bytes(4))]
        if identifier == 45 and len(body) == 4:
            # Durante una partida el 46 lo manda la sala, a todos a la vez (Room.sync_start).
            return [(46, body)]
        if identifier == 201 and not body and self.started:
            # 0x00535be6: confirmacion sin cuerpo al terminar la carga de musica.
            return [(202, b"")]
        if identifier == 159 and len(body) == 1:
            # 0x00531807: grupo, slot y estado de carga/accion.
            # El propio estado y el de los bots; el de los demas humanos llega por su conexion.
            return [(160, bytes((0, s)) + body) for s in [slot, *sorted(self.bots)]]
        if identifier == 749 and len(body) == 3 and body[0] == 2:
            if slot in self.humans:
                self.humans[slot]["ping"] = struct.unpack_from("<H", body, 1)[0]
            return [(750, room_ping_reply(body, {s: human.get("ping", 0) for s, human in self.humans.items()}))]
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
