"""Creador visual de charts y canciones para LoveRitmo / Love Bit.

Permite cargar cualquier audio (.mp3, .ogg, .wav, .flac) o una cancion existente del juego,
visualizar la onda de audio sincronizada a la rejilla BPM/Delay, editar cada bloque (Length,
MissionID1 1Beat..4Beat, MissionID2, KeyPatternID, baile y camara), auto-generar un chart
segun energia del audio y dificultad, probar la reproduccion con salto en la linea de tiempo,
instalar directamente en LoveRitmo-Server o exportar como paquete .zip compatible con music_porter.
"""
from __future__ import annotations

import argparse
import array
import ctypes
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from herramientas import music_porter as mp  # noqa: E402

AUDIO_EXTS = ("*.mp3", "*.ogg", "*.wav", "*.flac", "*.m4a", "*.aac", "*.wma")
MISSION_MAX_ID = 625  # 5^4 combinaciones de (0..4)^4 en PARAM/missiontable.slk.spak
NOTE_GLYPHS = {0: "·", 1: "1", 2: "2", 3: "3", 4: "4"}
KEYPATTERN_LABELS = {
    1: "1 - Suave (1 tecla)",
    2: "2 - Dobles / alterno",
    3: "3 - Medio / variado",
    4: "4 - Completo / intenso",
}
DANCE_CAMERA_CYCLE = [0, 111, 0, 111, 0, 201]


# ---------------------------------------------------------------------------
# Utilidades de MissionID y estructura de bloques de chart
# ---------------------------------------------------------------------------

def mission_id_from_beats(b1: int, b2: int, b3: int, b4: int) -> int:
    """Convierte (1Beat, 2Beat, 3Beat, 4Beat) en [0..4]^4 al ID 1..625 de missiontable.slk."""
    vals = (b1, b2, b3, b4)
    if any(not (0 <= v <= 4) for v in vals):
        raise ValueError(f"Cada beat debe estar entre 0 y 4: {vals}")
    return 1 + b1 * 125 + b2 * 25 + b3 * 5 + b4


def beats_from_mission_id(mid: int) -> tuple[int, int, int, int]:
    """Inverso de mission_id_from_beats: devuelve (b1, b2, b3, b4) o (0,0,0,0) si ID=0."""
    if mid <= 0:
        return (0, 0, 0, 0)
    if mid > MISSION_MAX_ID:
        raise ValueError(f"MissionID fuera de rango (1..625): {mid}")
    n = mid - 1
    b1, n = divmod(n, 125)
    b2, n = divmod(n, 25)
    b3, b4 = divmod(n, 5)
    return (b1, b2, b3, b4)


def sylk_rows_aware(text: str) -> list[dict[int, str]]:
    """Lector SYLK respetando registros F; (posicionamiento explicito e implicito)."""
    table: dict[int, dict[int, str]] = {}
    y = x = 0
    placed = False
    for line in text.splitlines():
        if not line.startswith(("C;", "F;")):
            continue
        fields = list(_sylk_split(line))[1:]
        coords = {f[0]: int(f[1:]) for f in fields if len(f) >= 2 and f[0] in ("X", "Y") and f[1:].isdigit()}
        if line.startswith("F;"):
            if coords:
                if "Y" in coords:
                    y = coords["Y"]
                x = coords.get("X", 1 if "Y" in coords else x)
                placed = True
            continue
        if "Y" in coords:
            y = coords["Y"]
        if "X" in coords:
            x = coords["X"]
        elif "Y" in coords:
            x = 1
        elif not placed:
            x += 1
        placed = False
        for f in fields:
            if f.startswith("K"):
                val = f[1:]
                if len(val) >= 2 and val[0] == val[-1] == '"':
                    val = val[1:-1].replace('""', '"')
                table.setdefault(y, {})[x] = val
                break
    return [row for _, row in sorted(table.items())]


def _sylk_split(line: str):
    start = 0
    quoted = False
    for idx, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
        elif ch == ";" and not quoted:
            yield line[start:idx]
            start = idx + 1
    yield line[start:]


def compute_bar_times(bars: list[dict], bpm: float, start_delay: float) -> list[tuple[float, float]]:
    """Devuelve [(inicio_s, fin_s), ...] para cada bloque segun Length, BPM y StartDelayTime."""
    if bpm <= 0:
        raise ValueError("El BPM debe ser mayor a 0.")
    sec_per_beat = 60.0 / bpm
    t = max(0.0, float(start_delay))
    times: list[tuple[float, float]] = []
    for bar in bars:
        length = max(1, int(bar.get("length", 16)))
        dur = length * sec_per_beat
        times.append((t, t + dur))
        t += dur
    return times


def default_bar(
    *,
    length: int = 16,
    key_pattern: int = 4,
    m1_beats: tuple[int, int, int, int] = (1, 1, 1, 1),
    m2_beats: tuple[int, int, int, int] | None = None,
    bar_index: int = 0,
    is_last: bool = False,
) -> dict:
    m1 = mission_id_from_beats(*m1_beats)
    m2 = mission_id_from_beats(*m2_beats) if (m2_beats and any(m2_beats)) else 0
    dance = 511 if m2 > 0 else 501
    succ = 611 if m2 > 0 else 601
    dcam = 241 if is_last else DANCE_CAMERA_CYCLE[bar_index % len(DANCE_CAMERA_CYCLE)]
    return {
        "length": int(length),
        "key_pattern": int(key_pattern),
        "key_sound": 0,
        "m1": m1,
        "m2": m2,
        "dance": dance,
        "dance_ok": succ,
        "dance_fail": 201,
        "mcam": 101 if bar_index == 0 else 0,
        "dcam": dcam,
    }


def serialize_bars_to_columns(bars: list[dict]) -> dict[str, str]:
    """Convierte la lista de bloques al diccionario de columnas de musictable.slk."""
    if not bars:
        raise ValueError("El chart necesita al menos un bloque.")
    return {
        "Length": ",".join(str(int(b["length"])) for b in bars),
        "KeyPatternID": ",".join(str(int(b["key_pattern"])) for b in bars),
        "KeySoundID": ",".join(str(int(b.get("key_sound", 0))) for b in bars),
        "MissionID1": ",".join(str(int(b["m1"])) for b in bars),
        "MissionID2": ",".join(str(int(b.get("m2", 0))) for b in bars),
        "MissionDanceID": ",".join(str(int(b.get("dance", 501))) for b in bars),
        "MissionSuccessDanceID": ",".join(str(int(b.get("dance_ok", 601))) for b in bars),
        "MissionFailDanceID": ",".join(str(int(b.get("dance_fail", 201))) for b in bars),
        "MissionCameraID": ",".join(str(int(b.get("mcam", 0))) for b in bars),
        "DanceCameraID": ",".join(str(int(b.get("dcam", 0))) for b in bars),
    }


