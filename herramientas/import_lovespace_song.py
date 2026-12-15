"""Importa canciones compatibles desde un cliente donador (p. ej. LoveSpace) al overlay local."""
from __future__ import annotations

if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib
    _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from cliente.check_sound_hashes import client_md5
from servidor.comun.dump_room_themes import table_key
from servidor.comun.resources import qpack_entries, read_member
from servidor.comun.sylk import rows
from servidor.juego.musicdata import (
    Blowfish,
    MusicCatalog,
    header_packets,
    ogg_pages,
    page_body,
    rebuild_ogg,
    table_xor,
)

BASE = Path(__file__).resolve().parents[1]
NUMERIC_MUSIC_COLS = {1, 4, 5, 7, 9, 10, 11, 12, 23}
INT_SONG_FIELDS = ("ID", "SoundSourceSN", "Difficulty", "Popularity", "Newsong")
FLOAT_SONG_FIELDS = ("BPM", "Second", "StartDelayTime")


def write_atomic(path: Path, payload: bytes | str, encoding: str = "utf-8") -> None:
    """Escribe de forma atomica mediante archivo temporal en el mismo directorio."""
    temp = path.with_name(path.name + ".tmp")
    if isinstance(payload, bytes):
        temp.write_bytes(payload)
    else:
        temp.write_text(payload, encoding=encoding, newline="")
    os.replace(temp, path)


def candidate_keys(executable: Path) -> list[bytes]:
    """Extrae las claves de tablas PARAM candidatas desde el ejecutable del cliente."""
    data = executable.read_bytes()
    keys: list[bytes] = []
    for match in re.findall(b"Lovebeat[\x20-\x7E]{4,16}\x00", data, re.I):
        key = match[:-1]
        if key not in keys:
            keys.append(key)
    if not keys:
        raise ValueError(f"No se encontraron claves PARAM en {executable}")
    return keys


def decode_spak_table(spak_path: Path, executable: Path) -> tuple[bytearray, str]:
    """Descifra un contenedor .slk.spak y devuelve (cabecera QPACK, texto SYLK)."""
    entry = next(qpack_entries(spak_path))
    raw_bytes = spak_path.read_bytes()
    prefix = bytearray(raw_bytes[: entry["offset"]])
    payload = read_member(spak_path, entry)
    if len(payload) % 8:
        raise ValueError(f"Longitud cifrada invalida en {spak_path}")
    for key in candidate_keys(executable):
        plain = table_xor(Blowfish(executable, key).decrypt(payload)).rstrip(b"\0")
        try:
            text = plain.decode("utf-8")
        except UnicodeDecodeError:
            text = plain.decode("cp1252", errors="replace")
        if text.startswith("ID;") or "\nC;" in text[:2000]:
            return prefix, text
    raise ValueError(f"No se pudo descifrar la tabla SYLK: {spak_path}")


def encode_spak_table(prefix: bytearray, sylk_text: str, executable: Path) -> bytes:
    """Cifra un texto SYLK y actualiza la longitud en la cabecera QPACK."""
    plain = sylk_text.encode("utf-8")
    plain += bytes((-len(plain)) % 8)
    cipher = Blowfish(executable, table_key(executable.read_bytes()))
    encrypted = cipher.encrypt(table_xor(plain))
    if table_xor(cipher.decrypt(encrypted)) != plain:
        raise ValueError("Error de verificacion al cifrar tabla PARAM")
    header = bytearray(prefix)
    struct.pack_into("<I", header, 21 + 512, len(encrypted))
    return bytes(header) + encrypted


