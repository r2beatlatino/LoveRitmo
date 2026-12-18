"""Boton Tienda del lobby sin la estrella "80%" (parte de Sin Cash, documentacion/SIN_CASH.md).

La imagen de fabrica MediaPath\\UI\\LobbyRenewal\\itemshop_bt_normal.png.spak trae dibujada una estrella "80%" y unas
rayas de oferta. No hay ninguna bandera que la esconda: es la imagen misma. Este modulo arma, a partir de esa imagen,
tres imagenes NUEVAS con solo la remera y la palabra "Tienda", centradas en el mismo tamano (85x44):

    shop_bt_normal.png.spak   la remera y "Tienda"
    shop_bt_over.png.spak     la misma, un poco mas clara (mouse encima)
    shop_bt_click.png.spak    la misma, un pixel mas abajo y un poco mas oscura (clic)

Las de fabrica no se tocan. El lobby las elige por nombre (R 0x527313 / 0x527326 / 0x527339: push del texto
"itemshop_bt_*.png"); el parche en memoria (cliente/sin_cash.py, BOTON_TIENDA) pasa a empujar el mismo texto 4 bytes
mas adelante, "shop_bt_*.png", y el juego busca ese archivo en la misma carpeta. Solo se aplica si los tres archivos
estan (listo()); si faltan, queda el boton de fabrica.

Solo se arma desde la imagen conocida (sha256 del .spak); con otra, no se hace nada. No usa Pillow.
"""
import hashlib
import struct
import zlib
from pathlib import Path

CARPETA = Path("UI") / "LobbyRenewal"
ORIGEN = "itemshop_bt_normal.png.spak"
ORIGEN_SHA256 = "26d822e00910d8e4b1a33dead845c1201a3544b793a81dc681201aad6e8b0309"
NOMBRES = ("shop_bt_normal.png", "shop_bt_over.png", "shop_bt_click.png")
FIRMA = b"\x89PNG\r\n\x1a\n"


# --- PNG RGBA de 8 bits sin entrelazar (el formato de los botones) ---------------------------------------------------