def parse_bars_from_record(record: dict[str, str]) -> list[dict]:
    """Lee una fila existente de musictable y la convierte a lista editable de bloques."""
    def split_ints(col: str, default: int = 0) -> list[int]:
        raw = str(record.get(col, "")).strip()
        if not raw:
            return []
        return [int(x.strip()) for x in raw.split(",") if x.strip()]

    lens = split_ints("Length")
    n = len(lens)
    if n == 0:
        return [default_bar()]

    def col_list(col: str, fallback: int) -> list[int]:
        vals = split_ints(col)
        if len(vals) < n:
            vals.extend([fallback] * (n - len(vals)))
        return vals[:n]

    kps = col_list("KeyPatternID", 4)
    ks = col_list("KeySoundID", 0)
    m1s = col_list("MissionID1", 157)
    m2s = col_list("MissionID2", 0)
    dances = col_list("MissionDanceID", 501)
    d_oks = col_list("MissionSuccessDanceID", 601)
    d_fails = col_list("MissionFailDanceID", 201)
    mcams = col_list("MissionCameraID", 0)
    dcams = col_list("DanceCameraID", 0)

    return [
        {
            "length": lens[i],
            "key_pattern": max(1, min(4, kps[i])),
            "key_sound": ks[i],
            "m1": max(1, min(MISSION_MAX_ID, m1s[i] or 1)),
            "m2": max(0, min(MISSION_MAX_ID, m2s[i])),
            "dance": dances[i],
            "dance_ok": d_oks[i],
            "dance_fail": d_fails[i],
            "mcam": mcams[i],
            "dcam": dcams[i],
        }
        for i in range(n)
    ]


# ---------------------------------------------------------------------------
# Analisis de audio (FFmpeg -> onda PCM + duracion) y autogenerador de chart
# ---------------------------------------------------------------------------

