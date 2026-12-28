"""Combinacion «Lala Jackpot» (2015 -> 2016): tabla de premios, curva del catalizador y sorteo.

Se abre con el objeto general 416 «Lala Jackpot» (50.000 Beat) y el catalizador es el 417 «Lala magica».
El cliente manda n >= 2 materiales de su inventario y cuantas Lala magica pone; el 2016 devuelve
exactamente 5 premios (analisis/paquetes/eventos_y_boda.md, A4).

Reglas acordadas con el equipo:

* El anillo y la criatura raros salen SIEMPRE permanentes (duracion 4); nunca por dias.
* Joyas de pareja, fondos de perfil y salas VIP salen por dias (1, 7 o 30), nunca permanentes: es como
  los vende el propio juego (dates A|B|C). Como ademas tienen max_quantity = 1, se sortean entre los que
  el jugador no tenga ahora mismo, asi que una repetida nunca es un premio muerto.
* Las Lala magica suben la probabilidad de los dos raros con rendimiento decreciente: cada una suma
  menos que la anterior, asi que meter diez no desperdicia ninguna, solo rinde menos por unidad.
  Mas alla de CATALIZADOR_MAX no se cobran ni se usan: se quedan en el inventario.
* El valor de los materiales no toca la probabilidad de los raros, solo los dias de lo que caduca.
  Se puntua por precio y no por rareza a proposito: nadie deberia quemar una pieza Rare aqui.
"""
import random

JACKPOT_SN = 416          # objeto general que abre la ventana
CATALYST_SN = 417         # Lala magica
PREMIOS = 5               # el 2016 lleva exactamente 5 casillas (0x4d6e9f)
MATERIALES_MIN = 2        # el propio cliente lo exige (INVEN_COMBINATION_COUNT_ERROR)
CATALIZADOR_MAX = 10      # tope de lo que se cobra y se usa

# Duraciones de compra: 1 = un dia, 2 = siete, 3 = treinta, 4 = indefinido.
# Tipos de premio tal y como los nombra servidor/juego/mail.py: 0 Beat, 10 corazones, 101 EXP,
# 11 pareja (joyas y fondos) y 7 accesorios (las piezas raras).
TIPO_BEAT, TIPO_CORAZONES, TIPO_EXP, TIPO_PAREJA, TIPO_ACCESORIO = 0, 10, 101, 11, 7

PERMANENTE = 4
SIN_CADUCIDAD = 1         # lo que no caduca (Beat, corazones, consumibles) viaja con 1, como las cajas

MAIL_TITLE = b"Lala Jackpot"
MAIL_TEXT = b"Premio obtenido de Lala Jackpot."

# Pesos base por casilla, sobre 1000. Los dos raros se multiplican por la curva del catalizador.
PESOS = (
    ("beat", 330),
    ("exp", 250),
    ("corazones", 230),
    ("fondo", 85),
    ("vip", 55),
    ("joya", 40),
    ("anillo", 7),
    ("criatura", 3),
)
RAROS = ("anillo", "criatura")

# Cantidad de Beat (tipo 0: el SN es la cantidad). Media ~16.700 por casilla.
BEAT_AMOUNTS = ((5000, 30), (10000, 30), (20000, 25), (40000, 12), (80000, 3))
# Experiencia suelta (tipo 101: el SN es la cantidad). En nivel 20 hacen falta 40.000 para subir,
# asi que el premio gordo de EXP vale mas de media subida ahi y se nota poco pasado el 40.
EXP_AMOUNTS = ((3000, 30), (6000, 30), (12000, 25), (25000, 12), (50000, 3))
# Corazones (tipo 10: el SN es cuantos).
CORAZONES = (40, 60)
# Joyas de pareja de bono bajo (<= 50 %). Las de 70 % en adelante no entran.
JOYAS = ((5, 30), (32, 25), (33, 20), (34, 13), (37, 7), (63, 5))
# Prefijo del icono de los fondos de perfil en la tienda de pareja (Couple_Bg_basicIcon, Couple_Bg_Sicon14...).
PREFIJO_FONDO = "Couple_Bg"
# Partes de los accesorios raros: el impar de cada pareja es el anillo y el par la criatura.
PARTE_ANILLO, PARTE_CRIATURA = "Rare_1", "Rare_2"

# Dias segun lo que valieran los materiales. Nunca permanente.
DURACIONES = (
    (2, ((1, 75), (2, 22), (3, 3))),
    (5, ((1, 60), (2, 32), (3, 8))),
    (9, ((1, 45), (2, 40), (3, 15))),
    (None, ((1, 30), (2, 45), (3, 25))),
)


def multiplicador(catalizadores):
    """Cuanto se multiplican los pesos de los raros con esas Lala magica (rendimiento decreciente)."""
    n = usadas(catalizadores)
    return 1 + 8 * n / (n + 3)


def usadas(catalizadores):
    """Cuantas Lala magica se cobran de verdad: el resto se queda en el inventario."""
    return max(0, min(int(catalizadores), CATALIZADOR_MAX))


def puntos_material(entry):
    """Puntos de un material por lo que costaba. Lo de Beat no puntua: esto premia vaciar el armario."""
    if not entry or entry.get("currency") != "Cash":
        return 0
    precio = entry.get("fixed") or 0
    return 1 if precio <= 500 else 2 if precio <= 1500 else 3


