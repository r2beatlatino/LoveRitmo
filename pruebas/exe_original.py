"""Saber si un LoveRitmo.exe es el ORIGINAL, para las pruebas que solo valen con ese.

Las direcciones y los huecos que parchea cliente/apply_lab_patch.py son del exe original: con uno ya parcheado
(el de laboratorio, por ejemplo) patch() lanza «Unsupported executable build» y la clase entera revienta al
arrancar en vez de saltarse. Mirar solo si el archivo existe no basta.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import hashlib


def es_el_original(ruta):
    """True solo si esa ruta es un archivo y su sha256 es el del exe original."""
    if ruta is None or not ruta.is_file():
        return False
    from cliente.apply_lab_patch import ORIGINAL_SHA256
    return hashlib.sha256(ruta.read_bytes()).hexdigest() == ORIGINAL_SHA256
