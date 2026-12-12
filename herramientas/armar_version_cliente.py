"""Armar la versión publicable del cliente con música sin llaves: sólo los archivos que cambian, en una carpeta nueva.

A partir del cliente de la versión anterior (o de la instalación original) y de la carpeta plana que genera
`herramientas/musica_plana.py generar`, deja en `<salida>/`:

  cliente/MediaPath/Sound/BKG/<canción>.snb          cada Ogg plano distinto del de la versión anterior
  cliente/MediaPath/PARAM/soundhashtable.slk.spak    la SoundHashTable con los MD5 de los archivos planos
  cambios.json                                      esos archivos: path, md5 y size (como la lista del launcher)

`cliente/` es lo que se sube a la CDN encima de una copia con enlaces duros de la versión anterior
(documentacion/MUSICA.md, «Publicar música sin llaves (paso a paso)»). No sube ni publica nada.

  python -X utf8 herramientas/armar_version_cliente.py --cliente <cliente anterior> --plana local-media-plana --salida version-cliente-plana

Antes de escribir comprueba que:
  - cada .snb de la carpeta plana sea un Ogg completo y sano (si alguno sigue cifrado, se niega: sonaría mudo);
  - cada fila de SoundHashTable tenga su archivo y su MD5 (con la llave PARAM del LoveRitmo.exe del cliente).
Nunca escribe en el cliente ni en la carpeta plana.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from herramientas.music_porter import client_md5, decode_spak_table, sylk_rows
from herramientas.musica_plana import check_ogg

BKG = ("MediaPath", "Sound", "BKG")
SOUND_HASHES = ("MediaPath", "PARAM", "soundhashtable.slk.spak")


def _md5(data):
    return hashlib.md5(data).hexdigest()


def _existing_names(folder):
    """Nombre real (mayúsculas incluidas) de cada archivo de una carpeta, por nombre sin mayúsculas: la CDN es
    Linux y la ruta de la lista tiene que ser exactamente la del cliente."""
    return {path.name.casefold(): path.name for path in folder.iterdir() if path.is_file()} if folder.is_dir() else {}


def check_sound_hashes(table_text, files):
    """(errores, avisos) de SoundHashTable frente a los archivos planos {nombre sin mayúsculas: bytes}."""
    errors, warnings = [], []
    listed = set()
    for row in sylk_rows(table_text)[1:]:
        name, digest = row.get(1, "").strip(), row.get(2, "").strip()
        if not name:
            continue
        listed.add(name.casefold())
        data = files.get(name.casefold())
        if data is None:
            warnings.append(f"SoundHashTable lista {name} y no está en la carpeta plana: el cliente intentaría bajarlo")
        elif client_md5(data) != digest:
            errors.append(f"{name}: el MD5 de SoundHashTable no es el del archivo plano (¿tabla de otra carpeta?)")
    for name in sorted(set(files) - listed):
        warnings.append(f"{name} no está en SoundHashTable: el cliente lo acepta sin comprobar su MD5")
    return errors, warnings


def build(client, plain, output, base_list=None, version=None, log=print):
    """Arma `output`. `base_list`: la lista (o el manifest) de la versión publicada, para comparar por md5 en vez
    de con los archivos de `client`. Devuelve el contenido de cambios.json."""
    client, plain, output = Path(client).resolve(strict=True), Path(plain).resolve(strict=True), Path(output).resolve()
    for protected in (client, plain):
        if output == protected or protected in output.parents or output in protected.parents:
            raise ValueError(f"La salida tiene que estar fuera de {protected}")
    if output.exists():
        raise ValueError(f"{output} ya existe: la versión se arma siempre en una carpeta nueva")
    executable = client / "LoveRitmo.exe"
    if not executable.is_file():
        raise ValueError(f"No está {executable}: hace falta para leer SoundHashTable")
    plain_bkg, plain_table = plain / "Sound" / "BKG", plain / "PARAM" / "soundhashtable.slk.spak"
    if not plain_bkg.is_dir() or not plain_table.is_file():
        raise ValueError(f"{plain} no es una carpeta plana (falta Sound/BKG o PARAM/soundhashtable.slk.spak)")
    client_bkg = client.joinpath(*BKG)
    client_table = client.joinpath(*SOUND_HASHES)

    # 1. Todos los .snb planos tienen que ser Ogg completos.
    files, problems = {}, []
    for path in sorted(plain_bkg.glob("*.snb")):
        data = path.read_bytes()
        try:
            check_ogg(data)
        except ValueError as err:
            problems.append(f"{path.name}: {err}")
            continue
        files[path.name.casefold()] = (path.name, data)
    if problems:
        raise ValueError("La carpeta plana tiene archivos que no son Ogg completos (sin el Ogg no suenan):\n  "
                         + "\n  ".join(problems))
    if not files:
        raise ValueError(f"{plain_bkg} no tiene .snb")

    # 2. SoundHashTable coherente con esos archivos.
    _, table_text, _ = decode_spak_table(plain_table, executable)
    errors, warnings = check_sound_hashes(table_text, {key: data for key, (_, data) in files.items()})
    if errors:
        raise ValueError("SoundHashTable no coincide con la carpeta plana:\n  " + "\n  ".join(errors))

    # 3. Lo que cambia respecto de la versión anterior.
    published = None
    if base_list is not None:
        document = json.loads(Path(base_list).read_text(encoding="utf-8-sig"))
        published = {item["path"].casefold(): item for item in document["files"]}
    names = _existing_names(client_bkg)
    if published is not None:
        names.update({item["path"].rsplit("/", 1)[-1].casefold(): item["path"].rsplit("/", 1)[-1]
                      for key, item in published.items() if key.startswith("/".join(BKG).casefold() + "/")})

    def unchanged(relative, data, local):
        if published is not None:
            item = published.get(relative.casefold())
            return item is not None and item["md5"] == _md5(data) and item["size"] == len(data)
        return local.is_file() and local.stat().st_size == len(data) and local.read_bytes() == data

    changes, same = [], 0
    for key, (plain_name, data) in sorted(files.items()):
        name = names.get(key, plain_name)
        relative = "/".join(BKG + (name,))
        if unchanged(relative, data, client_bkg / name):
            same += 1
        else:
            changes.append((relative, data))
    table_data = plain_table.read_bytes()
    table_name = _existing_names(client_table.parent).get(SOUND_HASHES[-1], SOUND_HASHES[-1])
    table_relative = "/".join(SOUND_HASHES[:-1] + (table_name,))
    if not unchanged(table_relative, table_data, client_table.parent / table_name):
        changes.append((table_relative, table_data))
    missing = sorted(set(names) - set(files))
    for key in missing:
        warnings.append(f"{names[key]} está en la versión anterior y no en la carpeta plana: queda el de antes "
                        "(el launcher no borra archivos)")

    # 4. Escribir (primero en una carpeta temporal: o queda todo, o nada).
    temporary = output.with_name(output.name + ".armando")
    if temporary.exists():
        raise ValueError(f"{temporary} quedó de un intento anterior: borrala")
    tree = temporary / "cliente"
    entries = []
    for relative, data in changes:
        destination = tree / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        entries.append({"path": relative, "md5": _md5(data), "size": len(data)})
        log(f"{relative}: {len(data)} bytes")
    document = {"schema": 1, "musica": "plana", "version": version, "files": entries, "sin_cambios": same,
                "bytes": sum(item["size"] for item in entries), "avisos": warnings}
    (temporary / "cambios.json").write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, output)
    return document


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cliente", type=Path, required=True,
                        help="cliente de la versión anterior o instalación original (lectura; con LoveRitmo.exe)")
    parser.add_argument("--plana", type=Path, required=True, help="carpeta plana (MediaPath) de musica_plana.py generar")
    parser.add_argument("--salida", type=Path, required=True, help="carpeta NUEVA")
    parser.add_argument("--base-lista", type=Path,
                        help="lista o manifest de la versión publicada (files: path, md5, size) para comparar por md5")
    parser.add_argument("--version", help="versión nueva para anotar en cambios.json (p. ej. 2026.12.20)")
    args = parser.parse_args()
    try:
        document = build(args.cliente, args.plana, args.salida, args.base_lista, args.version,
                         log=lambda line: print(line, file=sys.stderr))
    except ValueError as err:
        print(f"⛔ {err}", file=sys.stderr)
        return 1
    print(json.dumps({key: value for key, value in document.items() if key != "files"} | {"archivos": len(document["files"])},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
