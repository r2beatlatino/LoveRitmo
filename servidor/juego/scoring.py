"""Aumento de la puntuacion: una sola configuracion para todos los modos (documentacion/SERVIDOR.md, «Puntuación»).

El cliente calcula los puntos de cada nota y manda el incremento ya hecho: 1000 por flecha correcta (2000 en locura,
0x009031c0), 4000/3000/2000/1000/0 en el espacio segun el tiempo (0x00902c99) y, por cada acierto, el bono de combo
(2000c - 2000) // (c + 50) (0x009025d7). El servidor suma y devuelve el TOTAL, que el cliente asigna (0x00802606).
Por eso aqui no se vuelve a calcular nada de eso: se aumenta lo que llega. Todo va en porcentajes enteros (100 = sin
cambio) y con los valores neutros el total es exactamente el del cliente.

RoomSession.add_score es el unico sitio que aplica esta configuracion. La Exp, el Beat y el daño al jefe siguen
usando los puntos sin aumentar (RoomSession.base_score).
"""
import struct
from dataclasses import dataclass, field

U32 = 0xffffffff
PERCENT_MAX = 1000
JUDGE_POINTS_MAX = 5000
MODES = range(1, 33)
# Salta salta (19) cuenta de 1 en 1 y su marcador solo sabe dibujar ganancias de 1, 2, 4 y 8 (0x0077e467): no se aumenta.
FIXED_MODES = (19,)
# Orden de score_judge_points: WOW, BIEN, NORMAL, MAL y UY (juicios 4, 3, 2, 1 y 0 del cliente).
JUDGES = (4, 3, 2, 1, 0)
# Frases seguidas con NORMAL o mejor para que cuente score_combo_percent (regla pedida; el corte es el de los bots).
COMBO_STREAK = 5
COMBO_JUDGE = 2
# Donde va el juicio de la frase (0..4; 255 = tramo sin juicio) en cada paquete del cliente, sin contar el 186.
JUDGE_AT = {72: (18, 11), 134: (17, 11), 147: (13, 8), 153: (15, 10), 163: (17, 10), 179: (15, 10)}
# Lo mismo en el 186, por (modo, subcomando). Los que no estan no mandan el juicio junto a los puntos.
MODE_JUDGE_AT = {(12, 2): 11, (13, 2): 13, (14, 2): 13, (15, 1): 13, (16, 1): 11, (20, 1): 13, (21, 5): 13,
                 (22, 3): 13, (23, 1): 14, (25, 1): 13, (27, 1): 11, (29, 1): 19,
                 (30, 1): 14}
# Byte con el nivel de locura del jugador: solo lo llevan el 72 y el 134 (0x00880a57).
FEVER_AT = 6
FEVER_PACKETS = (72, 134)
BONUS_PACKET = 74


@dataclass(frozen=True)
class Scoring:
    """Valores neutros: sin configuracion, la puntuacion es la del cliente."""
    percent: int = 100
    mode_percent: dict = field(default_factory=dict)
    combo_percent: int = 100
    fever_percent: int = 100
    bonus_percent: int = 100
    judge_points: tuple = (0, 0, 0, 0, 0)

    def rate(self, mode):
        """Multiplicador global por el del modo, sobre 10000."""
        if mode in FIXED_MODES:
            return 10000
        return self.percent * self.mode_percent.get(mode, 100)

    def points(self, delta, judge=None, streak=0, fever=False, bonus=False):
        """Puntos de una nota con los bonos propios, antes del multiplicador global y del modo."""
        if streak >= COMBO_STREAK:
            delta = delta * self.combo_percent // 100
        if fever:
            delta = delta * self.fever_percent // 100
        if bonus:
            delta = delta * self.bonus_percent // 100
        if judge in JUDGES:
            delta += self.judge_points[JUDGES.index(judge)]
        return delta

    def scale(self, points, mode):
        return points * self.rate(mode) // 10000


NEUTRAL = Scoring()


def read_note(identifier, body):
    """(juicio de la frase o None, nivel de locura o None) de un paquete de puntos del cliente."""
    judge = None
    if identifier == 186 and len(body) >= 3:
        offset = MODE_JUDGE_AT.get((struct.unpack_from("<H", body)[0], body[2]))
        if offset is not None and len(body) > offset:
            judge = body[offset]
    elif identifier in JUDGE_AT and len(body) == JUDGE_AT[identifier][0]:
        judge = body[JUDGE_AT[identifier][1]]
    level = body[FEVER_AT] if identifier in FEVER_PACKETS and len(body) > FEVER_AT else None
    return judge, level


def _integer(value, name, maximum):
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value)
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f"{name}: debe ser un entero entre 0 y {maximum}")
    return value


def parse_mode_percent(value):
    """{"17": 120} en server.json o «17:120,30:90» en LR_PUNTOS_MODO -> {17: 120, 30: 90}."""
    name = "score_mode_percent (LR_PUNTOS_MODO)"
    if isinstance(value, (list, tuple)):
        parts = [str(item).split(":") for item in value]
        if any(len(part) != 2 for part in parts):
            raise ValueError(f"{name}: se espera modo:porcentaje, por ejemplo 17:120,30:90")
        if len({part[0].strip() for part in parts}) != len(parts):
            raise ValueError(f"{name}: hay un modo repetido")
        value = dict(parts)
    if not isinstance(value, dict):
        raise ValueError(f"{name}: se espera un objeto modo: porcentaje")
    result = {}
    for mode, percent in value.items():
        number = str(mode).strip()
        if not number.isdigit() or int(number) not in MODES:
            raise ValueError(f"{name}: {mode!r} no es un modo (1 a 32)")
        result[int(number)] = _integer(percent, name, PERCENT_MAX)
    return result


def parse_judge_points(value):
    name = "score_judge_points (LR_PUNTOS_JUICIO)"
    if not isinstance(value, (list, tuple)) or len(value) != len(JUDGES):
        raise ValueError(f"{name}: se esperan 5 numeros: WOW, BIEN, NORMAL, MAL y UY")
    return tuple(_integer(item, name, JUDGE_POINTS_MAX) for item in value)


PERCENTS = (("score_percent", "LR_PUNTOS", "percent"), ("score_combo_percent", "LR_PUNTOS_COMBO", "combo_percent"),
            ("score_fever_percent", "LR_PUNTOS_LOCURA", "fever_percent"),
            ("score_bonus_percent", "LR_PUNTOS_BONO", "bonus_percent"))


def from_config(config):
    """Scoring de una configuracion (server.json con las LR_* encima). Lo que falta queda neutro."""
    values = {attribute: _integer(config[option], f"{option} ({variable})", PERCENT_MAX)
              for option, variable, attribute in PERCENTS if option in config}
    if "score_mode_percent" in config:
        values["mode_percent"] = parse_mode_percent(config["score_mode_percent"])
    if "score_judge_points" in config:
        values["judge_points"] = parse_judge_points(config["score_judge_points"])
    return Scoring(**values)
