"""Imagenes de las pantallas del inicio de Love Bit (documentacion/LOGO_INICIO.md).

A partir de la carpeta de arte del equipo (fondo.png, LoveBit.png, N2Team_Navidad.png, Softnyx.png, Claro.png y
CrazyDiamond.png) arma los .spak que busca el parche en memoria (cliente/logo_inicio.py) en MediaPath\\UI\\Logo\\.
Las imagenes de fabrica (logo.png, la_logo.png, co_logo.png...) no se tocan.

  python herramientas/imagen_inicio.py instalar --arte <carpeta> --cliente <carpeta del juego>
  python herramientas/imagen_inicio.py publicar --arte <carpeta> --salida <carpeta>      (cliente/... + cambios.json)
  python herramientas/imagen_inicio.py vista --arte <carpeta> --salida <carpeta> [--tamano 1920x1080 ...]

El juego sube cada imagen a una textura de potencia de 2: el fondo se reduce a 2048 de ancho y Claro (un degrade) a
1024. Las imagenes son del equipo: no van a git. Necesita Pillow.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path

from cliente.logo_inicio import CLARO, CRAZY, FONDO, LOGO, N2TEAM, PANTALLAS, SOFTNYX, disposicion

# imagen del juego: (archivos posibles en la carpeta de arte, ancho maximo, modo)
ARTE = {FONDO: (("fondo.png",), 2048, "RGB"),
        LOGO: (("LoveBit.png",), 2048, "RGBA"),
        N2TEAM: (("N2Team_Navidad.png",), 2048, "RGBA"),
        SOFTNYX: (("Softnyx.png",), 2048, "RGBA"),
        CLARO: (("Claro.png",), 1024, "RGB"),
        CRAZY: (("CrazyDiamond.png",), 2048, "RGBA")}
CARPETA = Path("MediaPath") / "UI" / "Logo"
CABECERA = b"QPACK\0\0\0\x80\x3f\x01\0\0\0\0\x01\0\0\0\0\0"   # la de los .spak de MediaPath\UI\Logo (un archivo)
TAMANOS = ["1024x768", "1920x1080", "2560x1080", "1280x1024"]


def escribir_spak(cabecera, nombre, contenido):
    """Un QPACK sin cifrar con un solo archivo: cabecera de 21 bytes, nombre en 512 (NUL y relleno 0xfd), largo y
    posicion (541) y los datos, como los .spak de fabrica de MediaPath\\UI\\Logo\\."""
    campo = (nombre.encode("cp1252") + b"\0").ljust(512, b"\xfd")
    return cabecera[:21] + campo + struct.pack("<II", len(contenido), 541) + contenido


def _abrir(arte, nombres):
    from PIL import Image
    archivos = {p.name.lower(): p for p in Path(arte).iterdir()}
    for nombre in nombres:
        if nombre.lower() in archivos:
            return Image.open(archivos[nombre.lower()])
    raise FileNotFoundError(f"Falta {' o '.join(nombres)} en {arte}")


def imagenes(arte):
    """{nombre en el juego: imagen de Pillow}, ya reducida a lo que el juego necesita."""
    from PIL import Image
    salida = {}
    for nombre, (archivos, maximo, modo) in ARTE.items():
        imagen = _abrir(arte, archivos).convert(modo)
        if imagen.width > maximo:
            imagen = imagen.resize((maximo, round(imagen.height * maximo / imagen.width)), Image.LANCZOS)
        salida[nombre] = imagen
    ancho, alto = salida[FONDO].size
    if abs(ancho / alto - 16 / 9) > 0.01:
        raise ValueError(f"El fondo tiene que ser 16:9 (es {ancho}x{alto}): las reglas lo dibujan de ancho H*16/9")
    return salida


def spaks(arte):
    """{ruta relativa al cliente: bytes del .spak}."""
    salida = {}
    for nombre, imagen in imagenes(arte).items():
        png = io.BytesIO()
        imagen.save(png, "PNG", optimize=True)
        salida[(CARPETA / (nombre + ".spak")).as_posix()] = escribir_spak(CABECERA, nombre, png.getvalue())
    return salida


def vista(arte, k, ancho, alto, piezas=None):
    """La pantalla k del inicio como se ve en una pantalla de ancho x alto (para revisar las reglas)."""
    from PIL import Image
    piezas = piezas or imagenes(arte)
    d = disposicion(k, ancho, alto, {n: i.size for n, i in piezas.items()})
    lienzo = Image.new("RGBA", (ancho, alto), (0, 0, 0, 255))
    for capa in PANTALLAS[k]:
        x, y, w, h = d[capa.nombre]
        if capa.imagen is None:
            imagen = Image.new("RGBA", (round(w), round(h)), tuple(round(c * 255) for c in capa.color) + (255,))
        else:
            imagen = piezas[capa.imagen].convert("RGBA").resize((max(1, round(w)), max(1, round(h))), Image.LANCZOS)
        hoja = Image.new("RGBA", (ancho, alto))
        hoja.paste(imagen, (round(x), round(y)))
        lienzo.alpha_composite(hoja)
    return lienzo.convert("RGB")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("accion", choices=("instalar", "publicar", "vista"))
    parser.add_argument("--arte", type=Path, required=True, help="carpeta de arte del equipo")
    parser.add_argument("--cliente", type=Path, help="instalar: carpeta del juego (la que tiene MediaPath)")
    parser.add_argument("--salida", type=Path, help="publicar / vista: carpeta nueva")
    parser.add_argument("--tamano", nargs="*", default=TAMANOS)
    args = parser.parse_args()
    if args.accion == "instalar":
        if not args.cliente or not (args.cliente / "MediaPath").is_dir():
            raise SystemExit("--cliente: la carpeta del juego, con MediaPath")
        for ruta, datos in spaks(args.arte).items():
            (args.cliente / ruta).write_bytes(datos)
            print(json.dumps({"instalado": ruta, "bytes": len(datos)}, ensure_ascii=False))
        return
    if not args.salida:
        raise SystemExit("--salida: carpeta donde dejar el resultado")
    args.salida.mkdir(parents=True, exist_ok=True)
    if args.accion == "publicar":
        archivos = []
        for ruta, datos in spaks(args.arte).items():
            destino = args.salida / "cliente" / ruta
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(datos)
            archivos.append({"path": ruta, "md5": hashlib.md5(datos).hexdigest(), "size": len(datos)})
        documento = {"schema": 1, "imagen_inicio": True, "files": archivos, "bytes": sum(a["size"] for a in archivos)}
        (args.salida / "cambios.json").write_text(json.dumps(documento, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(documento, indent=2, ensure_ascii=False))
        return
    piezas = imagenes(args.arte)
    for tamano in args.tamano:
        ancho, alto = (int(v) for v in tamano.lower().split("x"))
        for k in range(len(PANTALLAS)):
            archivo = args.salida / f"inicio{k + 1}_{ancho}x{alto}.png"
            vista(args.arte, k, ancho, alto, piezas).save(archivo)
            print(archivo)


if __name__ == "__main__":
    main()