def clean_sylk_body(text: str) -> tuple[str, int]:
    """Normaliza saltos CRLF hasta la marca final E y devuelve el mayor indice Y."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    end_index = None
    max_y = 0
    for idx, line in enumerate(lines):
        if line.startswith("C;"):
            for part in line.split(";")[1:]:
                if part.startswith("Y") and part[1:].isdigit():
                    max_y = max(max_y, int(part[1:]))
        elif line.strip() == "E":
            end_index = idx
    if end_index is None:
        raise ValueError("La tabla SYLK no contiene marca de fin 'E'")
    body = "\r\n".join(lines[:end_index])
    if body and not body.endswith("\r\n"):
        body += "\r\n"
    return body, max_y


def format_musictable_row(y_index: int, row: dict[int, str], col_count: int) -> list[str]:
    """Serializa una fila de musictable en celdas SYLK compatibles con LoveRitmo."""
    lines = []
    for col in range(1, col_count + 1):
        val = str(row.get(col, ""))
        if "\r" in val or "\n" in val or '"' in val:
            raise ValueError(f"Valor no compatible en columna {col}: {val!r}")
        cell = f"K{val}" if (col in NUMERIC_MUSIC_COLS and val != "") else f'K"{val}"'
        prefix = f"C;Y{y_index};X{col};" if col == 1 else f"C;X{col};"
        lines.append(prefix + cell)
    return lines


def collect_donors(media_root: Path) -> list[tuple[Path, list[bytes]]]:
    """Recoge cabeceras Vorbis donadoras desde archivos *.ogg* de una carpeta MediaPath."""
    donors: list[tuple[Path, list[bytes]]] = []
    for path in sorted(media_root.rglob("*.ogg*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"OggS" not in data:
            continue
        try:
            packets = header_packets(ogg_pages(data, data.find(b"OggS")))
        except (ValueError, IndexError):
            continue
        if len(packets) == 3 and packets[2].startswith(b"\x05vorbis"):
            donors.append((path, packets))
    return donors


def find_compatible_packets(
    donors: list[tuple[Path, list[bytes]]],
    suffix: bytes,
) -> list[tuple[Path, list[bytes], str]]:
    """Busca cabeceras Vorbis donadoras exactas o por ancla del libro de codigos."""
    exact = [(donor, pk, "matching_setup_suffix") for donor, pk in donors if pk[2].endswith(suffix)]
    if exact:
        return exact
    if len(suffix) >= 64:
        anchor = suffix[:64]
        spliced: list[tuple[Path, list[bytes], str]] = []
        for donor, pk in donors:
            idx = pk[2].find(anchor)
            if idx > 0 and len(pk[2]) - idx == len(suffix):
                spliced.append((donor, [pk[0], pk[1], pk[2][:idx] + suffix], "spliced_setup_codebook"))
        return spliced
    return []


def reconstruct_and_encrypt_snb(
    snb_path: Path,
    donors: list[tuple[Path, list[bytes]]],
    ffmpeg_path: Path,
    target_exe: Path,
    lab_key: bytes = b"LoveRitmoLab2026",
) -> tuple[bytes, str, str, str]:
    """Reconstruye un .snb, lo valida con FFmpeg y lo recifra para LoveRitmo."""
    data = snb_path.read_bytes()
    start = data.find(b"OggS")
    if start < 0:
        raise ValueError(f"El archivo {snb_path.name} no contiene paginas OggS")
    pages = ogg_pages(data, start)
    if not pages:
        raise ValueError(f"El archivo {snb_path.name} no tiene paginas Ogg intactas")
    suffix = data[768:start]
    if pages[0][5] & 1 and int.from_bytes(pages[0][6:14], "little") == 0:
        suffix += page_body(pages[0])
    choices = find_compatible_packets(donors, suffix)
    if not choices:
        raise ValueError(f"No hay cabecera donadora compatible para {snb_path.name}")
    donor_path, packets, _ = choices[0]
    ogg = rebuild_ogg(data, *packets)
    with tempfile.TemporaryDirectory() as tmpdir:
        candidate = Path(tmpdir) / (snb_path.stem + ".ogg")
        candidate.write_bytes(ogg)
        decoded = subprocess.run(
            [str(ffmpeg_path), "-v", "error", "-xerror", "-i", str(candidate), "-f", "null", "-"],
            capture_output=True,
            timeout=60,
        )
        if decoded.returncode or decoded.stderr:
            detail = decoded.stderr.decode(errors="replace")[:300]
            raise ValueError(f"FFmpeg rechazo {snb_path.name}: {detail}")
    cipher = Blowfish(target_exe, lab_key)
    encrypted_header = cipher.encrypt(ogg[:256])
    snb = cipher.encrypt(ogg[256:1024]) + ogg[1024:]
    if cipher.decrypt(encrypted_header) + cipher.decrypt(snb[:768]) + snb[768:] != ogg:
        raise ValueError("Error al verificar el recifrado del audio .snb")
    return snb, encrypted_header.hex(), lab_key.hex(), donor_path.name


def parse_song_record(header_row: dict[int, str], row: dict[int, str]) -> dict:
    """Convierte una fila de musictable al formato JSON de evidence/songs.json."""
    record: dict[str, object] = {label: row.get(col, "") for col, label in header_row.items()}
    for field in INT_SONG_FIELDS:
        if field in record:
            record[field] = int(record[field] or 0)
    for field in FLOAT_SONG_FIELDS:
        if field in record:
            record[field] = float(record[field] or 0)
    return record


def resolve_ffmpeg(explicit: Path | None) -> Path:
    """Localiza ffmpeg.exe desde --ffmpeg, PATH o la carpeta hermana ffmpeg/."""
    if explicit is not None:
        return explicit.resolve(strict=True)
    which = shutil.which("ffmpeg")
    if which:
        return Path(which).resolve(strict=True)
    sibling = BASE.parent / "ffmpeg" / "bin" / "ffmpeg.exe"
    if sibling.is_file():
        return sibling.resolve(strict=True)
    raise FileNotFoundError("No se encontro ffmpeg.exe; indicalo con --ffmpeg.")


def find_source_executable(source_root: Path, explicit: Path | None) -> Path:
    """Localiza el ejecutable del cliente origen (p. ej. LoveSpace.exe o LoveRitmo.exe)."""
    if explicit is not None:
        return explicit.resolve(strict=True)
    for name in ("LoveSpace.exe", "LoveRitmo.exe"):
        candidate = source_root / name
        if candidate.is_file():
            return candidate.resolve(strict=True)
    raise FileNotFoundError(f"No se encontro ejecutable en {source_root}")


def import_songs(
    source_root: Path,
    source_exe: Path | None = None,
    ffmpeg_path: Path | None = None,
    song_id: int | None = None,
    title_query: str | None = None,
    dry_run: bool = False,
) -> list[dict]:
    """Importa una o varias canciones nuevas desde source_root al overlay activo."""
    source_root = source_root.resolve(strict=True)
    src_exe = find_source_executable(source_root, source_exe)
    ffmpeg = resolve_ffmpeg(ffmpeg_path)

    settings_path = BASE / "local_settings.json"
    catalog_path = BASE / "data" / "music-catalog.json"
    songs_path = BASE / "evidence" / "songs.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    catalog = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
    target_exe = Path(settings["game_root"]) / "LoveRitmo.exe"
    overlay = Path(catalog["media_root"]).resolve(strict=True)

    _, src_music_txt = decode_spak_table(source_root / "MediaPath" / "PARAM" / "musictable.slk.spak", src_exe)
    src_rows = rows(src_music_txt)
    src_hdr = src_rows[0]

    mt_prefix, dst_music_txt = decode_spak_table(overlay / "PARAM" / "musictable.slk.spak", target_exe)
    dst_rows = rows(dst_music_txt)
    dst_hdr = dst_rows[0]
    if [src_hdr[c] for c in sorted(src_hdr)] != [dst_hdr[c] for c in sorted(dst_hdr)]:
        raise ValueError("Las columnas de musictable no coinciden entre origen y destino")

    existing_ids = {int(r[1]) for r in dst_rows[1:] if r.get(1, "").isdigit()}
    existing_sn = {int(r[7]) for r in dst_rows[1:] if r.get(7, "").isdigit()}
    file_owners: dict[str, set[tuple[str, str]]] = {}
    for r in dst_rows[1:]:
        fn = r.get(6, "").strip().casefold()
        if fn:
            file_owners.setdefault(fn, set()).add((r.get(2, "").strip().casefold(), r.get(3, "").strip().casefold()))
    existing_titles = {
        (r.get(2, "").strip().casefold(), r.get(3, "").strip().casefold(), r.get(4, "").strip())
        for r in dst_rows[1:]
        if r.get(1, "").isdigit()
    }

    src_bkg = source_root / "MediaPath" / "Sound" / "BKG"
    selected_rows: list[dict[int, str]] = []
    needle = title_query.strip().casefold() if title_query else None
    for row in src_rows[1:]:
        sid_raw, sn_raw, fn = row.get(1, "").strip(), row.get(7, "").strip(), row.get(6, "").strip()
        if not (sid_raw.isdigit() and sn_raw.isdigit() and fn):
            continue
        sid, sn = int(sid_raw), int(sn_raw)
        if song_id is not None and sid != song_id:
            continue
        if needle is not None and needle not in row.get(2, "").strip().casefold():
            continue
        song_owner = (row.get(2, "").strip().casefold(), row.get(3, "").strip().casefold())
        title_key = (*song_owner, row.get(4, "").strip())
        owners = file_owners.get(fn.casefold(), set())
        file_conflict = bool(owners and song_owner not in owners)
        if sid in existing_ids or sn in existing_sn or file_conflict or title_key in existing_titles:
            if song_id is not None:
                raise ValueError(f"La cancion {sid} ({fn}) colisiona con una entrada existente en LoveRitmo")
            continue
        if (src_bkg / f"{fn}.snb").is_file():
            selected_rows.append(row)
            existing_ids.add(sid)
            existing_sn.add(sn)
            file_owners.setdefault(fn.casefold(), set()).add(song_owner)
            existing_titles.add(title_key)
            if title_query is None:
                break
    if not selected_rows:
        raise ValueError("No se encontro ninguna cancion nueva compatible para importar")

    summaries = [
        {
            "id": int(row[1]),
            "title": row.get(2, ""),
            "singer": row.get(3, ""),
            "difficulty": row.get(4, ""),
            "bpm": row.get(5, ""),
            "filename": f"{row[6].strip()}.snb",
            "overlay": str(overlay),
            "dry_run": dry_run,
        }
        for row in selected_rows
    ]
    if dry_run:
        return summaries

    donors = collect_donors(source_root / "MediaPath")
    validated_dir = BASE / "evidence" / "audio-audit" / "validated-ogg"
    if validated_dir.is_dir():
        donors.extend(collect_donors(validated_dir))
    sh_prefix, dst_hash_txt = decode_spak_table(overlay / "PARAM" / "soundhashtable.slk.spak", target_exe)
    hash_rows = rows(dst_hash_txt)
    existing_hashes = {
        r.get(1, "").strip().casefold(): r.get(2, "").strip().lower()
        for r in hash_rows[1:]
        if r.get(1, "").strip()
    }
    existing_catalog_by_file = {
        entry.get("filename", "").casefold(): entry
        for key, entry in catalog["entries"].items()
        if key.startswith("0:")
    }

    mt_body, mt_max_y = clean_sylk_body(dst_music_txt)
    sh_body, sh_max_y = clean_sylk_body(dst_hash_txt)
    songs_list = json.loads(songs_path.read_text(encoding="utf-8"))
    added_mt_lines: list[str] = []
    added_sh_lines: list[str] = []
    audio_cache: dict[str, tuple[str, str, str, str]] = {}

    for row, summary in zip(selected_rows, summaries):
        chosen_id = summary["id"]
        snb_filename = summary["filename"]
        snb_key = snb_filename.casefold()
        dst_snb = overlay / "Sound" / "BKG" / snb_filename
        if snb_key in audio_cache:
            header_hex, key_hex, donor_name, digest = audio_cache[snb_key]
        elif dst_snb.is_file() and snb_key in existing_catalog_by_file and snb_key in existing_hashes:
            cached = existing_catalog_by_file[snb_key]
            header_hex, key_hex = cached["header_hex"], cached["key_hex"]
            donor_name, digest = "cached", existing_hashes[snb_key]
        else:
            snb_bytes, header_hex, key_hex, donor_name = reconstruct_and_encrypt_snb(
                src_bkg / snb_filename, donors, ffmpeg, target_exe
            )
            digest = client_md5(snb_bytes)
            write_atomic(dst_snb, snb_bytes)
            audio_cache[snb_key] = (header_hex, key_hex, donor_name, digest)

        if snb_key not in existing_hashes:
            sh_max_y += 1
            added_sh_lines.append(f'C;X1;Y{sh_max_y};K"{snb_filename}"')
            added_sh_lines.append(f'C;X2;Y{sh_max_y};K"{digest}"')
            existing_hashes[snb_key] = digest

        mt_max_y += 1
        added_mt_lines.extend(format_musictable_row(mt_max_y, row, len(dst_hdr)))

        entry_data = {
            "key_hex": key_hex,
            "header_hex": header_hex,
            "filename": snb_filename,
            "reconstruction": "matching_setup_suffix",
        }
        catalog["entries"][f"0:{chosen_id}"] = entry_data
        existing_catalog_by_file[snb_key] = entry_data
        songs_list = [entry for entry in songs_list if int(entry.get("ID", -1)) != chosen_id]
        songs_list.append(parse_song_record(dst_hdr, row))
        summary.update({"donor": donor_name, "md5": digest})

    updated_mt_txt = mt_body + "\r\n".join(added_mt_lines) + "\r\nE\r\n"
    write_atomic(overlay / "PARAM" / "musictable.slk.spak", encode_spak_table(mt_prefix, updated_mt_txt, target_exe))

    updated_sh_txt = sh_body + ("\r\n".join(added_sh_lines) + "\r\n" if added_sh_lines else "") + "E\r\n"
    if added_sh_lines:
        write_atomic(overlay / "PARAM" / "soundhashtable.slk.spak", encode_spak_table(sh_prefix, updated_sh_txt, target_exe))

    tables_dir = BASE / "evidence" / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(tables_dir / "musictable.slk", updated_mt_txt)
    write_atomic(tables_dir / "soundhashtable.slk", updated_sh_txt)
    reconstructed_copy = overlay / "soundhashtable.reconstructed.slk"
    if reconstructed_copy.is_file():
        write_atomic(reconstructed_copy, updated_sh_txt)

    write_atomic(catalog_path, json.dumps(catalog, indent=2))
    MusicCatalog(catalog_path)
    write_atomic(songs_path, json.dumps(songs_list))

    settings["playable_songs"] = sum(1 for k in catalog["entries"] if k.startswith("0:"))
    write_atomic(settings_path, json.dumps(settings, indent=2))
    for summary in summaries:
        summary["playable_songs"] = settings["playable_songs"]
    return summaries


def main() -> int:
    parser = argparse.ArgumentParser(description="Importa canciones nuevas desde otro cliente compatible.")
    parser.add_argument("--source", type=Path, required=True, help="Carpeta raiz del cliente origen (p. ej. C:\\Game\\LoveSpace)")
    parser.add_argument("--source-exe", type=Path, help="Ejecutable del cliente origen si no es LoveSpace.exe")
    parser.add_argument("--ffmpeg", type=Path, help="Ruta a ffmpeg.exe")
    parser.add_argument("--song-id", type=int, help="ID especifico de musictable a importar")
    parser.add_argument("--title", help="Importa todas las dificultades que coincidan con este titulo")
    parser.add_argument("--dry-run", action="store_true", help="Muestra la cancion seleccionada sin escribir cambios")
    args = parser.parse_args()
    summaries = import_songs(args.source, args.source_exe, args.ffmpeg, args.song_id, args.title, args.dry_run)
    print(json.dumps(summaries[0] if len(summaries) == 1 else summaries, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
