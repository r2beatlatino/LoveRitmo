"""Importa canciones compatibles desde un cliente donador (p. ej. LoveSpace) al overlay local.

Este script solo elige que cancion importar (por ID, por titulo o la primera nueva). La instalacion la
hace music_porter, el mismo camino que el Gestor de Musicas: las tablas se vuelven a escribir en su
codificacion original (cp1252 en el cliente), los valores se escapan y se validan, el nombre del audio no
puede llevar rutas, todo se prepara en memoria antes de escribir y la musictable va al final. Antes de
escribir deja una copia con fecha de las tablas, el catalogo y songs.json en backups/lovespace/.
"""
from __future__ import annotations

if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib
    _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))

import argparse
import json
import shutil
import sys
from pathlib import Path

from herramientas import music_porter as mp

BASE = Path(__file__).resolve().parents[1]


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


def files_written_by_import(ctx: dict) -> list[Path]:
    """Lo que puede reescribir music_porter al importar (los .snb nuevos no pisan ninguno existente)."""
    overlay: Path = ctx["overlay"]
    tables_dir = ctx["server_root"] / "evidence" / "tables"
    return [
        overlay / "PARAM" / "musictable.slk.spak",
        overlay / "PARAM" / "soundhashtable.slk.spak",
        tables_dir / "musictable.slk",
        tables_dir / "soundhashtable.slk",
        overlay / "soundhashtable.reconstructed.slk",
        overlay / "soundhashtable.plana.slk",
        ctx["catalog_path"],
        ctx["settings_path"],
        ctx["songs_path"],
    ]


def import_songs(
    source_root: Path,
    source_exe: Path | None = None,
    ffmpeg_path: Path | None = None,
    song_id: int | None = None,
    title_query: str | None = None,
    dry_run: bool = False,
    server_root: Path | None = None,
    log=lambda msg: None,
) -> list[dict]:
    """Importa una o varias canciones nuevas desde source_root al overlay del servidor (por defecto, este repositorio)."""
    server_root = Path(server_root) if server_root is not None else BASE
    source_root = source_root.resolve(strict=True)
    src_exe = mp.find_source_executable(source_root, source_exe)
    ffmpeg = resolve_ffmpeg(ffmpeg_path)
    ctx = mp.load_server_context(server_root)
    overlay: Path = ctx["overlay"]

    _, src_music_txt, _ = mp.decode_spak_table(source_root / "MediaPath" / "PARAM" / "musictable.slk.spak", src_exe)
    src_rows = mp.sylk_rows(src_music_txt)
    src_hdr = src_rows[0]

    _, dst_music_txt, _ = mp.decode_spak_table(overlay / "PARAM" / "musictable.slk.spak", ctx["target_exe"])
    dst_rows = mp.sylk_rows(dst_music_txt)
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
        try:
            fn = mp._safe_audio_name(fn)  # el nombre viene de una tabla ajena: nada de rutas como ..\
        except ValueError:
            if song_id is not None:
                raise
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

    if dry_run:
        return [
            {
                "id": int(row[1]),
                "title": row.get(2, ""),
                "singer": row.get(3, ""),
                "difficulty": row.get(4, ""),
                "bpm": row.get(5, ""),
                "filename": f"{row[6].strip()}.snb",
                "overlay": str(overlay),
                "dry_run": True,
            }
            for row in selected_rows
        ]

    backup = mp.backup_files(ctx["server_root"], files_written_by_import(ctx), "lovespace", overlay)
    if backup is not None:
        log(f"Copia de seguridad en {backup}")
    results = mp.import_from_client(
        server_root,
        source_root,
        [int(row[1]) for row in selected_rows],
        ffmpeg_path=ffmpeg,
        source_exe=src_exe,
        log=log,
    )
    if backup is not None and not any(r.get("status") in ("imported", "repaired") for r in results):
        shutil.rmtree(backup, ignore_errors=True)  # no se escribio nada
        backup = None

    settings = json.loads(ctx["settings_path"].read_text(encoding="utf-8"))
    for result in results:
        result.update({
            "overlay": str(overlay),
            "dry_run": False,
            "playable_songs": settings.get("playable_songs"),
            "backup": str(backup) if backup else None,
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Importa canciones nuevas desde otro cliente compatible.")
    parser.add_argument("--source", type=Path, required=True, help="Carpeta raiz del cliente origen (p. ej. C:\\Game\\LoveSpace)")
    parser.add_argument("--source-exe", type=Path, help="Ejecutable del cliente origen si no es LoveSpace.exe")
    parser.add_argument("--ffmpeg", type=Path, help="Ruta a ffmpeg.exe")
    parser.add_argument("--song-id", type=int, help="ID especifico de musictable a importar")
    parser.add_argument("--title", help="Importa todas las dificultades que coincidan con este titulo")
    parser.add_argument("--dry-run", action="store_true", help="Muestra la cancion seleccionada sin escribir cambios")
    parser.add_argument("--server", type=Path, help="Carpeta de LoveRitmo-Server (por defecto, este repositorio)")
    args = parser.parse_args()
    summaries = import_songs(
        args.source, args.source_exe, args.ffmpeg, args.song_id, args.title, args.dry_run,
        server_root=args.server, log=lambda msg: print(msg, file=sys.stderr),
    )
    print(json.dumps(summaries[0] if len(summaries) == 1 else summaries, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
