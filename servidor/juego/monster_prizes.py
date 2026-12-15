"""Premios de las cartas de Derrota al monstruo (30).

Del cliente (R):
- La pantalla de carga del modo nombra los premios posibles (beat, experiencia, Lala Jackpot y Lala magica) y dice que
  con mas dificultad y mas jugadores son mejores; los objetos del jefe se usan en el Lala Jackpot.
- El icono de la carta sale del tipo del 187 (0x007a1056): 0 beat, 1 y 9 ropa, 7 accesorio (solo el SN de una gema,
  categoria Boss = 0x33, dibuja la gema), 8 objeto general, 10 corazones, 101 exp. Al primero le pone el icono doble.
- Las gemas son accesorios de itemtable_acc.slk con la categoria Boss: tres por jefe y genero.
Las cantidades y probabilidades no estan en el cliente: las pone el equipo en monster_prizes.json.
"""
import json
from pathlib import Path

TABLE = Path(__file__).with_name("monster_prizes.json")
BEAT, GEM, ITEM, HEARTS, EXP = 0, 7, 8, 10, 101      # tipo de la carta en el 187 sub 4/5
KINDS = {"beat": BEAT, "exp": EXP, "corazones": HEARTS, "gema": GEM, "objeto": ITEM}
AMOUNTS = (BEAT, EXP, HEARTS)
MALE, FEMALE = 0, 1
# SN de las gemas por jefe y genero: variantes 1, 2 y 3 (2000, 5000 y 10000 en la tabla del cliente).
GEMS = {
    1: ((2799, 2800, 2801), (2808, 2809, 2810)),
    2: ((2802, 2803, 2804), (2811, 2812, 2813)),
    3: ((2805, 2806, 2807), (2814, 2815, 2816)),
    4: ((3145, 3146, 3147), (3148, 3149, 3150)),
}
DEFAULT_DURATION = 4   # para siempre
MAIL_TITLE = b"Premio del jefe"
MAIL_TEXT = b"Has ganado un premio en Derrota al monstruo. Recogelo en este correo."


def _entry(raw):
    name, weight = raw["premio"], raw["peso"]
    if name not in KINDS or type(weight) is not int or weight < 0:
        raise ValueError(f"Premio del jefe inválido: {raw}")
    kind = KINDS[name]
    field = {GEM: "variante", ITEM: "sn"}.get(kind, "cantidad")
    value, players, duration = raw.get(field, 0), raw.get("jugadores", 1), raw.get("duracion", DEFAULT_DURATION)
    if any(type(number) is not int for number in (value, players, duration)) or duration not in (1, 2, 3, 4):
        raise ValueError(f"Premio del jefe inválido: {raw}")
    if weight and (not 1 <= value <= 0x7FFFFFFF or (kind == GEM and value > 3)):
        raise ValueError(f"Premio del jefe encendido sin {field}: {raw}")
    return dict(kind=kind, value=value, weight=weight, players=players, duration=duration)


def load(path=None):
    """{"ace": multiplicador del primero, 1: [premios], 2: [...], 3: [...]}; ValueError si la tabla esta mal."""
    raw = json.loads(Path(path or TABLE).read_text(encoding="utf-8"))
    table = {"ace": raw.get("multiplicador_as", 1)}
    if type(table["ace"]) is not int or table["ace"] < 1:
        raise ValueError("multiplicador_as debe ser un entero desde 1")
    for level in (1, 2, 3):
        table[level] = [_entry(entry) for entry in raw["niveles"][str(level)]]
        if not any(entry["weight"] and entry["players"] <= 1 for entry in table[level]):
            raise ValueError(f"El nivel {level} del jefe no tiene ningún premio encendido para un jugador")
    return table


def draw(table, rng, monster, level, players, gender, ace):
    """Sortea el premio de una carta: {"kind", "value", "duration"}. En gemas y objetos, value es el SN."""
    entries = [entry for entry in table[level] if entry["weight"] and entry["players"] <= players]
    entry = rng.choices(entries, [entry["weight"] for entry in entries])[0]
    value = entry["value"]
    if entry["kind"] == GEM:
        value = GEMS[monster][gender][value - 1]
    elif entry["kind"] in AMOUNTS and ace:
        value = min(0x7FFFFFFF, value * table["ace"])
    return dict(kind=entry["kind"], value=value, duration=entry["duration"])
