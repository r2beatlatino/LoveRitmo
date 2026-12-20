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
# Salta salta (19) puntua de 1 en 1: para el premio, cada punto vale lo que 100 de los demas modos (lo que valia
# antes cada salto), asi la Exp y el Beat no se hunden.
MODE_SCALE = {19: 100}
# Beat por desempeño (regla propia, 20-dic-2026, pedida por Eñeños). Antes el Beat salía del puntaje (100 + puntos/200) y
# con puntajes de millones daba ~20 000 por canción. El cliente no trae tabla de premio por canción (la del modo evento,
# gamemode_eventmodereward, paga decenas o cientos de GM), así que se cuenta lo que hizo cada jugador:
#   all combo = ningún juicio por debajo de scoring.COMBO_JUDGE (ni MAL ni UY);
#   alto = 80 % o más de WOW+BIEN; medio = más de la mitad; bajo = el resto.
# Los bonos (horario, sala VIP, accesorios, mascota, Fam, joya, superpoder, dobladores) van encima, como siempre.
BEAT_BY_PERFORMANCE = {"bajo": 200, "medio": 600, "alto": 1000, "all_combo": 1400}
HIGH_SHARE, MID_SHARE = 0.8, 0.5
WOW, GOOD = 4, 3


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
    Beat, del desempeño (judges). Los modos que no mandan juicios cobran por puntos, con el tope del all combo."""
    if score <= 0:
        return 0, 0
    score *= MODE_SCALE.get(mode, 1)
    exp = BASE_EXP + score // SCORE_PER_EXP
    level = performance(judges)
    beat = BEAT_BY_PERFORMANCE[level] if level else min(BASE_BEAT + score // SCORE_PER_BEAT, BEAT_BY_PERFORMANCE["all_combo"])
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
