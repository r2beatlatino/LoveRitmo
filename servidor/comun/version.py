"""Huella del codigo que esta corriendo, para saber si un servidor tiene un arreglo o no.

Es el sha256 de los .py de servidor/ (ruta y contenido, en orden), asi que sale igual en el contenedor y en cualquier
copia con los mismos archivos: `python servidor/comun/version.py` en una copia de la rama tiene que dar lo mismo que
la «Versión» del panel y el `build` del evento `listening`.
"""
import hashlib
from pathlib import Path

SERVIDOR = Path(__file__).resolve().parents[1]


def huella(raiz=SERVIDOR):
    suma = hashlib.sha256()
    for path in sorted(raiz.rglob("*.py"), key=lambda p: p.relative_to(raiz).as_posix()):
        data = path.read_bytes()
        suma.update(f"{path.relative_to(raiz).as_posix()}\0{len(data)}\0".encode("utf-8"))
        suma.update(data)
    return suma.hexdigest()[:12]


if __name__ == "__main__":
    print(huella())
