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
# antes cada salto), asi la Exp y el Beat de la cancion no cambian.
MODE_SCALE = {19: 100}


def song_rewards(score, rank=1, humans=1, mode=None):
    """(exp, beat) por una canción con esa puntuación. Sin puntuación no hay premio."""
    if score <= 0:
        return 0, 0
    score *= MODE_SCALE.get(mode, 1)
    exp = BASE_EXP + score // SCORE_PER_EXP
    beat = BASE_BEAT + score // SCORE_PER_BEAT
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
