"""Pantallas del inicio de Love Bit a la medida de cada pantalla: parche en memoria (documentacion/LOGO_INICIO.md).

La pantalla de logos del arranque (CRndLogo_Brazil, vtable 0xacc3d8, y CRndLogo_Latin, vtable 0xacc4dc) carga tres
imagenes de MediaPath\\UI\\Logo\\ en una lista ([this+0x18]: la_logo o pu_logo, co_logo y logo.png) y las muestra una
por vez con UN solo billboard ([this+0x1c]), del tamano de la imagen (0x4050a6) y en la posicion 0. La ranura 2 de las
dos vtables (0x792e72, compartida con otras clases) lo dibuja. No hay ningun FF: es anterior a cualquier conexion.

El parche cambia solo esa ranura en las dos vtables por una funcion propia que:
  - la primera vez carga del mismo directorio las imagenes NUEVAS de PANTALLAS (las de fabrica no se tocan) con el
    cargador de texturas del juego (0x6bcb28) y crea un billboard por capa (0x4051d8);
  - busca cual de las tres imagenes de la lista se esta mostrando (k = 0, 1 o 2);
  - si a la pantalla k le falta alguna imagen nueva, dibuja como siempre;
  - si no, dibuja sus capas EN CADA CUADRO a partir del area visible (la proyeccion de la camara 2D por defecto),
    con el alfa del fundido del juego.

Cada capa es un dato (CAPA, abajo): ancho = min(cW*W, cH*H) con su proporcion (o estirada a W x H), y posicion
x = L + px*W + qx*ancho, y = T + py*H + qy*alto. disposicion() hace la misma cuenta en Python.
Como el area visible sale de la proyeccion, sirve con la interfaz original, la panoramica (hud_wide_patch) y la pantalla
libre, a cualquier tamano y aunque la ventana cambie. El bloque va en la cola de .data del propio exe (cliente/huecos.py,
LOGO), que solo existe en memoria: es un parche para el lanzador (lanzar_firmado.py y el launcher), no para el disco.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import struct
from collections import namedtuple

import pefile

from cliente import huecos
from cliente.hud_wide_patch import X86

IMAGE = 0x400000
CARPETA = r"MediaPath\UI\Logo"
FONDO, LOGO, N2TEAM, SOFTNYX, CLARO, CRAZY = ("lovebit_fondo.png", "lovebit_logo.png", "lovebit_n2team.png",
                                             "lovebit_softnyx.png", "lovebit_claro.png", "lovebit_crazydiamond.png")
NOMBRES_IMAGENES = (FONDO, LOGO, N2TEAM, SOFTNYX, CLARO, CRAZY)
ESTIRAR = 1
INF = 1e9
ANCHO_16_9 = 16 / 9   # A = H * 3840/2160: los anchos en B = min(W, A) son min(k*W, k*16/9*H)


def _color(rgb):
    return tuple(c / 255 for c in rgb)


# imagen None = textura blanca del juego con un color (relleno)
Capa = namedtuple("Capa", "nombre imagen estirar cW cH px qx py qy color")


def capa(nombre, imagen, ancho=None, x=(0, 0), y=(0, 0), estirar=False, color=(255, 255, 255)):
    """ancho: (cW, cH) o None si se estira a W x H. x = (px, qx), y = (py, qy)."""
    cW, cH = ancho or (1.0, INF)
    return Capa(nombre, imagen, estirar, cW, cH, *x, *y, _color(color))


def en_b(k):
    """Ancho k*B, con B = min(W, A) y A = H*16/9."""
    return (k, k * ANCHO_16_9)


# Integracion.txt (equipo de diseno). Indice = imagen de la lista del juego: 0 la_logo/pu_logo, 1 co_logo, 2 logo.png.
PANTALLAS = (
    # 0. N2Team: negro; N2Team centrado (0.375 B); Softnyx abajo a la izquierda (410 B/3840, margenes 84 W/3840 y 72 H/2160)
    (capa("negro", None, estirar=True, color=(0, 0, 0)),
     capa("n2team", N2TEAM, en_b(0.375), x=(0.5, -0.5), y=(0.5, -0.5)),
     capa("softnyx", SOFTNYX, en_b(410 / 3840), x=(84 / 3840, 0), y=(1 - 72 / 2160, -1))),
    # 1. Crazy Diamond: Claro a toda la pantalla; logo de ancho min(0.64 W, 0.85 H) con centro en (0.5 W, 0.445 H)
    (capa("claro", CLARO, estirar=True),
     capa("crazydiamond", CRAZY, (0.64, 0.85), x=(0.5, -0.5), y=(0.445, -0.5))),
    # 2. Love Bit: relleno #02091b; fondo de alto H centrado; LoveBit arriba a la derecha (0.36 B, margenes 0.05 H y
    #    0.025 W); N2Team centrado abajo (0.114 B, margen 0.003 H); Softnyx abajo a la izquierda (0.10 B, 0.015 W, 0.02 H)
    (capa("relleno", None, estirar=True, color=(0x02, 0x09, 0x1B)),
     capa("fondo", FONDO, (INF, ANCHO_16_9), x=(0.5, -0.5), y=(0, 0)),
     capa("lovebit", LOGO, en_b(0.36), x=(1 - 0.025, -1), y=(0.05, 0)),
     capa("n2team", N2TEAM, en_b(0.114), x=(0.5, -0.5), y=(1 - 0.003, -1)),
     capa("softnyx", SOFTNYX, en_b(0.10), x=(0.015, 0), y=(1 - 0.02, -1))),
)

# Del exe
VTABLES = (0xACC3D8, 0xACC4DC)          # CRndLogo_Brazil, CRndLogo_Latin
DIBUJAR = 0x792E72                      # ranura 2: thiscall(float), dibuja [this+0x1c]
RANURA = 2
# Ranura 0 de cada vtable: el destructor (thiscall(flags), ret 4). Libera [this+0x18..0x24] con LIBERAR.
DESTRUCTORES = (0x40B731, 0x40BCB3)
LIBERAR = 0x4011B7                      # thiscall: --[ecx+4]; en 0 llama a su destructor (sin mirar si ecx es 0)
DIRECTORIO = 0xACC450                   # "MediaPath\UI\Logo\" (lo usan los constructores, 0x40b9c2 / 0x40bf43)
GESTOR_NOMBRE, GESTOR = 0xAC9598, 0x4048BC   # gestor de texturas: cdecl(nombre) (0x40bf14)
CARGAR = 0x6BCB28                       # thiscall(directorio, nombre) -> textura o 0
LISTA_ITEM = 0x7F4070                   # thiscall(indice) -> textura de la lista
BILLBOARD = 0x4051D8                    # fabrica (ecx = [0xd9539c])
RENDER = 0xD9539C
PONER_TEXTURA = 0x4050A6                # thiscall(textura): tamano = tamano logico de la textura
ENCOLAR = 0x4050EB                      # thiscall(float): dibujo del billboard
GESTOR_2D = 0xD969B0                    # [[0xd969b0]+0x9c] = camara 2D por defecto
PROYECCION = 0x1C0                      # matriz de proyeccion de la camara (m00 +0x1c0, m11 +0x1d4, m30 +0x1f0, m31 +0x1f4)

# Bloque (desplazamientos desde huecos.LOGO[0])
LISTO = 0x00
LISTA = 0x04                            # 3 dwords: la pantalla k tiene todas sus imagenes
L, T, W, H = 0x10, 0x14, 0x18, 0x1C
K_DOS, K_MDOS, K_UNO, K_MUNO = 0x20, 0x24, 0x28, 0x2C
TABLA = 0x30                            # 3 x (primer registro, cantidad)
NOMBRES = 0x50                          # 0x20 bytes por imagen
REGISTROS = NOMBRES + 0x20 * len(NOMBRES_IMAGENES)
TAM = 0x30                              # registro de capa:
R_TEX, R_BB, R_FLAGS, R_CW, R_CH, R_PX, R_QX, R_PY, R_QY, R_COLOR = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24


def _capas():
    return [c for pantalla in PANTALLAS for c in pantalla]


CODIGO = (REGISTROS + TAM * len(_capas()) + 0xF) & ~0xF


def disposicion(k, W_, H_, medidas, L0=0.0, T0=0.0, pantallas=PANTALLAS):
    """{capa: (x, y, ancho, alto)} de la pantalla k para un area visible W x H con origen (L0, T0).
    medidas: {imagen: (ancho, alto)}. Es la referencia de las pruebas y de herramientas/imagen_inicio.py."""
    salida = {}
    for c in pantallas[k]:
        if c.estirar:
            w, h = W_, H_
        else:
            w = min(c.cW * W_, c.cH * H_)
            h = w * medidas[c.imagen][1] / medidas[c.imagen][0]
        salida[c.nombre] = (L0 + c.px * W_ + c.qx * w, T0 + c.py * H_ + c.qy * h, w, h)
    return salida


def _a(v):
    return struct.pack("<I", v)


def _f(v):
    return struct.pack("<f", v)


def bloque(E, pantallas=PANTALLAS):
    capas = [c for p in pantallas for c in p]
    datos = bytearray(CODIGO)
    for desp, valor in ((K_DOS, 2.0), (K_MDOS, -2.0), (K_UNO, 1.0), (K_MUNO, -1.0)):
        datos[desp:desp + 4] = _f(valor)
    for i, nombre in enumerate(NOMBRES_IMAGENES):
        crudo = nombre.encode("ascii") + b"\0"
        datos[NOMBRES + 0x20 * i:NOMBRES + 0x20 * i + len(crudo)] = crudo
    n = 0
    for k, pantalla in enumerate(pantallas):
        datos[TABLA + 8 * k:TABLA + 8 * k + 8] = _a(E + REGISTROS + TAM * n) + _a(len(pantalla))
        n += len(pantalla)
    for i, c in enumerate(capas):
        r = REGISTROS + TAM * i
        datos[r + R_FLAGS:r + R_FLAGS + 4] = _a(ESTIRAR if c.estirar else 0)
        datos[r + R_CW:r + R_COLOR + 12] = b"".join(_f(v) for v in (c.cW, c.cH, c.px, c.qx, c.py, c.qy, *c.color))
    return datos + codigo(E + CODIGO, E, pantallas)


def codigo(a, E, pantallas=PANTALLAS, etiquetas=None):
    """thiscall(float) en lugar de 0x792e72 en la ranura 2 de las dos vtables; ret 4.
    Despues, la liberacion para la ranura 0 (el destructor) de cada vtable: etiquetas["destructor0"/"destructor1"]."""
    c = X86(a)
    e = lambda desp: _a(E + desp)
    c.emit("55 8bec 53 56 57 8bf1")
    # Primera vez: un billboard por capa y sus imagenes nuevas. Si falta una, esa pantalla queda como siempre.
    c.emit("833d"); c.emit(e(LISTO)); c.emit("00"); c.jump("0f85", "listo")
    c.emit("c705"); c.emit(e(LISTO)); c.emit(_a(1))
    c.emit("68"); c.emit(_a(GESTOR_NOMBRE)); c.jump("e8", GESTOR); c.emit("83c404 8bd8")
    i = 0
    for k, pantalla in enumerate(pantallas):
        c.emit("c705"); c.emit(e(LISTA + 4 * k)); c.emit(_a(1))
        for capa_ in pantalla:
            r = REGISTROS + TAM * i
            c.emit("8b0d"); c.emit(_a(RENDER)); c.jump("e8", BILLBOARD); c.emit("a3"); c.emit(e(r + R_BB))
            if capa_.imagen is None:
                c.emit("8bc8")                                     # mov ecx, eax: color del relleno
                for j, campo in enumerate((0x34, 0x38, 0x3C)):
                    c.emit("a1"); c.emit(e(r + R_COLOR + 4 * j)); c.emit(bytes((0x89, 0x41, campo)))
            else:
                nombre = NOMBRES + 0x20 * NOMBRES_IMAGENES.index(capa_.imagen)
                c.emit("68"); c.emit(e(nombre)); c.emit("68"); c.emit(_a(DIRECTORIO)); c.emit("8bcb")
                c.jump("e8", CARGAR); c.emit("a3"); c.emit(e(r + R_TEX))
                c.emit("85c0"); c.jump("0f85", f"hay{i}")
                c.emit("c705"); c.emit(e(LISTA + 4 * k)); c.emit(_a(0)); c.jump("e9", f"sig{i}")
                c.label(f"hay{i}")
                c.emit("50 8b0d"); c.emit(e(r + R_BB)); c.jump("e8", PONER_TEXTURA)
                c.label(f"sig{i}")
            i += 1
    c.label("listo")
    # k = la imagen de la lista que muestra el billboard del juego
    c.emit("8b7e1c 33db")
    c.label("buscar")
    c.emit("8b4e18 53"); c.jump("e8", LISTA_ITEM)
    c.emit("85c0"); c.jump("0f84", "otra")
    c.emit("3b4744"); c.jump("0f84", "hallada")
    c.label("otra")
    c.emit("43 83fb03"); c.jump("0f82", "buscar")
    c.jump("e9", "original")
    c.label("hallada")
    c.emit("833c9d"); c.emit(e(LISTA)); c.emit("00"); c.jump("0f84", "original")
    # Area visible desde la proyeccion ortografica de la camara 2D por defecto:
    #   W = 2/m00, L = (-1-m30)/m00, H = -2/m11, T = (1-m31)/m11
    c.emit("a1"); c.emit(_a(GESTOR_2D)); c.emit("8b809c000000")
    m00, m11, m30, m31 = (_a(PROYECCION + d) for d in (0x00, 0x14, 0x30, 0x34))
    c.emit("d905"); c.emit(e(K_DOS)); c.emit("d8b0"); c.emit(m00); c.emit("d91d"); c.emit(e(W))
    c.emit("d905"); c.emit(e(K_MUNO)); c.emit("d8a0"); c.emit(m30); c.emit("d8b0"); c.emit(m00); c.emit("d91d"); c.emit(e(L))
    c.emit("d905"); c.emit(e(K_MDOS)); c.emit("d8b0"); c.emit(m11); c.emit("d91d"); c.emit(e(H))
    c.emit("d905"); c.emit(e(K_UNO)); c.emit("d8a0"); c.emit(m31); c.emit("d8b0"); c.emit(m11); c.emit("d91d"); c.emit(e(T))
    # Capas de la pantalla k (ebx = registro, [esp] = las que faltan)
    c.emit("8bc3 8b0cc5"); c.emit(e(TABLA + 4)); c.emit("8b1cc5"); c.emit(e(TABLA)); c.emit("51")
    c.label("capa")
    c.emit("8b4b04 f6430801"); c.jump("0f84", "proporcion")
    c.emit("a1"); c.emit(e(W)); c.emit("894114 a1"); c.emit(e(H)); c.emit("894118"); c.jump("e9", "posicion")
    c.label("proporcion")
    # ancho = min(cW*W, cH*H); alto = ancho * alto/ancho de la imagen
    c.emit("d9430c d80d"); c.emit(e(W)); c.emit("d94310 d80d"); c.emit(e(H)); c.emit("dbf1 dbc1 ddd9")
    c.emit("d95114 8b13 d84a28 d87224 d95918")
    c.label("posicion")
    # x = L + px*W + qx*ancho; y = T + py*H + qy*alto
    c.emit("d94314 d80d"); c.emit(e(W)); c.emit("d805"); c.emit(e(L)); c.emit("d94318 d84914 dec1 d95908")
    c.emit("d9431c d80d"); c.emit(e(H)); c.emit("d805"); c.emit(e(T)); c.emit("d94320 d84918 dec1 d9590c")
    # profundidad y alfa del billboard del juego; se encola (el lote se dibuja en ese orden)
    c.emit("8b4710 894110 8b4740 894140 ff7508"); c.jump("e8", ENCOLAR)
    c.emit("83c330 ff0c24"); c.jump("0f85", "capa")
    c.emit("59 5f 5e 5b 5d c20400")
    c.label("original")
    c.emit("8bce 5f 5e 5b 5d"); c.jump("e9", DIBUJAR)
    # Al destruirse la pantalla de logos, el juego suelta su billboard y su lista; estos billboards son nuestros y tambien
    # hay que soltarlos: cada uno tiene una referencia a su textura, y sin esto el juego, al cerrar, avisa "The D3D device
    # has a non-zero reference count" (18-dic). Un billboard nuevo nunca tiene [+0x44] en 0 (nace con la textura blanca).
    # Las texturas de CARGAR no son nuestras (las guarda el gestor): solo se olvidan. Queda como antes de la primera vez.
    c.label("liberar")
    for i in range(sum(len(p) for p in pantallas)):
        r = REGISTROS + TAM * i
        c.emit("8b0d"); c.emit(e(r + R_BB)); c.emit("85c9"); c.jump("0f84", f"suelto{i}")
        c.jump("e8", LIBERAR)
        c.emit("c705"); c.emit(e(r + R_BB)); c.emit(_a(0))
        c.label(f"suelto{i}")
        c.emit("c705"); c.emit(e(r + R_TEX)); c.emit(_a(0))
    for desp in (LISTO, LISTA, LISTA + 4, LISTA + 8):
        c.emit("c705"); c.emit(e(desp)); c.emit(_a(0))
    c.emit("c3")
    # ranura 0: ecx = this y [esp+4] = flags quedan como llegaron para el destructor del juego
    for j, destructor in enumerate(DESTRUCTORES):
        c.label(f"destructor{j}")
        c.emit("51"); c.jump("e8", "liberar"); c.emit("59"); c.jump("e9", destructor)
    if etiquetas is not None:
        etiquetas.update(c.labels)
    return c.finish()


def install(source, pantallas=PANTALLAS):
    """(exe con el parche, cambios) como los demas parches: bytes originales verificados.

    En el archivo solo cambian cuatro ranuras: la 2 (dibujo) y la 0 (destructor) de las dos vtables. El bloque (capas, texturas, billboards y codigo) va en huecos.LOGO, la
    cola de .data que el cargador deja en cero y que no esta en el archivo: el cambio lo lleva en "bytes" y el lanzador lo
    escribe en memoria despues de darle lectura, escritura y ejecucion (lanzar_firmado.en_el_exe). Una copia parcheada
    en el disco no puede llevarlo: apply_lab_patch solo lo instala en memoria."""
    image = pefile.PE(data=source, fast_load=True)
    if image.OPTIONAL_HEADER.ImageBase != IMAGE or image.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError("La imagen no tiene la base fija esperada")
    inicio, fin = huecos.LOGO
    seccion = next(s for s in image.sections if s.VirtualAddress <= inicio - IMAGE < s.VirtualAddress + s.Misc_VirtualSize
                   + 0x1000)
    if not (seccion.VirtualAddress + max(seccion.Misc_VirtualSize, seccion.SizeOfRawData) <= inicio - IMAGE
            and fin - IMAGE <= (seccion.VirtualAddress + seccion.Misc_VirtualSize + 0xFFF) & ~0xFFF):
        raise ValueError(f"El hueco {inicio:#x} no es la cola vacia de su seccion")
    payload = bloque(inicio, pantallas)
    if len(payload) > fin - inicio:
        raise ValueError(f"El bloque no entra en el hueco de {inicio:#x}: {len(payload)} de {fin - inicio} bytes")
    output = bytearray(source)
    changes = [{"address": hex(inicio), "hueco": [inicio, len(payload)], "size": len(payload), "bytes": bytes(payload).hex(),
                "meaning": "Pantallas del inicio: bloque (capas, texturas, billboards y codigo) en la cola de .data, solo en memoria"}]
    etiquetas = {}
    codigo(inicio + CODIGO, inicio, pantallas, etiquetas)
    for j, vtable in enumerate(VTABLES):
        for ranura, antes, despues, que in (
                (vtable + 4 * RANURA, DIBUJAR, inicio + CODIGO,
                 "Pantalla de logos (ranura 2 de la vtable): dibujo por capas a la medida de la pantalla"),
                (vtable, DESTRUCTORES[j], etiquetas[f"destructor{j}"],
                 "Pantalla de logos (ranura 0, destructor): suelta los billboards propios y sigue con el del juego")):
            offset = image.get_offset_from_rva(ranura - IMAGE)
            antes, despues = _a(antes), _a(despues)
            if source[offset:offset + 4] != antes:
                raise ValueError(f"Bytes no reconocidos en {ranura:#x}")
            output[offset:offset + 4] = despues
            changes.append({"address": hex(ranura), "file_offset": offset, "before": antes.hex(), "after": despues.hex(),
                            "meaning": que})
    return bytes(output), changes


def main():
    """Muestra los cambios (JSON) sobre el exe original: lo que aplica el lanzador (el bloque con sus bytes y las dos
    ranuras de las vtables, con sus bytes de antes)."""
    import argparse, json
    from pathlib import Path
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("exe", type=Path)
    args = parser.parse_args()
    _, changes = install(args.exe.read_bytes())
    print(json.dumps(changes, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
