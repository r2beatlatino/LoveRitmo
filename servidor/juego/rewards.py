"""Experiencia y Beat que da cada canción terminada.

El cliente no trae tabla de premios por canción (musictable no tiene columnas de recompensa y
leveltable solo los umbrales): la fórmula base era del servidor original. Esta es propia del
servidor privado y se ajusta aquí.

El paquete 81 lleva por jugador la Exp ganada (int16 en 5) y el Beat ganado (int16 en 7). El cliente
los suma él solo: Exp a la XP del jugador en la sala (paquete 34), de ahí recalcula el nivel con
LevelTable, y Beat a su saldo. No espera otro paquete.
"""
from servidor.juego.progression import LEVEL_XP

# Las partidas más cortas no dan premio: empezar y terminar al instante no puede servir para acumular.
MIN_REWARD_S = 30.0
BASE_EXP, SCORE_PER_EXP = 20, 1000
BASE_BEAT, SCORE_PER_BEAT = 100, 200
WINNER_BONUS = 1.2  # primer puesto con dos o más personas en la sala
FIELD_MAX = 32767   # int16 del paquete
# Cada modo puntua a su manera y de esos puntos salen la Exp y el Beat, asi que los que se salen de la norma llevan
# su escala, como (multiplicar, dividir). Van por separado porque casi nunca hace falta la misma en las dos:
#   Sin parar (17 y 18) encadena varias canciones, asi que su Exp alta esta bien y lo unico que sobra es el Beat:
#   con los puntajes reales (676 465 y 1 427 897 medidos el 23-dic-2026) se iba siempre al tope, porque la formula
#   por puntos llega a 1400 con solo 260 000. El 18 ya multiplica por 3 (room_runtime.NONSTOP_FACTOR), asi que su
#   divisor es el triple y los dos pagan igual.
#   Salta salta (19) puntua de 1 en 1 (1 o 2 por salto) y una cancion da unos 27 saltos (medido sobre las 237
#   canciones), asi que se quedaba corto en las dos: pagaba menos que jugar mal en cualquier otro modo.
# Solo tocan la formula por puntos: los modos que mandan juicios cobran el Beat por desempeno y no pasan por aqui.
EXP_SCALE = {19: (5000, 1)}
BEAT_SCALE = {17: (1, 7), 18: (1, 21), 19: (1800, 1)}
REWARD_SCALE_ALIAS = {26: 18}   # Sin parar de locura 0 space (26) comparte la escala del 18.
# Beat por desempeño (regla propia, 20-dic-2026, pedida por Eñeños). Antes el Beat salía del puntaje (100 + puntos/200) y
# con puntajes de millones daba ~20 000 por canción. El cliente no trae tabla de premio por canción (la del modo evento,
# gamemode_eventmodereward, paga decenas o cientos de GM), así que se cuenta lo que hizo cada jugador:
#   all combo = ningún juicio por debajo de scoring.COMBO_JUDGE (ni MAL ni UY);
#   alto = 80 % o más de WOW+BIEN; medio = más de la mitad; bajo = el resto.
# Los bonos (horario, sala VIP, accesorios, mascota, Fam, joya, superpoder, dobladores) van encima, como siempre.
BEAT_BY_PERFORMANCE = {"bajo": 200, "medio": 600, "alto": 1000, "all_combo": 1400}
HIGH_SHARE, MID_SHARE = 0.8, 0.5
WOW, GOOD = 4, 3


def scaled(score, scale, mode):
    """Los puntos de un modo llevados a la escala comun, para que el premio no dependa de como puntue cada uno."""
    mode = REWARD_SCALE_ALIAS.get(mode, mode)
    multiply, divide = scale.get(mode, (1, 1))
    return score * multiply // divide


def performance(judges):
    """Nivel de desempeño por los juicios contados ({juicio: cantidad}, 4 WOW … 0 UY); None si no hubo juicios."""
    from servidor.juego.scoring import COMBO_JUDGE
    total = sum(judges.values()) if judges else 0
    if not total:
        return None
    if all(judge >= COMBO_JUDGE for judge, count in judges.items() if count):
        return "all_combo"
    share = (judges.get(WOW, 0) + judges.get(GOOD, 0)) / total
    return "alto" if share >= HIGH_SHARE else "medio" if share > MID_SHARE else "bajo"


def song_rewards(score, rank=1, humans=1, mode=None, judges=None):
    """(exp, beat) por una canción con esa puntuación. Sin puntuación no hay premio. La Exp sale de los puntos; el
    Beat, del desempeño (judges). Los modos que no mandan juicios (17, 18 y 19) cobran por puntos, con el tope del
    all combo y cada uno con su escala (EXP_SCALE, BEAT_SCALE)."""
    if score <= 0:
        return 0, 0
    exp = BASE_EXP + scaled(score, EXP_SCALE, mode) // SCORE_PER_EXP
    level = performance(judges)
    beat = (BEAT_BY_PERFORMANCE[level] if level else
            min(BASE_BEAT + scaled(score, BEAT_SCALE, mode) // SCORE_PER_BEAT, BEAT_BY_PERFORMANCE["all_combo"]))
    if humans > 1 and rank == 1:
        exp, beat = int(exp * WINNER_BONUS), int(beat * WINNER_BONUS)
    return min(exp, FIELD_MAX), min(beat, FIELD_MAX)


def level_for_experience(experience):
    """Nivel que corresponde a una XP total según LevelTable."""
    return max((level for level, threshold in LEVEL_XP.items() if threshold <= experience and level <= 99), default=1)


def grant_experience(characters, account, amount):
    """Suma XP a la cuenta (sin superar el limite de 32 bits) y sincroniza character_levels."""
    connection = characters.connection
    connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (?)", (account,))
    row = connection.execute(
        "SELECT experience FROM character_settings WHERE account = ?",
        (account,),
    ).fetchone()
    current_exp = row[0] if row else 0
    new_exp = min(2147483647, current_exp + amount)
    connection.execute(
        "UPDATE character_settings SET experience = ? WHERE account = ?",
        (new_exp, account),
    )
    if characters.get(account) is not None:
        # Como el resto del servidor: la experiencia sube el nivel, nunca lo baja (puede estar puesto a mano).
        level = min(99, max(characters.level(account), level_for_experience(new_exp)))
        connection.execute(
            "INSERT INTO character_levels(account, level) VALUES (?, ?) "
            "ON CONFLICT(account) DO UPDATE SET level = excluded.level",
            (account, level),
        )
    return new_exp
