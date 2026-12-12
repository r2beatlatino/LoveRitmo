"""Fabricar el setup Vorbis de una cancion sin donador: buscarlo entre encabezados generados con libvorbis.

El setup (codebooks, pisos, residuos, mapeos y modos) no es propio de cada cancion: lo escribe el codificador y es
identico byte a byte para la misma version de libvorbis + canales + frecuencia + calidad. Un .snb original deja en
claro el final del setup (de 0x300 hasta la primera pagina OggS). Si un setup generado TERMINA exactamente en esos
bytes, es el original: con sus encabezados se rearma el Ogg (music_porter.rebuild_ogg). Detalle en
documentacion/LLAVES_MUSICA.md y herramientas/vorbis_cabeceras/LEEME.md.

  buscar       .snb + carpeta de encabezados generados (setup_dump) -> los que terminan exactamente en la parte en claro;
               con --guardar, el primero queda como donador versionado en herramientas/vorbis_cabeceras
  diagnostico  los mas parecidos bit a bit (Vorbis empaqueta del bit menos significativo al mas significativo): pista
               de la configuracion cuando nada coincide exacto
  verificar    los donadores versionados: sha256 y tamano de indice.json
  reconstruir  .snb original -> Ogg completo con los donadores versionados (y FFmpeg, si se indica)

  python -X utf8 herramientas/fabricar_setup.py buscar <instalacion>/MediaPath/Sound/BKG/tutorial_mission.snb --setups vorbis-generado
  python -X utf8 herramientas/fabricar_setup.py reconstruir <...>/tutorial_mission.snb --salida tutorial.ogg --ffmpeg ffmpeg

Los .snb se leen y nunca se escriben. Solo --guardar escribe, y solo dentro de la carpeta de donadores.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from herramientas.music_porter import (FABRICATED_HEADERS_DIR, clear_setup_suffix, fabricated_donors,
                                       rebuild_ogg, validate_ogg_with_ffmpeg)

CONFIG = re.compile(r"c(?P<canales>\d+)_(?P<frecuencia>\d+)_q(?P<calidad>-?\d+)")


@dataclass
class Generated:
    """Un setup generado por setup_dump: su configuracion y, si estan, los otros dos encabezados."""
    version: str
    config: str
    setup: Path
    identification: Path | None
    comment: Path | None

    @property
    def nombre(self):
        return f"libvorbis-{self.version}/{self.config}"


def _version_of(path, root):
    """La version sale de la carpeta (`1.0.1` o `libvorbis-1.0.1`); en la raiz, «?»."""
    parent = path.parent
    if parent == root:
        return "?"
    name = parent.name
    return name[len("libvorbis-"):] if name.startswith("libvorbis-") else name


def generated_setups(folder):
    """Recorre una carpeta de encabezados generados. Acepta los nombres de setup_dump.c de este repositorio
    (`c1_44100_q40.setup.bin` + `.id.bin` + `.cm.bin`) y los del barrido original (`c1_44100_q40.bin` + `.id` + `.cm`)."""
    folder = Path(folder)
    found = []
    for path in sorted(folder.rglob("*.bin")):
        if path.name.endswith((".id.bin", ".cm.bin")):
            continue
        stem = path.name[:-len(".setup.bin")] if path.name.endswith(".setup.bin") else path.stem
        if not CONFIG.fullmatch(stem):
            continue
        with path.open("rb") as stream:
            if stream.read(7) != b"\x05vorbis":
                continue
        if path.name.endswith(".setup.bin"):
            ident, comment = path.with_name(stem + ".id.bin"), path.with_name(stem + ".cm.bin")
        else:
            ident, comment = path.with_name(stem + ".id"), path.with_name(stem + ".cm")
        found.append(Generated(_version_of(path, folder), stem, path, ident if ident.is_file() else None,
                               comment if comment.is_file() else None))
    return found


def find_exact(suffix, setups):
    """Los setups generados que terminan exactamente en `suffix` (comparacion de bytes)."""
    return [item for item in setups if item.setup.read_bytes().endswith(suffix)]


# --- Diagnostico bit a bit ------------------------------------------------------------------------

def _bits(data):
    """Bits en el orden de Vorbis (LSB primero), sin el relleno final: el ultimo bit en 1 es el de framing."""
    bits = "".join(format(value, "08b")[::-1] for value in data)
    return bits[:bits.rfind("1") + 1]


def common_tail_bits(setup, suffix):
    """Cuantos bits finales comparten un setup y la parte en claro, alineados en el bit de framing. Sirve aunque
    el setup tenga otro largo en bits (los mapeos y modos del final quedan corridos dentro del byte)."""
    a, b = _bits(setup), _bits(suffix)
    count = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        count += 1
    return count


def diagnose(suffix, setups, top=10):
    ranking = sorted(((common_tail_bits(item.setup.read_bytes(), suffix), item) for item in setups),
                     key=lambda pair: (-pair[0], pair[1].nombre))
    return [{"setup": item.nombre, "bits_finales_iguales": bits, "bits_en_claro": len(_bits(suffix)),
             "exacto": item.setup.read_bytes().endswith(suffix)} for bits, item in ranking[:top]]


# --- Donadores versionados ------------------------------------------------------------------------

def packets_of(item):
    if item.identification is None or item.comment is None:
        raise ValueError(f"{item.nombre}: faltan los encabezados de identificacion y comentario; generalos con "
                         "setup_dump.c de este repositorio (escribe .id.bin, .cm.bin y .setup.bin)")
    return [item.identification.read_bytes(), item.comment.read_bytes(), item.setup.read_bytes()]


def _entry(name, data):
    return {"archivo": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def save_donor(item, snb_name, destination=FABRICATED_HEADERS_DIR):
    """Copia los tres encabezados a <destino>/libvorbis-<version>/ y los agrega a indice.json (si ya estaban, no
    cambia nada). Devuelve la entrada del indice. Despues hay que sumar la fila a LEEME.md y regenerar
    release-manifest.json (AGENTS.md)."""
    if item.version == "?":
        raise ValueError("no se sabe la version de libvorbis: pone los encabezados en una carpeta con el nombre de la version")
    destination = Path(destination)
    index_path = destination / "indice.json"
    document = (json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file()
                else {"schema": 1, "cabeceras": []})
    packets = packets_of(item)
    folder = f"libvorbis-{item.version}"
    names = [f"{folder}/{item.config}.{kind}.bin" for kind in ("id", "cm", "setup")]
    match = CONFIG.fullmatch(item.config)
    entry = {"nombre": f"{folder}/{item.config}", "libvorbis": item.version, "canales": int(match["canales"]),
             "frecuencia": int(match["frecuencia"]), "calidad": int(match["calidad"]) / 100,
             "identificacion": _entry(names[0], packets[0]), "comentario": _entry(names[1], packets[1]),
             "setup": _entry(names[2], packets[2]), "usada_por": [snb_name]}
    for old in document["cabeceras"]:
        if old["nombre"] == entry["nombre"]:
            if old["setup"]["sha256"] != entry["setup"]["sha256"]:
                raise ValueError(f"{entry['nombre']} ya esta versionado con otro contenido")
            if snb_name not in old.setdefault("usada_por", []):
                old["usada_por"].append(snb_name)
            entry = old
            break
    else:
        (destination / folder).mkdir(parents=True, exist_ok=True)
        for name, data in zip(names, packets):
            (destination / name).write_bytes(data)
        document["cabeceras"].append(entry)
    temporary = index_path.with_name(index_path.name + ".tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(temporary, index_path)
    return entry


def verify(folder=FABRICATED_HEADERS_DIR):
    """Carga los donadores versionados (fabricated_donors ya comprueba sha256 y tamano)."""
    index = json.loads((Path(folder) / "indice.json").read_text(encoding="utf-8"))
    donors = fabricated_donors(folder)
    return [{"nombre": item["nombre"], "setup_bytes": len(packets[2]), "usada_por": item.get("usada_por", [])}
            for item, (_, packets) in zip(index["cabeceras"], donors)]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="orden", required=True)
    bus = sub.add_parser("buscar", help="setups generados que terminan exactamente en la parte en claro del .snb")
    bus.add_argument("snb", type=Path, help=".snb ORIGINAL (lectura)")
    bus.add_argument("--setups", type=Path, required=True, help="carpeta con los encabezados de setup_dump")
    bus.add_argument("--guardar", action="store_true", help="dejar el primero (o el de --elegir) como donador versionado")
    bus.add_argument("--elegir", help="cual guardar si coinciden varios, p. ej. libvorbis-1.0.1/c1_44100_q40")
    bus.add_argument("--destino", type=Path, default=FABRICATED_HEADERS_DIR)
    bus.add_argument("--ffmpeg", type=Path, help="decodificar el Ogg rearmado entero antes de guardar")
    dia = sub.add_parser("diagnostico", help="los setups mas parecidos bit a bit")
    dia.add_argument("snb", type=Path)
    dia.add_argument("--setups", type=Path, required=True)
    dia.add_argument("--top", type=int, default=10)
    sub.add_parser("verificar", help="sha256 de los donadores versionados")
    rec = sub.add_parser("reconstruir", help=".snb original -> Ogg con los donadores versionados")
    rec.add_argument("snb", type=Path)
    rec.add_argument("--salida", type=Path, required=True)
    rec.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()

    if args.orden == "verificar":
        print(json.dumps(verify(), indent=2, ensure_ascii=False))
        return 0
    data = args.snb.read_bytes()
    if args.orden == "reconstruir":
        from herramientas.music_porter import reconstruct_ogg_from_snb
        ogg, donor, method = reconstruct_ogg_from_snb(args.snb, [], args.ffmpeg, fabricated_donors())
        if args.salida.resolve() == args.snb.resolve():
            raise SystemExit("la salida no puede pisar el .snb")
        args.salida.write_bytes(ogg)
        print(json.dumps({"ogg": str(args.salida), "bytes": len(ogg), "donador": donor, "metodo": method,
                          "ffmpeg": bool(args.ffmpeg)}, ensure_ascii=False))
        return 0
    suffix = clear_setup_suffix(data)
    setups = generated_setups(args.setups)
    if args.orden == "diagnostico":
        print(json.dumps({"bytes_en_claro": len(suffix), "setups": len(setups),
                          "parecidos": diagnose(suffix, setups, args.top)}, indent=2, ensure_ascii=False))
        return 0
    found = find_exact(suffix, setups)
    report = {"bytes_en_claro": len(suffix), "setups_revisados": len(setups), "coinciden": [item.nombre for item in found]}
    if found and args.guardar:
        chosen = [item for item in found if args.elegir in (None, item.nombre)]
        if not chosen:
            raise SystemExit(f"--elegir {args.elegir}: no esta entre los que coinciden")
        item = chosen[0]
        ogg = rebuild_ogg(data, *packets_of(item))
        if args.ffmpeg:
            validate_ogg_with_ffmpeg(ogg, args.ffmpeg, args.snb.name)
        report["guardado"] = save_donor(item, args.snb.name.lower(), args.destino)
        report["siguiente_paso"] = ("sumar la fila a herramientas/vorbis_cabeceras/LEEME.md y regenerar "
                                    "release-manifest.json (AGENTS.md)")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