def pesos_duracion(puntos):
    for tope, pesos in DURACIONES:
        if tope is None or puntos <= tope:
            return pesos
    return DURACIONES[-1][1]


def _elegir(rng, opciones):
    valores, pesos = zip(*opciones)
    return rng.choices(valores, weights=pesos, k=1)[0]


def _raros(cat, form, parte, excluidos=()):
    """Piezas raras de esa parte que ese cuerpo puede llevar y no tenga ya.

    Salen permanentes, asi que una repetida no se puede llevar ni vale casi nada: no es premio. Las agotadas
    (condicion SoldOut) la tienda ya no las vende, y por aqui tampoco salen: como los fondos.
    """
    if not cat or not form:
        return ()
    return tuple((entry["kind"], entry["sn"]) for entry in cat.values()
                 if entry.get("kind") == 7 and entry.get("part") == parte
                 and entry.get("avatar_class") == form and entry.get("sell")
                 and entry.get("condition") != "SoldOut"
                 and (entry["kind"], entry["sn"]) not in excluidos)


def _fondos(cat, excluidos):
    """Fondos de perfil que no tenga ya puestos en el inventario.

    El tipo 11 es toda la tienda de pareja junta y la ficha no trae categoria: lo unico que separa
    los fondos de las poses, las pieles y las joyas es el nombre del icono (Couple_Bg_*).
    """
    if not cat:
        return ()
    return tuple((entry["kind"], entry["sn"]) for entry in cat.values()
                 if entry.get("kind") == TIPO_PAREJA and entry.get("sell")
                 and str(entry.get("file") or "").startswith(PREFIJO_FONDO)
                 and entry.get("condition") not in ("Basic", "SoldOut")
                 and (TIPO_PAREJA, entry["sn"]) not in excluidos)


def _joyas(excluidos):
    return tuple((sn, peso) for sn, peso in JOYAS if (TIPO_PAREJA, sn) not in excluidos)


def _vips(excluidos):
    """Salas VIP que no tenga vigentes. Las 14 se venden solo por dias (dates A|B|C), igual que las joyas."""
    from servidor.juego.random_boxes import _VIP_ROOMS
    return tuple(par for par in _VIP_ROOMS if par not in excluidos)


def premio(categoria, cat, form, excluidos, puntos, rng):
    """Un premio (kind, sn, duracion), o None si esa categoria no tiene nada que dar."""
    if categoria == "beat":
        return TIPO_BEAT, _elegir(rng, BEAT_AMOUNTS), SIN_CADUCIDAD
    if categoria == "exp":
        return TIPO_EXP, _elegir(rng, EXP_AMOUNTS), SIN_CADUCIDAD
    if categoria == "corazones":
        return TIPO_CORAZONES, rng.randint(*CORAZONES), SIN_CADUCIDAD
    if categoria == "joya":
        disponibles = _joyas(excluidos)
        if not disponibles:
            return None
        return TIPO_PAREJA, _elegir(rng, disponibles), _elegir(rng, pesos_duracion(puntos))
    if categoria == "fondo":
        disponibles = _fondos(cat, excluidos)
        if not disponibles:
            return None
        kind, sn = rng.choice(disponibles)
        return kind, sn, _elegir(rng, pesos_duracion(puntos))
    if categoria == "vip":
        disponibles = _vips(excluidos)
        if not disponibles:
            return None
        kind, sn = rng.choice(disponibles)
        return kind, sn, _elegir(rng, pesos_duracion(puntos))
    if categoria in RAROS:
        parte = PARTE_ANILLO if categoria == "anillo" else PARTE_CRIATURA
        disponibles = _raros(cat, form, parte, excluidos)
        if not disponibles:
            return None
        kind, sn = rng.choice(disponibles)
        return kind, sn, PERMANENTE
    return None


def pool(catalizadores):
    """Pesos por casilla con el catalizador ya aplicado."""
    factor = multiplicador(catalizadores)
    return tuple((nombre, peso * factor if nombre in RAROS else peso) for nombre, peso in PESOS)


def roll(catalizadores, puntos, cat=None, form=None, excluidos=(), rng=None):
    """Los PREMIOS premios de una tirada, como (kind, sn, duracion)."""
    picker = rng or random
    opciones = pool(catalizadores)
    # Lo que ya salio en esta misma tirada tampoco se repite: con max_quantity = 1 la segunda copia
    # seria un premio muerto, igual que una que ya tuviera en el inventario.
    vistos = set(excluidos)
    salida = []
    for _ in range(PREMIOS):
        categoria = _elegir(picker, opciones)
        ganado = premio(categoria, cat, form, vistos, puntos, picker)
        if ganado is not None and categoria not in ("beat", "exp", "corazones"):
            vistos.add((ganado[0], ganado[1]))
        if ganado is None:
            # Sin nada que dar en esa categoria (ya tiene todas las joyas, o el cuerpo no tiene raros):
            # Beat en su lugar, que nunca falla. Mejor eso que una casilla vacia.
            ganado = (TIPO_BEAT, _elegir(picker, BEAT_AMOUNTS), SIN_CADUCIDAD)
        salida.append(ganado)
    return salida
