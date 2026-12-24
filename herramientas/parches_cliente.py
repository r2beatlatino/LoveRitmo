"""Arma el archivo de parches del cliente: lo que el launcher escribe en la memoria del exe original al abrirlo.

    python herramientas/parches_cliente.py --exe <LoveRitmo.exe original> --base <parches.json del launcher> --salida <carpeta>

Asi un parche nuevo sale con una version del cliente y no con un launcher nuevo. El archivo se llama
lovebit-<8 primeros del sha256>.json: prueba y produccion comparten carpeta y no se pisan.

--base trae lo que ya hacia el launcher (seccion, tramos, ip, vsync, ventana, puerto, entrada, logo y teclas) y pasa
igual, byte a byte. Los CLIENT_FIXES de apply_lab_patch.py, la musica sin llaves y el Sin Cash salen de cliente/ y van en "extras": bloques y sitios que el
launcher escribe si se cumple "si" ({"musica": "plana"}, {"tienda": "beat"}; sin "si", siempre). Un parche nuevo es un
extra mas en extras().

Antes de escribir comprueba contra el exe original: los bytes de antes, que cada bloque caiga en ceros, que todo quede
dentro de la imagen y que nada se pise."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FORMATO = 1
TOPE = 1 << 20      # el launcher no lee un archivo mas grande
DE_BASE = ("seccion", "tramos", "ip", "vsync", "ventana", "puerto", "entrada", "logo", "teclas")
SI = {"musica": ("cifrada", "plana"), "tienda": ("cash", "beat")}


class Imagen:
    """El exe como queda en memoria antes de su primera instruccion (base fija, sin importaciones resueltas)."""

    def __init__(self, exe):
        import pefile
        pe = pefile.PE(data=exe, fast_load=True)
        self.base = pe.OPTIONAL_HEADER.ImageBase
        self.fin = self.base + pe.OPTIONAL_HEADER.SizeOfImage
        self.memoria = bytearray(pe.OPTIONAL_HEADER.SizeOfImage)
        for s in pe.sections:
            datos = exe[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData]
            self.memoria[s.VirtualAddress:s.VirtualAddress + len(datos)] = datos

    def leer(self, va, largo):
        if largo <= 0 or va < self.base or va + largo > self.fin:
            raise ValueError(f"{va:#x} (+{largo}) queda fuera del exe")
        return bytes(self.memoria[va - self.base:va - self.base + largo])


def arreglos(tramos):
    """Los CLIENT_FIXES que los tramos de la base no escriben ya. Uno a medias o con otro valor es un error."""
    from cliente.apply_lab_patch import CLIENT_FIXES
    puestos = {va + i: b for va, despues, *_ in tramos for i, b in enumerate(bytes.fromhex(despues))}
    sitios = []
    for va, antes, despues, nombre in CLIENT_FIXES:
        lugar = range(va, va + len(despues) // 2)
        queda = bytes(puestos.get(donde, byte) for donde, byte in zip(lugar, bytes.fromhex(antes)))
        if queda.hex() == despues.lower():
            continue
        if any(donde in puestos for donde in lugar):
            raise ValueError(f"la base ya escribe otra cosa en {va:#x} ({nombre})")
        sitios.append([va, antes, despues])
    return sitios


def extras(exe, tramos=()):
    from cliente import musica_plana, paquetes, sin_cash
    _, cambios = sin_cash.install(exe, boton_tienda=False, en_disco=False)
    bloque, *sitios = cambios
    return [
        # Los arreglos de cliente/apply_lab_patch.py (mascotas, buzon, Mini tienda, cajas...): siempre.
        {"nombre": "arreglos", "bloques": [], "sitios": arreglos(tramos)},
        # Carpetas repartidas en varios .PAK: siempre (sin trozos en PAK.cfg no cambia nada).
        {"nombre": "paquetes",
         "bloques": [{"va": paquetes.PAQUETES[0], "tamano": len(paquetes.BLOQUE), "hex": paquetes.BLOQUE.hex()}],
         "sitios": [[va, antes, despues] for va, antes, despues, _ in paquetes.SITES]},
        {"nombre": "musica_plana", "si": {"musica": "plana"}, "bloques": [],
         "sitios": [[va, antes, despues] for va, antes, despues, _ in musica_plana.SITES]},
        {"nombre": "sin_cash", "si": {"tienda": "beat"},
         "bloques": [{"va": bloque["hueco"][0], "tamano": bloque["size"], "hex": bloque["bytes"]}],
         "sitios": [[int(s["address"], 16), s["before"], s["after"]] for s in sitios]},
    ]


def rangos(datos):
    """(nombre, va, largo) de todo lo que se puede escribir a la vez."""
    def largo(texto):
        return len(bytes.fromhex(texto))
    lista = [(k, datos[k]["va"], datos[k]["tamano"]) for k in ("seccion", "logo", "teclas")]
    lista += [("tramo", t[0], largo(t[1])) for t in datos["tramos"]]
    lista += [("ranura", r[0], largo(r[2])) for r in datos["logo"]["ranuras"]]
    lista += [("ip", h["va"], largo(h["original"])) for h in datos["ip"]]
    lista += [("puerto", datos["puerto"]["va"], largo(datos["puerto"]["antes"])),
              ("vsync", datos["vsync"]["va"], largo(datos["vsync"]["despues"])),
              ("entrada", datos["entrada"]["va"], largo(datos["entrada"]["original"]))]
    lista += [("ventana", v["va"], 5) for v in datos["ventana"].values()]
    lista += [("tecla", s[0], largo(s[1])) for s in datos["teclas"]["sitios"]]
    for extra in datos["extras"]:
        lista += [(extra["nombre"], b["va"], b["tamano"]) for b in extra["bloques"]]
        lista += [(extra["nombre"], s[0], largo(s[1])) for s in extra["sitios"]]
    return lista


def comprobar(datos, exe):
    if hashlib.sha256(exe).hexdigest() != datos["exe_sha256"]:
        raise ValueError("el exe no es el original de los parches")
    imagen = Imagen(exe)
    for nombre, va, largo in rangos(datos):
        imagen.leer(va, largo)
    for tramo in datos["tramos"]:
        if len(tramo) != 3 or imagen.leer(tramo[0], len(tramo[1]) // 2).hex() != tramo[2]:
            raise ValueError(f"bytes de antes distintos en {tramo[0]:#x}")
    nombres = [extra["nombre"] for extra in datos["extras"]]
    if len(set(nombres)) != len(nombres):
        raise ValueError("hay dos extras con el mismo nombre")
    for extra in datos["extras"]:
        for clave, valor in extra.get("si", {}).items():
            if valor not in SI.get(clave, ()):
                raise ValueError(f"condicion desconocida en {extra['nombre']}: {clave}={valor}")
        for bloque in extra["bloques"]:
            if len(bytes.fromhex(bloque["hex"])) > bloque["tamano"] or any(imagen.leer(bloque["va"], bloque["tamano"])):
                raise ValueError(f"el bloque de {extra['nombre']} no entra o no cae en ceros ({bloque['va']:#x})")
        for va, antes, despues in extra["sitios"]:
            if len(antes) != len(despues) or imagen.leer(va, len(antes) // 2).hex() != antes:
                raise ValueError(f"bytes de antes distintos en {va:#x} ({extra['nombre']})")
    orden = sorted((va, va + largo, nombre) for nombre, va, largo in rangos(datos))
    for (_, fin, uno), (inicio, _, otro) in zip(orden, orden[1:]):
        if inicio < fin:
            raise ValueError(f"{uno} y {otro} se pisan en {inicio:#x}")


def armar(base, exe):
    """bytes del archivo: siempre los mismos para la misma entrada."""
    imagen = Imagen(exe)
    datos = {"formato": FORMATO, "juego": "loveritmo", "exe_sha256": base["exe_sha256"], **{k: base[k] for k in DE_BASE}}
    # Tercer dato de cada tramo: los bytes de antes, sacados del exe original.
    datos["tramos"] = [[va, despues, imagen.leer(va, len(despues) // 2).hex()] for va, despues, *_ in base["tramos"]]
    datos["extras"] = extras(exe, datos["tramos"])
    comprobar(datos, exe)
    salida = (json.dumps(datos, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    if len(salida) > TOPE:
        raise ValueError("el archivo de parches pasa del tope")
    return salida


def cabecera(salida, exigido=False):
    """Lo que va en la cabecera de la lista firmada."""
    huella = hashlib.sha256(salida).hexdigest()
    return {"archivo": f"parches/lovebit-{huella[:8]}.json", "sha256": huella, "formato": FORMATO, "exigido": exigido}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--salida", type=Path, required=True, help="Carpeta del cliente: el archivo queda en parches/")
    args = parser.parse_args()
    salida = armar(json.loads(args.base.read_text(encoding="utf-8")), args.exe.read_bytes())
    datos = cabecera(salida)
    destino = args.salida / datos["archivo"]
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(salida)
    print(json.dumps({"parches": datos, "tamano": len(salida), "md5": hashlib.md5(salida).hexdigest()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
