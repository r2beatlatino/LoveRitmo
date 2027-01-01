"""Panel de usuario del lobby sin el apartado de Cash (parte de Sin Cash, documentacion/SIN_CASH.md).

El panel de la esquina de abajo a la izquierda no dibuja sus etiquetas con fuente: la imagen de fondo
MediaPath\\UI\\LobbyRenewal\\user_info_base.png (291x206) ya trae pintados "Level", "Fam", "Beat", "Cash", la estrella
y "Corazon", y tambien el boton dorado "Recargar Cash". Encima van los sprites de los botones y los numeros. Por eso
el C11 (cliente/sin_cash.py, PANEL) deja la casilla del Cash vacia pero la palabra sigue ahi: es parte del dibujo.

Este modulo arma, a partir de esa imagen, dos imagenes NUEVAS:

    info_base.png.spak      el mismo panel sin la palabra "Cash" ni el boton dorado
    ge_bt_normal.png.spak   55x80 transparente, para que el sprite del boton tampoco se dibuje

Las de fabrica no se tocan. El lobby las elige por nombre (R 0x5274a2 / 0x5274b5 el fondo, 0x5274c8 / 0x5274db /
0x5274ee y sus tres _TN el boton); el parche en memoria (cliente/sin_cash.py, PANEL_IMAGENES) pasa a empujar el mismo
texto unos bytes mas adelante, "info_base.png" y "ge_bt_normal.png", y el juego los busca en la misma carpeta. Solo se
aplica si los dos archivos estan (listo()); si faltan, queda el panel de fabrica.

Los huecos se rellenan copiando fondo de la misma fila, a la izquierda, donde el panel esta limpio: el degradado
cambia dos o tres niveles en todo el ancho y el patron de puntitos se repite, asi que la costura no se ve.

El origen puede venir del .spak suelto o del LobbyRenewal.PAK. No usa Pillow.
"""
import hashlib
import struct
import zlib
from pathlib import Path

from cliente.boton_tienda import escribir_png, escribir_spak, leer_png, leer_spak

CARPETA = Path("UI") / "LobbyRenewal"
PAQUETE = "LobbyRenewal.PAK"
ORIGEN = "user_info_base.png"
ORIGEN_SHA256 = "08ff3d4dcfe1cead716a8d0185a188a89477b806eb08f456243bf789517c5f5b"
FONDO, BOTON = "info_base.png", "ge_bt_normal.png"
TAMANIO = (291, 206)
TAMANIO_BOTON = (55, 80)
# (x0, y0, x1, y1, de cuantos pixeles a la izquierda se copia el fondo). Medido sobre la imagen de fabrica:
# la palabra "Cash" ocupa x 102..141, y 113..126; el boton dorado, x 226..278, y 92..166.
HUECOS = (
    ( 99, 110, 142, 130,  -45),    # la palabra "Cash"
    (116, 128, 138, 150,  -45),    # la estrella, que se vuelve a pintar mas arriba
    (222,  88, 283, 171, -200),    # el boton dorado
)
# (x0, y0, x1, y1, dy): lo que se recorta antes de tapar los huecos y se vuelve a pintar dy pixeles mas abajo, solo
# los pixeles que no son fondo. Al irse la fila del Cash quedan tres filas en un panel de cuatro; el numero de las
# estrellas pasa de y=134 a y=124 (cliente/sin_cash.py, PANEL_IMAGENES), asi que su estrella sube los mismos 10 y las
# tres quedan repartidas: Beat 96, estrella 124, Corazon 153.
MUDANZAS = (
    (116, 128, 138, 150, -10),
)


def leer_del_pak(datos, nombre):
    """El contenido de `nombre` dentro de un QPACK de varios archivos (cabecera de 21 bytes, entradas de 520)."""
    if datos[:6] != b"QPACK\0":
        raise ValueError("No es un QPACK")
    cuantos, = struct.unpack_from("<I", datos, 10)
    for i in range(cuantos):
        entrada = 21 + i * 520
        if entrada + 520 > len(datos):
            break
        if datos[entrada:entrada + 512].split(b"\0", 1)[0].decode("cp1252").lower() == nombre.lower():
            largo, inicio = struct.unpack_from("<II", datos, entrada + 512)
            if inicio + largo <= len(datos):
                return datos[inicio:inicio + largo]
    raise ValueError(f"{nombre} no esta en el paquete")


def es_fondo(pixeles, ancho, x, y, referencia):
    """True si ese pixel es el fondo del panel (el degradado con puntitos), no dibujo."""
    o = (y * ancho + x) * 4
    return max(abs(pixeles[o + i] - referencia[i]) for i in range(3)) <= 40


