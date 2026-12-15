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
import hashlib
import io
import json
import os
import random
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

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

AUDIO_EXTS = ("*.mp3", "*.ogg", "*.wav", "*.flac", "*.m4a", "*.aac", "*.wma")
MISSION_MAX_ID = 625  # 5^4 combinaciones de (0..4)^4 en PARAM/missiontable.slk.spak
NOTE_GLYPHS = {0: "·", 1: "1", 2: "2", 3: "3", 4: "4"}
ARROW_NAMES = {
    1: "left",
    2: "up",
    3: "right",
    4: "down",
    5: "leftup",
    6: "rightup",
    7: "leftdown",
    8: "rightdown",
}
ARROW_UNICODE = {
    1: "←",
    2: "↑",
    3: "→",
    4: "↓",
    5: "↖",
    6: "↗",
    7: "↙",
    8: "↘",
}
KEYPATTERN_LABELS = {
    1: "1 - Suave (1 tecla)",
    2: "2 - Dobles / alterno",
    3: "3 - Medio / variado",
    4: "4 - Completo / intenso",
}
DANCE_CAMERA_CYCLE = [0, 111, 0, 111, 0, 201]

_DEFAULT_PATTERNS = {
    "4key": {
        pid: {
            1: [[1], [2], [3], [4]],
            2: [[1, 3], [2, 4], [1, 2], [3, 4], [1, 1], [4, 4]],
            3: [[1, 2, 3], [2, 3, 4], [1, 4, 2], [4, 3, 1]],
            4: [[1, 2, 3, 4], [4, 3, 2, 1], [1, 3, 2, 4], [2, 4, 1, 3]],
        }
        for pid in (1, 2, 3, 4)
    },
    "8key": {
        pid: {
            1: [[1], [2], [3], [4], [5], [6], [7], [8]],
            2: [[1, 3], [5, 8], [6, 7], [2, 4]],
            3: [[1, 5, 3], [2, 6, 4], [7, 8, 1]],
            4: [[1, 5, 2, 6], [3, 8, 4, 7], [5, 6, 7, 8]],
        }
        for pid in (1, 2, 3, 4)
    },
}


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
                    # En SYLK un ';' dentro del texto se escribe ';;' (format_musictable_row lo escapa asi).
                    val = val[1:-1].replace('""', '"').replace(";;", ";")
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

    # Ventanas de 25 ms (~40 puntos/s) para capturar mejor ataques rapidos y BPM altos
    step = max(1, sample_rate // 40)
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


def load_key_patterns(media_root: Path | None = None, executable: Path | None = None) -> dict:
    """Carga secuencias reales de KeyPatternTable (4Key y 8Key) si el cliente esta disponible."""
    result = {mode: {pid: {k: list(v) for k, v in d.items()} for pid, d in m.items()} for mode, m in _DEFAULT_PATTERNS.items()}
    if media_root is None or executable is None or not Path(executable).is_file():
        return result
    for mode, rel in (("4key", "PARAM/KeyPattern/keypatterntable_4key.slk.spak"), ("8key", "PARAM/KeyPattern/keypatterntable_8key.slk.spak")):
        spak = Path(media_root) / rel
        if not spak.is_file():
            continue
        try:
            _, txt, _ = mp.decode_spak_table(spak, Path(executable))
            rows = sylk_rows_aware(txt)
            if len(rows) < 2:
                continue
            hdr = rows[0]
            col_of = {label: col for col, label in hdr.items()}
            id_col = col_of.get("ID", 1)
            key_col = col_of.get("Key", 2)
            note_cols = [col_of[k] for k in ("1st Key", "2nd Key", "3rd Key", "4th Key") if k in col_of]
            parsed: dict[int, dict[int, list[list[int]]]] = {1: {}, 2: {}, 3: {}, 4: {}}
            for r in rows[1:]:
                pid_s, k_s = str(r.get(id_col, "")).strip(), str(r.get(key_col, "")).strip()
                if not pid_s.isdecimal() or not k_s.isdecimal():
                    continue
                pid, n_keys = int(pid_s), int(k_s)
                if pid not in parsed or not (1 <= n_keys <= 4):
                    continue
                seq = [int(r[c]) for c in note_cols[:n_keys] if str(r.get(c, "")).strip().isdecimal()]
                if len(seq) == n_keys:
                    parsed[pid].setdefault(n_keys, []).append(seq)
            for pid in (1, 2, 3, 4):
                for n_keys, seqs in parsed[pid].items():
                    if seqs:
                        result[mode][pid][n_keys] = seqs
        except Exception:
            continue
    return result


def sample_bar_arrows(
    bar: dict,
    mode: str = "4key",
    patterns: dict | None = None,
    seed: int | None = None,
) -> list[list[int]]:
    """Genera 4 listas de flechas (1..4 o 1..8) usando las teclas grabadas si coinciden o KeyPatternTable."""
    beats = beats_from_mission_id(int(bar.get("m1", 1)))
    custom = bar.get("arrows")
    if isinstance(custom, list) and len(custom) == 4 and all(len(custom[i]) == beats[i] for i in range(4)):
        max_code = 8 if mode == "8key" else 4
        if all(1 <= int(c) <= max_code for slot in custom for c in slot):
            return [[int(c) for c in slot] for slot in custom]

    pat_map = (patterns or _DEFAULT_PATTERNS).get(mode, _DEFAULT_PATTERNS["4key"])
    pid = max(1, min(4, int(bar.get("key_pattern", 4))))
    pool = pat_map.get(pid, pat_map[4])
    rng = random.Random(seed)
    slots: list[list[int]] = []
    for count in beats:
        if count <= 0:
            slots.append([])
        else:
            cands = pool.get(count) or _DEFAULT_PATTERNS["4key"][4][count]
            slots.append(list(rng.choice(cands)))
    return slots


def record_arrow_in_bar(bar: dict, slot: int, arrow_code: int, *, mode: str = "4key") -> tuple[int, int, int, int]:
    """Agrega una flecha real pulsada (`1..4` o `1..8`) en `slot` (0..3) y actualiza `m1` y `key_pattern`."""
    slot = max(0, min(3, int(slot)))
    max_code = 8 if mode == "8key" else 4
    code = max(1, min(max_code, int(arrow_code)))
    bts = list(beats_from_mission_id(int(bar.get("m1", 1))))
    existing = bar.get("arrows")
    if not (isinstance(existing, list) and len(existing) == 4 and all(len(existing[i]) == bts[i] for i in range(4))):
        existing = sample_bar_arrows(bar, mode=mode, seed=1)
    arrows = [list(s) for s in existing]
    if len(arrows[slot]) < 4:
        arrows[slot].append(code)
    new_bts = tuple(len(s) for s in arrows)
    bar["arrows"] = arrows
    bar["m1"] = mission_id_from_beats(*new_bts)
    peak_n = max(new_bts)
    if peak_n >= 3:
        bar["key_pattern"] = max(int(bar.get("key_pattern", 3)), 3 if peak_n == 3 else 4)
    elif peak_n >= 2:
        bar["key_pattern"] = max(int(bar.get("key_pattern", 2)), 2)
    return new_bts


def estimate_bpm_from_peaks(peaks: list[float], peak_dt: float = 0.05) -> float:
    """Estima un BPM sugerido por autocorrelacion de energia sobre la envolvente de picos."""
    if not peaks or len(peaks) < 80 or peak_dt <= 0:
        return 120.0
    # Usar delta positiva (ataques) para detectar pulso incluso en temas comprimidos
    onset = [max(0.0, peaks[i] - peaks[i - 1]) for i in range(1, len(peaks))]
    max_samples = min(len(onset), int(60.0 / peak_dt))
    onset = onset[:max_samples]
    min_lag = max(2, int(round((60.0 / 195.0) / peak_dt)))
    max_lag = int(round((60.0 / 70.0) / peak_dt))
    scores: dict[int, float] = {}
    for lag in range(min_lag, max_lag + 1):
        n = len(onset) - 4 * lag
        if n <= 10:
            continue
        # Sumar lag 1x, 2x y 4x (compas) para evitar confusiones armonicas simples
        s = 0.0
        for i in range(n):
            v = onset[i]
            if v > 0.01:
                s += v * (onset[i + lag] + 0.75 * onset[i + 2 * lag] + 0.5 * onset[i + 4 * lag])
        scores[lag] = s
    if not scores:
        return 120.0
    best_lag = max(scores, key=lambda lg: scores[lg])
    s_l = scores.get(best_lag - 1, 0.0)
    s_c = scores[best_lag]
    s_r = scores.get(best_lag + 1, 0.0)
    denom = s_l - 2.0 * s_c + s_r
    shift = 0.5 * (s_l - s_r) / denom if denom < -1e-9 else 0.0
    refined_lag = max(1.0, best_lag + max(-0.5, min(0.5, shift)))
    return round(max(75.0, min(190.0, 60.0 / (refined_lag * peak_dt))), 1)


def note_slot_from_timestamp(pos_sec: float, bars: list[dict], bpm: float, start_delay: float) -> tuple[int, int] | None:
    """Mapea un instante de audio (s) a (indice_de_bloque, tiempo_0..3) para grabacion en vivo."""
    times = compute_bar_times(bars, bpm, start_delay)
    for idx, (t0, t1) in enumerate(times):
        if t0 <= pos_sec < t1:
            frac = (pos_sec - t0) / max(0.001, t1 - t0)
            slot = max(0, min(3, int(frac * 4.0)))
            return idx, slot
    return None


def split_bar(bar: dict) -> list[dict]:
    """Divide un bloque de N beats (>= 16) en dos mitades iguales."""
    length = int(bar.get("length", 16))
    half = max(4, length // 2)
    b1 = dict(bar)
    b2 = dict(bar)
    b1["length"] = half
    b2["length"] = max(4, length - half)
    b2["mcam"] = 0
    return [b1, b2]


def paste_pattern_to_bars(bars: list[dict], indices: list[int], template: dict) -> int:
    """Copia el patron de notas, KeyPattern y baile de `template` a los bloques indicados."""
    updated = 0
    for idx in indices:
        if 0 <= idx < len(bars):
            bars[idx]["m1"] = int(template["m1"])
            bars[idx]["m2"] = int(template.get("m2", 0))
            bars[idx]["key_pattern"] = int(template["key_pattern"])
            bars[idx]["dance"] = int(template.get("dance", 501))
            bars[idx]["dance_ok"] = int(template.get("dance_ok", 601))
            updated += 1
    return updated


def add_chart_section_at(
    bars: list[dict],
    target_sec: float,
    bpm: float,
    start_delay: float,
    bar_length: int = 16,
    beats: tuple[int, int, int, int] = (1, 1, 1, 1),
) -> tuple[int, float]:
    """Inserta o activa un bloque editable exactamente en `target_sec` y devuelve (indice, nuevo_delay)."""
    target_sec = max(0.0, float(target_sec))
    bpm = max(20.0, float(bpm))
    start_delay = max(0.0, float(start_delay))
    sec_per_beat = 60.0 / bpm
    bar_length = max(4, int(bar_length))

    if not bars:
        bars.append(default_bar(length=bar_length, m1_beats=beats, bar_index=0))
        return 0, target_sec

    times = compute_bar_times(bars, bpm, start_delay)
    first_start = times[0][0]
    if target_sec < first_start:
        gap_beats = int(round((first_start - target_sec) / sec_per_beat))
        if gap_beats >= 4:
            ins_len = min(bar_length, max(4, (gap_beats // 4) * 4))
            nb = default_bar(length=ins_len, m1_beats=beats, bar_index=0)
            bars.insert(0, nb)
            return 0, max(0.0, first_start - ins_len * sec_per_beat)
        if bars[0]["m1"] == 1:
            bars[0]["m1"] = mission_id_from_beats(*beats)
        return 0, target_sec

    for idx, (t0, t1) in enumerate(times):
        if t0 <= target_sec < t1:
            if bars[idx]["m1"] == 1:
                bars[idx]["m1"] = mission_id_from_beats(*beats)
                return idx, start_delay
            offset_beats = int(round((target_sec - t0) / sec_per_beat / 4.0)) * 4
            cur_len = int(bars[idx].get("length", 16))
            if offset_beats >= 4 and (cur_len - offset_beats) >= 4:
                first = dict(bars[idx])
                first["length"] = offset_beats
                second = default_bar(
                    length=cur_len - offset_beats,
                    key_pattern=int(bars[idx].get("key_pattern", 4)),
                    m1_beats=beats,
                    bar_index=idx + 1,
                )
                bars[idx : idx + 1] = [first, second]
                return idx + 1, start_delay
            return idx, start_delay

    # Despues del ultimo bloque: rellenar silencio con bloques 0-0-0-0 si hace falta y agregar el nuevo chart
    gap_beats = int(round((target_sec - times[-1][1]) / sec_per_beat / 4.0)) * 4
    while gap_beats >= 4:
        chunk = min(64, gap_beats)
        bars.append(default_bar(length=chunk, key_pattern=1, m1_beats=(0, 0, 0, 0), bar_index=len(bars)))
        gap_beats -= chunk
    bars.append(default_bar(length=bar_length, m1_beats=beats, bar_index=len(bars)))
    return len(bars) - 1, start_delay


def collapse_intro_rests(bars: list[dict], bpm: float, start_delay: float) -> tuple[list[dict], float]:
    """Convierte bloques iniciales 0-0-0-0 en StartDelayTime para que en el juego solo haya baile sin Espacio."""
    sec_per_beat = 60.0 / max(20.0, float(bpm))
    delay = max(0.0, float(start_delay))
    remaining = list(bars)
    while len(remaining) > 1 and int(remaining[0].get("m1", 1)) == 1:
        delay += int(remaining[0].get("length", 16)) * sec_per_beat
        remaining.pop(0)
    return remaining, round(delay, 3)


def detect_beat_delay(peaks: list[float], peak_dt: float, bpm: float) -> float:
    """Detecta StartDelayTime donde entra el pulso principal (omitir intro suave evita barra/Espacio en juego)."""
    if not peaks or peak_dt <= 0 or bpm <= 0:
        return 2.0
    beat_sec = 60.0 / bpm
    lag = max(2, int(round(beat_sec / peak_dt)))
    onset = [0.0] + [max(0.0, peaks[i] - peaks[i - 1]) for i in range(1, len(peaks))]
    limit = min(len(onset), int(60.0 / peak_dt))
    best_phase, best_score = 0, -1.0
    for phase in range(lag):
        s = sum(onset[i] for i in range(phase, limit, lag))
        if s > best_score:
            best_score = s
            best_phase = phase

    # Medir energia por ventana de ~1 compas (4 pulsos) frente al percentil 75 activo para no disparar con un sinte suave
    win_len = max(lag * 2, int(round((beat_sec * 4.0) / peak_dt)))
    energies = []
    for i in range(0, max(1, len(peaks) - win_len), max(1, lag)):
        seg = peaks[i : i + win_len]
        atk = onset[i : i + win_len]
        energies.append(0.55 * (sum(seg) / len(seg)) + 0.45 * (max(atk) if atk else 0.0))
    sorted_e = sorted(energies) if energies else [0.5]
    ref_e = sorted_e[int(len(sorted_e) * 0.75)] or max(sorted_e) or 1.0
    thresh = 0.36 * ref_e

    t = best_phase * peak_dt
    while t + beat_sec * 4 < len(peaks) * peak_dt:
        idx = int(t / peak_dt)
        seg = peaks[idx : min(len(peaks), idx + lag)]
        atk = onset[idx : min(len(onset), idx + lag)]
        cur_e = 0.55 * (sum(seg) / max(1, len(seg))) + 0.45 * (max(atk) if atk else 0.0)
        if cur_e >= thresh:
            break
        t += beat_sec
    return round(min(t, max(0.0, len(peaks) * peak_dt - beat_sec * 4)), 3)


def extract_game_chart_templates(server_root: Path | None = None, difficulty: int = 5) -> list[tuple[int, int, int, int]]:
    """Extrae frases reales de `musictable.slk` cercanas a `difficulty` (con respaldo integrado del juego)."""
    builtin = {
        "easy": [(1, 0, 1, 0), (1, 1, 1, 0), (1, 1, 1, 1), (0, 1, 1, 1), (1, 2, 1, 1)],
        "mid": [(2, 1, 2, 1), (1, 2, 1, 2), (2, 1, 0, 2), (2, 2, 1, 2), (0, 2, 1, 2), (2, 2, 2, 2)],
        "hard": [(3, 2, 0, 2), (3, 2, 2, 2), (0, 2, 3, 2), (3, 2, 0, 3), (2, 2, 3, 2), (3, 3, 2, 4)],
    }
    tier = "easy" if difficulty <= 3 else "mid" if difficulty <= 6 else "hard"
    found: list[tuple[int, int, int, int]] = []
    if server_root is not None:
        try:
            hdr, recs, _ = load_overlay_song_records(Path(server_root))
            diff_col = next((c for c, h in hdr.items() if h == "Difficulty"), 4)
            m1_col = next((c for c, h in hdr.items() if h == "MissionID1"), 16)
            counts: dict[tuple[int, int, int, int], int] = {}
            for r in recs:
                d_s = str(r.get(diff_col, "")).strip()
                if not d_s.isdecimal() or abs(int(d_s) - int(difficulty)) > 1:
                    continue
                for tok in str(r.get(m1_col, "")).split(","):
                    tok = tok.strip()
                    if tok.isdecimal():
                        mid = int(tok)
                        if 2 <= mid <= MISSION_MAX_ID:
                            bts = beats_from_mission_id(mid)
                            counts[bts] = counts.get(bts, 0) + 1
            if counts:
                found = [bts for bts, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:16]]
        except Exception:
            pass
    return found or builtin[tier]


def auto_generate_chart(
    duration: float,
    bpm: float,
    start_delay: float,
    difficulty: int,
    peaks: list[float] | None = None,
    peak_dt: float = 0.05,
    *,
    include_rests: bool = True,
    templates: list[tuple[int, int, int, int]] | None = None,
) -> list[dict]:
    """Genera bloques sincronizados al ritmo real (ataques por tiempo T1..T4 + frases reales del juego)."""
    if bpm <= 0:
        raise ValueError("El BPM debe ser mayor a 0.")
    difficulty = max(1, min(10, int(difficulty)))
    sec_per_beat = 60.0 / bpm
    bar_beats = 16
    bar_dur = bar_beats * sec_per_beat
    end_limit = max(start_delay + bar_dur, duration - 1.5)

    max_note = 1 if difficulty <= 2 else 2 if difficulty <= 5 else 3 if difficulty <= 8 else 4
    base_kp = 1 if difficulty <= 2 else 2 if difficulty <= 4 else 3 if difficulty <= 6 else 4

    # Extraer envolvente de ataques por tiempo (T1, T2, T3, T4) de cada compas
    onset = [0.0] + [max(0.0, peaks[i] - peaks[i - 1]) for i in range(1, len(peaks))] if peaks else []
    bar_metrics: list[tuple[float, list[float]]] = []
    t = start_delay
    while t + bar_dur <= end_limit + 0.01:
        if peaks and peak_dt > 0:
            i0 = max(0, int(t / peak_dt))
            i1 = min(len(peaks), max(i0 + 1, int((t + bar_dur) / peak_dt)))
            seg = peaks[i0:i1]
            bar_e = sum(seg) / len(seg) if seg else 0.4
            q_scores: list[float] = []
            q_dur = bar_dur / 4.0
            for q in range(4):
                qi0 = max(0, int((t + q * q_dur) / peak_dt))
                qi1 = min(len(peaks), max(qi0 + 1, int((t + (q + 1) * q_dur) / peak_dt)))
                atk = max(onset[qi0:qi1], default=0.0) if qi0 < len(onset) else 0.0
                rms = sum(peaks[qi0:qi1]) / max(1, qi1 - qi0)
                q_scores.append(0.6 * atk + 0.4 * rms)
            bar_metrics.append((bar_e, q_scores))
        else:
            bar_metrics.append((0.5, [0.5, 0.35, 0.5, 0.35]))
        t += bar_dur

    if not bar_metrics:
        bar_metrics = [(0.5, [0.5, 0.35, 0.5, 0.35])]

    sorted_e = sorted(m[0] for m in bar_metrics)
    ref_e = sorted_e[int(len(sorted_e) * 0.85)] or max(sorted_e) or 1.0
    all_q = sorted(v for _, qs in bar_metrics for v in qs)
    ref_q = all_q[int(len(all_q) * 0.85)] or 1.0

    # Frases tipicas estilo LoveRitmo (par A/B complementario como en Don't Touch / Tell Me / Savage)
    phrase_bank = templates or extract_game_chart_templates(None, difficulty)
    bars: list[dict] = []
    n_bars = len(bar_metrics)
    active_streak = 0

    for idx, (bar_e, q_scores) in enumerate(bar_metrics):
        is_last = idx == n_bars - 1
        rel = bar_e / ref_e
        q_norm = [v / ref_q for v in q_scores]
        bar_peak_q = max(q_norm) or 0.0

        # Descansos reales (0-0-0-0 sin flechas) cuando baja el pulso/ataque o tras rachas largas
        is_quiet = include_rests and (rel < 0.32 or bar_peak_q < 0.25)
        is_breather = include_rests and active_streak >= 8 and (rel < 0.62 or bar_peak_q < 0.42) and not is_last
        if is_quiet or is_breather:
            beats = (0, 0, 0, 0)
            kp = 1
            m2 = None
            active_streak = 0
        else:
            active_streak += 1
            if idx == 0 or (active_streak == 1 and rel < 0.45):
                # Entrada progresiva alineada al pulso de T1..T4
                beats_list = [1 if q_norm[s] >= 0.28 * bar_peak_q or s % 2 == 0 else 0 for s in range(4)]
                if not any(beats_list):
                    beats_list = [1, 0, 1, 0]
                beats = tuple(min(max_note, b) for b in beats_list)  # type: ignore[assignment]
                kp = 1 if difficulty <= 5 else 2
                m2 = None
            elif rel < 0.58:
                # Verso sincopado segun golpes reales en T1..T4 + patron A/B
                tmpl = phrase_bank[idx % len(phrase_bank)]
                beats_list = []
                for s in range(4):
                    if q_norm[s] < 0.24 * bar_peak_q and idx % 2 == 1:
                        beats_list.append(0)
                    else:
                        v = round(min(max_note, max(1, (tmpl[s] + (1 if q_norm[s] >= 0.72 else 0)) * (0.85 if difficulty <= 4 else 1.0))))
                        beats_list.append(max(0, min(max_note, v)))
                if not any(beats_list):
                    beats_list = [1, 0, 1, 0]
                beats = tuple(beats_list)  # type: ignore[assignment]
                kp = max(1, base_kp - (idx % 2))
                m2 = (1, 0, 1, 0) if (difficulty >= 3 and idx % 4 == 2) else None
            else:
                # Coro / drop: sigue picos de ataque en cada tiempo y alterna par/impar
                beats_list = []
                hi = max_note
                lo = max(1, max_note - 1)
                for s in range(4):
                    accent = (s % 2 == 0) if (idx % 2 == 0) else (s % 2 == 1)
                    if q_norm[s] >= 0.85:
                        val = hi
                    elif q_norm[s] >= 0.48:
                        val = hi if accent else lo
                    elif q_norm[s] < 0.20 * bar_peak_q:
                        val = 0
                    else:
                        val = lo
                    beats_list.append(max(0, min(max_note, val)))
                if sum(beats_list) == 0:
                    beats_list = [hi, lo, hi, lo]
                beats = tuple(beats_list)  # type: ignore[assignment]
                kp = 4 if difficulty >= 6 else max(2, base_kp)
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

    def position_sec(self, check_mode: bool = False) -> float:
        if self.winmm is None or self.loaded_path is None:
            return 0.0
        try:
            pos = self._mci(f"status {self.alias} position")
            if check_mode:
                mode = self._mci(f"status {self.alias} mode")
                if mode == "stopped":
                    self.playing = False
            return int(pos) / 1000.0
        except Exception:
            return 0.0


# ---------------------------------------------------------------------------
# Lectura, escritura y exportacion a juego / paquete ZIP
# ---------------------------------------------------------------------------

def musictable_signature(spak_path: Path) -> tuple:
    """Firma de la musictable: ruta, tamano, fecha y sha256 del contenido.

    Si cambia (el Gestor de Musicas la reescribio o se eligio otra carpeta de servidor), una copia
    descifrada en memoria ya no sirve para reconstruir la tabla."""
    path = Path(spak_path).resolve()
    st = path.stat()
    return (str(path), st.st_size, st.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())


def read_musictable_cache(server_root: Path) -> tuple[tuple, tuple, dict]:
    """Lee la musictable del overlay: (firma, (prefijo, texto, codificacion, cabecera, filas), ctx)."""
    ctx = mp.load_server_context(Path(server_root))
    mt_spak = ctx["overlay"] / "PARAM" / "musictable.slk.spak"
    # La firma se toma antes de leer: si el archivo cambia en medio, la firma queda vieja y se vuelve a leer.
    sig = musictable_signature(mt_spak)
    mt_pfx, mt_txt, mt_enc = mp.decode_spak_table(mt_spak, Path(ctx["target_exe"]))
    rows = sylk_rows_aware(mt_txt)
    return sig, (mt_pfx, mt_txt, mt_enc, rows[0], rows), ctx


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


def _table_files(ctx: dict) -> list[Path]:
    """Tablas, catalogo y canciones que puede reescribir un guardado (para la copia de seguridad)."""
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


def _backup_before_save(ctx: dict, extra: list[Path] = ()) -> Path | None:
    """Copia con fecha de todo lo que va a escribir un guardado, en backups/charts/<fecha>/."""
    return mp.backup_files(ctx["server_root"], [*_table_files(ctx), *extra], "charts", ctx["overlay"])


# Columnas que el creador no muestra: (clave en meta, valor para una cancion nueva).
OPTIONAL_META_COLUMNS = {
    "Genre": ("genre", "Dance"),
    "Popularity": ("popularity", 0),
    "Newsong": ("newsong", 1),
    "CutOff": ("cutoff", 50000),
}


def build_song_row_dict(
    header: dict[int, str],
    meta: dict,
    bars: list[dict],
    base_row: dict[int, str] | None = None,
) -> dict[int, str]:
    """Fila de musictable con los datos del chart.

    base_row: la fila original de una cancion que ya esta en el juego. Se parte de ella y solo se
    reemplazan el chart y los campos del panel; Genre, Popularity, Newsong, CutOff (y cualquier otra
    columna) se conservan salvo que meta los traiga."""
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
        "Second": str(int(round(float(meta["second"])))),
        "StartDelayTime": f"{float(meta['start_delay']):.3f}".rstrip("0").rstrip(".") or "0",
        **cols_text,
    }
    row: dict[int, str] = dict(base_row) if base_row else {}
    for label, (key, default) in OPTIONAL_META_COLUMNS.items():
        col = col_by_name.get(label)
        if meta.get(key) not in (None, ""):
            raw = str(meta[key]).strip()
        elif col is not None and str(row.get(col, "")).strip():
            continue  # valor de la fila original
        else:
            raw = str(default)
        if label != "Genre" and not re.fullmatch(r"-?\d+(\.\d+)?", raw):
            raise ValueError(f"{label} debe ser numerico: {raw!r}")
        values[label] = raw
    for label, val in values.items():
        if label in col_by_name:
            row[col_by_name[label]] = val
    return row


def _prepare_audio_replacement(
    ctx: dict,
    rows: list[dict[int, str]],
    hdr: dict[int, str],
    row_dict: dict[int, str],
    sid: int,
    ogg_bytes: bytes,
) -> dict:
    """Prepara en memoria el cambio de audio de una cancion que ya esta en el juego, sin escribir nada.

    - No pisa un .snb que usa otra cancion (otro titulo o artista; las otras dificultades del mismo tema
      si lo comparten, igual que en music_porter): para esas hay que elegir otro nombre de archivo.
    - Si el archivo es nuevo, agrega su fila a soundhashtable; si ya estaba, actualiza su MD5.
    - Respeta el modo plano del catalogo (ctx["plana"]): el .snb es el Ogg completo, sin cifrar.
    - Actualiza en ctx["catalog"] la entrada de este ID y la de todo ID que use el mismo archivo.
    """
    overlay: Path = ctx["overlay"]
    target_exe: Path = ctx["target_exe"]
    col_by_name = {label: col for col, label in hdr.items()}
    fn_col = col_by_name.get("Filename", 6)
    title_col = col_by_name.get("Title", 2)
    singer_col = col_by_name.get("Singer", 3)

    base_fn = mp._safe_audio_name(str(row_dict.get(fn_col, "")))
    snb_name = f"{base_fn}.snb"
    snb_key = snb_name.casefold()
    bkg = (overlay / "Sound" / "BKG").resolve()
    snb_path = (bkg / snb_name).resolve()
    if snb_path.parent != bkg:
        raise ValueError(f"Ruta de audio fuera de Sound/BKG: {snb_name}")

    def owner_of(r: dict[int, str]) -> tuple[str, str]:
        return (str(r.get(title_col, "")).strip().casefold(), str(r.get(singer_col, "")).strip().casefold())

    me = owner_of(row_dict)
    others = sorted({
        f"{r.get(title_col, '')} (ID {r.get(1, '')})"
        for r in rows[1:]
        if str(r.get(fn_col, "")).strip().casefold() == base_fn.casefold()
        and not (r.get(1, "").isdecimal() and int(r[1]) == sid)
        and owner_of(r) != me
    })
    if others:
        raise ValueError(
            f"El audio {snb_name} tambien lo usan otras canciones ({', '.join(others[:5])}). "
            "Cambia 'Archivo' a un nombre nuevo para no cambiarles la musica."
        )

    if ctx.get("plana"):
        # Musica sin llaves: el archivo del disco ES el Ogg completo.
        if not ogg_bytes.startswith(b"OggS") or len(ogg_bytes) < 1024:
            raise ValueError("El archivo Ogg de entrada es invalido o demasiado pequeno")
        snb_bytes, header_hex, key_hex = ogg_bytes, None, None
    else:
        snb_bytes, header_hex, key_hex = mp.encrypt_ogg_to_snb(ogg_bytes, target_exe)
    digest = mp.client_md5(snb_bytes)

    sh_spak = overlay / "PARAM" / "soundhashtable.slk.spak"
    sh_pfx, sh_txt, sh_enc = mp.decode_spak_table(sh_spak, target_exe)
    sh_body, sh_max_y = mp.clean_sylk_body(sh_txt)
    known = {r.get(1, "").strip().casefold() for r in mp.sylk_rows(sh_txt)[1:] if r.get(1, "").strip()}
    if snb_key in known:
        sh_upd = mp.update_soundhashtable_hashes(sh_body, {snb_key: digest}) + "E\r\n"
    else:
        y = sh_max_y + 1
        sh_upd = sh_body + f'C;X1;Y{y};K"{snb_name}"\r\nC;X2;Y{y};K"{digest}"\r\n' + "E\r\n"

    entry = {
        "key_hex": key_hex,
        "header_hex": header_hex,
        "filename": snb_name,
        "reconstruction": "chart_creator",
    } if key_hex else {"filename": snb_name, "reconstruction": "chart_creator", "md5": digest}
    entries = ctx["catalog"]["entries"]
    # Las otras dificultades que comparten el archivo necesitan el encabezado nuevo para seguir sonando.
    for key in [k for k, e in entries.items() if k.startswith("0:") and str(e.get("filename", "")).casefold() == snb_key]:
        entries[key] = dict(entry)
    entries[f"0:{sid}"] = dict(entry)

    return {
        "snb_path": snb_path,
        "snb_bytes": snb_bytes,
        "sh_spak": sh_spak,
        "sh_spak_bytes": mp.encode_spak_table(sh_pfx, sh_upd, target_exe, sh_enc),
        "sh_plain": mp.encode_table_text(sh_upd, sh_enc, "soundhashtable"),
        "digest": digest,
    }


def save_chart_to_overlay(
    server_root: Path,
    meta: dict,
    bars: list[dict],
    ogg_bytes: bytes | None = None,
    *,
    log=lambda msg: None,
    cached_table: tuple | None = None,
) -> dict:
    """Guarda un chart nuevo o editado en el overlay de LoveRitmo-Server.

    cached_table: (firma, datos) de read_musictable_cache. Solo se usa si la firma sigue coincidiendo con
    la musictable de este servidor; si no (otra carpeta, o el Gestor de Musicas la cambio), se vuelve a leer.
    """
    ctx = mp.load_server_context(server_root)
    overlay: Path = ctx["overlay"]
    target_exe: Path = ctx["target_exe"]
    mt_spak = overlay / "PARAM" / "musictable.slk.spak"
    if cached_table is not None and cached_table[0] == musictable_signature(mt_spak):
        mt_prefix, mt_txt, mt_enc, hdr, rows = cached_table[1]
    else:
        mt_prefix, mt_txt, mt_enc = mp.decode_spak_table(mt_spak, target_exe)
        rows = sylk_rows_aware(mt_txt)
        hdr = rows[0]

    sid = int(meta["id"])
    orig_row = next((r for r in rows[1:] if r.get(1, "").isdecimal() and int(r[1]) == sid), None)
    row_dict = build_song_row_dict(hdr, meta, bars, base_row=orig_row)

    if orig_row is None:
        if ogg_bytes is None:
            raise ValueError("Para agregar una cancion nueva hace falta el audio OGG.")
        # music_porter solo reescribe un .snb existente al reparar una cancion con el mismo titulo,
        # artista y dificultad: se copian esos audios junto con las tablas.
        col_by_name = {label: col for col, label in hdr.items()}
        key_cols = [col_by_name.get(c, d) for c, d in (("Title", 2), ("Singer", 3), ("Difficulty", 4))]
        same_song = [str(row_dict.get(c, "")).strip().casefold() for c in key_cols]
        bkg = ctx["overlay"] / "Sound" / "BKG"
        snb_names = {str(row_dict.get(col_by_name.get("Filename", 6), "")).strip()}
        snb_names |= {
            str(r.get(col_by_name.get("Filename", 6), "")).strip()
            for r in rows[1:]
            if [str(r.get(c, "")).strip().casefold() for c in key_cols] == same_song
        }
        backup = _backup_before_save(ctx, [bkg / f"{n}.snb" for n in snb_names if mp.AUDIO_NAME.fullmatch(n)])
        res = mp._apply_ogg_songs_to_overlay(
            ctx,
            [(hdr, row_dict, ogg_bytes, "chart_creator")],
            log=log,
        )
        # music_porter no agrega la fila si ya hay una cancion con el mismo titulo, artista y dificultad
        # (already_installed / repaired) o si su audio es de otra cancion (shared_audio); puede ademas
        # darle otro ID u otro archivo si estaban ocupados.
        item = res[0] if res else {}
        status = item.get("status", "")
        mode = {"imported": "created"}.get(status, status or "not_saved")
        if status not in ("imported", "repaired") and backup is not None:
            shutil.rmtree(backup, ignore_errors=True)  # no se escribio nada
            backup = None
        filename = item.get("filename")
        return {
            "mode": mode,
            "id": int(item.get("id", sid)),
            "filename": Path(filename).stem if filename else None,
            "backup": str(backup) if backup else None,
            "result": res,
        }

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

    songs_path = ctx["songs_path"]
    songs_list = json.loads(songs_path.read_text(encoding="utf-8")) if songs_path.is_file() else []
    songs_list = [s for s in songs_list if int(s.get("ID", -1)) != sid]
    songs_list.append(mp.parse_song_record(hdr, row_dict))
    songs_list.sort(key=lambda s: int(s.get("ID", 0)))

    col_by_name = {label: col for col, label in hdr.items()}
    fn_col = col_by_name.get("Filename", 6)
    new_fn = str(row_dict.get(fn_col, "")).strip()
    audio = None
    if ogg_bytes is not None:
        audio = _prepare_audio_replacement(ctx, rows, hdr, row_dict, sid, ogg_bytes)
    elif new_fn.casefold() != str(orig_row.get(fn_col, "")).strip().casefold():
        raise ValueError(
            f"Cambiaste 'Archivo' a {new_fn!r} sin cargar audio nuevo: la cancion quedaria sin musica. "
            "Carga el audio o deja el nombre original."
        )

    # Todo preparado y validado: copia de seguridad, luego el audio y sus tablas, la musictable al final.
    backup = _backup_before_save(ctx, [audio["snb_path"]] if audio is not None else [])
    tables_dir = server_root / "evidence" / "tables"
    if audio is not None:
        mp.write_atomic(audio["snb_path"], audio["snb_bytes"])
        mp.write_atomic(audio["sh_spak"], audio["sh_spak_bytes"])
        if ctx.get("plana"):
            # La tabla de evidence/ describe el overlay recifrado: la plana queda solo en su carpeta.
            mp.write_atomic(overlay / "soundhashtable.plana.slk", audio["sh_plain"])
        else:
            if tables_dir.is_dir():
                mp.write_atomic(tables_dir / "soundhashtable.slk", audio["sh_plain"])
            reconstructed_copy = overlay / "soundhashtable.reconstructed.slk"
            if reconstructed_copy.is_file():
                mp.write_atomic(reconstructed_copy, audio["sh_plain"])
        mp.write_atomic(ctx["catalog_path"], json.dumps(ctx["catalog"], indent=2))
        ctx["settings"]["playable_songs"] = sum(1 for k in ctx["catalog"]["entries"] if k.startswith("0:"))
        mp.write_atomic(ctx["settings_path"], json.dumps(ctx["settings"], indent=2))

    mp.write_atomic(songs_path, json.dumps(songs_list))
    if tables_dir.is_dir():
        mp.write_atomic(tables_dir / "musictable.slk", encoded_plain)
    mp.write_atomic(mt_spak, encoded_spak)

    log(f"Chart actualizado en musictable ID {sid}: {meta['title']} ({len(bars)} bloques)")
    return {"mode": "updated", "id": sid, "filename": new_fn, "bars": len(bars), "backup": str(backup) if backup else None}


PROJECT_META_TYPES = {
    "id": int, "title": str, "singer": str, "difficulty": int, "bpm": float,
    "start_delay": float, "second": float, "filename": str, "sound_source_sn": int,
}
# Campo del bloque -> valor si falta (None: obligatorio).
PROJECT_BAR_FIELDS = {
    "length": None, "key_pattern": None, "m1": None, "m2": 0, "key_sound": 0,
    "dance": 501, "dance_ok": 601, "dance_fail": 201, "mcam": 0, "dcam": 0,
}


def parse_project_doc(doc) -> tuple[dict, list[dict]]:
    """Valida un proyecto .json del creador y devuelve (meta, bloques) normalizados.

    Lanza ValueError con un mensaje legible si falta algo o un valor esta fuera de rango (por ejemplo un
    MissionID mayor que 625), en vez de dejar que falle despues al dibujar."""
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict) or not isinstance(doc.get("bars"), list):
        raise ValueError("El proyecto debe tener 'meta' (objeto) y 'bars' (lista de bloques).")
    m = doc["meta"]
    missing = [k for k in PROJECT_META_TYPES if k not in m]
    if missing:
        raise ValueError(f"Faltan datos en 'meta': {', '.join(missing)}.")
    meta: dict = {}
    for key, typ in PROJECT_META_TYPES.items():
        try:
            if typ is str and not isinstance(m[key], str):
                raise TypeError
            meta[key] = typ(m[key])
        except (TypeError, ValueError):
            raise ValueError(f"'meta.{key}' no es valido: {m[key]!r}.") from None
    if meta["bpm"] <= 0:
        raise ValueError("El BPM debe ser mayor a 0.")
    if not doc["bars"]:
        raise ValueError("El proyecto no tiene bloques.")
    bars: list[dict] = []
    for idx, raw in enumerate(doc["bars"], 1):
        if not isinstance(raw, dict):
            raise ValueError(f"El bloque {idx} no es un objeto.")
        bar: dict = {}
        for key, default in PROJECT_BAR_FIELDS.items():
            if key not in raw and default is None:
                raise ValueError(f"Al bloque {idx} le falta '{key}'.")
            val = raw.get(key, default)
            if isinstance(val, bool) or not isinstance(val, (int, float, str)):
                raise ValueError(f"Bloque {idx}: '{key}' no es un numero: {val!r}.")
            try:
                bar[key] = int(val)
            except ValueError:
                raise ValueError(f"Bloque {idx}: '{key}' no es un numero: {val!r}.") from None
        if bar["length"] < 1:
            raise ValueError(f"Bloque {idx}: 'length' debe ser al menos 1.")
        if not 1 <= bar["key_pattern"] <= 4:
            raise ValueError(f"Bloque {idx}: 'key_pattern' debe estar entre 1 y 4.")
        for key in ("m1", "m2"):
            if not 0 <= bar[key] <= MISSION_MAX_ID:
                raise ValueError(f"Bloque {idx}: '{key}' debe estar entre 0 y {MISSION_MAX_ID} (es {bar[key]}).")
        arrows = raw.get("arrows")
        # Flechas grabadas: se conservan solo si tienen la forma que espera la vista previa.
        if (
            isinstance(arrows, list) and len(arrows) == 4
            and all(isinstance(slot, list) and all(isinstance(c, int) and 1 <= c <= 8 for c in slot) for slot in arrows)
        ):
            bar["arrows"] = [list(slot) for slot in arrows]
        bars.append(bar)
    return meta, bars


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
    root.geometry("1280x860")
    root.minsize(1060, 720)
    root.configure(bg="#F1F5F9")

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", background="#F1F5F9", foreground="#0F172A", font=("Segoe UI", 9))
    style.configure("TLabelframe", background="#FFFFFF", bordercolor="#CBD5E1")
    style.configure("TLabelframe.Label", background="#FFFFFF", foreground="#0F172A", font=("Segoe UI", 9, "bold"))
    style.configure("Accent.TButton", background="#2563EB", foreground="#FFFFFF", font=("Segoe UI", 9, "bold"), padding=(8, 4))
    style.map("Accent.TButton", background=[("active", "#1D4ED8"), ("disabled", "#94A3B8")])
    style.configure("Treeview", rowheight=21, background="#FFFFFF", fieldbackground="#FFFFFF")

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
    arrow_mode_var = tk.StringVar(value="4key")
    record_var = tk.BooleanVar(value=False)
    include_rests_var = tk.BooleanVar(value=True)
    metro_var = tk.BooleanVar(value=False)
    loop_bar_var = tk.BooleanVar(value=False)
    follow_play_var = tk.BooleanVar(value=True)

    player = MCIAudioPlayer()
    workdir = Path(tempfile.mkdtemp(prefix="lr_chart_"))
    state: dict = {
        "ogg_bytes": None,
        "wav_path": None,
        "peaks": [],
        "peak_dt": 0.05,
        "duration": 0.0,
        "bars": [default_bar(bar_index=i) for i in range(4)],
        "selected_bar": 0,
        "tap_times": [],
        "patterns": {m: {pid: {k: list(v) for k, v in d.items()} for pid, d in mp_d.items()} for m, mp_d in _DEFAULT_PATTERNS.items()},
        "sprites": {"nomal": {}, "focus": {}, "space": None, "space_focus": None, "base": None, "base_w": 0},
        "preview_seed": 1,
        "copied_bar": None,
        "rec_undo": [],
        "last_metro_beat": -1,
        "active_beat_slot": -1,
        "kb_slot": 0,
        "space_flash": False,
        "space_flash_id": None,
        "pcm_sig": None,
        "arrow_sig": None,
        "arrow_geom": (16, 498, 78),
        "audio_dirty": False,
        "saving": False,
        "table_cache": None,
        "templates_cache": {},
        "prev_matrix": [-1, -1, -1, -1],
        "bar_times": [],
        "closed": False,
    }

    def cleanup():
        state["closed"] = True
        player.close()
        shutil.rmtree(workdir, ignore_errors=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", cleanup)

    # --- 1. Barra superior de entorno y archivos ---
    top = ttk.LabelFrame(root, text="Proyecto y Entorno", padding=4)
    top.pack(fill="x", padx=10, pady=(4, 2))

    ttk.Label(top, text="LoveRitmo-Server:", background="#FFFFFF").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=srv_var, width=40).grid(row=0, column=1, sticky="ew", padx=5)
    ttk.Button(top, text="…", width=3, command=lambda: srv_var.set(filedialog.askdirectory() or srv_var.get())).grid(row=0, column=2, padx=(0, 8))

    ttk.Label(top, text="ffmpeg.exe:", background="#FFFFFF").grid(row=0, column=3, sticky="w")
    ttk.Entry(top, textvariable=ff_var, width=30).grid(row=0, column=4, sticky="ew", padx=5)
    ttk.Button(top, text="…", width=3, command=lambda: ff_var.set(filedialog.askopenfilename() or ff_var.get())).grid(row=0, column=5, padx=(0, 6))

    btn_row = ttk.Frame(top)
    btn_row.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(3, 0))
    top.columnconfigure(1, weight=1)
    top.columnconfigure(4, weight=1)

    # --- 2. Panel de metadatos ---
    meta_frm = ttk.LabelFrame(root, text="Datos del Chart (musictable.slk)", padding=4)
    meta_frm.pack(fill="x", padx=10, pady=2)
    fields = [
        ("ID:", id_var, 6),
        ("Título:", title_var, 22),
        ("Artista:", singer_var, 15),
        ("Dif:", diff_var, 4),
        ("BPM:", bpm_var, 6),
        ("Delay:", delay_var, 6),
        ("Dur:", sec_var, 5),
        ("Archivo:", file_var, 16),
        ("SoundSN:", sn_var, 6),
    ]
    for lbl, var, w in fields:
        f = ttk.Frame(meta_frm)
        f.pack(side="left", padx=(0, 7))
        ttk.Label(f, text=lbl).pack(side="left")
        e = ttk.Entry(f, textvariable=var, width=w)
        e.pack(side="left", padx=(3, 0))
        if lbl in ("BPM:", "Delay:", "Dur:"):
            e.bind("<Return>", lambda _ev: refresh_tree())
            e.bind("<FocusOut>", lambda _ev: refresh_tree())

    # --- 3. Linea de tiempo / Onda + Controles de ritmo ---
    wave_frm = ttk.LabelFrame(root, text="Línea de tiempo (clic: ir ahí · doble clic o '✚ Añadir chart aquí': crear bloque en esa parte)", padding=4)
    wave_frm.pack(fill="x", padx=10, pady=2)

    ctrl = ttk.Frame(wave_frm)
    ctrl.pack(fill="x", pady=(0, 3))
    pos_lbl = ttk.Label(ctrl, text="00:00.00 / 00:00.00", font=("Consolas", 9, "bold"))
    metro_led = tk.Label(ctrl, text="●", fg="#475569", bg="#F1F5F9", font=("Segoe UI", 12, "bold"))

    wave_canvas = tk.Canvas(wave_frm, height=78, bg="#0F172A", highlightthickness=1, highlightbackground="#334155")
    wave_hscroll = ttk.Scrollbar(wave_frm, orient="horizontal", command=wave_canvas.xview)
    wave_canvas.configure(xscrollcommand=wave_hscroll.set)
    wave_canvas.pack(fill="x")
    wave_hscroll.pack(fill="x", pady=(1, 0))

    # --- 4. Vista Previa en Juego (Solo Flechas del juego) + Creación con tu teclado ---
    preview_frm = ttk.LabelFrame(root, text="Vista Previa en Juego (clic en T1-T4 para editar · en modo teclado: ← ↑ → ↓ ponen flechas y ESPACIO saca Space y avanza)", padding=4)
    preview_frm.pack(fill="x", padx=10, pady=2)

    prev_bar = ttk.Frame(preview_frm)
    prev_bar.pack(fill="x", pady=(0, 3))
    prev_info_lbl = ttk.Label(prev_bar, text="Bloque #1 · 1-1-1-1", font=("Consolas", 9, "bold"), foreground="#1D4ED8")

    note_canvas = tk.Canvas(preview_frm, height=78, bg="#091022", highlightthickness=1, highlightbackground="#38BDF8")
    note_canvas.pack(fill="x")

    # --- 5. Zona principal: Izquierda (Bloques multi-selección) + Derecha (Editor visual con scroll) ---
    main_pane = ttk.PanedWindow(root, orient="horizontal")
    main_pane.pack(fill="both", expand=True, padx=10, pady=3)

    left_frm = ttk.LabelFrame(main_pane, text="Compases / Bloques del Chart (Ctrl/Shift para seleccionar varios)", padding=6)
    main_pane.add(left_frm, weight=3)

    right_outer = ttk.LabelFrame(main_pane, text="Editor Visual del Bloque Seleccionado", padding=6, width=410)
    main_pane.add(right_outer, weight=2)

    cols = ("idx", "time", "len", "kp", "m1", "beats", "m2", "dance", "cam")
    tree = ttk.Treeview(left_frm, columns=cols, show="headings", selectmode="extended")
    for cid, hdr_txt, w in (
        ("idx", "#", 34),
        ("time", "Tiempo", 90),
        ("len", "Beats", 46),
        ("kp", "KeyPat", 52),
        ("m1", "M1 ID", 50),
        ("beats", "1B-2B-3B-4B", 92),
        ("m2", "Dúo M2", 56),
        ("dance", "Baile", 50),
        ("cam", "Cámara", 54),
    ):
        tree.heading(cid, text=hdr_txt)
        tree.column(cid, width=w, anchor="center")
    tscroll = ttk.Scrollbar(left_frm, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=tscroll.set)
    tree.pack(side="left", fill="both", expand=True)
    tscroll.pack(side="left", fill="y")

    bar_btns = ttk.Frame(left_frm, padding=(6, 0, 0, 0))
    bar_btns.pack(side="left", fill="y")

    # Panel derecho con scroll interno para que nada quede cortado en pantallas pequeñas
    right_canvas = tk.Canvas(right_outer, bg="#FFFFFF", highlightthickness=0)
    right_vscroll = ttk.Scrollbar(right_outer, orient="vertical", command=right_canvas.yview)
    right_frm = ttk.Frame(right_canvas)
    right_frm_id = right_canvas.create_window((0, 0), window=right_frm, anchor="nw")
    right_canvas.configure(yscrollcommand=right_vscroll.set)
    right_canvas.pack(side="left", fill="both", expand=True)
    right_vscroll.pack(side="right", fill="y")

    def _on_right_config(_e=None):
        right_canvas.configure(scrollregion=right_canvas.bbox("all"))

    def _on_right_canvas_resize(event):
        right_canvas.itemconfigure(right_frm_id, width=event.width)

    right_frm.bind("<Configure>", _on_right_config)
    right_canvas.bind("<Configure>", _on_right_canvas_resize)

    sel_hdr = ttk.Frame(right_frm)
    sel_hdr.pack(fill="x", pady=(0, 3))
    sel_title_lbl = ttk.Label(sel_hdr, text="Bloque #1 (de 4)", font=("Segoe UI", 10, "bold"), background="#FFFFFF")
    sel_title_lbl.pack(side="left")
    mid_preview_lbl = ttk.Label(sel_hdr, text="M1: 157 (1-1-1-1)", font=("Consolas", 9, "bold"), foreground="#1D4ED8", background="#FFFFFF")
    mid_preview_lbl.pack(side="right")

    # Matriz visual interactiva 4 tiempos x (0..4 notas) compacta
    matrix_frm = ttk.LabelFrame(right_frm, text="Notas por Tiempo (clic directo 0..4)", padding=4)
    matrix_frm.pack(fill="x", pady=(0, 4))

    beat_vars = [tk.IntVar(value=1) for _ in range(4)]
    matrix_btns: list[dict[int, tk.Button]] = []
    COUNT_COLORS = {
        0: ("#F1F5F9", "#64748B"),
        1: ("#DBEAFE", "#1D4ED8"),
        2: ("#D1FAE5", "#047857"),
        3: ("#FEF3C7", "#B45309"),
        4: ("#FCE7F3", "#BE185D"),
    }

    for slot_i in range(4):
        ttk.Label(matrix_frm, text=f"Tiempo {slot_i + 1}:", font=("Segoe UI", 8, "bold"), background="#FFFFFF", width=9).grid(row=slot_i, column=0, sticky="w", padx=(2, 4), pady=1)
        col_map: dict[int, tk.Button] = {}
        for cnt in range(5):
            b = tk.Button(
                matrix_frm,
                text=f"{cnt}" if cnt == 0 else f"{cnt} {'●' * cnt}",
                font=("Consolas", 8, "bold"),
                relief="flat",
                bd=1,
                pady=0,
                command=lambda slot=slot_i, val=cnt: set_beat_count(slot, val),
            )
            b.grid(row=slot_i, column=cnt + 1, sticky="ew", padx=2, pady=1)
            matrix_frm.columnconfigure(cnt + 1, weight=1)
            col_map[cnt] = b
        matrix_btns.append(col_map)

    presets_frm = ttk.LabelFrame(right_frm, text="Patrones rápidos + Opción sin flechas", padding=3)
    presets_frm.pack(fill="x", pady=(0, 4))

    prop_frm = ttk.LabelFrame(right_frm, text="Propiedades del bloque", padding=4)
    prop_frm.pack(fill="x", pady=(0, 2))
    len_var = tk.StringVar(value="16")
    kp_var = tk.StringVar(value=KEYPATTERN_LABELS[4])
    m2_var = tk.StringVar(value="0")
    dance_var = tk.StringVar(value="501")
    cam_var = tk.StringVar(value="0")

    ttk.Label(prop_frm, text="Beats:", background="#FFFFFF").grid(row=0, column=0, sticky="w", pady=1)
    len_cb = ttk.Combobox(prop_frm, textvariable=len_var, values=["8", "12", "16", "20", "24", "32", "48", "64"], width=6)
    len_cb.grid(row=0, column=1, sticky="w", padx=(3, 8))
    ttk.Label(prop_frm, text="KeyPat:", background="#FFFFFF").grid(row=0, column=2, sticky="w", pady=1)
    kp_cb = ttk.Combobox(prop_frm, textvariable=kp_var, state="readonly", values=[KEYPATTERN_LABELS[i] for i in (1, 2, 3, 4)], width=20)
    kp_cb.grid(row=0, column=3, sticky="ew", padx=3)

    ttk.Label(prop_frm, text="Dúo M2:", background="#FFFFFF").grid(row=1, column=0, sticky="w", pady=1)
    m2_ent = ttk.Entry(prop_frm, textvariable=m2_var, width=8)
    m2_ent.grid(row=1, column=1, sticky="w", padx=(3, 8))
    ttk.Label(prop_frm, text="Baile:", background="#FFFFFF").grid(row=1, column=2, sticky="w", pady=1)
    dance_cb = ttk.Combobox(prop_frm, textvariable=dance_var, values=["501", "511"], width=6)
    dance_cb.grid(row=1, column=3, sticky="w", padx=3)

    ttk.Label(prop_frm, text="Cámara:", background="#FFFFFF").grid(row=2, column=0, sticky="w", pady=1)
    cam_cb = ttk.Combobox(prop_frm, textvariable=cam_var, values=["0", "111", "201", "241"], width=6)
    cam_cb.grid(row=2, column=1, sticky="w", padx=(3, 8))
    ttk.Button(prop_frm, text="Aplicar propiedades", command=lambda: apply_editor_to_selected()).grid(row=2, column=2, columnspan=2, sticky="ew", padx=3, pady=1)
    prop_frm.columnconfigure(3, weight=1)

    # Pie de estado
    ttk.Label(root, textvariable=status_var, padding=(10, 3, 10, 6), font=("Segoe UI", 9, "bold")).pack(anchor="w")

    # ---------------- Carga de sprites y KeyPatterns reales ----------------
    def _qpack_first_bytes(spak_path: Path) -> bytes | None:
        if not spak_path.is_file():
            return None
        try:
            entry = next(mp.qpack_entries(spak_path), None)
            return mp.read_member(spak_path, entry) if entry is not None else None
        except Exception:
            return None

    def _load_assets_bg(srv_text: str):
        if not srv_text:
            return
        srv_p = Path(srv_text)
        media_cands: list[Path] = []
        exe_cands: list[Path] = []
        try:
            ctx = mp.load_server_context(srv_p)
            texe = Path(ctx["target_exe"])
            exe_cands.append(texe)
            media_cands.append(texe.parent / "MediaPath")
        except Exception:
            pass
        media_cands.extend([srv_p / "client" / "MediaPath", srv_p / "MediaPath"])
        media_root = next((p for p in media_cands if p.is_dir()), None)
        exe_path = next((p for p in exe_cands if p.is_file()), None)
        if exe_path is None and media_root is not None:
            for nm in ("LoveRitmo.exe", "LoveRitmoLS.exe", "LoveBit.exe"):
                cand = media_root.parent / nm
                if cand.is_file():
                    exe_path = cand
                    break

        pats = load_key_patterns(media_root, exe_path)
        raw_imgs: dict = {"nomal": {}, "focus": {}, "space": None, "space_focus": None, "base": None}
        if media_root is not None:
            nk = media_root / "Game2D" / "NewKeyNote"
            for code, name in ARROW_NAMES.items():
                raw_n = _qpack_first_bytes(nk / "nomal" / f"note2_key_{name}.png.spak")
                if raw_n:
                    raw_imgs["nomal"][code] = raw_n
                raw_f = _qpack_first_bytes(nk / "focus" / f"note2_key_{name}_focus.png.spak")
                if raw_f:
                    raw_imgs["focus"][code] = raw_f
            raw_imgs["space"] = _qpack_first_bytes(nk / "note2_key_space.png.spak")
            raw_imgs["space_focus"] = _qpack_first_bytes(nk / "note2_key_space_focus.png.spak")
            raw_imgs["base"] = _qpack_first_bytes(nk / "note2_base.png.spak")

        def _make_photo(raw: bytes, size: tuple[int, int] | None = None):
            if HAS_PIL and size is not None:
                im = Image.open(io.BytesIO(raw)).convert("RGBA").resize(size, Image.LANCZOS)
                return ImageTk.PhotoImage(im)
            return tk.PhotoImage(data=raw)

        def _load_table_bg():
            try:
                return read_musictable_cache(srv_p)
            except Exception:
                return None

        tbl_bundle = _load_table_bg()

        def _apply_assets():
            if state["closed"]:
                return
            state["patterns"] = pats
            # Si mientras se leia se eligio otra carpeta de servidor, esta tabla ya no corresponde.
            if tbl_bundle is not None and srv_var.get().strip() == srv_text:
                sig_t, tbl_data, ctx = tbl_bundle
                state["table_cache"] = (sig_t, tbl_data, ctx)
                _build_templates_cache(tbl_data[3], tbl_data[4][1:])
            arrow_sz = (36, 36) if HAS_PIL else None
            for folder in ("nomal", "focus"):
                for code, raw in raw_imgs[folder].items():
                    try:
                        state["sprites"][folder][code] = _make_photo(raw, arrow_sz)
                    except Exception:
                        pass
            for key, sz in (("space", (36, 36)), ("space_focus", (36, 36)), ("base", (620, 52))):
                if raw_imgs[key]:
                    try:
                        ph = _make_photo(raw_imgs[key], sz if HAS_PIL else None)
                        state["sprites"][key] = ph
                        if key == "base":
                            state["sprites"]["base_w"] = ph.width()
                    except Exception:
                        pass
            state["arrow_sig"] = None
            redraw_arrow_preview(force=True)

        try:
            root.after(0, _apply_assets)
        except Exception:
            pass

    def _build_templates_cache(hdr: dict[int, str], recs: list[dict[int, str]]) -> None:
        diff_col = next((c for c, h in hdr.items() if h == "Difficulty"), 4)
        m1_col = next((c for c, h in hdr.items() if h == "MissionID1"), 16)
        by_diff: dict[int, dict[tuple[int, int, int, int], int]] = {}
        for r in recs:
            ds = str(r.get(diff_col, "")).strip()
            if not ds.isdecimal():
                continue
            d_val = int(ds)
            bucket = by_diff.setdefault(d_val, {})
            for tok in str(r.get(m1_col, "")).split(","):
                tok = tok.strip()
                if tok.isdecimal():
                    mid = int(tok)
                    if 2 <= mid <= MISSION_MAX_ID:
                        bts = beats_from_mission_id(mid)
                        bucket[bts] = bucket.get(bts, 0) + 1
        state["templates_cache"] = {}
        for diff in range(1, 11):
            merged: dict[tuple[int, int, int, int], int] = {}
            for d_cand in (diff - 1, diff, diff + 1):
                for k, cnt in by_diff.get(d_cand, {}).items():
                    merged[k] = merged.get(k, 0) + cnt
            if merged:
                state["templates_cache"][diff] = [k for k, _ in sorted(merged.items(), key=lambda kv: -kv[1])[:16]]

    def _get_cached_table():
        srv_text = srv_var.get().strip()
        if not srv_text:
            raise ValueError("Indica la carpeta LoveRitmo-Server.")
        srv_p = Path(srv_text)
        ctx = mp.load_server_context(srv_p)
        mt_spak = ctx["overlay"] / "PARAM" / "musictable.slk.spak"
        tc = state.get("table_cache")
        if tc is not None and tc[0] == musictable_signature(mt_spak):
            return tc[1], ctx
        sig_t, tbl_data, ctx = read_musictable_cache(srv_p)
        state["table_cache"] = (sig_t, tbl_data, ctx)
        _build_templates_cache(tbl_data[3], tbl_data[4][1:])
        return tbl_data, ctx

    def _on_server_changed(*_):
        # La tabla en memoria es de la carpeta anterior: no debe usarse para guardar en la nueva.
        state["table_cache"] = None
        state["templates_cache"] = {}

    srv_var.trace_add("write", _on_server_changed)

    threading.Thread(target=_load_assets_bg, args=(srv_var.get().strip(),), daemon=True).start()

    # ---------------- Logica interactiva ----------------
    def safe_float(val: str, fallback: float) -> float:
        try:
            return float(val)
        except ValueError:
            return fallback

    def update_matrix_styles():
        prev = state["prev_matrix"]
        for col_i, var in enumerate(beat_vars):
            cur = var.get()
            if prev[col_i] == cur:
                continue
            prev[col_i] = cur
            for cnt, btn in matrix_btns[col_i].items():
                bg_c, fg_c = COUNT_COLORS[cnt]
                if cnt == cur:
                    btn.configure(bg=fg_c, fg="#FFFFFF", relief="solid")
                else:
                    btn.configure(bg=bg_c, fg=fg_c, relief="flat")

    def _update_arrow_cursor(play_frac: float | None):
        margin_l, track_w, h = state["arrow_geom"]
        note_canvas.delete("arrow_cursor")
        if play_frac is not None and 0.0 <= play_frac <= 1.0:
            cx = margin_l + play_frac * track_w
            note_canvas.create_line(cx, 6, cx, h - 6, fill="#FACC15", width=2, tags="arrow_cursor")

    def redraw_arrow_preview(active_slot: int | None = None, play_frac: float | None = None, force: bool = False):
        if active_slot is None:
            active_slot = state["kb_slot"] if (record_var.get() and not player.playing) else state["active_beat_slot"]
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        bar = state["bars"][idx]
        mode = arrow_mode_var.get()
        w = max(700, note_canvas.winfo_width())
        custom_sig = tuple(tuple(s) for s in bar.get("arrows", [])) if isinstance(bar.get("arrows"), list) else ()
        sig = (
            idx, bar["m1"], bar["key_pattern"], mode, state["preview_seed"],
            active_slot, state["space_flash"], custom_sig, w,
            state["sprites"]["base_w"], len(state["sprites"]["nomal"]),
        )
        if not force and sig == state["arrow_sig"]:
            _update_arrow_cursor(play_frac)
            return
        state["arrow_sig"] = sig

        note_canvas.delete("all")
        h = 78
        bts = beats_from_mission_id(bar["m1"])
        is_rest = (bts == (0, 0, 0, 0))
        prev_info_lbl.configure(
            text=f"Bloque #{idx + 1} · {'Sin flechas/Espacio' if is_rest else '-'.join(str(x) for x in bts)} · KeyPat {bar['key_pattern']} ({mode.upper()})"
        )

        space_w = 58
        base_w = state["sprites"]["base_w"] or min(620, max(498, w - space_w - 48))
        track_w = min(base_w, max(440, w - space_w - 40))
        margin_l = max(14, (w - (track_w + space_w + 10)) // 2)
        state["arrow_geom"] = (margin_l, track_w, h)
        slot_w = track_w / 4.0
        cy = h // 2 + 4

        if is_rest:
            note_canvas.create_rectangle(margin_l, 16, margin_l + track_w + space_w, h - 10, fill="#0F172A", outline="#334155", width=1, dash=(5, 4))
            note_canvas.create_text(
                margin_l + (track_w + space_w) / 2,
                cy,
                text="🚫 Sin flechas ni Espacio (Pausa / Baile libre — haz clic o pulsa flechas para agregar)",
                fill="#94A3B8",
                font=("Segoe UI", 9, "italic"),
            )
            if state["space_flash"]:
                spx = margin_l + track_w + 10 + (space_w - 10) / 2
                note_canvas.create_rectangle(margin_l + track_w + 10, 18, margin_l + track_w + space_w, h - 10, fill="#78350F", outline="#FACC15", width=2)
                sp_img = state["sprites"]["space_focus"] or state["sprites"]["space"]
                if sp_img is not None:
                    note_canvas.create_image(spx, cy, image=sp_img)
                else:
                    note_canvas.create_text(spx, cy, text="SPACE!", fill="#FACC15", font=("Segoe UI", 8, "bold"))
            _update_arrow_cursor(play_frac)
            return

        arrows_per_beat = sample_bar_arrows(bar, mode=mode, patterns=state["patterns"], seed=state["preview_seed"] + idx)
        # Barra base real del juego (note2_base.png) o marco oscuro equivalente
        if state["sprites"]["base"] is not None:
            note_canvas.create_image(margin_l + track_w / 2, cy, image=state["sprites"]["base"])
        else:
            note_canvas.create_rectangle(margin_l, 16, margin_l + track_w, h - 8, fill="#111C3A", outline="#38BDF8", width=2)

        for s in range(4):
            sx0 = margin_l + s * slot_w
            sx1 = sx0 + slot_w
            is_act = (s == active_slot)
            if is_act:
                note_canvas.create_rectangle(sx0 + 1, 16, sx1 - 1, h - 8, fill="", outline="#FACC15", width=2)
            if s > 0:
                note_canvas.create_line(sx0, 12, sx0, h - 6, fill="#64748B", width=1, dash=(3, 2))
            note_canvas.create_text(
                (sx0 + sx1) / 2,
                2,
                anchor="n",
                text=f"T{s + 1} · {len(arrows_per_beat[s])}",
                fill="#FACC15" if is_act else "#94A3B8",
                font=("Consolas", 8, "bold"),
            )

            seq = arrows_per_beat[s]
            n_seq = len(seq)
            if n_seq == 0:
                note_canvas.create_text((sx0 + sx1) / 2, cy, text="· · ·", fill="#64748B", font=("Segoe UI", 9, "bold"))
                continue

            step = min(38.0, max(24.0, (slot_w - 14) / max(1, n_seq)))
            start_x = (sx0 + sx1) / 2 - ((n_seq - 1) * step) / 2
            folder = "focus" if is_act else "nomal"
            for ni, code in enumerate(seq):
                nx = start_x + ni * step
                spr = state["sprites"][folder].get(code) or state["sprites"]["nomal"].get(code)
                if spr is not None:
                    note_canvas.create_image(nx, cy, image=spr)
                else:
                    is_diag = code >= 5
                    fill_c = "#FACC15" if is_act else ("#EC4899" if is_diag else "#0EA5E9")
                    out_c = "#FEF08A" if is_act else "#BAE6FD"
                    r = 11
                    note_canvas.create_oval(nx - r, cy - r, nx + r, cy + r, fill=fill_c, outline=out_c, width=2)
                    note_canvas.create_text(nx, cy, text=ARROW_UNICODE.get(code, "?"), fill="#0F172A" if is_act else "#FFFFFF", font=("Segoe UI", 10, "bold"))

        # Bloque SPACE real al final del compas (brilla cuando se presiona Espacio)
        spx = margin_l + track_w + 10 + (space_w - 10) / 2
        sp_lit = state["space_flash"] or active_slot == 3
        note_canvas.create_rectangle(
            margin_l + track_w + 10, 18, margin_l + track_w + space_w, h - 10,
            fill="#78350F" if state["space_flash"] else "#1E293B",
            outline="#FEF08A" if state["space_flash"] else "#FACC15",
            width=3 if state["space_flash"] else 2,
        )
        sp_img = state["sprites"]["space_focus"] if sp_lit else state["sprites"]["space"]
        sp_img = sp_img or state["sprites"]["space"]
        if sp_img is not None:
            note_canvas.create_image(spx, cy, image=sp_img)
        else:
            note_canvas.create_text(spx, cy, text="SPACE", fill="#FACC15", font=("Segoe UI", 8, "bold"))

        _update_arrow_cursor(play_frac)

    def _move_wave_playhead(pos: float):
        px = pos * zoom_var.get()
        wave_canvas.coords("playhead", px, 0, px, 78)

    def redraw_waveform(redraw_pcm: bool = False):
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        dur = max(state["duration"], safe_float(sec_var.get(), 10.0), 10.0)
        pps = zoom_var.get()
        total_w = max(800, int(dur * pps) + 60)
        h = 78
        mid_y = h // 2
        wave_canvas.configure(scrollregion=(0, 0, total_w, h))

        peaks = state["peaks"]
        dt = state["peak_dt"]
        pcm_sig = (id(peaks), len(peaks), round(pps, 2), round(dur, 1))
        if redraw_pcm or pcm_sig != state["pcm_sig"]:
            state["pcm_sig"] = pcm_sig
            wave_canvas.delete("pcm")
            if peaks:
                # 1 solo poligono para toda la onda (~100x mas rapido que miles de lineas)
                step_x = max(1, len(peaks) // max(1, int(dur * pps / 2)))
                top_pts: list[float] = []
                bot_pts: list[float] = []
                for i in range(0, len(peaks), step_x):
                    x = (i * dt) * pps
                    amp = max(1.0, peaks[i] * (mid_y - 12))
                    top_pts.extend((x, mid_y - amp))
                    bot_pts.append((x, mid_y + amp))
                flat_bot: list[float] = []
                for x, y in reversed(bot_pts):
                    flat_bot.extend((x, y))
                if len(top_pts) >= 4:
                    wave_canvas.create_polygon(*(top_pts + flat_bot), fill="#38BDF8", outline="", tags="pcm")

        wave_canvas.delete("bars", "sel_bar")
        try:
            times = compute_bar_times(state["bars"], bpm, delay)
        except ValueError:
            times = []
        state["bar_times"] = times
        for idx, (t0, t1) in enumerate(times):
            x0, x1 = t0 * pps, t1 * pps
            is_sel = idx == state["selected_bar"]
            if is_sel:
                wave_canvas.create_rectangle(x0, 2, x1, h - 2, fill="#1D4ED8", stipple="gray25", outline="#FACC15", width=2, tags="sel_bar")
                for sub in range(1, 4):
                    sx = x0 + (x1 - x0) * (sub / 4.0)
                    wave_canvas.create_line(sx, 18, sx, h - 4, fill="#93C5FD", width=1, dash=(2, 2), tags="sel_bar")
            wave_canvas.create_line(x0, 0, x0, h, fill="#64748B", width=1, tags="bars")
            b = state["bars"][idx]
            bts = beats_from_mission_id(b["m1"])
            wave_canvas.create_text(x0 + 4, 6, anchor="nw", text=f"#{idx+1} {''.join(NOTE_GLYPHS[v] for v in bts)}", fill="#F8FAFC", font=("Consolas", 8, "bold"), tags="bars")

        if not wave_canvas.find_withtag("playhead"):
            wave_canvas.create_line(0, 0, 0, h, fill="#EF4444", width=2, tags="playhead")
        _move_wave_playhead(player.position_sec())
        wave_canvas.tag_raise("sel_bar")
        wave_canvas.tag_raise("bars")
        wave_canvas.tag_raise("playhead")

    def _move_sel_bar_fast(idx: int):
        times = state["bar_times"]
        if not (0 <= idx < len(times)):
            return
        pps = zoom_var.get()
        h = 78
        t0, t1 = times[idx]
        x0, x1 = t0 * pps, t1 * pps
        wave_canvas.delete("sel_bar")
        wave_canvas.create_rectangle(x0, 2, x1, h - 2, fill="#1D4ED8", stipple="gray25", outline="#FACC15", width=2, tags="sel_bar")
        for sub in range(1, 4):
            sx = x0 + (x1 - x0) * (sub / 4.0)
            wave_canvas.create_line(sx, 18, sx, h - 4, fill="#93C5FD", width=1, dash=(2, 2), tags="sel_bar")
        wave_canvas.tag_raise("playhead")

    def update_single_tree_row(idx: int):
        if not (0 <= idx < len(state["bars"])):
            return
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        times = compute_bar_times(state["bars"], bpm, delay)
        t0, t1 = times[idx]
        b = state["bars"][idx]
        bts = beats_from_mission_id(b["m1"])
        vals = (idx + 1, f"{t0:5.1f}s-{t1:5.1f}s", b["length"], b["key_pattern"], b["m1"], "-".join(str(x) for x in bts), b["m2"] or "-", b["dance"], b["dcam"])
        iid = str(idx)
        if tree.exists(iid):
            tree.item(iid, values=vals)
        redraw_waveform()
        redraw_arrow_preview()

    def refresh_tree(keep_selection: bool = True):
        sel_indices = [int(s) for s in tree.selection() if s.isdigit()]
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
                f"{t0:5.1f}s-{t1:5.1f}s",
                b["length"],
                b["key_pattern"],
                b["m1"],
                b_str,
                b["m2"] or "-",
                b["dance"],
                b["dcam"],
            ))
        if keep_selection and state["bars"]:
            valid = [str(i) for i in sel_indices if 0 <= i < len(state["bars"])]
            if not valid and 0 <= sel_idx < len(state["bars"]):
                valid = [str(sel_idx)]
            if valid:
                tree.selection_set(valid)
                tree.see(valid[0])
        redraw_waveform()
        redraw_arrow_preview()

    def load_selected_bar_to_editor():
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        b = state["bars"][idx]
        sel_title_lbl.configure(text=f"Bloque #{idx + 1} (de {len(state['bars'])})")
        bts = beats_from_mission_id(b["m1"])
        for i, val in enumerate(bts):
            beat_vars[i].set(val)
        update_matrix_styles()
        mid_preview_lbl.configure(text=f"M1: {b['m1']} ({'-'.join(str(x) for x in bts)})")
        len_var.set(str(b["length"]))
        kp_var.set(KEYPATTERN_LABELS.get(b["key_pattern"], KEYPATTERN_LABELS[4]))
        m2_var.set(str(b["m2"]))
        dance_var.set(str(b["dance"]))
        cam_var.set(str(b["dcam"]))
        redraw_arrow_preview()

    def apply_editor_to_selected(*_):
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        b = state["bars"][idx]
        bts = tuple(v.get() for v in beat_vars)
        new_m1 = mission_id_from_beats(*bts)
        if new_m1 != b["m1"]:
            b.pop("arrows", None)
        b["m1"] = new_m1
        prev_len = b["length"]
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
        update_matrix_styles()
        mid_preview_lbl.configure(text=f"M1: {b['m1']} ({'-'.join(str(x) for x in bts)})")
        if b["length"] != prev_len:
            refresh_tree()
        else:
            update_single_tree_row(idx)

    def set_beat_count(slot: int, val: int):
        beat_vars[slot].set(max(0, min(4, val)))
        apply_editor_to_selected()

    for cb in (len_cb, kp_cb, dance_cb, cam_cb):
        cb.bind("<<ComboboxSelected>>", apply_editor_to_selected)
    m2_ent.bind("<Return>", apply_editor_to_selected)
    m2_ent.bind("<FocusOut>", apply_editor_to_selected)

    def apply_preset(bts: tuple[int, int, int, int]):
        if 0 <= state["selected_bar"] < len(state["bars"]):
            state["bars"][state["selected_bar"]].pop("arrows", None)
        for i, val in enumerate(bts):
            beat_vars[i].set(val)
        apply_editor_to_selected()

    for p_idx, (plabel, pbts) in enumerate([
        ("🚫 Sin flechas", (0, 0, 0, 0)),
        ("Suave 1-0-1-0", (1, 0, 1, 0)),
        ("Básico 1-1-1-1", (1, 1, 1, 1)),
        ("Alterno 2-1-2-1", (2, 1, 2, 1)),
        ("Medio 1-2-1-2", (1, 2, 1, 2)),
        ("Rápido 2-2-2-2", (2, 2, 2, 2)),
        ("Intenso 3-3-2-4", (3, 3, 2, 4)),
        ("Clímax 4-4-4-4", (4, 4, 4, 4)),
    ]):
        ttk.Button(presets_frm, text=plabel, command=lambda b=pbts: apply_preset(b)).grid(row=p_idx // 4, column=p_idx % 4, sticky="ew", padx=1, pady=1)
    for col_p in range(4):
        presets_frm.columnconfigure(col_p, weight=1)

    def on_note_canvas_click(event):
        margin_l, track_w, _h = state["arrow_geom"]
        if margin_l <= event.x <= margin_l + track_w:
            slot = max(0, min(3, int(((event.x - margin_l) / track_w) * 4.0)))
            state["kb_slot"] = slot
            set_beat_count(slot, (beat_vars[slot].get() + 1) % 5)

    note_canvas.bind("<Button-1>", on_note_canvas_click)
    note_canvas.bind("<Configure>", lambda _e: redraw_arrow_preview())

    def on_tree_select(_e=None):
        sel = tree.selection()
        if not sel:
            return
        state["selected_bar"] = int(sel[0])
        state["kb_slot"] = 0
        load_selected_bar_to_editor()
        redraw_waveform()

    tree.bind("<<TreeviewSelect>>", on_tree_select)

    # Botones de bloque (agregar / duplicar / dividir / subir / bajar / copiar-pegar / borrar / autogenerar)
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
        sel = sorted({int(s) for s in tree.selection() if s.isdigit()}, reverse=True)
        if not sel:
            sel = [state["selected_bar"]]
        if len(state["bars"]) - len(sel) < 1:
            messagebox.showwarning("Mínimo 1 bloque", "El chart debe tener al menos 1 bloque.")
            return
        for idx in sel:
            if 0 <= idx < len(state["bars"]):
                state["bars"].pop(idx)
        state["selected_bar"] = max(0, min(state["selected_bar"], len(state["bars"]) - 1))
        refresh_tree(keep_selection=False)
        tree.selection_set(str(state["selected_bar"]))
        load_selected_bar_to_editor()

    def split_selected_bar():
        idx = state["selected_bar"]
        if not (0 <= idx < len(state["bars"])):
            return
        if state["bars"][idx]["length"] < 8:
            messagebox.showinfo("No divisible", "El bloque ya tiene menos de 8 beats.")
            return
        halves = split_bar(state["bars"][idx])
        state["bars"][idx : idx + 1] = halves
        refresh_tree()
        load_selected_bar_to_editor()
        status_var.set(f"Bloque #{idx + 1} dividido en {halves[0]['length']} + {halves[1]['length']} beats.")

    def move_bar(delta: int):
        idx = state["selected_bar"]
        new_idx = idx + delta
        if not (0 <= idx < len(state["bars"]) and 0 <= new_idx < len(state["bars"])):
            return
        state["bars"][idx], state["bars"][new_idx] = state["bars"][new_idx], state["bars"][idx]
        state["selected_bar"] = new_idx
        refresh_tree(keep_selection=False)
        tree.selection_set(str(new_idx))
        load_selected_bar_to_editor()

    def copy_pattern():
        idx = state["selected_bar"]
        if 0 <= idx < len(state["bars"]):
            state["copied_bar"] = dict(state["bars"][idx])
            bts = beats_from_mission_id(state["copied_bar"]["m1"])
            status_var.set(f"Patrón copiado: {'-'.join(str(x) for x in bts)} (KeyPat {state['copied_bar']['key_pattern']}).")

    def paste_pattern():
        tmpl = state["copied_bar"]
        if tmpl is None:
            messagebox.showinfo("Sin patrón copiado", "Primero selecciona un bloque y pulsa 'Copiar patrón'.")
            return
        indices = [int(s) for s in tree.selection() if s.isdigit()] or [state["selected_bar"]]
        count = paste_pattern_to_bars(state["bars"], indices, tmpl)
        refresh_tree()
        load_selected_bar_to_editor()
        status_var.set(f"Patrón pegado en {count} bloque(s).")

    def run_autogen():
        try:
            bpm = float(bpm_var.get())
            delay = float(delay_var.get())
            diff = int(diff_var.get())
            dur = max(state["duration"], float(sec_var.get() or "60"))
        except ValueError:
            messagebox.showerror("Valores inválidos", "Revisa BPM, Delay, Dificultad y Duración.")
            return
        if state["peaks"] and delay <= 0.1:
            delay = detect_beat_delay(state["peaks"], state["peak_dt"], bpm)
        tmpls = state["templates_cache"].get(diff)
        if tmpls is None:
            tmpls = extract_game_chart_templates(None, diff)
        bars = auto_generate_chart(
            dur, bpm, delay, diff, state["peaks"], state["peak_dt"],
            include_rests=include_rests_var.get(), templates=tmpls,
        )
        # Convertir los descansos iniciales 0-0-0-0 en StartDelayTime para que en el juego NO salga Espacio al inicio
        bars, delay = collapse_intro_rests(bars, bpm, delay)
        delay_var.set(f"{delay:.3f}")
        state["bars"] = bars
        state["selected_bar"] = 0
        refresh_tree(keep_selection=False)
        tree.selection_set("0")
        load_selected_bar_to_editor()
        status_var.set(f"Chart auto-generado ({len(bars)} bloques · Delay {delay:.2f}s solo baile al inicio, Dif {diff}).")

    ttk.Button(bar_btns, text="+ Nuevo bloque", command=lambda: add_bar(False)).pack(fill="x", pady=1)
    ttk.Button(bar_btns, text="Duplicar", command=lambda: add_bar(True)).pack(fill="x", pady=1)
    ttk.Button(bar_btns, text="Dividir (÷2)", command=split_selected_bar).pack(fill="x", pady=1)
    mv_row = ttk.Frame(bar_btns)
    mv_row.pack(fill="x", pady=1)
    ttk.Button(mv_row, text="▲", width=4, command=lambda: move_bar(-1)).pack(side="left", expand=True, fill="x", padx=(0, 1))
    ttk.Button(mv_row, text="▼", width=4, command=lambda: move_bar(1)).pack(side="left", expand=True, fill="x", padx=(1, 0))
    cp_row = ttk.Frame(bar_btns)
    cp_row.pack(fill="x", pady=1)
    ttk.Button(cp_row, text="Copiar", width=6, command=copy_pattern).pack(side="left", expand=True, fill="x", padx=(0, 1))
    ttk.Button(cp_row, text="Pegar", width=6, command=paste_pattern).pack(side="left", expand=True, fill="x", padx=(1, 0))
    ttk.Button(bar_btns, text="Eliminar sel.", command=del_bar).pack(fill="x", pady=1)
    ttk.Separator(bar_btns, orient="horizontal").pack(fill="x", pady=4)
    ttk.Checkbutton(bar_btns, text="Con pausas 0-0-0-0", variable=include_rests_var).pack(anchor="w", pady=(0, 2))
    ttk.Button(bar_btns, text="⚡ Auto-generar chart", style="Accent.TButton", command=run_autogen).pack(fill="x", pady=2)

    # Creación con tu propio teclado (flechas reales + ESPACIO) y opción sin flechas ni espacio
    KEY_TO_ARROW_4 = {
        "Left": 1, "a": 1, "A": 1, "j": 1, "J": 1, "1": 1, "z": 1, "Z": 1,
        "Up": 2, "w": 2, "W": 2, "i": 2, "I": 2, "2": 2, "x": 2, "X": 2,
        "Right": 3, "d": 3, "D": 3, "l": 3, "L": 3, "3": 3, "c": 3, "C": 3,
        "Down": 4, "s": 4, "S": 4, "k": 4, "K": 4, "4": 4, "v": 4, "V": 4,
    }
    KEY_TO_ARROW_8 = {
        "Left": 1, "a": 1, "A": 1, "KP_4": 1,
        "Up": 2, "w": 2, "W": 2, "KP_8": 2,
        "Right": 3, "d": 3, "D": 3, "KP_6": 3,
        "Down": 4, "s": 4, "S": 4, "KP_2": 4,
        "q": 5, "Q": 5, "7": 5, "KP_7": 5,
        "e": 6, "E": 6, "9": 6, "KP_9": 6,
        "z": 7, "Z": 7, "1": 7, "KP_1": 7,
        "c": 8, "C": 8, "3": 8, "KP_3": 8,
    }

    def _clear_space_flash():
        state["space_flash"] = False
        redraw_arrow_preview()

    def flash_and_advance_space():
        state["space_flash"] = True
        if state["space_flash_id"] is not None:
            try:
                root.after_cancel(state["space_flash_id"])
            except Exception:
                pass
        state["space_flash_id"] = root.after(280, _clear_space_flash)

        if player.playing:
            bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
            delay = max(0.0, safe_float(delay_var.get(), 0.0))
            pos = player.position_sec()
            times = compute_bar_times(state["bars"], bpm, delay)
            if times and pos >= times[-1][1] - 0.15:
                add_chart_at_pos(pos + 0.05)
        else:
            cur = state["selected_bar"]
            if cur + 1 < len(state["bars"]):
                state["selected_bar"] = cur + 1
            else:
                nb = default_bar(length=int(len_var.get() or 16), m1_beats=(0, 0, 0, 0), bar_index=len(state["bars"]))
                state["bars"].append(nb)
                state["selected_bar"] = len(state["bars"]) - 1
                refresh_tree(keep_selection=False)
            state["kb_slot"] = 0
            tree.selection_set(str(state["selected_bar"]))
            tree.see(str(state["selected_bar"]))
            load_selected_bar_to_editor()
        redraw_arrow_preview(force=True)
        status_var.set(f"ESPACIO pulsado -> Bloque #{state['selected_bar'] + 1} listo (T1).")

    def record_arrow_key(arrow_code: int | None = None):
        mode = arrow_mode_var.get()
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        if player.playing:
            pos = player.position_sec()
            hit = note_slot_from_timestamp(pos, state["bars"], bpm, delay)
            if hit is None:
                idx, new_delay = add_chart_section_at(state["bars"], pos, bpm, delay, beats=(0, 0, 0, 0))
                if abs(new_delay - delay) > 0.002:
                    delay_var.set(f"{new_delay:.3f}")
                refresh_tree(keep_selection=False)
                hit = note_slot_from_timestamp(pos, state["bars"], bpm, safe_float(delay_var.get(), delay))
                slot = hit[1] if hit else 0
            else:
                idx, slot = hit
        else:
            idx = state["selected_bar"]
            slot = state["kb_slot"]

        b = state["bars"][idx]
        state["rec_undo"].append((idx, b["m1"], [list(x) for x in b.get("arrows", [])] if isinstance(b.get("arrows"), list) else None))
        if arrow_code is None:
            arrow_code = random.randint(1, 8 if mode == "8key" else 4)
        bts = record_arrow_in_bar(b, slot, arrow_code, mode=mode)
        if not player.playing and bts[slot] >= 4 and slot < 3:
            state["kb_slot"] = slot + 1
        state["selected_bar"] = idx
        update_single_tree_row(idx)
        tree.selection_set(str(idx))
        load_selected_bar_to_editor()
        redraw_arrow_preview(active_slot=slot, force=True)
        arrow_lbl = ARROW_UNICODE.get(arrow_code, "?")
        status_var.set(f"Tecla {arrow_lbl} grabada en Bloque #{idx + 1} T{slot + 1} -> {'-'.join(str(x) for x in bts)}")

    def set_no_arrows_no_space():
        idx = state["selected_bar"]
        if 0 <= idx < len(state["bars"]):
            b = state["bars"][idx]
            state["rec_undo"].append((idx, b["m1"], [list(x) for x in b.get("arrows", [])] if isinstance(b.get("arrows"), list) else None))
            b.pop("arrows", None)
            if idx == 0 and len(state["bars"]) > 1:
                bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
                delay = max(0.0, safe_float(delay_var.get(), 0.0))
                b["m1"] = 1
                new_bars, new_delay = collapse_intro_rests(state["bars"], bpm, delay)
                state["bars"] = new_bars
                delay_var.set(f"{new_delay:.3f}")
                state["selected_bar"] = 0
                refresh_tree(keep_selection=False)
                tree.selection_set("0")
                load_selected_bar_to_editor()
                status_var.set(f"Intro movida a Delay ({new_delay:.2f}s): en el juego será SOLO BAILE sin barra ni Espacio.")
            else:
                apply_preset((0, 0, 0, 0))
                status_var.set(f"Bloque #{idx + 1} en 0-0-0-0 (sin flechas; en medio de la canción LoveRitmo muestra Espacio al final del compás).")

    def undo_hit():
        if not state["rec_undo"]:
            return
        idx, prev_m1, prev_arrows = state["rec_undo"].pop()
        if 0 <= idx < len(state["bars"]):
            state["bars"][idx]["m1"] = prev_m1
            if prev_arrows is not None:
                state["bars"][idx]["arrows"] = prev_arrows
            else:
                state["bars"][idx].pop("arrows", None)
            state["selected_bar"] = idx
            update_single_tree_row(idx)
            tree.selection_set(str(idx))
            load_selected_bar_to_editor()

    def on_key_hit(event):
        if not record_var.get():
            return
        wcls = event.widget.winfo_class() if event.widget else ""
        if wcls in ("Entry", "TEntry", "TCombobox"):
            return
        sym = event.keysym
        if sym == "space":
            flash_and_advance_space()
            return "break"
        if sym in ("Tab", "ISO_Left_Tab"):
            step_t = -1 if (event.state & 0x1) else 1
            state["kb_slot"] = (state["kb_slot"] + step_t) % 4
            redraw_arrow_preview()
            return "break"
        if sym in ("BackSpace", "Delete", "0"):
            set_no_arrows_no_space()
            return "break"
        kmap = KEY_TO_ARROW_8 if arrow_mode_var.get() == "8key" else KEY_TO_ARROW_4
        if sym in kmap:
            record_arrow_key(kmap[sym])
            return "break"

    root.bind_all("<KeyPress>", on_key_hit)

    ttk.Radiobutton(prev_bar, text="4 Flechas", value="4key", variable=arrow_mode_var, command=redraw_arrow_preview).pack(side="left", padx=(0, 4))
    ttk.Radiobutton(prev_bar, text="8 Flechas", value="8key", variable=arrow_mode_var, command=redraw_arrow_preview).pack(side="left", padx=(0, 6))
    ttk.Button(prev_bar, text="🎲 Variar", command=lambda: (0 <= state["selected_bar"] < len(state["bars"]) and state["bars"][state["selected_bar"]].pop("arrows", None), state.__setitem__("preview_seed", state["preview_seed"] + 1), redraw_arrow_preview(force=True))).pack(side="left", padx=(0, 8))
    ttk.Checkbutton(prev_bar, text="🎹 Crear con teclado (←↑→↓ + Espacio)", variable=record_var, command=redraw_arrow_preview).pack(side="left", padx=(0, 6))
    ttk.Button(prev_bar, text="🚫 Sin flechas ni Espacio", command=set_no_arrows_no_space).pack(side="left", padx=2)
    ttk.Button(prev_bar, text="Deshacer", command=undo_hit).pack(side="left", padx=2)
    ttk.Checkbutton(prev_bar, text="Seguir bloque", variable=follow_play_var).pack(side="left", padx=(6, 0))
    prev_info_lbl.pack(side="right")

    # Reproductor, BPM, Delay y Crear Chart en punto tocado
    def add_chart_at_pos(target_sec: float):
        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        new_idx, new_delay = add_chart_section_at(state["bars"], target_sec, bpm, delay)
        if abs(new_delay - delay) > 0.002:
            delay_var.set(f"{new_delay:.3f}")
        state["selected_bar"] = new_idx
        refresh_tree(keep_selection=False)
        tree.selection_set(str(new_idx))
        tree.see(str(new_idx))
        load_selected_bar_to_editor()
        status_var.set(f"Bloque #{new_idx + 1} listo en {target_sec:.2f}s. Ajusta las notas o pulsa Grabar al ritmo.")

    def on_wave_click(event):
        if state["duration"] <= 0:
            return
        cx = wave_canvas.canvasx(event.x)
        sec = max(0.0, min(state["duration"], cx / zoom_var.get()))
        player.seek(sec)
        _move_wave_playhead(sec)
        pm, ps = divmod(sec, 60)
        dm, ds = divmod(state["duration"], 60)
        pos_lbl.configure(text=f"{int(pm):02d}:{ps:05.2f} / {int(dm):02d}:{ds:05.2f}")

        bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
        delay = max(0.0, safe_float(delay_var.get(), 0.0))
        try:
            times = compute_bar_times(state["bars"], bpm, delay)
        except ValueError:
            times = []
        hit_bar = next((i for i, (t0, t1) in enumerate(times) if t0 <= sec < t1), None)
        if hit_bar is not None and hit_bar != state["selected_bar"]:
            state["selected_bar"] = hit_bar
            tree.selection_set(str(hit_bar))
            tree.see(str(hit_bar))
            load_selected_bar_to_editor()
            redraw_waveform()
        elif hit_bar is None:
            status_var.set(f"Cursor en {sec:.2f}s (zona sin bloques) — pulsa '✚ Añadir chart aquí' o doble clic para agregar bloques aquí.")

    def on_wave_double_click(event):
        if state["duration"] <= 0:
            return
        cx = wave_canvas.canvasx(event.x)
        sec = max(0.0, min(state["duration"], cx / zoom_var.get()))
        player.seek(sec)
        add_chart_at_pos(sec)

    wave_canvas.bind("<Button-1>", on_wave_click)
    wave_canvas.bind("<Double-Button-1>", on_wave_double_click)

    def toggle_play():
        if state["wav_path"] is None:
            messagebox.showinfo("Sin audio", "Primero carga un archivo de audio o una canción del juego.")
            return
        if player.playing:
            player.pause()
        else:
            player.play()
            aid = state.get("tick_after_id")
            if aid is not None:
                try:
                    root.after_cancel(aid)
                except Exception:
                    pass
            state["tick_after_id"] = root.after(15, tick_playhead)

    def stop_audio():
        player.stop()
        state["last_metro_beat"] = -1
        state["active_beat_slot"] = -1
        metro_led.configure(fg="#475569")
        redraw_waveform()
        redraw_arrow_preview(active_slot=-1, play_frac=None)

    def tap_bpm():
        now = time.perf_counter()
        taps = state["tap_times"]
        if taps and (now - taps[-1]) > 2.5:
            taps.clear()
        taps.append(now)
        if len(taps) >= 2:
            diffs = [taps[i] - taps[i - 1] for i in range(max(1, len(taps) - 7), len(taps))]
            avg = sum(diffs) / len(diffs)
            if avg > 0:
                bpm_var.set(f"{60.0 / avg:.1f}")
                refresh_tree()

    def detect_bpm_action():
        if not state["peaks"]:
            messagebox.showinfo("Sin audio", "Carga primero un audio para analizar su BPM.")
            return
        bpm_est = estimate_bpm_from_peaks(state["peaks"], state["peak_dt"])
        d_est = detect_beat_delay(state["peaks"], state["peak_dt"], bpm_est)
        bpm_var.set(f"{bpm_est:.0f}")
        delay_var.set(f"{d_est:.3f}")
        refresh_tree()
        status_var.set(f"Detectado al ritmo: {bpm_est:.0f} BPM · Delay {d_est:.3f}s.")

    def scale_bpm(factor: float):
        bpm = max(20.0, min(300.0, safe_float(bpm_var.get(), 120.0) * factor))
        bpm_var.set(f"{bpm:.1f}")
        refresh_tree()

    def nudge_delay(delta_s: float):
        d = max(0.0, safe_float(delay_var.get(), 0.0) + delta_s)
        delay_var.set(f"{d:.3f}")
        refresh_tree()

    def set_delay_from_playhead():
        delay_var.set(f"{player.position_sec():.3f}")
        refresh_tree()

    ttk.Button(ctrl, text="▶ Play / Pausa", command=toggle_play).pack(side="left", padx=(0, 3))
    ttk.Button(ctrl, text="■ Stop", command=stop_audio).pack(side="left", padx=(0, 4))
    ttk.Checkbutton(ctrl, text="🔁 Bucle", variable=loop_bar_var).pack(side="left", padx=(0, 8))
    ttk.Button(ctrl, text="✚ Añadir chart aquí", style="Accent.TButton", command=lambda: add_chart_at_pos(player.position_sec())).pack(side="left", padx=(0, 8))
    ttk.Button(ctrl, text="♪ Tap BPM", command=tap_bpm).pack(side="left", padx=(0, 2))
    ttk.Button(ctrl, text="⚡ Auto BPM", command=detect_bpm_action).pack(side="left", padx=(0, 2))
    ttk.Button(ctrl, text="÷2", width=3, command=lambda: scale_bpm(0.5)).pack(side="left", padx=1)
    ttk.Button(ctrl, text="×2", width=3, command=lambda: scale_bpm(2.0)).pack(side="left", padx=(1, 6))
    ttk.Button(ctrl, text="⏱ Delay=aquí", command=set_delay_from_playhead).pack(side="left", padx=(0, 2))
    ttk.Button(ctrl, text="-50ms", width=5, command=lambda: nudge_delay(-0.05)).pack(side="left", padx=1)
    ttk.Button(ctrl, text="+50ms", width=5, command=lambda: nudge_delay(0.05)).pack(side="left", padx=(1, 6))
    ttk.Checkbutton(ctrl, text="Metrónomo", variable=metro_var).pack(side="left", padx=(2, 2))
    metro_led.pack(side="left", padx=(0, 6))
    ttk.Label(ctrl, text="Zoom:").pack(side="left")
    ttk.Button(ctrl, text="-", width=2, command=lambda: (zoom_var.set(max(8.0, zoom_var.get() / 1.3)), redraw_waveform(redraw_pcm=True))).pack(side="left", padx=1)
    ttk.Button(ctrl, text="+", width=2, command=lambda: (zoom_var.set(min(140.0, zoom_var.get() * 1.3)), redraw_waveform(redraw_pcm=True))).pack(side="left", padx=1)
    pos_lbl.pack(side="right")

    def _metro_click(downbeat: bool):
        if sys.platform != "win32":
            return
        try:
            import winsound
            winsound.Beep(1040 if downbeat else 740, 24)
        except Exception:
            pass

    def tick_playhead():
        if state["closed"]:
            return
        if state["wav_path"] is not None and player.playing:
            pos = player.position_sec(check_mode=(state["last_metro_beat"] % 4 == 0))
            dur = state["duration"]
            pm, ps = divmod(pos, 60)
            dm, ds = divmod(dur, 60)
            pos_lbl.configure(text=f"{int(pm):02d}:{ps:05.2f} / {int(dm):02d}:{ds:05.2f}")
            _move_wave_playhead(pos)

            bpm = max(20.0, safe_float(bpm_var.get(), 120.0))
            delay = max(0.0, safe_float(delay_var.get(), 0.0))
            beat_pos = (pos - delay) * (bpm / 60.0)
            if beat_pos >= 0:
                cur_beat = int(beat_pos)
                if cur_beat != state["last_metro_beat"]:
                    state["last_metro_beat"] = cur_beat
                    metro_led.configure(fg="#22C55E" if (cur_beat % 4 == 0) else "#38BDF8")
                    if metro_var.get():
                        threading.Thread(target=_metro_click, args=(cur_beat % 4 == 0,), daemon=True).start()
                elif beat_pos - cur_beat > 0.25:
                    metro_led.configure(fg="#475569")

            times = state["bar_times"] or []
            if not times:
                try:
                    times = compute_bar_times(state["bars"], bpm, delay)
                except ValueError:
                    times = []

            if loop_bar_var.get() and 0 <= state["selected_bar"] < len(times):
                bt0, bt1 = times[state["selected_bar"]]
                if pos >= bt1 - 0.04 or pos < bt0 - 0.5:
                    player.seek(bt0)
                    pos = bt0

            active_bar = None
            frac = None
            for i, (t0, t1) in enumerate(times):
                if t0 <= pos < t1:
                    active_bar = i
                    frac = (pos - t0) / max(0.001, t1 - t0)
                    break
            if active_bar is not None:
                slot = max(0, min(3, int(frac * 4.0)))
                state["active_beat_slot"] = slot
                if follow_play_var.get() and active_bar != state["selected_bar"] and not loop_bar_var.get():
                    state["selected_bar"] = active_bar
                    tree.selection_set(str(active_bar))
                    tree.see(str(active_bar))
                    load_selected_bar_to_editor()
                    _move_sel_bar_fast(active_bar)
                    _update_arrow_cursor(frac)
                elif active_bar == state["selected_bar"]:
                    if slot != (state["arrow_sig"][5] if state["arrow_sig"] else -1):
                        redraw_arrow_preview(active_slot=slot, play_frac=frac)
                    else:
                        _update_arrow_cursor(frac)
            state["tick_after_id"] = root.after(55, tick_playhead)
        else:
            state["tick_after_id"] = root.after(240, tick_playhead)

    state["tick_after_id"] = root.after(80, tick_playhead)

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
                state["audio_dirty"] = True
                state["wav_path"] = wav_p
                state["peaks"] = info["peaks"]
                state["peak_dt"] = info["peak_dt"]
                state["duration"] = info["duration"]
                state["pcm_sig"] = None
                sec_var.set(str(int(round(info["duration"]))))
                bpm_est = estimate_bpm_from_peaks(info["peaks"], info["peak_dt"])
                d_est = detect_beat_delay(info["peaks"], info["peak_dt"], bpm_est)
                bpm_var.set(f"{bpm_est:.0f}")
                delay_var.set(f"{d_est:.3f}")
                safe_stem = "".join(c if c.isalnum() or c == "_" else "_" for c in src.stem.lower()).strip("_") or "custom_song"
                file_var.set(f"custom_{safe_stem[:20]}")
                title_var.set(src.stem)
                if next_id is not None:
                    id_var.set(str(next_id))
                    sn_var.set(str(next_id))
                refresh_tree()
                status_var.set(f"Audio cargado ({info['duration']:.1f}s · ~{bpm_est:.0f} BPM · Delay {d_est:.2f}s). Pulsa Auto-generar o usa tu teclado.")

            root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def open_existing_song():
        if not srv_var.get().strip():
            messagebox.showwarning("Falta servidor", "Indica la carpeta de LoveRitmo-Server.")
            return
        try:
            (_, _, _, hdr, rows), ctx = _get_cached_table()
            recs = rows[1:]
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
            state["audio_dirty"] = False
            ff_text = ff_var.get().strip()

            if ff_text and Path(ff_text).is_file():
                status_var.set(f"Cargando audio de {d.get('Title', '')}…")

                def _audio_bg():
                    try:
                        ogg_b = extract_ogg_from_overlay_song(ctx, sid)
                        out_ogg = workdir / "current.ogg"
                        out_wav = workdir / "current.wav"
                        out_ogg.write_bytes(ogg_b)
                        subprocess.run(
                            [str(Path(ff_text)), "-y", "-v", "error", "-i", str(out_ogg), "-ar", "44100", "-ac", "2", str(out_wav)],
                            capture_output=True,
                            timeout=120,
                        )
                        info = analyze_audio_pcm(out_wav, Path(ff_text))
                    except Exception:
                        root.after(0, lambda: status_var.set(f"Editando ID {sid}: {d.get('Title', '')} ({len(state['bars'])} bloques, sin audio)."))
                        return

                    def _done():
                        if state["closed"]:
                            return
                        player.load(out_wav)
                        state["ogg_bytes"] = ogg_b
                        state["wav_path"] = out_wav
                        state["peaks"] = info["peaks"]
                        state["peak_dt"] = info["peak_dt"]
                        state["duration"] = info["duration"]
                        state["pcm_sig"] = None
                        redraw_waveform(redraw_pcm=True)
                        status_var.set(f"Editando ID {sid}: {d.get('Title', '')} ({len(state['bars'])} bloques · {info['duration']:.1f}s).")

                    root.after(0, _done)

                threading.Thread(target=_audio_bg, daemon=True).start()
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
        try:
            m, bars = parse_project_doc(json.loads(Path(src).read_text(encoding="utf-8")))
        except (OSError, ValueError) as err:  # json.JSONDecodeError es un ValueError
            messagebox.showerror("Proyecto inválido", f"No se pudo abrir {Path(src).name}:\n{err}")
            return
        id_var.set(str(m["id"]))
        title_var.set(m["title"])
        singer_var.set(m["singer"])
        diff_var.set(str(m["difficulty"]))
        bpm_var.set(str(m["bpm"]))
        delay_var.set(str(m["start_delay"]))
        sec_var.set(str(m["second"]))
        file_var.set(m["filename"])
        sn_var.set(str(m["sound_source_sn"]))
        state["bars"] = bars
        state["selected_bar"] = 0
        refresh_tree()
        load_selected_bar_to_editor()
        status_var.set(f"Proyecto cargado: {m['title']} ({len(state['bars'])} bloques).")

    def install_to_game():
        srv_text = srv_var.get().strip()
        if not srv_text:
            messagebox.showwarning("Falta carpeta", "Indica la carpeta LoveRitmo-Server.")
            return
        if state["saving"]:
            return
        try:
            meta = current_meta()
        except ValueError as err:
            messagebox.showerror("Valores inválidos", str(err))
            return

        state["saving"] = True
        save_btn.configure(state="disabled")
        status_var.set(f"Guardando chart ID {meta['id']}…")
        bars_snap = [dict(b) for b in state["bars"]]
        ogg_payload = state["ogg_bytes"] if state["audio_dirty"] else None
        tc = state.get("table_cache")
        # Con su firma: save_chart_to_overlay la compara con la musictable actual antes de usarla.
        tbl_snap = (tc[0], tc[1]) if tc is not None else None

        def _save_bg():
            t0 = time.perf_counter()
            try:
                res = save_chart_to_overlay(
                    Path(srv_text),
                    meta,
                    bars_snap,
                    ogg_payload,
                    log=lambda msg: root.after(0, lambda m=msg: status_var.set(m)),
                    cached_table=tbl_snap,
                )
                elapsed = time.perf_counter() - t0
            except Exception as err:
                msg = str(err)
                def _fail():
                    state["saving"] = False
                    save_btn.configure(state="normal")
                    messagebox.showerror("Error al guardar", msg)
                root.after(0, _fail)
                return

            def _ok():
                state["saving"] = False
                state["table_cache"] = None
                save_btn.configure(state="normal")
                threading.Thread(target=_load_assets_bg, args=(srv_text,), daemon=True).start()
                mode = res["mode"]
                if mode not in ("created", "updated"):
                    other = res.get("id")
                    reasons = {
                        "already_installed": f"Ya hay una canción con el mismo título, artista y dificultad (ID {other}).",
                        "repaired": f"Ya hay una canción con el mismo título, artista y dificultad (ID {other}); solo se reparó su audio.",
                        "shared_audio": f"Ya hay una canción con el mismo título, artista y dificultad (ID {other}) y su audio lo usa otra canción.",
                    }
                    status_var.set(f"No se guardó el chart de '{meta['title']}' ({mode}).")
                    messagebox.showwarning(
                        "Chart no guardado",
                        reasons.get(mode, f"El guardado terminó con estado {mode}.")
                        + "\n\nEl chart no se agregó. Abre esa canción con 'Abrir canción del juego…' para editarla, "
                        "o cambia el título, el artista o la dificultad.",
                    )
                    return
                state["audio_dirty"] = False
                # music_porter puede asignar otro ID u otro archivo si estaban ocupados.
                if res.get("id") is not None:
                    id_var.set(str(res["id"]))
                if res.get("filename"):
                    file_var.set(res["filename"])
                status_var.set(f"Guardado '{meta['title']}' (ID {res.get('id', meta['id'])}, {mode}) en {elapsed:.2f}s.")

            root.after(0, _ok)

        threading.Thread(target=_save_bg, daemon=True).start()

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
    save_btn = ttk.Button(btn_row, text="Guardar en el juego", style="Accent.TButton", command=install_to_game)
    save_btn.pack(side="right", padx=(6, 0))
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
