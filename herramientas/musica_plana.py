"""Musica sin llaves: genera la carpeta Sound\\BKG con cada cancion como Ogg Vorbis completo y sin cifrar.

Va con el parche del cliente cliente/musica_plana.py (`lanzar_firmado.py --musica plana`). Detalle en
documentacion/MUSICA_SIN_LLAVES.md; el sistema de llaves que reemplaza, en documentacion/LLAVES_MUSICA.md.

  generar   overlay recifrado (data/music-catalog.json) -> carpeta plana + SoundHashTable + catalogo sin llaves;
            un .snb sin llave (el tutorial) se reconstruye con los donadores fabricados (herramientas/vorbis_cabeceras)
  desarmar  .snb + llave + encabezado -> Ogg (lo que hace el cliente sin parche)
  armar     Ogg -> .snb + encabezado + cuerpo del 158 (lo que hacia el servidor de Softnyx)
  ejemplo   el ejemplo resuelto de documentacion/LLAVES_MUSICA.md, con la llave de laboratorio y un Ogg de muestra
  evidencia una llave por cancion: analisis de los .snb originales (solo lectura, no imprime contenido)

  python -X utf8 herramientas/musica_plana.py generar --salida local-media-plana
  python -X utf8 herramientas/musica_plana.py ejemplo

Nunca escribe en el overlay de origen, en el catalogo de origen ni en la instalacion original.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from servidor.juego.musicdata import (CIPHER_SPAN, HEADER_SIZE, Blowfish, make_page, ogg_from_snb, ogg_pages,
                                      snb_from_ogg, update_page)

HERE = Path(__file__).resolve().parents[1]
LAB_KEY = b"LoveRitmoLab2026"


# --- Ogg plano ------------------------------------------------------------------------------------

def check_ogg(ogg):
    """Estructura Ogg de punta a punta (paginas encadenadas hasta el final) y CRC de las paginas de
    encabezado (las que pasaron por Blowfish). Devuelve la cantidad de paginas."""
    if not ogg.startswith(b"OggS"):
        raise ValueError("no empieza con OggS")
    pages = ogg_pages(ogg, 0)
    if sum(len(page) for page in pages) != len(ogg):
        raise ValueError("sobran bytes despues de la ultima pagina Ogg")
    for page in pages[:3]:
        if update_page(page) != bytes(page):
            raise ValueError("CRC invalido en una pagina de encabezado")
    return len(pages)


def ffmpeg_ok(ffmpeg, ogg, name, carpeta):
    temporal = carpeta / (name + ".prueba.ogg")
    temporal.write_bytes(ogg)
    try:
        result = subprocess.run([str(ffmpeg), "-v", "error", "-xerror", "-i", str(temporal), "-f", "null", "-"],
                                capture_output=True, timeout=120)
    finally:
        temporal.unlink(missing_ok=True)
    return result.returncode == 0 and not result.stderr


def plain_from_overlay(snb, entry, executable=None):
    """Ogg completo de un .snb del overlay recifrado, con la llave y el encabezado de su entrada."""
    cipher = Blowfish(executable, bytes.fromhex(entry["key_hex"]))
    return ogg_from_snb(cipher, bytes.fromhex(entry["header_hex"]), snb)


# --- Carpeta plana --------------------------------------------------------------------------------

# Archivos sin fila en las tablas de musica cuya entrada del catalogo se conoce (tipo:id del 157).
KNOWN_ENTRIES = {"tutorial_mission.snb": "1:1"}


def recover_without_key(path, data, ffmpeg=None):
    """(Ogg, metodo, detalle) de un .snb ORIGINAL de Softnyx sin donador en el juego, con los donadores
    fabricados versionados; (None, None, motivo) si ninguno termina en la parte en claro."""
    from herramientas.music_porter import fabricated_donors, reconstruct_ogg_from_snb
    if data.startswith(b"OggS"):
        return data, "plain_ogg", "ya era un Ogg plano"
    try:
        ogg, donor, method = reconstruct_ogg_from_snb(path, [], ffmpeg, fabricated_donors())
    except ValueError as err:
        return None, None, f"copiado tal cual (sin llave ni donador: {err})"
    return ogg, method, f"Ogg plano recuperado con un donador fabricado ({donor})"


def _link_or_copy(destination, source, enlazar):
    if source.is_dir():
        if enlazar:
            from cliente.prepare_audio_overlay import directory_link
            directory_link(destination, source.resolve())
        else:
            destination.mkdir()
    else:
        shutil.copy2(source, destination)


def rewrite_sound_hashes(param_dir, executable, digests):
    """Vuelve a escribir PARAM\\soundhashtable.slk.spak con el MD5 (formato del cliente) de cada archivo plano.
    Las filas son las mismas de la tabla del overlay (incluidas las canciones importadas)."""
    from herramientas.music_porter import clean_sylk_body, decode_spak_table, encode_spak_table, sylk_rows, update_soundhashtable_hashes
    path = param_dir / "soundhashtable.slk.spak"
    prefix, text, encoding = decode_spak_table(path, executable)
    listed = {row.get(1, "").strip().casefold() for row in sylk_rows(text)[1:]}
    updates = {name: digest for name, digest in digests.items() if name in listed}
    body, _ = clean_sylk_body(text)
    new_text = update_soundhashtable_hashes(body, updates) + "E\r\n"
    path.write_bytes(encode_spak_table(prefix, new_text, executable, encoding))
    return new_text, len(updates), sorted(listed - set(digests))


def generate(catalog_path, output, catalog_output, validated=None, ffmpeg=None, enlazar=True, log=print):
    from herramientas.music_porter import client_md5
    catalog_path, output = Path(catalog_path).resolve(strict=True), Path(output).resolve()
    document = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
    if document.get("mode") == "plana":
        raise ValueError("El catalogo de origen ya es plano: indica el catalogo del overlay recifrado")
    overlay = Path(document["media_root"]).resolve(strict=True)
    original_media = Path(document["source_media_root"]).resolve(strict=True)
    executable = original_media.parent / "LoveRitmo.exe"
    for protected in (overlay, original_media):
        if output == protected or protected in output.parents or output in protected.parents:
            raise ValueError(f"La carpeta plana tiene que estar fuera de {protected}")
    if output.exists():
        raise ValueError(f"{output} ya existe: la carpeta plana se genera siempre nueva")
    catalog_output = Path(catalog_output).resolve()
    if catalog_output == catalog_path:
        raise ValueError("El catalogo plano no puede pisar el catalogo recifrado")

    by_file = {}
    for identity, entry in document["entries"].items():
        by_file.setdefault(entry["filename"].casefold(), []).append((identity, entry))
    validated = Path(validated) if validated else None

    output.mkdir(parents=True)
    bkg = output / "Sound" / "BKG"
    bkg.mkdir(parents=True)
    shutil.copytree(overlay / "PARAM", output / "PARAM")
    for child in original_media.iterdir():
        if child.name not in ("PARAM", "Sound"):
            _link_or_copy(output / child.name, child, enlazar)
    for child in (original_media / "Sound").iterdir():
        if child.name != "BKG":
            _link_or_copy(output / "Sound" / child.name, child, enlazar)

    report = {"planos": 0, "recuperados_con_cabecera_fabricada": [], "copiados_sin_llave": [], "iguales_a_validados": 0,
              "distintos_de_validados": [], "ffmpeg_fallo": [], "bytes": 0}
    digests, recovered = {}, {}
    for source in sorted((overlay / "Sound" / "BKG").glob("*.snb")):
        key = source.name.casefold()
        data = source.read_bytes()
        entries = by_file.get(key)
        how = "Ogg plano"
        if not entries:
            # Sin llave en el catalogo: el overlay dejo el .snb original (p. ej. tutorial_mission.snb, sin donador
            # en el juego). Se reconstruye con los donadores fabricados con libvorbis (herramientas/vorbis_cabeceras).
            plain, method, how = recover_without_key(source, data, ffmpeg)
            if plain is None:
                report["copiados_sin_llave"].append(source.name)
                plain = data
            else:
                check_ogg(plain)
                if ffmpeg and not ffmpeg_ok(ffmpeg, plain, source.stem, output):
                    report["ffmpeg_fallo"].append(source.name)
                if method != "plain_ogg":
                    report["recuperados_con_cabecera_fabricada"].append(source.name)
                recovered[key] = method
                report["planos"] += 1
        else:
            plain = plain_from_overlay(data, entries[0][1], executable)
            for _, other in entries[1:]:
                if (other["key_hex"], other["header_hex"]) != (entries[0][1]["key_hex"], entries[0][1]["header_hex"]):
                    if plain_from_overlay(data, other, executable) != plain:
                        raise ValueError(f"{source.name}: dos entradas del catalogo dan audios distintos")
            check_ogg(plain)
            if validated is not None and (validated / (source.stem + ".ogg")).is_file():
                if (validated / (source.stem + ".ogg")).read_bytes() == plain:
                    report["iguales_a_validados"] += 1
                else:
                    report["distintos_de_validados"].append(source.name)
            if ffmpeg and not ffmpeg_ok(ffmpeg, plain, source.stem, output):
                report["ffmpeg_fallo"].append(source.name)
            report["planos"] += 1
        (bkg / source.name).write_bytes(plain)
        digests[key] = client_md5(plain)
        report["bytes"] += len(plain)
        log(f"{source.name}: {how}")

    text, updated, missing = rewrite_sound_hashes(output / "PARAM", executable, digests)
    (output / "soundhashtable.plana.slk").write_text(text, encoding="ascii", errors="replace", newline="")
    report["hashes_actualizados"] = updated
    report["en_tabla_sin_archivo"] = missing

    entries = {}
    for identity, entry in document["entries"].items():
        plain_entry = {k: v for k, v in entry.items() if k not in ("key_hex", "header_hex")}
        plain_entry["md5"] = digests.get(entry["filename"].casefold())
        entries[identity] = plain_entry
    for name, method in recovered.items():
        identity = KNOWN_ENTRIES.get(name)
        if identity and identity not in entries:
            entries[identity] = {"filename": name, "reconstruction": method, "md5": digests[name]}
    plain_catalog = {"schema": 1, "mode": "plana", "media_root": str(output), "source_media_root": str(original_media),
                     "source_catalog": str(catalog_path), "entries": entries,
                     "recovered_files": report["planos"], "unrecovered_files": report["copiados_sin_llave"],
                     "originals_modified": False}
    catalog_output.parent.mkdir(parents=True, exist_ok=True)
    temporary = catalog_output.with_suffix(".tmp")
    temporary.write_text(json.dumps(plain_catalog, indent=2), encoding="utf-8")
    os.replace(temporary, catalog_output)
    report.update({"carpeta": str(output), "catalogo": str(catalog_output), "archivos": len(digests),
                   "entradas": len(entries)})
    (output / "musica-plana.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


# --- Armar y desarmar (referencia del sistema de llaves) -------------------------------------------

def musicdata_body(kind, identifier, key, header):
    """Cuerpo del 158 SC_SEND_MUSICDATA (280 bytes): u32 tipo | u32 id | llave[16] | encabezado[256]."""
    return struct.pack("<II16s256s", kind, identifier, key, header)


def sample_ogg():
    """Un Ogg de muestra, armado aca mismo (no es audio de nadie): tres paquetes de encabezado Vorbis
    con contenido sintetico y una pagina de audio. Sirve para el ejemplo resuelto."""
    serial = 0x4C52
    identification = (b"\x01vorbis" + struct.pack("<IBIiii", 0, 2, 44100, 0, 128000, 0) + bytes((0xB8, 1)))
    tag = b"TITLE=muestra plana"
    comment = b"\x03vorbis" + struct.pack("<I", 9) + b"LoveRitmo" + struct.pack("<II", 1, len(tag)) + tag + b"\x01"
    setup = b"\x05vorbis" + bytes((i * 37 + 11) & 0xFF for i in range(1800))
    audio = bytes((i * 91 + 7) & 0xFF for i in range(1200))
    pages = make_page([identification], serial, 0, 2) + make_page([comment, setup], serial, 1)
    lacing = [255] * (len(audio) // 255) + [len(audio) % 255]
    last = (b"OggS" + bytes((0, 4)) + struct.pack("<q", 44100) + struct.pack("<II", serial, 2) + bytes(4)
            + bytes((len(lacing),)) + bytes(lacing) + audio)
    return pages + update_page(last)


def example():
    """Texto del ejemplo resuelto (documentacion/LLAVES_MUSICA.md); todo se calcula, nada se copia del juego."""
    out = []
    zero = Blowfish(None, bytes(8)).encrypt(bytes(8)).hex()
    out.append(f"0. Blowfish estandar: llave 00x8, bloque 00x8 -> {zero} (vector de Schneier 4ef997456198dd78)")
    key = LAB_KEY
    cipher = Blowfish(None, key)
    out.append(f"1. Llave: {key.decode()} = {key.hex()} ({len(key)} bytes); expandida a 56 con ceros")
    out.append(f"   P[0] tras la expansion = {cipher.p[0]:08x}, P[17] = {cipher.p[17]:08x}")
    ogg = sample_ogg()
    out.append(f"2. Ogg de muestra: {len(ogg)} bytes, sha256 {hashlib.sha256(ogg).hexdigest()[:16]}..., empieza {ogg[:8].hex()}")
    block = ogg[:8]
    out.append(f"3. Primer bloque (big-endian L|R): {block.hex()} -> cifrado {cipher.encrypt(block).hex()}")
    snb, header = snb_from_ogg(cipher, ogg)
    out.append(f"4. Encabezado del 158 = Blowfish(ogg[0:256]): {header[:16].hex()}... ({len(header)} bytes)")
    out.append(f"5. .snb = Blowfish(ogg[256:1024]) + ogg[1024:]: {len(snb)} bytes, empieza {snb[:16].hex()}...")
    out.append(f"   y desde el byte 768 del .snb es Ogg plano: {snb[CIPHER_SPAN:CIPHER_SPAN + 8].hex()} == ogg[1024:1032] {ogg[HEADER_SIZE + CIPHER_SPAN:HEADER_SIZE + CIPHER_SPAN + 8].hex()}")
    body = musicdata_body(0, 2138, key, header)
    out.append(f"6. Cuerpo del 158 para tipo 0, SoundSourceSN 2138: {len(body)} bytes: {body[:24].hex()}...")
    back = ogg_from_snb(cipher, header, snb)
    out.append(f"7. El cliente: dec(encabezado) + dec(snb[:768]) + snb[768:] = {len(back)} bytes, igual al Ogg: {back == ogg}")
    out.append(f"8. MD5 para SoundHashTable (cada byte con %x): cifrado {md5x(snb)} / plano {md5x(ogg)}")
    return "\n".join(out)


def key_evidence(bkg, validated):
    """Con los .snb ORIGINALES y los Ogg validados: ¿una llave por cancion o una sola para todas?

    En cada .snb original los 768 bytes cifrados caen dentro del paquete setup de Vorbis, que se conoce
    (es el del Ogg validado: el final del setup esta en claro en el propio .snb). Blowfish ECB cifra igual
    dos bloques iguales con la misma llave: se cuentan los bloques repetidos dentro de cada cancion (misma
    llave) y entre canciones distintas."""
    from collections import defaultdict
    from servidor.juego.musicdata import header_packets, page_body
    pairs = {}
    for snb in sorted(Path(bkg).glob("*.snb")):
        ogg_path = Path(validated) / (snb.stem + ".ogg")
        if not ogg_path.is_file():
            continue
        data = snb.read_bytes()
        start = data.find(b"OggS")
        setup = header_packets(ogg_pages(ogg_path.read_bytes(), 0))[2]
        first = ogg_pages(data, start)[0]
        tail = page_body(first) if first[5] & 1 and int.from_bytes(first[6:14], "little") == 0 else b""
        setup = setup[:len(setup) - len(tail)]
        begin = start + HEADER_SIZE - len(setup)     # donde empieza el setup en el Ogg original
        pairs[snb.name] = [(setup[o - begin:o - begin + 8], data[o - HEADER_SIZE:o - HEADER_SIZE + 8])
                           for o in range(HEADER_SIZE, HEADER_SIZE + CIPHER_SPAN, 8) if o >= begin]
    same_song = other_song = clash = 0
    by_plain = defaultdict(set)
    for name, blocks in pairs.items():
        seen = {}
        for plain, cipher in blocks:
            if plain in seen:
                same_song += seen[plain] == cipher
                clash += seen[plain] != cipher
            seen[plain] = cipher
            by_plain[plain].add((name, cipher))
    for plain, found in by_plain.items():
        if len({name for name, _ in found}) > 1:
            other_song += len({cipher for _, cipher in found}) > 1
    # Pares de canciones con algun bloque en claro igual: si compartieran llave, su cifrado seria igual.
    compared, same_key = set(), set()
    for found in by_plain.values():
        first = {}
        for name, cipher in sorted(found):
            first.setdefault(name, cipher)
        names = sorted(first)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                compared.add((a, b))
                if first[a] == first[b]:
                    same_key.add((a, b))
    return {"canciones": len(pairs), "bloques_conocidos": sum(map(len, pairs.values())),
            "repetidos_en_la_misma_cancion_iguales": same_song, "repetidos_en_la_misma_cancion_distintos": clash,
            "bloques_en_claro_compartidos_entre_canciones": other_song,
            "pares_de_canciones_comparables": len(compared), "pares_con_la_misma_llave": len(same_key)}


def md5x(data):
    return "".join(format(value, "x") for value in hashlib.md5(data).digest())


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="orden", required=True)
    gen = sub.add_parser("generar", help="carpeta plana + SoundHashTable + catalogo sin llaves")
    gen.add_argument("--catalogo", type=Path, default=HERE / "data" / "music-catalog.json",
                     help="catalogo del overlay recifrado (lectura)")
    gen.add_argument("--salida", type=Path, required=True, help="carpeta nueva (MediaPath plano)")
    gen.add_argument("--catalogo-salida", type=Path, help="por defecto, music-catalog.plana.json junto al de origen")
    gen.add_argument("--validados", type=Path, default=HERE / "evidence" / "audio-audit" / "validated-ogg",
                     help="Ogg ya validados para comparar byte a byte (si existe)")
    gen.add_argument("--ffmpeg", type=Path, help="ademas, decodificar cada cancion entera con FFmpeg")
    gen.add_argument("--sin-enlaces", action="store_true", help="no crear junctions al resto de MediaPath (solo pruebas)")
    des = sub.add_parser("desarmar", help=".snb + llave + encabezado -> Ogg")
    des.add_argument("snb", type=Path)
    des.add_argument("--llave", required=True, help="hex de la llave (16 bytes)")
    des.add_argument("--encabezado", required=True, help="hex del encabezado cifrado (256 bytes)")
    des.add_argument("--salida", type=Path, required=True)
    arm = sub.add_parser("armar", help="Ogg -> .snb + encabezado + cuerpo del 158")
    arm.add_argument("ogg", type=Path)
    arm.add_argument("--llave", default=LAB_KEY.hex(), help="hex de la llave (por defecto la de laboratorio)")
    arm.add_argument("--salida", type=Path, required=True, help=".snb de salida")
    arm.add_argument("--tipo", type=int, default=0)
    arm.add_argument("--id", type=int, default=0)
    sub.add_parser("ejemplo", help="ejemplo resuelto de documentacion/LLAVES_MUSICA.md")
    evi = sub.add_parser("evidencia", help="una llave por cancion: analisis con los .snb originales (documentacion/LLAVES_MUSICA.md)")
    evi.add_argument("--bkg", type=Path, required=True, help="MediaPath\\Sound\\BKG de la instalacion ORIGINAL (lectura)")
    evi.add_argument("--validados", type=Path, default=HERE / "evidence" / "audio-audit" / "validated-ogg")
    args = parser.parse_args()
    if args.orden == "generar":
        destination = args.catalogo_salida or args.catalogo.with_name("music-catalog.plana.json")
        validated = args.validados if args.validados and args.validados.is_dir() else None
        report = generate(args.catalogo, args.salida, destination, validated, args.ffmpeg, not args.sin_enlaces,
                          log=lambda line: print(line, file=sys.stderr))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if report["distintos_de_validados"] or report["ffmpeg_fallo"] else 0
    if args.orden == "desarmar":
        ogg = ogg_from_snb(Blowfish(None, bytes.fromhex(args.llave)), bytes.fromhex(args.encabezado), args.snb.read_bytes())
        check_ogg(ogg)
        args.salida.write_bytes(ogg)
        print(json.dumps({"ogg": str(args.salida), "bytes": len(ogg)}))
        return 0
    if args.orden == "armar":
        key = bytes.fromhex(args.llave)
        snb, header = snb_from_ogg(Blowfish(None, key), args.ogg.read_bytes())
        args.salida.write_bytes(snb)
        print(json.dumps({"snb": str(args.salida), "key_hex": key.hex(), "header_hex": header.hex(),
                          "sc_send_musicdata": musicdata_body(args.tipo, args.id, key, header).hex()}))
        return 0
    if args.orden == "evidencia":
        print(json.dumps(key_evidence(args.bkg, args.validados), indent=2, ensure_ascii=False))
        return 0
    print(example())
    return 0


if __name__ == "__main__":
    sys.exit(main())