def sin_apartado_de_cash(ancho, alto, pixeles):
    """La palabra "Cash" y el boton dorado, tapados con el fondo de su misma fila; la estrella, diez pixeles mas arriba."""
    salida = bytearray(pixeles)
    referencia = tuple(pixeles[(120 * ancho + 60) * 4:(120 * ancho + 60) * 4 + 3])
    guardado = [(x0, y0, x1, y1, dy,
                 [(x, y) for y in range(y0, y1) for x in range(x0, x1)
                  if not es_fondo(pixeles, ancho, x, y, referencia)])
                for x0, y0, x1, y1, dy in MUDANZAS]
    for x0, y0, x1, y1, dx in HUECOS:
        if not (0 <= x0 + dx and x1 <= ancho and y1 <= alto):
            raise ValueError("El hueco se sale de la imagen")
        for y in range(y0, y1):
            for x in range(x0, x1):
                aqui, desde = (y * ancho + x) * 4, (y * ancho + x + dx) * 4
                salida[aqui:aqui + 4] = pixeles[desde:desde + 4]
    for _, _, _, _, dy, puntos in guardado:
        if not puntos:
            raise ValueError("No hay nada que mudar: la imagen no es la esperada")
        for x, y in puntos:
            if not 0 <= y + dy < alto:
                raise ValueError("La mudanza se sale de la imagen")
            aqui, desde = ((y + dy) * ancho + x) * 4, (y * ancho + x) * 4
            salida[aqui:aqui + 4] = pixeles[desde:desde + 4]
    return salida


def transparente(ancho, alto):
    """Un PNG RGBA entero en blanco: el sprite que se carga en lugar del boton dorado."""
    return escribir_png(ancho, alto, bytearray(ancho * alto * 4))


def imagenes(origen_png):
    """{nombre: png} de las dos imagenes nuevas."""
    ancho, alto, pixeles = leer_png(origen_png)
    if (ancho, alto) != TAMANIO:
        raise ValueError(f"El panel no mide {TAMANIO[0]}x{TAMANIO[1]}")
    return {FONDO: escribir_png(ancho, alto, sin_apartado_de_cash(ancho, alto, pixeles)),
            BOTON: transparente(*TAMANIO_BOTON)}


# --- En el cliente --------------------------------------------------------------------------------------------------

def modelo_y_origen(media):
    """(cabecera de QPACK, png de fabrica), del .spak suelto o del paquete. (None, None) si no esta o no es el conocido."""
    carpeta = Path(media) / CARPETA
    suelto = carpeta / (ORIGEN + ".spak")
    if suelto.is_file():
        datos = suelto.read_bytes()
        try:
            png = leer_spak(datos)[1]
        except (ValueError, struct.error):
            return None, None
        return datos[:21], png
    paquete = carpeta.parent / PAQUETE
    if not paquete.is_file():
        return None, None
    datos = paquete.read_bytes()
    try:
        png = leer_del_pak(datos, ORIGEN)
    except (ValueError, struct.error):
        return None, None
    return datos[:10] + struct.pack("<I", 1) + datos[14:21], png


def fabricar(media):
    """Escribe los dos .spak junto a los de fabrica (sin tocarlos). Devuelve True si quedaron listos."""
    modelo, origen = modelo_y_origen(media)
    if origen is None or hashlib.sha256(origen).hexdigest() != ORIGEN_SHA256:
        return False
    carpeta = Path(media) / CARPETA
    carpeta.mkdir(parents=True, exist_ok=True)
    for nombre, png in imagenes(origen).items():
        destino = carpeta / (nombre + ".spak")
        datos = escribir_spak(modelo, nombre, png)
        if not destino.is_file() or destino.read_bytes() != datos:
            temporal = destino.with_name(destino.name + ".tmp")
            temporal.write_bytes(datos)
            temporal.replace(destino)
    return listo(media)


def listo(media):
    """True si los dos .spak estan y son PNG validos de su tamano: solo entonces el parche los usa."""
    carpeta = Path(media) / CARPETA
    try:
        for nombre, tamanio in ((FONDO, TAMANIO), (BOTON, TAMANIO_BOTON)):
            ancho, alto, _ = leer_png(leer_spak((carpeta / (nombre + ".spak")).read_bytes())[1])
            if (ancho, alto) != tamanio:
                return False
    except (OSError, ValueError, zlib.error, struct.error):
        return False
    return True