def analyze_audio_pcm(audio_source: Path | bytes, ffmpeg_path: Path, sample_rate: int = 4000) -> dict:
    """Extrae duracion y envolvente de picos RMS usando FFmpeg (sin depender de librerias C)."""
    cmd = [str(ffmpeg_path), "-v", "error"]
    stdin_data = None
    if isinstance(audio_source, (bytes, bytearray)):
        cmd += ["-i", "pipe:0"]
        stdin_data = bytes(audio_source)
    else:
        cmd += ["-i", str(audio_source)]
    cmd += ["-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "pipe:1"]
    proc = subprocess.run(cmd, input=stdin_data, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise ValueError(f"FFmpeg no pudo leer el audio: {proc.stderr.decode(errors='replace')[:300]}")
    raw = proc.stdout
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    total_samples = len(samples)
    duration = total_samples / float(sample_rate) if total_samples else 0.0

    # Ventanas de 50 ms para pintar onda fluida en el canvas (~20 puntos/s)
    step = max(1, sample_rate // 20)
    peaks: list[float] = []
    for i in range(0, total_samples, step):
        seg = samples[i : i + step]
        peak = max((abs(v) for v in seg), default=0) / 32768.0
        peaks.append(peak)
    return {
        "duration": duration,
        "sample_rate": sample_rate,
        "peaks": peaks,
        "peak_dt": step / float(sample_rate),
    }


def auto_generate_chart(
    duration: float,
    bpm: float,
    start_delay: float,
    difficulty: int,
    peaks: list[float] | None = None,
    peak_dt: float = 0.05,
) -> list[dict]:
    """Genera bloques sincronizados al BPM/Delay adaptando densidad a la energia y dificultad (1..10)."""
    if bpm <= 0:
        raise ValueError("El BPM debe ser mayor a 0.")
    difficulty = max(1, min(10, int(difficulty)))
    sec_per_beat = 60.0 / bpm
    bar_beats = 16
    bar_dur = bar_beats * sec_per_beat
    end_limit = max(start_delay + bar_dur, duration - 2.0)

    # Nivel maximo de notas por beat segun dificultad
    max_note = 1 if difficulty <= 2 else 2 if difficulty <= 5 else 3 if difficulty <= 8 else 4
    base_kp = 1 if difficulty <= 2 else 2 if difficulty <= 4 else 3 if difficulty <= 6 else 4

    # Calcular energia relativa de cada compas desde la onda si esta disponible
    energies: list[float] = []
    t = start_delay
    while t + bar_dur <= end_limit + 0.01:
        if peaks and peak_dt > 0:
            i0 = max(0, int(t / peak_dt))
            i1 = min(len(peaks), max(i0 + 1, int((t + bar_dur) / peak_dt)))
            seg = peaks[i0:i1]
            e = sum(seg) / len(seg) if seg else 0.4
        else:
            e = 0.5
        energies.append(e)
        t += bar_dur

    if not energies:
        energies = [0.5]
    max_e = max(energies) or 1.0
    norm_e = [e / max_e for e in energies]

    bars: list[dict] = []
    n_bars = len(norm_e)
    for idx, rel in enumerate(norm_e):
        is_last = idx == n_bars - 1
        # Primer bloque introductorio suave
        if idx == 0:
            beats = (min(1, max_note), 0, min(1, max_note), 0)
            kp = 1
            m2 = None
        elif rel < 0.35:
            b = min(max_note, 1)
            beats = (b, 0, b, 1 if difficulty >= 4 else 0)
            kp = max(1, base_kp - 1)
            m2 = None
        elif rel < 0.65:
            b1 = min(max_note, 1 if difficulty <= 3 else 2)
            b2 = min(max_note, 1 if difficulty <= 5 else 2)
            beats = (b1, b2, b1, min(max_note, b2 + (1 if idx % 2 else 0)))
            kp = base_kp
            m2 = (1, 0, 1, 0) if (idx % 4 == 2 and difficulty >= 3) else None
        else:
            hi = max_note
            lo = max(1, max_note - 1)
            beats = (hi, lo, hi, lo) if idx % 2 == 0 else (lo, hi, lo, hi)
            kp = 4 if difficulty >= 6 else base_kp
            m2 = (min(2, hi), min(2, lo), min(2, hi), min(2, lo)) if (idx % 3 != 0) else None

        bars.append(
            default_bar(
                length=bar_beats,
                key_pattern=kp,
                m1_beats=beats,
                m2_beats=m2,
                bar_index=idx,
                is_last=is_last,
            )
        )
    return bars


def convert_audio_to_ogg_and_wav(
    audio_path: Path,
    ffmpeg_path: Path,
    out_ogg: Path,
    out_wav: Path,
) -> None:
    """Convierte cualquier audio a Ogg Vorbis (44.1 kHz estereo) y WAV PCM para reproduccion MCI."""
    res_ogg = subprocess.run(
        [str(ffmpeg_path), "-y", "-v", "error", "-i", str(audio_path), "-vn", "-c:a", "libvorbis", "-ar", "44100", "-ac", "2", "-q:a", "5", str(out_ogg)],
        capture_output=True,
        timeout=180,
    )
    if res_ogg.returncode != 0 or not out_ogg.is_file():
        raise ValueError(f"Error convirtiendo a OGG: {res_ogg.stderr.decode(errors='replace')[:300]}")

    res_wav = subprocess.run(
        [str(ffmpeg_path), "-y", "-v", "error", "-i", str(out_ogg), "-ar", "44100", "-ac", "2", str(out_wav)],
        capture_output=True,
        timeout=180,
    )
    if res_wav.returncode != 0 or not out_wav.is_file():
        raise ValueError(f"Error convirtiendo a WAV: {res_wav.stderr.decode(errors='replace')[:300]}")


# ---------------------------------------------------------------------------
# Reproductor MCI (Windows stdlib, posicion exacta en milisegundos)
# ---------------------------------------------------------------------------

class MCIAudioPlayer:
    """Reproductor de WAV por winmm.dll con seek en milisegundos y lectura de posicion."""

    def __init__(self, alias: str = "lrchart") -> None:
        self.alias = alias
        self.winmm = ctypes.WinDLL("winmm") if sys.platform == "win32" else None
        self.loaded_path: Path | None = None
        self.playing = False

    def _mci(self, cmd: str) -> str:
        if self.winmm is None:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        err = self.winmm.mciSendStringW(cmd, buf, 255, None)
        if err:
            err_buf = ctypes.create_unicode_buffer(256)
            self.winmm.mciGetErrorStringW(err, err_buf, 255)
            raise RuntimeError(f"Audio MCI ({err}): {err_buf.value}")
        return buf.value

    def close(self) -> None:
        if self.winmm is not None and self.loaded_path is not None:
            try:
                self._mci(f"close {self.alias}")
            except Exception:
                pass
        self.loaded_path = None
        self.playing = False

    def load(self, wav_path: Path) -> None:
        self.close()
        if self.winmm is None:
            return
        self._mci(f'open "{wav_path}" type waveaudio alias {self.alias}')
        self._mci(f"set {self.alias} time format milliseconds")
        self.loaded_path = wav_path

    def play(self, start_sec: float | None = None) -> None:
        if self.winmm is None or self.loaded_path is None:
            return
        if start_sec is not None:
            ms = max(0, int(start_sec * 1000))
            self._mci(f"play {self.alias} from {ms}")
        else:
            self._mci(f"play {self.alias}")
        self.playing = True

    def pause(self) -> None:
        if self.winmm is None or self.loaded_path is None:
            return
        try:
            self._mci(f"pause {self.alias}")
        except Exception:
            pass
        self.playing = False

    def stop(self) -> None:
        if self.winmm is None or self.loaded_path is None:
            return
        try:
            self._mci(f"stop {self.alias}")
            self._mci(f"seek {self.alias} to 0")
        except Exception:
            pass
        self.playing = False

    def seek(self, sec: float) -> None:
        if self.winmm is None or self.loaded_path is None:
            return
        ms = max(0, int(sec * 1000))
        if self.playing:
            self._mci(f"play {self.alias} from {ms}")
        else:
            self._mci(f"seek {self.alias} to {ms}")

    def position_sec(self) -> float:
        if self.winmm is None or self.loaded_path is None:
            return 0.0
        try:
            pos = self._mci(f"status {self.alias} position")
            mode = self._mci(f"status {self.alias} mode")
            if mode == "stopped":
                self.playing = False
            return int(pos) / 1000.0
        except Exception:
            return 0.0


# ---------------------------------------------------------------------------
# Lectura, escritura y exportacion a juego / paquete ZIP
# ---------------------------------------------------------------------------

def load_overlay_song_records(server_root: Path) -> tuple[dict[int, str], list[dict[int, str]], dict]:
    ctx = mp.load_server_context(server_root)
    spak = ctx["overlay"] / "PARAM" / "musictable.slk.spak"
    _, txt, _ = mp.decode_spak_table(spak, ctx["target_exe"])
    rows = sylk_rows_aware(txt)
    return rows[0], rows[1:], ctx


def extract_ogg_from_overlay_song(ctx: dict, song_id: int) -> bytes:
    """Reconstruye el Ogg reproducible de una cancion instalada en el overlay."""
    entry = ctx["catalog"]["entries"].get(f"0:{song_id}")
    if entry is None:
        raise ValueError(f"La cancion ID {song_id} no tiene audio en music-catalog.json.")
    snb_path = ctx["overlay"] / "Sound" / "BKG" / entry["filename"]
    raw = snb_path.read_bytes()
    if raw.startswith(b"OggS"):
        return raw
    key = bytes.fromhex(entry["key_hex"])
    header = bytes.fromhex(entry["header_hex"])
    bf = mp.Blowfish(ctx["target_exe"], key)
    return bf.decrypt(header) + bf.decrypt(raw[:768]) + raw[768:]


def _backup_musictable(server_root: Path, spak_path: Path) -> None:
    bdir = server_root / "backups" / "charts"
    bdir.mkdir(parents=True, exist_ok=True)
    orig = bdir / "musictable.slk.spak.orig"
    if not orig.is_file() and spak_path.is_file():
        shutil.copy2(spak_path, orig)


def build_song_row_dict(
    header: dict[int, str],
    meta: dict,
    bars: list[dict],
) -> dict[int, str]:
    col_by_name = {label: col for col, label in header.items()}
    cols_text = serialize_bars_to_columns(bars)
    values = {
        "ID": str(int(meta["id"])),
        "Title": str(meta["title"]),
        "Singer": str(meta["singer"]),
        "Difficulty": str(int(meta["difficulty"])),
        "BPM": f"{float(meta['bpm']):g}",
        "Filename": str(meta["filename"]),
        "SoundSourceSN": str(int(meta["sound_source_sn"])),
        "Genre": str(meta.get("genre", "Dance") or "Dance"),
        "Popularity": str(int(meta.get("popularity", 0))),
        "Newsong": str(int(meta.get("newsong", 1))),
        "Second": str(int(round(float(meta["second"])))),
        "StartDelayTime": f"{float(meta['start_delay']):.3f}".rstrip("0").rstrip(".") or "0",
        "CutOff": str(int(meta.get("cutoff", 50000))),
        **cols_text,
    }
    row: dict[int, str] = {}
    for label, val in values.items():
        if label in col_by_name:
            row[col_by_name[label]] = val
    return row


def save_chart_to_overlay(
    server_root: Path,
    meta: dict,
    bars: list[dict],
    ogg_bytes: bytes | None = None,
    *,
    log=lambda msg: None,
) -> dict:
    """Guarda un chart nuevo o editado en el overlay de LoveRitmo-Server."""
    ctx = mp.load_server_context(server_root)
    overlay: Path = ctx["overlay"]
    target_exe: Path = ctx["target_exe"]
    mt_spak = overlay / "PARAM" / "musictable.slk.spak"
    mt_prefix, mt_txt, mt_enc = mp.decode_spak_table(mt_spak, target_exe)
    rows = sylk_rows_aware(mt_txt)
    hdr = rows[0]

    row_dict = build_song_row_dict(hdr, meta, bars)
    sid = int(meta["id"])
    existing_ids = {int(r[1]) for r in rows[1:] if r.get(1, "").isdecimal()}

    _backup_musictable(server_root, mt_spak)

    if sid not in existing_ids:
        if ogg_bytes is None:
            raise ValueError("Para agregar una cancion nueva hace falta el audio OGG.")
        res = mp._apply_ogg_songs_to_overlay(
            ctx,
            [(hdr, row_dict, ogg_bytes, "chart_creator")],
            log=log,
        )
        return {"mode": "created", "result": res}

    # Actualizar fila existente en musictable.slk.spak y evidence/songs.json
    new_rows = [hdr]
    replaced = False
    for r in rows[1:]:
        if r.get(1, "").isdecimal() and int(r[1]) == sid:
            new_rows.append(row_dict)
            replaced = True
        else:
            new_rows.append(r)
    if not replaced:
        raise ValueError(f"No se encontro la fila ID {sid} para actualizar.")

    # Conservar la cabecera P;/F; inicial y reescribir filas C;
    body_prefix_lines = []
    for line in mt_txt.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith(("ID;", "P;", "F;", "O;", "B;")):
            body_prefix_lines.append(line)
        elif line.startswith("C;"):
            break
    header_block = "\r\n".join(body_prefix_lines)
    new_b = f"B;Y{len(new_rows)};X{len(hdr)};D0 0 {len(new_rows) - 1} {len(hdr) - 1}"
    if re.search(r"^B;Y\d+;X\d+;D0 0 \d+ \d+", header_block, flags=re.MULTILINE):
        header_block = re.sub(r"^B;Y\d+;X\d+;D0 0 \d+ \d+", new_b, header_block, count=1, flags=re.MULTILINE)
    else:
        header_block += "\r\n" + new_b

    body_lines: list[str] = []
    # Header row Y1
    for col in range(1, len(hdr) + 1):
        val = str(hdr.get(col, "")).replace('"', '""').replace(";", ";;")
        pfx = f"C;Y1;X{col};" if col == 1 else f"C;X{col};"
        body_lines.append(f'{pfx}K"{val}"')
    for y_idx, r in enumerate(new_rows[1:], 2):
        body_lines.extend(mp.format_musictable_row(y_idx, r, len(hdr)))

    updated_txt = header_block + "\r\n" + "\r\n".join(body_lines) + "\r\nE\r\n"
    encoded_spak = mp.encode_spak_table(mt_prefix, updated_txt, target_exe, mt_enc)
    encoded_plain = mp.encode_table_text(updated_txt, mt_enc, "musictable")

    mp.write_atomic(mt_spak, encoded_spak)
    tables_dir = server_root / "evidence" / "tables"
    if tables_dir.is_dir():
        mp.write_atomic(tables_dir / "musictable.slk", encoded_plain)

    songs_path = ctx["songs_path"]
    songs_list = json.loads(songs_path.read_text(encoding="utf-8")) if songs_path.is_file() else []
    songs_list = [s for s in songs_list if int(s.get("ID", -1)) != sid]
    songs_list.append(mp.parse_song_record(hdr, row_dict))
    songs_list.sort(key=lambda s: int(s.get("ID", 0)))
    mp.write_atomic(songs_path, json.dumps(songs_list))

    if ogg_bytes is not None:
        # Actualizar tambien el .snb del overlay si se sustituyo el audio
        snb_name = f"{mp._safe_audio_name(meta['filename'])}.snb"
        snb_bytes, hdr_hex, key_hex = mp.encrypt_ogg_to_snb(ogg_bytes, target_exe)
        mp.write_atomic(overlay / "Sound" / "BKG" / snb_name, snb_bytes)
        sh_spak = overlay / "PARAM" / "soundhashtable.slk.spak"
        sh_pfx, sh_txt, sh_enc = mp.decode_spak_table(sh_spak, target_exe)
        sh_body, _ = mp.clean_sylk_body(sh_txt)
        digest = mp.client_md5(snb_bytes)
        sh_upd = mp.update_soundhashtable_hashes(sh_body, {snb_name.casefold(): digest}) + "E\r\n"
        mp.write_atomic(sh_spak, mp.encode_spak_table(sh_pfx, sh_upd, target_exe, sh_enc))
        if tables_dir.is_dir():
            mp.write_atomic(tables_dir / "soundhashtable.slk", mp.encode_table_text(sh_upd, sh_enc, "soundhashtable"))
        ctx["catalog"]["entries"][f"0:{sid}"] = {
            "key_hex": key_hex,
            "header_hex": hdr_hex,
            "filename": snb_name,
            "reconstruction": "chart_creator",
        }
        mp.write_atomic(ctx["catalog_path"], json.dumps(ctx["catalog"], indent=2))

    log(f"Chart actualizado en musictable ID {sid}: {meta['title']} ({len(bars)} bloques)")
    return {"mode": "updated", "id": sid, "bars": len(bars)}


def export_chart_zip(
    dest_zip: Path,
    server_root: Path,
    meta: dict,
    bars: list[dict],
    ogg_bytes: bytes,
) -> dict:
    """Exporta la cancion y su chart en un paquete .zip compatible 100% con music_porter."""
    hdr, _, _ = load_overlay_song_records(server_root)
    row_dict = build_song_row_dict(hdr, meta, bars)
    base_fn = mp._safe_audio_name(meta["filename"])
    audio_rel = f"audio/{base_fn}.ogg"
    manifest = {
        "schema": mp.PACKAGE_SCHEMA,
        "columns": [hdr[c] for c in sorted(hdr)],
        "songs": [
            {
                "row": {str(c): row_dict.get(c, "") for c in sorted(hdr)},
                "audio": audio_rel,
            }
        ],
    }
    dest_zip = Path(dest_zip)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_zip.with_name(dest_zip.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        zf.writestr(audio_rel, ogg_bytes)
    os.replace(tmp, dest_zip)
    return {"package": str(dest_zip), "bytes": dest_zip.stat().st_size}


# ---------------------------------------------------------------------------
# Interfaz grafica del Creador de Charts
# ---------------------------------------------------------------------------

def launch_gui(initial_server: Path | None = None) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("LoveRitmo / Love Bit · Creador Visual de Charts")
    root.geometry("1260x820")
    root.minsize(1060, 700)
    root.configure(bg="#F1F5F9")

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", background="#F1F5F9", foreground="#0F172A", font=("Segoe UI", 9))
    style.configure("TLabelframe", background="#FFFFFF", bordercolor="#CBD5E1")
    style.configure("TLabelframe.Label", background="#FFFFFF", foreground="#0F172A", font=("Segoe UI", 9, "bold"))
    style.configure("Accent.TButton", background="#2563EB", foreground="#FFFFFF", font=("Segoe UI", 9, "bold"), padding=(10, 5))
    style.map("Accent.TButton", background=[("active", "#1D4ED8"), ("disabled", "#94A3B8")])
    style.configure("Treeview", rowheight=22, background="#FFFFFF", fieldbackground="#FFFFFF")

    detected_srv = initial_server or mp.default_server_root()
    detected_ff = mp.default_ffmpeg()

    srv_var = tk.StringVar(value=str(detected_srv) if detected_srv else "")
    ff_var = tk.StringVar(value=str(detected_ff) if detected_ff else "")
    status_var = tk.StringVar(value="Carga un audio (.mp3/.ogg/.wav) o abre una canción del juego para comenzar.")

    # Metadatos del chart
    id_var = tk.StringVar(value="5001")
    title_var = tk.StringVar(value="Mi Canción Custom")
    singer_var = tk.StringVar(value="Artista")
    diff_var = tk.StringVar(value="5")
    bpm_var = tk.StringVar(value="120")
    delay_var = tk.StringVar(value="2.000")
    sec_var = tk.StringVar(value="120")
    file_var = tk.StringVar(value="custom_chart_1")
    sn_var = tk.StringVar(value="5001")
    zoom_var = tk.DoubleVar(value=28.0)  # pixeles por segundo

    player = MCIAudioPlayer()
    workdir = Path(tempfile.mkdtemp(prefix="lr_chart_"))
    state = {
        "ogg_bytes": None,
        "wav_path": None,
        "peaks": [],
        "peak_dt": 0.05,
        "duration": 0.0,
        "bars": [default_bar(bar_index=i) for i in range(4)],
        "selected_bar": 0,
        "tap_times": [],
        "busy": False,
    }

    def cleanup():
        player.close()
        shutil.rmtree(workdir, ignore_errors=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", cleanup)

    # --- 1. Barra superior de entorno y archivos ---
    top = ttk.LabelFrame(root, text="Proyecto y Entorno", padding=8)
    top.pack(fill="x", padx=10, pady=(8, 4))

    ttk.Label(top, text="LoveRitmo-Server:", background="#FFFFFF").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=srv_var, width=42).grid(row=0, column=1, sticky="ew", padx=6)
    ttk.Button(top, text="…", width=3, command=lambda: srv_var.set(filedialog.askdirectory() or srv_var.get())).grid(row=0, column=2, padx=(0, 8))

    ttk.Label(top, text="ffmpeg.exe:", background="#FFFFFF").grid(row=0, column=3, sticky="w")
    ttk.Entry(top, textvariable=ff_var, width=32).grid(row=0, column=4, sticky="ew", padx=6)
    ttk.Button(top, text="…", width=3, command=lambda: ff_var.set(filedialog.askopenfilename() or ff_var.get())).grid(row=0, column=5, padx=(0, 10))

    btn_row = ttk.Frame(top)
    btn_row.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(6, 0))
    top.columnconfigure(1, weight=1)
    top.columnconfigure(4, weight=1)

    # --- 2. Panel de metadatos ---
    meta_frm = ttk.LabelFrame(root, text="Datos del Chart (musictable.slk)", padding=8)
    meta_frm.pack(fill="x", padx=10, pady=4)
    fields = [
        ("ID:", id_var, 7),
        ("Título:", title_var, 26),
        ("Artista:", singer_var, 18),
        ("Dif (1-10):", diff_var, 5),
        ("BPM:", bpm_var, 7),
        ("Delay (s):", delay_var, 8),
        ("Duración (s):", sec_var, 6),
        ("Archivo (.snb):", file_var, 16),
        ("SoundSN:", sn_var, 7),
    ]
    for col_i, (lbl, var, w) in enumerate(fields):
        f = ttk.Frame(meta_frm)
        f.pack(side="left", padx=(0, 10))
        ttk.Label(f, text=lbl).pack(side="left")
        e = ttk.Entry(f, textvariable=var, width=w)
        e.pack(side="left", padx=(4, 0))

    # --- 3. Linea de tiempo / Onda + Reproductor ---
    wave_frm = ttk.LabelFrame(root, text="Línea de tiempo, Onda de audio y Rejilla de Compases (clic para saltar)", padding=8)
    wave_frm.pack(fill="x", padx=10, pady=4)

    ctrl = ttk.Frame(wave_frm)
    ctrl.pack(fill="x", pady=(0, 6))
    pos_lbl = ttk.Label(ctrl, text="00:00.00 / 00:00.00", font=("Consolas", 10, "bold"))

    wave_canvas = tk.Canvas(wave_frm, height=135, bg="#0F172A", highlightthickness=1, highlightbackground="#334155")
    wave_hscroll = ttk.Scrollbar(wave_frm, orient="horizontal", command=wave_canvas.xview)
    wave_canvas.configure(xscrollcommand=wave_hscroll.set)
    wave_canvas.pack(fill="x")
    wave_hscroll.pack(fill="x", pady=(2, 0))

    # --- 4. Zona principal: Izquierda (Lista de bloques) + Derecha (Editor visual de beats) ---
    main_pane = ttk.PanedWindow(root, orient="horizontal")
    main_pane.pack(fill="both", expand=True, padx=10, pady=4)

    left_frm = ttk.LabelFrame(main_pane, text="Compases / Bloques del Chart", padding=8)
    main_pane.add(left_frm, weight=3)

    right_frm = ttk.LabelFrame(main_pane, text="Editor del Bloque Seleccionado", padding=10, width=360)
    main_pane.add(right_frm, weight=2)

    cols = ("idx", "time", "len", "kp", "m1", "beats", "m2", "dance", "cam")
    tree = ttk.Treeview(left_frm, columns=cols, show="headings", selectmode="browse")
    for cid, hdr_txt, w in (
        ("idx", "#", 38),
        ("time", "Tiempo", 95),
        ("len", "Beats", 50),
        ("kp", "KeyPat", 55),
        ("m1", "M1 ID", 55),
        ("beats", "1B-2B-3B-4B", 100),
        ("m2", "Dúo M2", 65),
        ("dance", "Baile", 55),
        ("cam", "Cámara", 60),
    ):
        tree.heading(cid, text=hdr_txt)
        tree.column(cid, width=w, anchor="center")
    tscroll = ttk.Scrollbar(left_frm, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=tscroll.set)
    tree.pack(side="left", fill="both", expand=True)
    tscroll.pack(side="left", fill="y")

    bar_btns = ttk.Frame(left_frm, padding=(8, 0, 0, 0))
    bar_btns.pack(side="left", fill="y")

    # Panel derecho: 4 tiempos visuales clickables
    sel_title_lbl = ttk.Label(right_frm, text="Bloque #1", font=("Segoe UI", 10, "bold"))
    sel_title_lbl.pack(anchor="w", pady=(0, 6))

    beats_row = ttk.Frame(right_frm)
    beats_row.pack(fill="x", pady=4)
    beat_vars = [tk.IntVar(value=1) for _ in range(4)]
    beat_buttons = []

    mid_preview_lbl = ttk.Label(right_frm, text="MissionID1: 157  (1-1-1-1)", font=("Consolas", 10, "bold"), foreground="#1D4ED8")
    mid_preview_lbl.pack(anchor="w", pady=(4, 8))

    # Presets rapidos
    presets_frm = ttk.LabelFrame(right_frm, text="Patrones rápidos (clic)", padding=6)
    presets_frm.pack(fill="x", pady=(0, 8))

    # Propiedades del bloque (Length, KeyPat, M2, Baile, Camara)
    prop_frm = ttk.Frame(right_frm)
    prop_frm.pack(fill="x", pady=4)
    len_var = tk.StringVar(value="16")
    kp_var = tk.StringVar(value=KEYPATTERN_LABELS[4])
    m2_var = tk.StringVar(value="0")
    dance_var = tk.StringVar(value="501")
    cam_var = tk.StringVar(value="0")

    ttk.Label(prop_frm, text="Duración (beats):").grid(row=0, column=0, sticky="w", pady=2)
    ttk.Combobox(prop_frm, textvariable=len_var, values=["8", "12", "16", "20", "24", "32", "48", "64"], width=10).grid(row=0, column=1, sticky="w", padx=6)
    ttk.Label(prop_frm, text="KeyPattern:").grid(row=1, column=0, sticky="w", pady=2)
    ttk.Combobox(prop_frm, textvariable=kp_var, state="readonly", values=[KEYPATTERN_LABELS[i] for i in (1, 2, 3, 4)], width=24).grid(row=1, column=1, sticky="w", padx=6)
    ttk.Label(prop_frm, text="MissionID2 (0=sin dúo):").grid(row=2, column=0, sticky="w", pady=2)
    ttk.Entry(prop_frm, textvariable=m2_var, width=12).grid(row=2, column=1, sticky="w", padx=6)
    ttk.Label(prop_frm, text="Baile (501/511):").grid(row=3, column=0, sticky="w", pady=2)
    ttk.Combobox(prop_frm, textvariable=dance_var, values=["501", "511"], width=10).grid(row=3, column=1, sticky="w", padx=6)
    ttk.Label(prop_frm, text="Cámara (0/111/201/241):").grid(row=4, column=0, sticky="w", pady=2)
    ttk.Combobox(prop_frm, textvariable=cam_var, values=["0", "111", "201", "241"], width=10).grid(row=4, column=1, sticky="w", padx=6)

    # Pie de estado
    ttk.Label(root, textvariable=status_var, padding=(10, 4, 10, 8), font=("Segoe UI", 9, "bold")).pack(anchor="w")

    # ---------------- Logica interactiva ----------------
    def safe_float(val: str, fallback: float) -> float:
        try:
            return float(val)
        except ValueError:
            return fallback

    def redraw_waveform(*_):
        wave_canvas.delete("all")
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        dur = max(state["duration"], safe_float(sec_var.get(), 10.0), 10.0)
        pps = zoom_var.get()
        total_w = max(800, int(dur * pps) + 60)
        h = 135
        mid_y = h // 2
        wave_canvas.configure(scrollregion=(0, 0, total_w, h))

        # Onda PCM
        peaks = state["peaks"]
        dt = state["peak_dt"]
        if peaks:
            step_x = max(1, len(peaks) // max(1, int(dur * pps)))
            for i in range(0, len(peaks), step_x):
                t = i * dt
                x = t * pps
                amp = peaks[i] * (mid_y - 18)
                wave_canvas.create_line(x, mid_y - amp, x, mid_y + amp, fill="#38BDF8")

        # Rejilla de compases
        try:
            times = compute_bar_times(state["bars"], bpm, delay)
        except ValueError:
            times = []
        for idx, (t0, t1) in enumerate(times):
            x0, x1 = t0 * pps, t1 * pps
            is_sel = idx == state["selected_bar"]
            if is_sel:
                wave_canvas.create_rectangle(x0, 2, x1, h - 2, fill="#1D4ED8", stipple="gray25", outline="#FACC15", width=2)
            wave_canvas.create_line(x0, 0, x0, h, fill="#FACC15" if is_sel else "#64748B", width=2 if is_sel else 1)
            b = state["bars"][idx]
            bts = beats_from_mission_id(b["m1"])
            wave_canvas.create_text(x0 + 4, 10, anchor="nw", text=f"#{idx+1} {''.join(NOTE_GLYPHS[v] for v in bts)}", fill="#F8FAFC", font=("Consolas", 8, "bold"))

        # Cabezal de reproduccion
        px = player.position_sec() * pps
        wave_canvas.create_line(px, 0, px, h, fill="#EF4444", width=2, tags="playhead")

    def refresh_tree(keep_selection: bool = True):
        sel_idx = state["selected_bar"]
        tree.delete(*tree.get_children())
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        times = compute_bar_times(state["bars"], bpm, delay)
        for idx, b in enumerate(state["bars"]):
            t0, t1 = times[idx]
            bts = beats_from_mission_id(b["m1"])
            b_str = "-".join(str(x) for x in bts)
            tree.insert("", "end", iid=str(idx), values=(
                idx + 1,
                f"{t0:5.1f}s - {t1:5.1f}s",
                b["length"],
                b["key_pattern"],
                b["m1"],
                b_str,
                b["m2"] or "-",
                b["dance"],
                b["dcam"],
            ))
        if keep_selection and 0 <= sel_idx < len(state["bars"]):
            tree.selection_set(str(sel_idx))
            tree.see(str(sel_idx))
        redraw_waveform()

    def load_selected_bar_to_editor():
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        b = state["bars"][idx]
        sel_title_lbl.configure(text=f"Bloque #{idx + 1} (de {len(state['bars'])})")
        bts = beats_from_mission_id(b["m1"])
        for i, val in enumerate(bts):
            beat_vars[i].set(val)
            beat_buttons[i].configure(text=f"Tiempo {i+1}\n[{val}] notas")
        mid_preview_lbl.configure(text=f"MissionID1: {b['m1']}  ({'-'.join(str(x) for x in bts)})")
        len_var.set(str(b["length"]))
        kp_var.set(KEYPATTERN_LABELS.get(b["key_pattern"], KEYPATTERN_LABELS[4]))
        m2_var.set(str(b["m2"]))
        dance_var.set(str(b["dance"]))
        cam_var.set(str(b["dcam"]))

    def apply_editor_to_selected(*_):
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        b = state["bars"][idx]
        bts = tuple(v.get() for v in beat_vars)
        b["m1"] = mission_id_from_beats(*bts)
        try:
            b["length"] = max(4, int(len_var.get()))
        except ValueError:
            pass
        try:
            b["key_pattern"] = int(kp_var.get().split(" ")[0])
        except Exception:
            pass
        try:
            b["m2"] = max(0, min(MISSION_MAX_ID, int(m2_var.get() or "0")))
        except ValueError:
            pass
        try:
            b["dance"] = int(dance_var.get())
            b["dance_ok"] = 611 if b["dance"] == 511 else 601
        except ValueError:
            pass
        try:
            b["dcam"] = int(cam_var.get())
        except ValueError:
            pass
        for i, v in enumerate(bts):
            beat_buttons[i].configure(text=f"Tiempo {i+1}\n[{v}] notas")
        mid_preview_lbl.configure(text=f"MissionID1: {b['m1']}  ({'-'.join(str(x) for x in bts)})")
        refresh_tree()

    def on_beat_click(i: int):
        beat_vars[i].set((beat_vars[i].get() + 1) % 5)
        apply_editor_to_selected()

    for i in range(4):
        btn = tk.Button(
            beats_row,
            text=f"Tiempo {i+1}\n[1] notas",
            width=11,
            height=3,
            bg="#EFF6FF",
            fg="#1E3A8A",
            font=("Segoe UI", 9, "bold"),
            relief="groove",
            command=lambda i=i: on_beat_click(i),
        )
        btn.pack(side="left", expand=True, fill="x", padx=3)
        beat_buttons.append(btn)

    def apply_preset(bts: tuple[int, int, int, int]):
        for i, val in enumerate(bts):
            beat_vars[i].set(val)
        apply_editor_to_selected()

    for p_idx, (plabel, pbts) in enumerate([
        ("Silencio 0-0-0-0", (0, 0, 0, 0)),
        ("Suave 1-0-1-0", (1, 0, 1, 0)),
        ("Básico 1-1-1-1", (1, 1, 1, 1)),
        ("Medio 1-2-1-2", (1, 2, 1, 2)),
        ("Rápido 2-2-2-2", (2, 2, 2, 2)),
        ("Intenso 3-3-2-4", (3, 3, 2, 4)),
        ("Clímax 4-4-4-4", (4, 4, 4, 4)),
    ]):
        ttk.Button(presets_frm, text=plabel, command=lambda b=pbts: apply_preset(b)).grid(row=p_idx // 2, column=p_idx % 2, sticky="ew", padx=2, pady=2)
    presets_frm.columnconfigure(0, weight=1)
    presets_frm.columnconfigure(1, weight=1)

    ttk.Button(right_frm, text="Aplicar cambios de propiedades", command=apply_editor_to_selected).pack(fill="x", pady=(6, 0))

    def on_tree_select(_e=None):
        sel = tree.selection()
        if not sel:
            return
        state["selected_bar"] = int(sel[0])
        load_selected_bar_to_editor()
        redraw_waveform()

    tree.bind("<<TreeviewSelect>>", on_tree_select)

    # Botones de bloque (agregar / duplicar / subir / bajar / borrar / autogenerar)
    def add_bar(copy_current: bool = False):
        idx = state["selected_bar"]
        if copy_current and 0 <= idx < len(state["bars"]):
            nb = dict(state["bars"][idx])
            nb["mcam"] = 0
        else:
            nb = default_bar(bar_index=len(state["bars"]))
        ins = min(len(state["bars"]), idx + 1)
        state["bars"].insert(ins, nb)
        state["selected_bar"] = ins
        refresh_tree()
        load_selected_bar_to_editor()

    def del_bar():
        if len(state["bars"]) <= 1:
            messagebox.showwarning("Mínimo 1 bloque", "El chart debe tener al menos 1 bloque.")
            return
        idx = state["selected_bar"]
        state["bars"].pop(idx)
        state["selected_bar"] = max(0, min(idx, len(state["bars"]) - 1))
        refresh_tree()
        load_selected_bar_to_editor()

    def run_autogen():
        try:
            bpm = float(bpm_var.get())
            delay = float(delay_var.get())
            diff = int(diff_var.get())
            dur = max(state["duration"], float(sec_var.get() or "60"))
        except ValueError:
            messagebox.showerror("Valores inválidos", "Revisa BPM, Delay, Dificultad y Duración.")
            return
        state["bars"] = auto_generate_chart(dur, bpm, delay, diff, state["peaks"], state["peak_dt"])
        state["selected_bar"] = 0
        refresh_tree()
        load_selected_bar_to_editor()
        status_var.set(f"Chart auto-generado: {len(state['bars'])} bloques (Dificultad {diff}).")

    ttk.Button(bar_btns, text="+ Nuevo bloque", command=lambda: add_bar(False)).pack(fill="x", pady=2)
    ttk.Button(bar_btns, text="Duplicar bloque", command=lambda: add_bar(True)).pack(fill="x", pady=2)
    ttk.Button(bar_btns, text="Eliminar bloque", command=del_bar).pack(fill="x", pady=2)
    ttk.Separator(bar_btns, orient="horizontal").pack(fill="x", pady=8)
    ttk.Button(bar_btns, text="⚡ Auto-generar chart", style="Accent.TButton", command=run_autogen).pack(fill="x", pady=4)

    # Reproductor y Tap BPM
    def on_wave_click(event):
        if state["duration"] <= 0:
            return
        cx = wave_canvas.canvasx(event.x)
        sec = max(0.0, min(state["duration"], cx / zoom_var.get()))
        player.seek(sec)
        redraw_waveform()

    wave_canvas.bind("<Button-1>", on_wave_click)

    def toggle_play():
        if state["wav_path"] is None:
            messagebox.showinfo("Sin audio", "Primero carga un archivo de audio o una canción del juego.")
            return
        if player.playing:
            player.pause()
        else:
            player.play()

    def stop_audio():
        player.stop()
        redraw_waveform()

    def tap_bpm():
        now = time.perf_counter()
        taps = state["tap_times"]
        if taps and (now - taps[-1]) > 2.5:
            taps.clear()
        taps.append(now)
        if len(taps) >= 2:
            diffs = [taps[i] - taps[i - 1] for i in range(1, len(taps[-8:]))] if len(taps) <= 8 else [taps[i] - taps[i - 1] for i in range(len(taps) - 7, len(taps))]
            avg = sum(diffs) / len(diffs)
            if avg > 0:
                bpm_var.set(f"{60.0 / avg:.1f}")
                refresh_tree()

    def set_delay_from_playhead():
        sec = player.position_sec()
        delay_var.set(f"{sec:.3f}")
        refresh_tree()

    ttk.Button(ctrl, text="▶ Play / Pausa", command=toggle_play).pack(side="left", padx=(0, 4))
    ttk.Button(ctrl, text="■ Stop", command=stop_audio).pack(side="left", padx=(0, 8))
    ttk.Button(ctrl, text="♪ Tap BPM", command=tap_bpm).pack(side="left", padx=(0, 4))
    ttk.Button(ctrl, text="⏱ Delay = posición actual", command=set_delay_from_playhead).pack(side="left", padx=(0, 12))
    ttk.Label(ctrl, text="Zoom:").pack(side="left")
    ttk.Button(ctrl, text="-", width=3, command=lambda: (zoom_var.set(max(8.0, zoom_var.get() / 1.3)), redraw_waveform())).pack(side="left", padx=2)
    ttk.Button(ctrl, text="+", width=3, command=lambda: (zoom_var.set(min(140.0, zoom_var.get() * 1.3)), redraw_waveform())).pack(side="left", padx=2)
    pos_lbl.pack(side="right")

    def tick_playhead():
        if state["wav_path"] is not None:
            pos = player.position_sec()
            dur = state["duration"]
            pm, ps = divmod(pos, 60)
            dm, ds = divmod(dur, 60)
            pos_lbl.configure(text=f"{int(pm):02d}:{ps:05.2f} / {int(dm):02d}:{ds:05.2f}")
            wave_canvas.delete("playhead")
            px = pos * zoom_var.get()
            wave_canvas.create_line(px, 0, px, 135, fill="#EF4444", width=2, tags="playhead")
        root.after(60, tick_playhead)

    root.after(100, tick_playhead)

    # Carga de audio y canciones existentes
    def load_new_audio():
        ff_text = ff_var.get().strip()
        if not ff_text or not Path(ff_text).is_file():
            messagebox.showerror("Falta FFmpeg", "Indica la ruta de ffmpeg.exe para convertir y analizar el audio.")
            return
        chosen = filedialog.askopenfilename(
            title="Selecciona el audio de tu canción",
            filetypes=[("Audio compatible", "*.mp3 *.ogg *.wav *.flac *.m4a *.aac"), ("Todos", "*.*")],
        )
        if not chosen:
            return
        src = Path(chosen)
        ff = Path(ff_text)
        status_var.set(f"Procesando audio {src.name}…")

        def worker():
            try:
                out_ogg = workdir / "current.ogg"
                out_wav = workdir / "current.wav"
                convert_audio_to_ogg_and_wav(src, ff, out_ogg, out_wav)
                pcm_info = analyze_audio_pcm(out_ogg, ff)
                next_id = None
                srv_text = srv_var.get().strip()
                if srv_text:
                    try:
                        _, existing, _ = load_overlay_song_records(Path(srv_text))
                        nums = [int(r[1]) for r in existing if r.get(1, "").isdecimal()]
                        if nums:
                            next_id = max(nums) + 1
                    except Exception:
                        pass
                res = (out_ogg.read_bytes(), out_wav, pcm_info, next_id)
            except Exception as err:
                msg = str(err)
                root.after(0, lambda m=msg: (status_var.set(f"Error: {m}"), messagebox.showerror("Error con audio", m)))
                return

            def finish():
                ogg_b, wav_p, info, next_id = res
                player.load(wav_p)
                state["ogg_bytes"] = ogg_b
                state["wav_path"] = wav_p
                state["peaks"] = info["peaks"]
                state["peak_dt"] = info["peak_dt"]
                state["duration"] = info["duration"]
                sec_var.set(str(int(round(info["duration"]))))
                safe_stem = "".join(c if c.isalnum() or c == "_" else "_" for c in src.stem.lower()).strip("_") or "custom_song"
                file_var.set(f"custom_{safe_stem[:20]}")
                title_var.set(src.stem)
                if next_id is not None:
                    id_var.set(str(next_id))
                    sn_var.set(str(next_id))
                refresh_tree()
                status_var.set(f"Audio cargado ({info['duration']:.1f}s). Ajusta BPM/Delay o pulsa Auto-generar chart.")

            root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def open_existing_song():
        srv_text = srv_var.get().strip()
        ff_text = ff_var.get().strip()
        if not srv_text:
            messagebox.showwarning("Falta servidor", "Indica la carpeta de LoveRitmo-Server.")
            return
        try:
            hdr, recs, ctx = load_overlay_song_records(Path(srv_text))
        except Exception as err:
            messagebox.showerror("Error", str(err))
            return

        dlg = tk.Toplevel(root)
        dlg.title("Abrir canción existente del juego")
        dlg.geometry("680x440")
        q_var = tk.StringVar()
        ttk.Entry(dlg, textvariable=q_var).pack(fill="x", padx=8, pady=6)
        lb_tree = ttk.Treeview(dlg, columns=("id", "title", "singer", "diff", "bpm", "file"), show="headings")
        for cid, txt, w in (("id", "ID", 60), ("title", "Título", 240), ("singer", "Artista", 140), ("diff", "Dif", 45), ("bpm", "BPM", 60), ("file", "Archivo", 100)):
            lb_tree.heading(cid, text=txt)
            lb_tree.column(cid, width=w, anchor="w" if cid in ("title", "singer") else "center")
        lb_tree.pack(fill="both", expand=True, padx=8)

        rec_by_id = {}
        for r in recs:
            d = {hdr.get(c, str(c)): r.get(c, "") for c in hdr}
            if d.get("ID", "").isdecimal():
                rec_by_id[int(d["ID"])] = d

        def fill(*_):
            lb_tree.delete(*lb_tree.get_children())
            q = q_var.get().strip().casefold()
            for sid, d in sorted(rec_by_id.items()):
                vals = (sid, d.get("Title", ""), d.get("Singer", ""), d.get("Difficulty", ""), d.get("BPM", ""), d.get("Filename", ""))
                if not q or any(q in str(v).casefold() for v in vals):
                    lb_tree.insert("", "end", iid=str(sid), values=vals)

        q_var.trace_add("write", fill)
        fill()

        def pick_song(_e=None):
            sel = lb_tree.selection()
            if not sel:
                return
            sid = int(sel[0])
            d = rec_by_id[sid]
            dlg.destroy()

            id_var.set(d.get("ID", str(sid)))
            title_var.set(d.get("Title", ""))
            singer_var.set(d.get("Singer", ""))
            diff_var.set(d.get("Difficulty", "4"))
            bpm_var.set(d.get("BPM", "120"))
            delay_var.set(d.get("StartDelayTime", "0"))
            sec_var.set(d.get("Second", "120"))
            file_var.set(d.get("Filename", ""))
            sn_var.set(d.get("SoundSourceSN", str(sid)))
            state["bars"] = parse_bars_from_record(d)
            state["selected_bar"] = 0

            # Cargar tambien el audio real si FFmpeg esta disponible
            if ff_text and Path(ff_text).is_file():
                try:
                    ogg_b = extract_ogg_from_overlay_song(ctx, sid)
                    out_ogg = workdir / "current.ogg"
                    out_wav = workdir / "current.wav"
                    out_ogg.write_bytes(ogg_b)
                    convert_audio_to_ogg_and_wav(out_ogg, Path(ff_text), workdir / "conv.ogg", out_wav)
                    info = analyze_audio_pcm(ogg_b, Path(ff_text))
                    player.load(out_wav)
                    state["ogg_bytes"] = ogg_b
                    state["wav_path"] = out_wav
                    state["peaks"] = info["peaks"]
                    state["peak_dt"] = info["peak_dt"]
                    state["duration"] = info["duration"]
                except Exception:
                    state["peaks"] = []
            refresh_tree()
            load_selected_bar_to_editor()
            status_var.set(f"Editando ID {sid}: {d.get('Title', '')} ({len(state['bars'])} bloques).")

        lb_tree.bind("<Double-1>", pick_song)
        ttk.Button(dlg, text="Abrir seleccionada", style="Accent.TButton", command=pick_song).pack(pady=6)

    def current_meta() -> dict:
        return {
            "id": int(id_var.get()),
            "title": title_var.get().strip() or "Sin título",
            "singer": singer_var.get().strip() or "Artista",
            "difficulty": int(diff_var.get()),
            "bpm": float(bpm_var.get()),
            "start_delay": float(delay_var.get()),
            "second": float(sec_var.get()),
            "filename": file_var.get().strip(),
            "sound_source_sn": int(sn_var.get()),
        }

    def save_project_json():
        dest = filedialog.asksaveasfilename(title="Guardar proyecto de chart", defaultextension=".json", filetypes=[("Proyecto JSON", "*.json")])
        if not dest:
            return
        payload = {"meta": current_meta(), "bars": state["bars"]}
        Path(dest).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        status_var.set(f"Proyecto guardado en {dest}.")

    def load_project_json():
        src = filedialog.askopenfilename(title="Abrir proyecto de chart", filetypes=[("Proyecto JSON", "*.json")])
        if not src:
            return
        doc = json.loads(Path(src).read_text(encoding="utf-8"))
        m = doc["meta"]
        id_var.set(str(m["id"]))
        title_var.set(m["title"])
        singer_var.set(m["singer"])
        diff_var.set(str(m["difficulty"]))
        bpm_var.set(str(m["bpm"]))
        delay_var.set(str(m["start_delay"]))
        sec_var.set(str(m["second"]))
        file_var.set(m["filename"])
        sn_var.set(str(m["sound_source_sn"]))
        state["bars"] = doc["bars"]
        state["selected_bar"] = 0
        refresh_tree()
        load_selected_bar_to_editor()
        status_var.set(f"Proyecto cargado: {m['title']} ({len(state['bars'])} bloques).")

    def install_to_game():
        srv_text = srv_var.get().strip()
        if not srv_text:
            messagebox.showwarning("Falta carpeta", "Indica la carpeta LoveRitmo-Server.")
            return
        try:
            meta = current_meta()
            res = save_chart_to_overlay(Path(srv_text), meta, state["bars"], state["ogg_bytes"], log=lambda msg: status_var.set(msg))
            messagebox.showinfo("Guardado", f"Chart '{meta['title']}' (ID {meta['id']}) guardado correctamente ({res['mode']}).")
        except Exception as err:
            messagebox.showerror("Error al guardar", str(err))

    def export_zip():
        srv_text = srv_var.get().strip()
        if not srv_text or state["ogg_bytes"] is None:
            messagebox.showwarning("Faltan datos", "Necesitas la carpeta LoveRitmo-Server y el audio cargado.")
            return
        dest = filedialog.asksaveasfilename(
            title="Exportar paquete de canción + chart (.zip)",
            defaultextension=".zip",
            initialfile=f"{file_var.get().strip() or 'chart'}.zip",
            filetypes=[("Paquete ZIP", "*.zip")],
        )
        if not dest:
            return
        try:
            res = export_chart_zip(Path(dest), Path(srv_text), current_meta(), state["bars"], state["ogg_bytes"])
            mb = res["bytes"] / (1024 * 1024)
            messagebox.showinfo("Paquete exportado", f"Paquete creado ({mb:.2f} MB):\n{res['package']}")
        except Exception as err:
            messagebox.showerror("Error al exportar", str(err))

    ttk.Button(btn_row, text="Cargar audio nuevo (.mp3/.ogg/.wav)…", command=load_new_audio).pack(side="left", padx=(0, 6))
    ttk.Button(btn_row, text="Abrir canción del juego…", command=open_existing_song).pack(side="left", padx=(0, 6))
    ttk.Button(btn_row, text="Abrir proyecto .json…", command=load_project_json).pack(side="left", padx=(0, 6))
    ttk.Button(btn_row, text="Guardar proyecto .json…", command=save_project_json).pack(side="left", padx=(0, 14))
    ttk.Button(btn_row, text="Guardar en el juego", style="Accent.TButton", command=install_to_game).pack(side="right", padx=(6, 0))
    ttk.Button(btn_row, text="Exportar paquete .zip…", command=export_zip).pack(side="right")

    refresh_tree()
    load_selected_bar_to_editor()
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Creador visual de charts para LoveRitmo / Love Bit")
    parser.add_argument("--server", type=Path)
    args = parser.parse_args()
    return launch_gui(args.server)


if __name__ == "__main__":
    raise SystemExit(main())
