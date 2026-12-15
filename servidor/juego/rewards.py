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

# Poderes especiales de la sala de espera (SpecialtemInfo.slk, tipo 8 -> 1504/1505):
# cada SN da multiplicadores (EXP, Beat, EXP de pareja) para la siguiente cancion terminada.
POWER_EFFECTS = {
    244: (1, 2, 1),   # Super poder beat
    255: (1, 2, 1),   # Super Beat(5+1)
    256: (1, 2, 1),   # Super Beat(10+3)
    245: (2, 1, 1),   # Super poder Envolven (EXP)
    257: (2, 1, 1),   # Super Exp(5+1)
    258: (2, 1, 1),   # Super Exp(10+3)
    246: (2, 2, 1),   # Super doble poder (EXP + Beat)
    259: (2, 2, 1),   # Doble poder(5+1)
    260: (2, 2, 1),   # Doble poder(10+3)
    261: (1, 1, 2),   # Super love power
    351: (1, 1, 2),   # Super Love Power
    352: (1, 1, 2),   # Love Power (5+1)
    353: (1, 1, 2),   # Love Power (10+3)
    363: (1, 1, 2),   # Love Power(x10)
    364: (1, 1, 2),   # Love Power(x15)
    365: (1, 1, 2),   # Love Power(x20)
    380: (1, 1, 2),   # Love Power(x5)
}


def is_power_item(sn):
    return sn in POWER_EFFECTS


def combine_powers(current, item_sn):
    """Combina el multiplicador activo (exp, beat, love) con el nuevo poder activado."""
    cur = current or (1, 1, 1)
    eff = POWER_EFFECTS.get(item_sn, (1, 1, 1))
    return max(cur[0], eff[0]), max(cur[1], eff[1]), max(cur[2], eff[2])


def song_rewards(score, rank=1, humans=1):
    """(exp, beat) por una canción con esa puntuación. Sin puntuación no hay premio."""
    if score <= 0:
        return 0, 0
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
