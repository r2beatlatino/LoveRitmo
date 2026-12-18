"""Raices de los archivos del servidor: las tablas del juego y el estado.

Sin variables todo queda como siempre (las tablas las genera el lanzador al preparar el juego):
    tablas  data/levels.json, data/avatar-items.json, data/shop-items.json (y .version),
            data/collections.json, data/misiones.json, data/bots.json, data/music-catalog.json y evidence/songs.json
    estado  data/ (bases SQLite y sus copias en data/backups/) y evidence/login-layout.ndjson

En un contenedor (despliegue/LEEME.md):
    LR_TABLAS  carpeta de solo lectura con las tablas, todas juntas (sin data/ ni evidence/).
    LR_ESTADO  carpeta de lo que escribe el servidor: bases, copias de seguridad y capturas.
"""
import os
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]

# Carpeta de cada tabla dentro del repositorio cuando no hay LR_TABLAS.
ORIGEN = {
    "levels.json": "data",
    "avatar-items.json": "data",
    "shop-items.json": "data",
    "shop-items.version": "data",
    "collections.json": "data",
    "misiones.json": "data",
    "bots.json": "data",
    "music-catalog.json": "data",
    "songs.json": "evidence",
}


def _carpeta(variable, environ=None):
    valor = ((os.environ if environ is None else environ).get(variable) or "").strip()
    return Path(valor) if valor else None


def tablas(environ=None):
    """Carpeta de LR_TABLAS o None."""
    return _carpeta("LR_TABLAS", environ)


def estado(environ=None):
    """Carpeta de LR_ESTADO o None."""
    return _carpeta("LR_ESTADO", environ)


def tabla(nombre, environ=None):
    """Ruta de una tabla del juego (solo lectura)."""
    raiz = tablas(environ)
    return raiz / nombre if raiz else BASE / ORIGEN[nombre] / nombre


def carpeta_estado(environ=None):
    """Donde van las bases del servidor: LR_ESTADO o data/ del repositorio."""
    return estado(environ) or BASE / "data"


def ruta_estado(valor, environ=None):
    """Ruta de un archivo del estado escrita en server.json. Las absolutas no cambian; las relativas
    son relativas al repositorio o, con LR_ESTADO, a esa carpeta (sin el data/ inicial)."""
    path = Path(valor)
    if path.is_absolute():
        return path
    raiz = estado(environ)
    if raiz is None:
        return BASE / path
    partes = path.parts
    if partes and partes[0] == "data":
        partes = partes[1:]
    return raiz.joinpath(*partes) if partes else raiz