def leer_png(datos):
    """(ancho, alto, pixeles RGBA)."""
    if datos[:8] != FIRMA:
        raise ValueError("No es un PNG")
    i, idat, ancho = 8, b"", None
    while i < len(datos):
        largo, = struct.unpack(">I", datos[i:i + 4])
        tipo, cuerpo = datos[i + 4:i + 8], datos[i + 8:i + 8 + largo]
        if tipo == b"IHDR":
            ancho, alto, bits, color, _, _, entrelazado = struct.unpack(">IIBBBBB", cuerpo)
            if (bits, color, entrelazado) != (8, 6, 0):
                raise ValueError("Se espera RGBA de 8 bits sin entrelazar")
        elif tipo == b"IDAT":
            idat += cuerpo
        i += 12 + largo
    crudo, paso = zlib.decompress(idat), ancho * 4
    pixeles, anterior, p = bytearray(alto * paso), bytearray(paso), 0
    for y in range(alto):
        filtro, linea = crudo[p], bytearray(crudo[p + 1:p + 1 + paso])
        p += 1 + paso
        for x in range(paso):
            a = linea[x - 4] if x >= 4 else 0
            c = anterior[x - 4] if x >= 4 else 0
            b = anterior[x]
            if filtro == 1:
                linea[x] = (linea[x] + a) & 255
            elif filtro == 2:
                linea[x] = (linea[x] + b) & 255
            elif filtro == 3:
                linea[x] = (linea[x] + (a + b) // 2) & 255
            elif filtro == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                linea[x] = (linea[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        pixeles[y * paso:(y + 1) * paso] = linea
        anterior = linea
    return ancho, alto, pixeles


def escribir_png(ancho, alto, pixeles):
    paso = ancho * 4
    crudo = b"".join(b"\0" + bytes(pixeles[y * paso:(y + 1) * paso]) for y in range(alto))

    def trozo(tipo, cuerpo):
        return struct.pack(">I", len(cuerpo)) + tipo + cuerpo + struct.pack(">I", zlib.crc32(tipo + cuerpo))
    return (FIRMA + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(crudo, 9)) + trozo(b"IEND", b""))


# --- Contenedor QPACK (.spak) con un solo archivo -------------------------------------------------------------------

def leer_spak(datos):
    """(nombre, contenido) del primer archivo de un QPACK."""
    if datos[:6] != b"QPACK\0" or len(datos) < 21 + 520:
        raise ValueError("No es un QPACK")
    entrada = datos[21:21 + 520]
    nombre = entrada[:512].split(b"\0", 1)[0].decode("cp1252")
    largo, inicio = struct.unpack_from("<II", entrada, 512)
    if inicio < 541 or inicio + largo > len(datos):
        raise ValueError("QPACK truncado")
    return nombre, datos[inicio:inicio + largo]


def escribir_spak(modelo, nombre, contenido):
    """Un QPACK como `modelo` (misma cabecera) con un solo archivo `nombre`."""
    nombre = nombre.encode("cp1252")
    campo = (nombre + b"\0").ljust(512, b"\xfd")
    return modelo[:21] + campo + struct.pack("<II", len(contenido), 541) + contenido


# --- La imagen ------------------------------------------------------------------------------------------------------

def solo_remera(ancho, alto, pixeles):
    """La remera (entre su contorno oscuro, fila por fila) y el texto gris de abajo, centrados; el resto transparente."""
    def px(x, y):
        return pixeles[(y * ancho + x) * 4:(y * ancho + x) * 4 + 4]

    def oscuro(x, y):
        return px(x, y)[3] > 100 and max(px(x, y)[:3]) < 90

    def gris(x, y):
        r, g, b, _ = px(x, y)
        return max(r, g, b) - min(r, g, b) < 60

    texto = next(y for y in range(alto // 2, alto)
                 if (op := [x for x in range(40, ancho) if px(x, y)[3] > 40])
                 and sum(gris(x, y) for x in op) > len(op) * 0.55)
    limpio = bytearray(len(pixeles))
    izquierda = derecha = None
    for y in range(texto):
        izq = [x for x in range(44, 62) if oscuro(x, y)]
        der = [x for x in range(62, ancho) if oscuro(x, y)]
        if not izq and not der:
            continue
        izquierda = min(izq) if izq else izquierda
        derecha = max(der) if der else derecha
        a, b = (min(izq + der), max(izq + der)) if izquierda is None or derecha is None else (izquierda, derecha)
        for x in range(a, b + 1):
            limpio[(y * ancho + x) * 4:(y * ancho + x) * 4 + 4] = px(x, y)
    for y in range(texto, alto):
        for x in range(40, ancho):
            if gris(x, y):
                limpio[(y * ancho + x) * 4:(y * ancho + x) * 4 + 4] = px(x, y)
    return mover(ancho, alto, limpio, centrar(ancho, alto, limpio), 0)


def centrar(ancho, alto, pixeles):
    xs = [x for y in range(alto) for x in range(ancho) if pixeles[(y * ancho + x) * 4 + 3] > 20]
    return (ancho - 1 - max(xs) - min(xs)) // 2


def mover(ancho, alto, pixeles, dx, dy):
    salida = bytearray(len(pixeles))
    for y in range(alto):
        for x in range(ancho):
            nx, ny = x + dx, y + dy
            if 0 <= nx < ancho and 0 <= ny < alto:
                salida[(ny * ancho + nx) * 4:(ny * ancho + nx) * 4 + 4] = pixeles[(y * ancho + x) * 4:(y * ancho + x) * 4 + 4]
    return salida


def luz(pixeles, factor):
    salida = bytearray(pixeles)
    for i in range(0, len(salida), 4):
        for c in range(3):
            salida[i + c] = min(255, round(salida[i + c] * factor))
    return salida


def imagenes(origen_png):
    """{nombre: png} de los tres estados del boton."""
    ancho, alto, pixeles = leer_png(origen_png)
    normal = solo_remera(ancho, alto, pixeles)
    estados = (normal, luz(normal, 1.15), luz(mover(ancho, alto, normal, 0, 1), 0.9))
    return {nombre: escribir_png(ancho, alto, p) for nombre, p in zip(NOMBRES, estados)}


# --- En el cliente --------------------------------------------------------------------------------------------------

def fabricar(media):
    """Escribe los tres .spak junto a los de fabrica (sin tocarlos). Devuelve True si quedaron listos."""
    carpeta = Path(media) / CARPETA
    origen = carpeta / ORIGEN
    if not origen.is_file():
        return False
    modelo = origen.read_bytes()
    if hashlib.sha256(modelo).hexdigest() != ORIGEN_SHA256:
        return False
    for nombre, png in imagenes(leer_spak(modelo)[1]).items():
        destino = carpeta / (nombre + ".spak")
        datos = escribir_spak(modelo, nombre, png)
        if not destino.is_file() or destino.read_bytes() != datos:
            temporal = destino.with_name(destino.name + ".tmp")
            temporal.write_bytes(datos)
            temporal.replace(destino)
    return listo(media)


def listo(media):
    """True si los tres .spak estan y son PNG validos del tamano del boton: solo entonces el parche los usa."""
    carpeta = Path(media) / CARPETA
    try:
        for nombre in NOMBRES:
            ancho, alto, _ = leer_png(leer_spak((carpeta / (nombre + ".spak")).read_bytes())[1])
            if (ancho, alto) != (85, 44):
                return False
    except (OSError, ValueError, zlib.error, struct.error):
        return False
    return True
