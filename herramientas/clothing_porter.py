"""Gestor visual, importador y empaquetador stand-alone de ropa, trajes y accesorios.

Puede ejecutarse en el repositorio o copiarse junto a un paquete .zip a otra PC:
descifra tablas PARAM (.slk.spak), resuelve mallas (.gb.spak), texturas (.dds.spak),
animaciones/huesos e iconos (.png.spak) con vista previa real en la interfaz.
"""
from __future__ import annotations

import argparse
import ctypes
from functools import lru_cache
import hashlib
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:
    HAS_PIL = False

PACKAGE_SCHEMA = 1
TABLES = {
    1: "itemtable",
    7: "itemtable_acc",
    8: "generalitemtable",
    9: "itemtable_set",
    11: "newcoupleiteminfotable",
}
CLOTHING_KINDS = {
    1: {
        "table": "itemtable",
        "label": "Ropa individual",
        "numeric_cols": {1, 12, 13, 14, 15, 16, 18, 19, 20},
        "orig_max_sn": 12513,
    },
    9: {
        "table": "itemtable_set",
        "label": "Trajes / Conjuntos",
        "numeric_cols": {1, 6, 7, 8, 9, 10, 16, 17, 18, 19, 20, 22, 23, 24},
        "orig_max_sn": 918,
    },
    7: {
        "table": "itemtable_acc",
        "label": "Accesorios",
        "numeric_cols": {1, 12, 13, 14, 15, 16, 18, 19, 20, 30, 31, 32, 33, 34, 35, 36},
        "orig_max_sn": 3992,
    },
}
BODY_FILTER_MAP = {
    "Todos": None,
    "F1 - Mujer 1": "Form_00_Female",
    "F2 - Mujer 2": "Form_01_Female",
    "F3 - Mujer 3": "Form_02_Female",
    "F4 - Niña": "Form_03_Female",
    "M1 - Hombre 1": "Form_00_Male",
    "M2 - Hombre 2": "Form_01_Male",
    "M3 - Hombre 3": "Form_02_Male",
    "M4 - Niño": "Form_03_Male",
    "Común / Unisex": "Common",
}
BODY_SHORT = {
    "Form_00_Female": "F1",
    "Form_01_Female": "F2",
    "Form_02_Female": "F3",
    "Form_03_Female": "F4",
    "Form_00_Male": "M1",
    "Form_01_Male": "M2",
    "Form_02_Male": "M3",
    "Form_03_Male": "M4",
    "Common": "Común",
}
SHOP_CATALOG_VERSION = 4

TABLE_XOR_WORDS = (
    0xED41, 0xF319, 0xF87B, 0xE3D1, 0xDAC3, 0xDB67, 0xD489, 0xC829,
    0xA49B, 0x74A7, 0x5A7F, 0x1AD7, 0x0305, 0xE545, 0xFEE9, 0x5597,
)


# ---------------------------------------------------------------------------
# Utilidades binarias autocontenidas (Blowfish + aceleracion OpenSSL, QPACK, SYLK)
# ---------------------------------------------------------------------------

def _load_libcrypto():
    """Carga libcrypto-3 de Python si existe para acelerar Blowfish ECB en C."""
    for candidate in sorted(Path(sys.prefix).rglob("*libcrypto*.dll")):
        try:
            lib = ctypes.CDLL(str(candidate))
            if hasattr(lib, "BF_ecb_encrypt"):
                lib.BF_ecb_encrypt.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    ctypes.c_int,
                ]
                return lib
        except OSError:
            continue
    return None


_LIBCRYPTO = _load_libcrypto()


class _BFKeyStruct(ctypes.Structure):
    _fields_ = [("P", ctypes.c_uint32 * 18), ("S", ctypes.c_uint32 * 1024)]


class Blowfish:
    """Blowfish ECB estandar con constantes pi leidas del ejecutable del cliente."""

    def __init__(self, executable: Path, key: bytes) -> None:
        data = Path(executable).read_bytes()
        offset = data.find(struct.pack("<II", 0x243F6A88, 0x85A308D3))
        if offset < 0:
            raise ValueError(f"Constantes Blowfish ausentes en {executable}")
        self.p = list(struct.unpack_from("<18I", data, offset))
        self.s = list(struct.unpack_from("<1024I", data, offset + 72))
        if len(key) > 56:
            raise ValueError("La clave Blowfish supera 56 bytes")
        padded = key + bytes(56 - len(key))
        for i in range(18):
            word = 0
            for j in range(4):
                word = (word << 8) | padded[(i * 4 + j) % 56]
            self.p[i] ^= word
        left = right = 0
        for table in (self.p, self.s):
            for index in range(0, len(table), 2):
                left, right = self._encrypt_block(left, right)
                table[index : index + 2] = [left, right]
        self._c_key = None
        if _LIBCRYPTO is not None:
            ck = _BFKeyStruct()
            for i, val in enumerate(self.p):
                ck.P[i] = val
            for i, val in enumerate(self.s):
                ck.S[i] = val
            self._c_key = ck

    def _f(self, value: int) -> int:
        s = self.s
        return (
            (((s[value >> 24] + s[256 + ((value >> 16) & 255)]) & 0xFFFFFFFF)
             ^ s[512 + ((value >> 8) & 255)])
            + s[768 + (value & 255)]
        ) & 0xFFFFFFFF

    def _encrypt_block(self, left: int, right: int) -> tuple[int, int]:
        for index in range(16):
            left ^= self.p[index]
            right ^= self._f(left)
            left, right = right, left
        return right ^ self.p[17], left ^ self.p[16]

    def _run_c(self, data: bytes, enc: int) -> bytes:
        n = len(data)
        if n == 0:
            return b""
        in_buf = (ctypes.c_ubyte * n).from_buffer_copy(data)
        out_buf = (ctypes.c_ubyte * n)()
        ecb = _LIBCRYPTO.BF_ecb_encrypt
        kp = ctypes.addressof(self._c_key)
        bi = ctypes.addressof(in_buf)
        bo = ctypes.addressof(out_buf)
        for off in range(0, n, 8):
            ecb(bi + off, bo + off, kp, enc)
        return bytes(out_buf)

    def encrypt(self, data: bytes) -> bytes:
        if len(data) % 8:
            raise ValueError("La longitud de datos ECB debe ser multiplo de 8")
        if self._c_key is not None:
            return self._run_c(data, 1)
        out = bytearray()
        for left, right in struct.iter_unpack(">II", data):
            out += struct.pack(">II", *self._encrypt_block(left, right))
        return bytes(out)

    def decrypt(self, data: bytes) -> bytes:
        if len(data) % 8:
            raise ValueError("La longitud de datos ECB debe ser multiplo de 8")
        if self._c_key is not None:
            return self._run_c(data, 0)
        out = bytearray()
        s = self.s
        p = self.p
        for left, right in struct.iter_unpack(">II", data):
            for index in range(17, 1, -1):
                left ^= p[index]
                f_val = (
                    (((s[left >> 24] + s[256 + ((left >> 16) & 255)]) & 0xFFFFFFFF)
                     ^ s[512 + ((left >> 8) & 255)])
                    + s[768 + (left & 255)]
                ) & 0xFFFFFFFF
                right ^= f_val
                left, right = right, left
            out += struct.pack(">II", right ^ p[0], left ^ p[1])
        return bytes(out)


def _build_xor_lut() -> tuple[bytes, bytes]:
    lo = bytearray(65536)
    hi = bytearray(65536)
    for idx in range(65536):
        mask = 0
        for bit, word in enumerate(TABLE_XOR_WORDS):
            if idx & (1 << bit):
                mask ^= word
        lo[idx] = mask & 0xFF
        hi[idx] = (mask >> 8) & 0xFF
    return bytes(lo), bytes(hi)


_XOR_LO, _XOR_HI = _build_xor_lut()


def table_xor(data: bytes) -> bytes:
    """XOR reversible utilizado en las tablas PARAM (compatible con music_porter)."""
    counter = int(f"{len(data):032b}"[::-1], 2)
    out = bytearray(data)
    lo, hi = _XOR_LO, _XOR_HI
    for offset in range(0, len(data) - 1, 2):
        idx = counter & 0xFFFF
        out[offset] ^= lo[idx]
        out[offset + 1] ^= hi[idx]
        counter = (counter + 1) & 0xFFFFFFFF
    return bytes(out)


def qpack_entries(path: Path):
    """Itera las entradas de un contenedor QPACK (.spak)."""
    size = Path(path).stat().st_size
    with Path(path).open("rb") as stream:
        header = stream.read(21)
        if len(header) != 21 or header[:6] != b"QPACK\0":
            raise ValueError(f"Cabecera QPACK invalida en {path}")
        count = struct.unpack_from("<I", header, 10)[0]
        table_end = 21 + count * 520
        if table_end > size:
            raise ValueError(f"Directorio QPACK truncado en {path}")
        for index in range(count):
            entry = stream.read(520)
            name = entry[:512].split(b"\0", 1)[0].decode("cp1252", "replace")
            length, offset = struct.unpack_from("<II", entry, 512)
            if not name or ":" in name or ".." in Path(name).parts:
                raise ValueError(f"Nombre de entrada inseguro en indice {index}")
            if offset < table_end or offset + length > size:
                raise ValueError(f"Rango invalido en indice {index}")
            yield {"index": index, "name": name, "offset": offset, "length": length}


def read_member(path: Path, entry: dict) -> bytes:
    with Path(path).open("rb") as stream:
        stream.seek(entry["offset"])
        data = stream.read(entry["length"])
    if len(data) != entry["length"]:
        raise ValueError("Entrada truncada en QPACK")
    return data


def read_qpack_first(path: Path) -> bytes:
    return read_member(path, next(qpack_entries(path)))


def write_atomic(path: Path, payload: bytes | str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    if isinstance(payload, bytes):
        temp.write_bytes(payload)
    else:
        temp.write_text(payload, encoding=encoding, newline="")
    os.replace(temp, path)


def candidate_keys(executable: Path) -> list[bytes]:
    data = Path(executable).read_bytes()
    keys: list[bytes] = []
    for match in re.findall(rb"Lovebeat[\x20-\x7E]{4,16}\x00", data, re.I):
        key = match[:-1]
        if key not in keys:
            keys.append(key)
    if not keys:
        raise ValueError(f"No se encontraron claves PARAM en {executable}")
    return keys


def table_key(executable: Path) -> bytes:
    match = re.search(rb"Lovebeat[\x20-\x7E]{6}\x00", Path(executable).read_bytes())
    if not match:
        raise ValueError(f"Falta la clave de cifrado PARAM en {executable}")
    return match.group(0)[:-1]


def decode_table_text(plain: bytes) -> tuple[str, str]:
    try:
        text = plain.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        text = plain.decode("cp1252", errors="replace")
        encoding = "cp1252"
    text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    return text, encoding


def _cache_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "loveritmo_cloth_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def decode_spak_table(spak_path: Path, executable: Path, use_cache: bool = True) -> tuple[bytearray, str, str]:
    """Descifra .slk.spak y usa cache temporal en disco segun mtime/size para cargas instantaneas."""
    spak_path = Path(spak_path).resolve()
    executable = Path(executable).resolve()
    stat = spak_path.stat()
    cache_key = hashlib.sha256(f"{spak_path}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:24]
    cache_meta = _cache_dir() / f"{cache_key}.json"
    cache_slk = _cache_dir() / f"{cache_key}.slk"
    cache_pfx = _cache_dir() / f"{cache_key}.pfx"
    if use_cache and cache_meta.is_file() and cache_slk.is_file() and cache_pfx.is_file():
        try:
            meta = json.loads(cache_meta.read_text(encoding="utf-8"))
            return bytearray(cache_pfx.read_bytes()), cache_slk.read_text(encoding="utf-8"), meta["encoding"]
        except Exception:
            pass

    entry = next(qpack_entries(spak_path))
    raw_bytes = spak_path.read_bytes()
    prefix = bytearray(raw_bytes[: entry["offset"]])
    payload = read_member(spak_path, entry)
    if len(payload) % 8:
        raise ValueError(f"Longitud cifrada invalida en {spak_path}")
    for key in candidate_keys(executable):
        plain = table_xor(Blowfish(executable, key).decrypt(payload)).rstrip(b"\0")
        text, encoding = decode_table_text(plain)
        if text.startswith("ID;") or "\nC;" in text[:2000]:
            if use_cache:
                try:
                    cache_pfx.write_bytes(prefix)
                    cache_slk.write_text(text, encoding="utf-8", newline="")
                    cache_meta.write_text(json.dumps({"encoding": encoding}), encoding="utf-8")
                except OSError:
                    pass
            return prefix, text, encoding
    raise ValueError(f"No se pudo descifrar la tabla SYLK: {spak_path}")


def encode_table_text(sylk_text: str, encoding: str, label: str) -> bytes:
    """Codifica un texto SYLK saneando caracteres no representables en cp1252 si hiciera falta."""
    try:
        return sylk_text.encode(encoding)
    except UnicodeEncodeError:
        if encoding != "utf-8":
            return sylk_text.encode(encoding, errors="replace")
        raise ValueError(f"No se pudo codificar {label} en {encoding}")


def encode_spak_table(prefix: bytearray, sylk_text: str, executable: Path, encoding: str = "cp1252") -> bytes:
    plain = encode_table_text(sylk_text, encoding, "tabla PARAM")
    plain += bytes((-len(plain)) % 8)
    cipher = Blowfish(executable, table_key(executable))
    encrypted = cipher.encrypt(table_xor(plain))
    if table_xor(cipher.decrypt(encrypted)) != plain:
        raise ValueError("Error de verificacion al cifrar tabla PARAM")
    header = bytearray(prefix)
    struct.pack_into("<I", header, 21 + 512, len(encrypted))
    return bytes(header) + encrypted


# ---------------------------------------------------------------------------
# Lector / escritor SYLK respetando F; (posicionamiento explicito e implicito)
# ---------------------------------------------------------------------------

def _sylk_parts(line: str):
    start = 0
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ";" and not quoted:
            yield line[start:index]
            start = index + 1
    yield line[start:]


def sylk_rows(text: str) -> list[dict[int, str]]:
    """Extrae filas SYLK respetando registros C; y F; con coordenadas X/Y."""
    table: dict[int, dict[int, str]] = {}
    y = x = 0
    placed = False
    for line in text.splitlines():
        if not line.startswith(("C;", "F;")):
            continue
        fields = list(_sylk_parts(line))[1:]
        coordinates = {field[0]: int(field[1:]) for field in fields if re.fullmatch(r"[XY]\d+", field)}
        if line.startswith("F;"):
            if coordinates:
                if "Y" in coordinates:
                    y = coordinates["Y"]
                x = coordinates.get("X", 1 if "Y" in coordinates else x)
                placed = True
            continue
        if "Y" in coordinates:
            y = coordinates["Y"]
        if "X" in coordinates:
            x = coordinates["X"]
        elif "Y" in coordinates:
            x = 1
        elif not placed:
            x += 1
        placed = False
        for field in fields:
            if field.startswith("K"):
                value = field[1:]
                if len(value) >= 2 and value[0] == value[-1] == '"':
                    value = value[1:-1].replace('""', '"')
                table.setdefault(y, {})[x] = value
                break
    return [row for _, row in sorted(table.items())]


def clean_sylk_body(text: str) -> tuple[str, int]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    end_index = None
    max_y = 0
    for idx, line in enumerate(lines):
        if line.startswith(("C;", "F;")):
            for part in line.split(";")[1:]:
                if part.startswith("Y") and part[1:].isdigit():
                    max_y = max(max_y, int(part[1:]))
        elif line.strip() == "E":
            end_index = idx
    if end_index is None:
        raise ValueError("Tabla SYLK sin marca de fin 'E'")
    body = "\r\n".join(lines[:end_index])
    if body and not body.endswith("\r\n"):
        body += "\r\n"
    return body, max_y


def update_sylk_bounds(body: str, total_rows: int, col_count: int) -> str:
    """Actualiza la cabecera B;Y...;X...;D0 0 ... si esta presente."""
    new_b = f"B;Y{total_rows};X{col_count};D0 0 {max(0, total_rows - 1)} {max(0, col_count - 1)}"
    return re.sub(r"^B;Y\d+;X\d+;D0 0 \d+ \d+", new_b, body, count=1, flags=re.MULTILINE)


def format_sylk_row(y_index: int, row: dict[int, str], col_count: int, numeric_cols: set[int]) -> list[str]:
    lines = []
    last_col = col_count
    while last_col > 1 and str(row.get(last_col, "")) == "":
        last_col -= 1
    for col in range(1, last_col + 1):
        val = str(row.get(col, ""))
        val_clean = val.replace("\r", " ").replace("\n", " ").replace("\0", "")
        if col in numeric_cols and val_clean != "" and re.fullmatch(r"-?\d+(\.\d+)?", val_clean):
            cell = f"K{val_clean}"
        else:
            escaped = val_clean.replace('"', '""').replace(";", ";;")
            cell = f'K"{escaped}"'
        prefix = f"C;Y{y_index};X{col};" if col == 1 else f"C;X{col};"
        lines.append(prefix + cell)
    return lines


# Las condiciones que admite la columna byCondition, en el orden del enum del cliente (cargador 0x7fd2c6).
SHOP_CONDITIONS = ("Basic", "Default", "New", "Hot", "SoldOut", "Plus", "Sale",
                   "Discount", "Time", "Discount2", "VIP", "Limited")


def sylk_cells(text: str) -> dict[int, dict[int, tuple[int, str]]]:
    """Fila Y -> columna X -> (numero de linea, valor), en el mismo recorrido que sylk_rows.

    sylk_rows devuelve los valores pero no donde estan: en SYLK las coordenadas X/Y solo aparecen cuando cambian,
    asi que para reescribir una celda suelta hay que rehacer el recorrido guardando el numero de linea. Parte por LF
    y no con splitlines(): las tablas del juego usan LF, traen relleno binario detras de la E final y splitlines()
    cortaria tambien por otros caracteres, con lo que los numeros de linea ya no servirian para rejuntar."""
    cells: dict[int, dict[int, tuple[int, str]]] = {}
    y = x = 0
    placed = False
    for number, raw in enumerate(text.split("\n")):
        line = raw[:-1] if raw.endswith("\r") else raw
        if not line.startswith(("C;", "F;")):
            continue
        fields = list(_sylk_parts(line))[1:]
        coordinates = {field[0]: int(field[1:]) for field in fields if re.fullmatch(r"[XY]\d+", field)}
        if line.startswith("F;"):
            if coordinates:
                if "Y" in coordinates:
                    y = coordinates["Y"]
                x = coordinates.get("X", 1 if "Y" in coordinates else x)
                placed = True
            continue
        if "Y" in coordinates:
            y = coordinates["Y"]
        if "X" in coordinates:
            x = coordinates["X"]
        elif "Y" in coordinates:
            x = 1
        elif not placed:
            x += 1
        placed = False
        for field in fields:
            if field.startswith("K"):
                value = field[1:]
                if len(value) >= 2 and value[0] == value[-1] == '"':
                    value = value[1:-1].replace('""', '"')
                cells.setdefault(y, {})[x] = (number, value)
                break
    return cells


def sylk_replace_cell(line: str, value: str) -> str:
    """Cambia el valor de una celda SYLK y deja igual el resto del registro (mismo escapado que format_sylk_row).

    Conserva el CR final si lo hay: las tablas del juego usan LF, pero el importador escribe las filas nuevas con
    CRLF, asi que una misma tabla puede traer de los dos."""
    end = "\r" if line.endswith("\r") else ""
    fields = list(_sylk_parts(line[:-1] if end else line))
    for index, field in enumerate(fields):
        if index and field.startswith("K"):
            escaped = value.replace("\r", " ").replace("\n", " ").replace('"', '""').replace(";", ";;")
            fields[index] = f'K"{escaped}"'
            return ";".join(fields) + end
    raise ValueError(f"el registro SYLK no tiene celda de valor: {line!r}")


# ---------------------------------------------------------------------------
# Contexto de servidor/cliente, overlays NTFS seguros y catalogo de tienda
# ---------------------------------------------------------------------------

def default_server_root() -> Path | None:
    here = Path(__file__).resolve()
    for candidate in (Path.cwd(), here.parent, here.parents[1]):
        if (candidate / "client" / "MediaPath" / "PARAM").is_dir() or (
            (candidate / "local_settings.json").is_file() and (candidate / "data").is_dir()
        ):
            return candidate
    return None


def find_source_executable(source_root: Path, explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.resolve(strict=True)
    for name in ("LoveSpace.exe", "LoveRitmo.exe"):
        candidate = source_root / name
        if candidate.is_file():
            return candidate.resolve(strict=True)
    raise FileNotFoundError(f"No se encontro LoveSpace.exe ni LoveRitmo.exe en {source_root}")


def load_target_context(target_root: Path) -> dict:
    """Carga el entorno destino (LoveRitmo-Server completo o carpeta de cliente independiente)."""
    target_root = target_root.resolve(strict=True)
    settings_path = target_root / "local_settings.json"
    catalog_path = target_root / "data" / "music-catalog.json"
    game_media_root: Path | None = None
    overlay: Path | None = None
    target_exe: Path | None = None

    if settings_path.is_file():
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        game_root = Path(settings["game_root"])
        if (game_root / "MediaPath").is_dir():
            game_media_root = (game_root / "MediaPath").resolve()
        if catalog_path.is_file():
            mcat = json.loads(catalog_path.read_text(encoding="utf-8-sig"))
            media_root = Path(mcat["media_root"])
            if media_root.is_dir():
                overlay = media_root.resolve()
        for exe_cand in (target_root / "client" / "LoveRitmo.exe", game_root / "LoveRitmo.exe"):
            if exe_cand.is_file():
                target_exe = exe_cand.resolve()
                break

    if overlay is None:
        for cand in (target_root / "client" / "MediaPath", target_root / "MediaPath"):
            if cand.is_dir():
                overlay = cand.resolve()
                break
    if target_exe is None:
        for cand in (target_root / "client" / "LoveRitmo.exe", target_root / "LoveRitmo.exe"):
            if cand.is_file():
                target_exe = cand.resolve()
                break

    if overlay is None or target_exe is None:
        raise FileNotFoundError(
            "No se encontro MediaPath ni LoveRitmo.exe en la carpeta destino indicada."
        )
    is_server = (target_root / "servidor").is_dir() or (target_root / "data").is_dir()
    return {
        "server_root": target_root,
        "is_server": is_server,
        "overlay": overlay,
        "game_media_root": game_media_root,
        "target_exe": target_exe,
    }


def _is_reparse_dir(path: Path) -> bool:
    try:
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & 0x0400) or os.path.islink(path)
    except OSError:
        return False


def _create_junction(dst: Path, target: Path) -> None:
    if sys.platform == "win32":
        import subprocess
        ps = (
            "New-Item -ItemType Junction -Path '"
            + str(dst).replace("'", "''")
            + "' -Target '"
            + str(target).replace("'", "''")
            + "' | Out-Null"
        )
        subprocess.run(["powershell.exe", "-NoProfile", "-Command", ps], check=True, capture_output=True)
    else:
        os.symlink(target, dst, target_is_directory=True)


def ensure_writable_overlay_dir(overlay: Path, rel_dir: Path | str) -> Path:
    """Convierte una cadena de junctions dentro del overlay en carpetas reales sin tocar el original.

    Las carpetas hermanas quedan como junctions hacia su origen; la hoja donde se escribiran
    archivos nuevos enlaza sus archivos existentes por hardlink (o copia) y queda lista para
    anadir nuevos archivos sin ensuciar la instalacion limpia original.
    """
    rel_parts = [p for p in Path(rel_dir).parts if p not in ("", ".")]
    cur = overlay
    for idx, part in enumerate(rel_parts):
        cur = cur / part
        is_leaf = idx == len(rel_parts) - 1
        if not cur.exists():
            cur.mkdir(parents=True, exist_ok=True)
            continue
        if not _is_reparse_dir(cur):
            continue
        real_target = cur.resolve(strict=True)
        # Quitar unicamente el punto de analisis (nunca el contenido del destino).
        os.rmdir(cur)
        cur.mkdir(parents=True, exist_ok=True)
        for entry in os.scandir(real_target):
            dst_entry = cur / entry.name
            src_entry = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                _create_junction(dst_entry, src_entry.resolve())
            elif is_leaf:
                try:
                    os.link(src_entry, dst_entry)
                except OSError:
                    shutil.copy2(src_entry, dst_entry)
            else:
                try:
                    os.link(src_entry, dst_entry)
                except OSError:
                    shutil.copy2(src_entry, dst_entry)
    return cur


def rebuild_shop_catalog(server_root: Path, overlay: Path, target_exe: Path) -> dict | None:
    """Regenera data/shop-items.json y data/avatar-items.json tras editar PARAM."""
    data_dir = server_root / "data"
    if not data_dir.is_dir():
        return None
    data_dir.mkdir(parents=True, exist_ok=True)
    # Leer precios Star si existen
    star_prices: dict[tuple[int, int], list[int]] = {}
    star_spak = overlay / "PARAM" / "starpointpricetable.slk.spak"
    if star_spak.is_file():
        _, star_text, _ = decode_spak_table(star_spak, target_exe, use_cache=True)
        star_tbl = sylk_rows(star_text)
        if star_tbl:
            hdr = star_tbl[0]
            for row in star_tbl[1:]:
                item = {hdr.get(c, str(c)): row.get(c, "") for c in hdr}
                if not item.get("Itemtype", "").isdecimal() or not item.get("Itemindex", "").isdecimal():
                    continue
                cols = ("starprice_day", "starprice_week", "starprice_month", "starPrice_indefinite")
                star_prices[(int(item["Itemtype"]), int(item["Itemindex"]))] = [
                    int(item.get(c, "0") or "0") for c in cols
                ]

    result, avatar = {}, {}
    for kind, name in TABLES.items():
        source = overlay / "PARAM" / f"{name}.slk.spak"
        if not source.is_file():
            continue
        _, text, _ = decode_spak_table(source, target_exe, use_cache=True)
        table = sylk_rows(text)
        if not table:
            continue
        hdr = table[0]
        for row in table[1:]:
            item = {hdr.get(c, str(c)): row.get(c, "") for c in hdr}
            if not item.get("iItemSN", "").isdecimal():
                continue
            sn = int(item["iItemSN"])
            columns = (
                ("iPrice", "iPrice_Week", "iPrice_Month", "iPrice_infinite")
                if kind in (8, 11)
                else ("iPrice_Day", "iPrice_Week", "iPrice_Month", "iPrice_Indefinite")
            )
            record = dict(
                kind=kind,
                sn=sn,
                name=item.get("strItemName", ""),
                gender=item.get("eGender", ""),
                avatar_class=item.get("byClass", ""),
                part=item.get("ePart", ""),
                file=item.get("strFileName", ""),
                sell=item.get("bSellEnable") == "Yes",
                condition=item.get("byCondition", ""),
                currency=item.get("byPriceType", ""),
                dates=item.get("strBuyDate", ""),
                prices=[int(item.get(c, "0") or "0") for c in columns],
                fixed=int(item.get("iFixedPrice", "0") or "0"),
                server_sn=int(item.get("ServerSendSN", "0") or "0") or sn,
                max_quantity=int(item.get("limit_total_quantity", "0") or "0"),
                single_quantity=int(item.get("limit_single_quantity", "0") or "0") or 1,
                minimum_level=int(item.get("limit_level", "0") or "0"),
            )
            if kind == 11:
                record.update(couple_type=item.get("CoupleItemType", ""), wedding=item.get("Wedding") == "1")
            elif kind == 8:
                record["heart"] = item.get("Heart", "No")
            if (kind, sn) in star_prices:
                record["star_prices"] = star_prices[(kind, sn)]
            if record["avatar_class"].endswith(("_Male", "_Female")):
                record["gender"] = record["avatar_class"].rsplit("_", 1)[1]
            if kind == 1:
                avatar[str(sn)] = dict(
                    part=record["part"], **{"class": record["avatar_class"]}, gender=record["gender"]
                )
            result[f"{kind}:{sn}"] = record

    write_atomic(data_dir / "shop-items.json", json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    write_atomic(data_dir / "avatar-items.json", json.dumps(avatar, ensure_ascii=True, separators=(",", ":")))
    write_atomic(data_dir / "shop-items.version", str(SHOP_CATALOG_VERSION), encoding="ascii")
    return {"total": len(result), "avatar": len(avatar)}


# ---------------------------------------------------------------------------
# Indexado y resolucion de archivos 3D, texturas, animaciones e iconos
# ---------------------------------------------------------------------------

class MediaIndex:
    """Indice rapido en memoria de archivos .spak bajo MediaPath (Avatar, Game3D, UI)."""

    def __init__(self, media_root: Path) -> None:
        self.media_root = Path(media_root).resolve()
        self.by_name: dict[str, list[str]] = {}
        self.by_stem_prefix: dict[str, list[str]] = {}
        self.ui_icons: dict[tuple[str, str], str] = {}
        prefix_len = len(str(self.media_root).rstrip("\\/")) + 1

        for top in ("Avatar", "Game3D"):
            root_dir = self.media_root / top
            if not root_dir.is_dir():
                continue
            stack = [str(root_dir)]
            while stack:
                d = stack.pop()
                try:
                    with os.scandir(d) as it:
                        for entry in it:
                            if entry.is_dir(follow_symlinks=True):
                                stack.append(entry.path)
                            else:
                                low = entry.name.lower()
                                if low.endswith(".spak"):
                                    rel = entry.path[prefix_len:]
                                    self.by_name.setdefault(low, []).append(rel)
                                    base_tok = low[:-5].rsplit(".", 1)[0]
                                    self.by_stem_prefix.setdefault(base_tok, []).append(rel)
                                    if "_" in base_tok:
                                        parts = base_tok.split("_")
                                        for i in range(1, len(parts)):
                                            self.by_stem_prefix.setdefault("_".join(parts[:i]), []).append(rel)
                except OSError:
                    continue

        for ui_sub in ("ItemImage", "SetItemImage", "AccItemImage", "Popup/SetItemPopup"):
            ui_dir = self.media_root / "UI" / ui_sub
            if not ui_dir.is_dir():
                continue
            try:
                with os.scandir(ui_dir) as it:
                    for entry in it:
                        if entry.is_file(follow_symlinks=True):
                            low = entry.name.lower()
                            if low.endswith(".spak"):
                                self.ui_icons[(ui_sub, low)] = entry.path[prefix_len:]
            except OSError:
                continue

    def find_by_filename(self, name: str) -> list[Path]:
        return [Path(r) for r in self.by_name.get(name.lower(), ())]

    def find_by_prefix(self, prefix: str) -> list[Path]:
        return [Path(r) for r in self.by_stem_prefix.get(prefix.lower(), ())]

    def find_icon_for(self, kind: int, file_code: str) -> tuple[Path | None, Path | None]:
        fn = file_code.strip().lower()
        if not fn:
            return None, None
        sub = {1: "ItemImage", 9: "SetItemImage", 7: "AccItemImage"}.get(kind, "ItemImage")
        icon = self.ui_icons.get((sub, f"{fn}.png.spak")) or self.ui_icons.get((sub, f"{fn}.tga.spak"))
        if icon is None:
            for alt in ("ItemImage", "SetItemImage", "AccItemImage"):
                icon = self.ui_icons.get((alt, f"{fn}.png.spak"))
                if icon is not None:
                    break
        popup = self.ui_icons.get(("Popup/SetItemPopup", f"{fn}_set.png.spak")) if kind == 9 else None
        return (Path(icon) if icon else None), (Path(popup) if popup else None)


def _embedded_gw_refs(gb_spak: Path) -> list[str]:
    """Extrae referencias .dds/.gb/.ab incrustadas en un modelo GwFileFormat."""
    try:
        raw = read_qpack_first(gb_spak)
    except Exception:
        return []
    refs = []
    seen = set()
    for match in re.findall(rb"[A-Za-z0-9_\\/\.-]+\.(?:dds|tga|gb|ab)", raw, re.I):
        val = Path(match.decode("ascii", "ignore").replace("\\", "/")).name
        low = val.lower()
        if low and low not in seen:
            seen.add(low)
            refs.append(low)
    return refs


def _gender_hint(avatar_class: str, gender: str) -> str | None:
    if avatar_class.endswith("_Female") or gender == "Female":
        return "female"
    if avatar_class.endswith("_Male") or gender == "Male":
        return "male"
    return None


def _pick_prefer_gender(paths: list[Path], g_hint: str | None) -> list[Path]:
    if not paths:
        return []
    if len(paths) == 1 or g_hint is None:
        return paths
    preferred = [p for p in paths if g_hint in [part.lower() for part in p.parts]]
    return preferred or paths


def resolve_item_assets(
    kind: int,
    item: dict[str, str],
    src_index: MediaIndex,
    dst_index: MediaIndex | None = None,
) -> dict:
    """Resuelve todos los archivos necesarios para importar un item (mesh, texturas, bone/ani, UI)."""
    fn = item.get("strFileName", "").strip()
    fn_low = fn.lower()
    g_hint = _gender_hint(item.get("byClass", ""), item.get("eGender", ""))
    collected: list[Path] = []
    seen: set[str] = set()

    def add_rel(rel: Path | None) -> None:
        if rel is None:
            return
        key = str(rel).lower()
        if key not in seen:
            seen.add(key)
            collected.append(rel)

    # 1. Mallas (.gb.spak)
    meshes: list[Path] = []
    for cand_name in (f"{fn_low}.gb.spak", f"{fn_low}_1th.gb.spak", f"{fn_low}_2th.gb.spak"):
        hits = src_index.find_by_filename(cand_name)
        if kind == 9:
            set_hits = [p for p in hits if len(p.parts) >= 2 and p.parts[1].lower() == "set"]
            hits = set_hits or hits
        elif kind == 1:
            mesh_hits = [p for p in hits if len(p.parts) >= 2 and p.parts[1].lower() == "mesh"]
            hits = mesh_hits or hits
        for p in _pick_prefer_gender(hits, g_hint):
            meshes.append(p)
            add_rel(p)

    # 2. Referencias dentro de cada mesh (.dds, .gb, .ab)
    for mrel in meshes:
        full_mesh = src_index.media_root / mrel
        for ref in _embedded_gw_refs(full_mesh):
            ref_spak = f"{ref}.spak"
            hits = src_index.find_by_filename(ref_spak)
            if not hits:
                continue
            picked = _pick_prefer_gender(hits, g_hint)
            for p in picked:
                # Si es una textura de piel compartida (pt_nude_...) y ya existe en destino, no la sobreescribimos
                if ref.startswith("pt_nude_") and dst_index is not None and dst_index.find_by_filename(ref_spak):
                    continue
                if kind == 9:
                    in_set = [x for x in picked if "set" in [part.lower() for part in x.parts]]
                    if in_set and p not in in_set:
                        continue
                add_rel(p)

    # 3. Variantes de textura por prefijo del archivo (ej. colores _beige, _black)
    for rel in src_index.find_by_prefix(fn_low):
        parts_low = [part.lower() for part in rel.parts]
        name_low = rel.name.lower()
        if not name_low.endswith((".dds.spak", ".gb.spak", ".ab.spak")):
            continue
        if kind == 9 and "set" not in parts_low:
            continue
        if g_hint and any(x in parts_low for x in ("male", "female")) and g_hint not in parts_low:
            continue
        if fn_low and (
            name_low.startswith(fn_low + ".") or name_low.startswith(fn_low + "_")
        ):
            add_rel(rel)

    # 4. BoneFilename y AniFilename*
    for col in ("BoneFilename", "AniFilename", "AniFilename_Idle", "AniFilename_Begin", "AniFilename_Walk", "AniFilename_End"):
        val = item.get(col, "").strip().lower()
        if not val or val in ("0", "none", "no"):
            continue
        for ext in (".gb.spak", ".ab.spak"):
            hits = src_index.find_by_filename(f"{val}{ext}")
            for p in _pick_prefer_gender(hits, g_hint):
                if dst_index is None or not dst_index.find_by_filename(f"{val}{ext}"):
                    add_rel(p)

    # 5. Iconos UI
    icon, popup = src_index.find_icon_for(kind, fn)
    add_rel(icon)
    add_rel(popup)

    has_mesh = bool(meshes)
    has_icon = icon is not None
    # Recolores o variaciones que comparten mesh existente en el mismo cliente destino
    reusable_mesh = False
    if not has_mesh and dst_index is not None and dst_index.find_by_filename(f"{fn_low}.gb.spak"):
        reusable_mesh = True

    return {
        "files": collected,
        "icon": icon,
        "popup": popup,
        "has_mesh": has_mesh or reusable_mesh,
        "has_icon": has_icon,
        "meshes": meshes,
    }


# ---------------------------------------------------------------------------
# Lectura de catalogos e importacion / empaquetado de ropa
# ---------------------------------------------------------------------------

def _table_rows_to_records(kind: int, rows_list: list[dict[int, str]]) -> tuple[dict[int, str], list[dict]]:
    if not rows_list:
        return {}, []
    hdr = rows_list[0]
    records = []
    for row in rows_list[1:]:
        d = {hdr.get(c, str(c)): row.get(c, "") for c in hdr}
        sn_str = d.get("iItemSN", "").strip()
        if not sn_str.isdecimal():
            continue
        records.append({
            "kind": kind,
            "sn": int(sn_str),
            "name": d.get("strItemName", ""),
            "file": d.get("strFileName", ""),
            "desc": d.get("strDesc", ""),
            "gender": d.get("eGender", ""),
            "avatar_class": d.get("byClass", ""),
            "part": d.get("ePart", "") or _set_parts_summary(d),
            "condition": d.get("byCondition", ""),
            "currency": d.get("byPriceType", ""),
            "price_perm": d.get("iPrice_Indefinite", "") or d.get("iPrice_Month", "") or "0",
            "sell": d.get("bSellEnable", "") == "Yes",
            "dict": d,
            "row": row,
        })
    return hdr, records


def _set_parts_summary(d: dict[str, str]) -> str:
    slots = [name for col, name in (
        ("ePart_Head", "Head"),
        ("ePart_Face", "Face"),
        ("ePart_Tunic", "Tunic"),
        ("ePart_Pants", "Pants"),
        ("ePart_Shoes", "Shoes"),
    ) if d.get(col) == "1"]
    return "+".join(slots) if slots else "Set"


def load_clothing_catalog(media_root: Path, executable: Path, kind: int) -> tuple[dict[int, str], list[dict], bytearray, str, str]:
    info = CLOTHING_KINDS[kind]
    spak = Path(media_root) / "PARAM" / f"{info['table']}.slk.spak"
    prefix, text, encoding = decode_spak_table(spak, executable)
    rows_list = sylk_rows(text)
    hdr, records = _table_rows_to_records(kind, rows_list)
    return hdr, records, prefix, text, encoding


def backup_param_file(server_root: Path, table_name: str, overlay: Path) -> None:
    src = overlay / "PARAM" / f"{table_name}.slk.spak"
    bdir = server_root / "backups" / "clothing"
    bdir.mkdir(parents=True, exist_ok=True)
    orig = bdir / f"{table_name}.slk.spak.orig"
    if not orig.is_file() and src.is_file():
        shutil.copy2(src, orig)


def _apply_items_to_target(
    target_root: Path,
    kind: int,
    entries: list[dict],
    file_provider,
    *,
    reassign_collisions: bool = True,
    force_new_condition: bool = False,
    log=lambda msg: None,
) -> list[dict]:
    """Inserta filas en la tabla PARAM destino, copia assets en overlay y actualiza shop-items.json."""
    ctx = load_target_context(target_root)
    overlay: Path = ctx["overlay"]
    target_exe: Path = ctx["target_exe"]
    server_root: Path = ctx["server_root"]
    meta = CLOTHING_KINDS[kind]
    table_name = meta["table"]

    dst_hdr, dst_records, dst_prefix, dst_text, dst_encoding = load_clothing_catalog(overlay, target_exe, kind)
    dst_body, dst_max_y = clean_sylk_body(dst_text)

    existing_sns = {rec["sn"] for rec in dst_records}
    existing_files = {rec["file"].strip().lower(): rec for rec in dst_records if rec["file"].strip()}
    next_free_sn = (max(existing_sns) + 1) if existing_sns else 1

    # Detectar tambien nombres de columna para localizar iItemSN y byCondition
    col_by_name = {label: col for col, label in dst_hdr.items()}
    sn_col = col_by_name.get("iItemSN", 1)
    cond_col = col_by_name.get("byCondition")
    sell_col = col_by_name.get("bSellEnable")

    added_lines: list[str] = []
    planned_copies: list[tuple[Path, bytes]] = []
    results: list[dict] = []

    for item_entry in entries:
        orig_sn = int(item_entry["sn"])
        fn = item_entry["file"].strip()
        fn_low = fn.lower()
        name = item_entry["name"]

        # Verificar si exactamente este objeto (por SN + nombre de archivo o por archivo identico) ya existe
        same_file = existing_files.get(fn_low)
        if same_file is not None and same_file["avatar_class"] == item_entry.get("avatar_class", same_file["avatar_class"]):
            log(f"Omitido (ya existe SN {same_file['sn']}): {name} ({fn})")
            results.append({"sn": same_file["sn"], "orig_sn": orig_sn, "name": name, "status": "already_installed"})
            continue

        # Ropa suelta (1): se conserva el SN del paquete (el del cliente donador). El cliente arma un indice SN -> fila
        # que crece hasta el SN mas alto (R 0x007FCCD9: si el SN no entra, agranda a SN+1), asi que los huecos no rompen
        # nada; renumerar en cambio desordena la ropa respecto del donador (20-dic-2026: 21 387 de 22 002 prendas).
        # Conjuntos (9) y accesorios (7) siguen contiguos: los accesorios se leen por [SN-1] (R 0x5f27d2) y los
        # conjuntos no estan verificados.
        new_sn = orig_sn
        collision = orig_sn in existing_sns
        gap = orig_sn != next_free_sn and kind != 1
        if collision or (reassign_collisions and gap):
            if collision and not reassign_collisions:
                log(f"Omitido por colision SN {orig_sn}: {name}")
                results.append({"sn": orig_sn, "orig_sn": orig_sn, "name": name, "status": "collision_skipped"})
                continue
            while next_free_sn in existing_sns:
                next_free_sn += 1
            new_sn = next_free_sn
            next_free_sn += 1
        else:
            next_free_sn = max(next_free_sn, new_sn + 1)
        existing_sns.add(new_sn)

        row_map: dict[int, str] = {int(k): str(v) for k, v in item_entry["row"].items()}
        row_map[sn_col] = str(new_sn)
        if force_new_condition:
            if cond_col:
                row_map[cond_col] = "New"
            if sell_col:
                row_map[sell_col] = "Yes"

        # Recolectar bytes de archivos necesarios sin sobreescribir archivos base distintos
        asset_rels: list[Path] = [Path(p) for p in item_entry["files"]]
        for rel in asset_rels:
            data = file_provider(rel)
            if data is not None:
                planned_copies.append((rel, data))

        dst_max_y += 1
        added_lines.extend(format_sylk_row(dst_max_y, row_map, len(dst_hdr), meta["numeric_cols"]))
        existing_files[fn_low] = {"sn": new_sn, "avatar_class": item_entry.get("avatar_class", "")}

        results.append({
            "sn": new_sn,
            "orig_sn": orig_sn,
            "name": name,
            "file": fn,
            "reassigned": new_sn != orig_sn,
            "files_count": len(asset_rels),
            "status": "imported",
        })
        tag = f"SN {orig_sn} -> {new_sn}" if new_sn != orig_sn else f"SN {new_sn}"
        log(f"Preparado [{tag}]: {name} ({fn}, {len(asset_rels)} archivos)")

    if not added_lines:
        return results

    # Generar tabla SYLK y cifrar antes de escribir en disco
    updated_body = update_sylk_bounds(dst_body, dst_max_y, len(dst_hdr))
    updated_txt = updated_body + "\r\n".join(added_lines) + "\r\nE\r\n"
    spak_bytes = encode_spak_table(dst_prefix, updated_txt, target_exe, dst_encoding)
    plain_bytes = encode_table_text(updated_txt, dst_encoding, table_name)

    backup_param_file(server_root, table_name, overlay)

    # Materializar carpetas destino en overlay de forma segura y copiar assets
    written_dirs: dict[Path, Path] = {}
    copied_seen: set[str] = set()
    for rel, blob in planned_copies:
        rel_norm = Path(rel)
        key = str(rel_norm).lower()
        if key in copied_seen:
            continue
        copied_seen.add(key)
        rel_dir = rel_norm.parent
        if rel_dir not in written_dirs:
            written_dirs[rel_dir] = ensure_writable_overlay_dir(overlay, rel_dir)
        dst_file = written_dirs[rel_dir] / rel_norm.name
        if not dst_file.exists():
            write_atomic(dst_file, blob)

    # Actualizar PARAM al final para que el cliente solo vea items con archivos ya presentes
    param_dir = ensure_writable_overlay_dir(overlay, Path("PARAM"))
    write_atomic(param_dir / f"{table_name}.slk.spak", spak_bytes)

    tables_dir = server_root / "evidence" / "tables"
    if tables_dir.is_dir():
        write_atomic(tables_dir / f"{table_name}.slk", plain_bytes)

    if ctx["is_server"]:
        cat_res = rebuild_shop_catalog(server_root, overlay, target_exe)
        if cat_res:
            log(f"Catalogo regenerado: {cat_res['total']} items en shop-items.json.")

    return results


def sns_que_faltan(target_root: Path, source_root: Path, kind: int, *, source_exe: Path | None = None) -> list[int]:
    """Los SN que el cliente de origen tiene y la tabla del servidor no.

    El overlay se queda atras cuando se reparte un cliente con ropa que nunca se instalo aca. La tienda la dibuja el
    cliente con sus propias tablas, asi que esas prendas se ven igual, pero al comprarlas shop.check las rechaza con
    'tipo_o_item_desconocido': no estan en data/shop-items.json (servidor/juego/shop.py). Devuelve la lista ordenada,
    vacia si no falta ninguna."""
    src_root = Path(source_root).resolve(strict=True)
    src_exe = find_source_executable(src_root, source_exe)
    src_media = (src_root / "MediaPath").resolve(strict=True)
    ctx = load_target_context(target_root)
    _, src_records, _, _, _ = load_clothing_catalog(src_media, src_exe, kind)
    _, dst_records, _, _, _ = load_clothing_catalog(ctx["overlay"], ctx["target_exe"], kind)
    ya_estan = {rec["sn"] for rec in dst_records}
    return sorted({rec["sn"] for rec in src_records} - ya_estan)


def set_clothing_condition(
    target_root: Path,
    kind: int,
    selected_sns: list[int],
    condition: str,
    *,
    log=lambda msg: None,
) -> dict:
    """Cambia byCondition de esas prendas en la tabla del servidor, celda por celda.

    La tienda del cliente no ordena: reparte las prendas en secciones por condicion y dentro de cada seccion las
    deja en el orden de la tabla (analisis/pantalla/tienda_orden.md). Asi que la condicion es lo unico que mueve una
    prenda de sitio, y por eso 22 002 prendas importadas todas con 'Default' caen juntas en un solo bloque.

    Pisar la condicion que una prenda ya tenia tiene dos efectos en el servidor: 'SoldOut' la deja sin vender
    (servidor/juego/shop.py, check) y los cupones filtran por condicion (Condition_Type). Como el catalogo tiene hoy
    1098 prendas en 'SoldOut' a proposito, conviene mirar antes con --solo-ver, que dice cuantas de cada condicion
    se pisarian.

    Solo reescribe la celda byCondition de cada prenda: el resto del archivo queda byte a byte igual. Si alguna
    prenda no tiene esa celda no escribe nada y avisa, para no dejar la tabla a medias. Que prendas merecen 'New' o
    'Hot' es una decision de contenido, no un dato que se pueda deducir: esta funcion ejecuta la lista que le den."""
    if condition not in SHOP_CONDITIONS:
        raise ValueError(f"condicion desconocida: {condition!r}; las validas son {', '.join(SHOP_CONDITIONS)}")
    if kind not in CLOTHING_KINDS:
        raise ValueError(f"tipo de prenda desconocido: {kind}")

    ctx = load_target_context(target_root)
    overlay, target_exe, server_root = ctx["overlay"], ctx["target_exe"], ctx["server_root"]
    table_name = CLOTHING_KINDS[kind]["table"]
    hdr, _records, prefix, text, encoding = load_clothing_catalog(overlay, target_exe, kind)

    by_label = {label: col for col, label in hdr.items()}
    cond_col = by_label.get("byCondition")
    sn_col = by_label.get("iItemSN")
    if cond_col is None or sn_col is None:
        raise ValueError(f"{table_name} no tiene columna iItemSN o byCondition")

    cells = sylk_cells(text)
    lines = text.split("\n")
    by_sn: dict[int, dict[int, tuple[int, str]]] = {}
    for row in cells.values():
        cell = row.get(sn_col)
        if cell and cell[1].isdecimal():
            by_sn[int(cell[1])] = row

    changed: list[int] = []
    already: list[int] = []
    missing: list[int] = []
    without_cell: list[int] = []
    for sn in sorted({int(s) for s in selected_sns}):
        row = by_sn.get(sn)
        if row is None:
            missing.append(sn)
            continue
        cell = row.get(cond_col)
        if cell is None:
            without_cell.append(sn)
            continue
        number, current = cell
        if current == condition:
            already.append(sn)
            continue
        lines[number] = sylk_replace_cell(lines[number], condition)
        changed.append(sn)

    if without_cell:
        raise ValueError(
            f"{len(without_cell)} prendas no tienen celda byCondition (SN {without_cell[:5]}): no se toco nada")

    summary = {
        "tabla": table_name,
        "condicion": condition,
        "cambiadas": len(changed),
        "ya_estaban": len(already),
        "sin_fila": missing[:20],
        "sin_fila_total": len(missing),
    }
    if missing:
        log(f"Aviso: {len(missing)} SN no estan en {table_name} y se saltan (por ejemplo {missing[:5]}).")
    if not changed:
        log("Ninguna prenda que cambiar: ya estaban todas con esa condicion.")
        return summary

    new_text = "\n".join(lines)
    spak_bytes = encode_spak_table(prefix, new_text, target_exe, encoding)
    plain_bytes = encode_table_text(new_text, encoding, table_name)

    backup_param_file(server_root, table_name, overlay)
    param_dir = ensure_writable_overlay_dir(overlay, Path("PARAM"))
    write_atomic(param_dir / f"{table_name}.slk.spak", spak_bytes)

    tables_dir = server_root / "evidence" / "tables"
    if tables_dir.is_dir():
        write_atomic(tables_dir / f"{table_name}.slk", plain_bytes)

    log(f"{len(changed)} prendas de {table_name} pasan a '{condition}' ({len(already)} ya lo estaban).")

    if ctx["is_server"]:
        cat_res = rebuild_shop_catalog(server_root, overlay, target_exe)
        if cat_res:
            log(f"Catalogo regenerado: {cat_res['total']} items en shop-items.json.")

    return summary


def import_clothing_from_client(
    target_root: Path,
    source_root: Path,
    kind: int,
    selected_sns: list[int],
    *,
    source_exe: Path | None = None,
    reassign_collisions: bool = True,
    force_new_condition: bool = False,
    log=lambda msg: None,
) -> list[dict]:
    src_root = Path(source_root).resolve(strict=True)
    src_exe = find_source_executable(src_root, source_exe)
    src_media = (src_root / "MediaPath").resolve(strict=True)
    ctx = load_target_context(target_root)

    log("Indexando tablas y archivos de origen/destino...")
    _, records, _, _, _ = load_clothing_catalog(src_media, src_exe, kind)
    by_sn = {rec["sn"]: rec for rec in records}
    src_idx = MediaIndex(src_media)
    dst_idx = MediaIndex(ctx["overlay"])

    entries = []
    for sn in selected_sns:
        rec = by_sn.get(sn)
        if rec is None:
            continue
        assets = resolve_item_assets(kind, rec["dict"], src_idx, dst_idx)
        entries.append({
            **rec,
            "files": [str(p).replace("\\", "/") for p in assets["files"]],
        })

    def provider(rel: Path) -> bytes | None:
        src_file = (src_media / rel).resolve()
        return src_file.read_bytes() if src_file.is_file() else None

    return _apply_items_to_target(
        target_root,
        kind,
        entries,
        provider,
        reassign_collisions=reassign_collisions,
        force_new_condition=force_new_condition,
        log=log,
    )


def export_clothing_package(
    dest_zip: Path,
    kind: int,
    selected_sns: list[int],
    source_mode: str,
    *,
    source_root: Path | None = None,
    target_root: Path | None = None,
    log=lambda msg: None,
) -> dict:
    """Empaqueta prendas/trajes/accesorios + assets + iconos en un .zip auto-contenido."""
    if source_mode == "client":
        assert source_root is not None
        root = Path(source_root).resolve(strict=True)
        exe = find_source_executable(root)
        media = (root / "MediaPath").resolve(strict=True)
    else:
        assert target_root is not None
        ctx = load_target_context(target_root)
        exe = ctx["target_exe"]
        media = ctx["overlay"]

    _, records, _, _, _ = load_clothing_catalog(media, exe, kind)
    by_sn = {rec["sn"]: rec for rec in records}
    idx = MediaIndex(media)

    manifest_items = []
    asset_files: dict[str, Path] = {}
    for sn in selected_sns:
        rec = by_sn.get(sn)
        if rec is None:
            continue
        assets = resolve_item_assets(kind, rec["dict"], idx, None)
        rel_list = [str(p).replace("\\", "/") for p in assets["files"]]
        for rel_str in rel_list:
            full = (media / rel_str).resolve()
            if full.is_file():
                asset_files[rel_str] = full
        manifest_items.append({
            "kind": kind,
            "sn": rec["sn"],
            "name": rec["name"],
            "file": rec["file"],
            "desc": rec["desc"],
            "gender": rec["gender"],
            "avatar_class": rec["avatar_class"],
            "part": rec["part"],
            "condition": rec["condition"],
            "currency": rec["currency"],
            "price_perm": rec["price_perm"],
            "icon_rel": str(assets["icon"]).replace("\\", "/") if assets["icon"] else "",
            "popup_rel": str(assets["popup"]).replace("\\", "/") if assets["popup"] else "",
            "row": {str(k): v for k, v in rec["row"].items()},
            "files": rel_list,
        })
        log(f"Empaquetado SN {rec['sn']}: {rec['name']} ({len(rel_list)} archivos)")

    manifest = {
        "schema": PACKAGE_SCHEMA,
        "kind": kind,
        "kind_label": CLOTHING_KINDS[kind]["label"],
        "table": CLOTHING_KINDS[kind]["table"],
        "items": manifest_items,
    }
    dest_zip = Path(dest_zip)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = dest_zip.with_name(dest_zip.name + ".tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        for rel_str, src_path in sorted(asset_files.items()):
            zf.write(src_path, f"assets/{rel_str}")
    os.replace(tmp_zip, dest_zip)
    return {
        "package": str(dest_zip),
        "items": len(manifest_items),
        "assets": len(asset_files),
        "bytes": dest_zip.stat().st_size,
    }


def inspect_clothing_package(package_zip: Path, target_root: Path | None = None) -> dict:
    with zipfile.ZipFile(package_zip, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    if manifest.get("schema") != PACKAGE_SCHEMA:
        raise ValueError("Formato de paquete .zip de ropa incompatible.")
    existing_sns: set[int] = set()
    existing_files: set[str] = set()
    if target_root is not None:
        try:
            ctx = load_target_context(target_root)
            _, recs, _, _, _ = load_clothing_catalog(ctx["overlay"], ctx["target_exe"], int(manifest["kind"]))
            existing_sns = {r["sn"] for r in recs}
            existing_files = {r["file"].strip().lower() for r in recs if r["file"].strip()}
        except Exception:
            pass
    for item in manifest["items"]:
        fn_low = item.get("file", "").strip().lower()
        sn = int(item["sn"])
        if fn_low and fn_low in existing_files:
            item["state"] = "Ya instalada"
        elif sn in existing_sns:
            item["state"] = "Colisión SN (se reasignará)"
        else:
            item["state"] = "Nueva"
    return manifest


def import_clothing_package(
    package_zip: Path,
    target_root: Path,
    *,
    reassign_collisions: bool = True,
    force_new_condition: bool = False,
    log=lambda msg: None,
) -> list[dict]:
    with zipfile.ZipFile(package_zip, "r") as zf:
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if manifest.get("schema") != PACKAGE_SCHEMA:
            raise ValueError("Formato de paquete .zip incompatible.")
        kind = int(manifest["kind"])
        blob_cache: dict[str, bytes] = {}
        for name in zf.namelist():
            if name.startswith("assets/"):
                blob_cache[name[len("assets/"):].lower()] = zf.read(name)

    def provider(rel: Path) -> bytes | None:
        return blob_cache.get(str(rel).replace("\\", "/").lower())

    return _apply_items_to_target(
        target_root,
        kind,
        manifest["items"],
        provider,
        reassign_collisions=reassign_collisions,
        force_new_condition=force_new_condition,
        log=log,
    )


# ---------------------------------------------------------------------------
# Interfaz grafica visual con vista previa de items (.png.spak)
# ---------------------------------------------------------------------------

def _bytes_to_tk_photo(png_bytes: bytes, max_size: tuple[int, int] | None = None):
    """Convierte bytes PNG a PhotoImage (redimensionando con Pillow si esta disponible)."""
    import tkinter as tk
    if HAS_PIL:
        im = Image.open(io.BytesIO(png_bytes))
        im.load()
        if max_size is not None:
            im.thumbnail(max_size, Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(im)
    photo = tk.PhotoImage(data=png_bytes)
    if max_size is not None:
        w, h = photo.width(), photo.height()
        scale = max(w // max(1, max_size[0]), h // max(1, max_size[1]), 1)
        if scale > 1:
            photo = photo.subsample(scale, scale)
    return photo


def launch_gui(initial_server: Path | None = None, initial_source: Path | None = None) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("LoveRitmo · Importador Visual y Empaquetador de Ropa")
    root.geometry("1220x780")
    root.minsize(1020, 660)
    root.configure(bg="#F3F5FA")

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure(".", background="#F3F5FA", foreground="#1E293B", font=("Segoe UI", 9))
    style.configure("TLabelframe", background="#FFFFFF", bordercolor="#DCE2EE")
    style.configure("TLabelframe.Label", background="#FFFFFF", foreground="#0F172A", font=("Segoe UI", 9, "bold"))
    style.configure("Card.TFrame", background="#FFFFFF")
    style.configure("TNotebook", background="#F3F5FA", borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 6), font=("Segoe UI", 9, "bold"))
    style.configure("Accent.TButton", background="#2563EB", foreground="#FFFFFF", font=("Segoe UI", 9, "bold"), padding=(10, 5))
    style.map("Accent.TButton", background=[("active", "#1D4ED8"), ("disabled", "#94A3B8")])
    style.configure("Treeview", rowheight=24, background="#FFFFFF", fieldbackground="#FFFFFF")
    style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    detected_server = initial_server or default_server_root()
    detected_source = initial_source or (Path(r"C:\Game\LoveSpace") if Path(r"C:\Game\LoveSpace").is_dir() else None)

    server_var = tk.StringVar(value=str(detected_server) if detected_server else "")
    status_var = tk.StringVar(value="Listo para explorar ropa.")
    busy = {"value": False}

    # --- Cabecera de entorno ---
    top = ttk.LabelFrame(root, text="Tu servidor / cliente destino (LoveRitmo-Server)", padding=10)
    top.pack(fill="x", padx=12, pady=(10, 6))
    ttk.Label(top, text="Carpeta destino:", background="#FFFFFF").grid(row=0, column=0, sticky="w")
    ttk.Entry(top, textvariable=server_var).grid(row=0, column=1, sticky="ew", padx=8)

    def browse_server():
        chosen = filedialog.askdirectory(title="Selecciona LoveRitmo-Server o carpeta del cliente")
        if chosen:
            server_var.set(chosen)
            refresh_status()

    ttk.Button(top, text="Examinar…", command=browse_server).grid(row=0, column=2)
    top.columnconfigure(1, weight=1)

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=12, pady=4)

    # --- Barra de estado + registro ---
    bottom = ttk.Frame(root, padding=(12, 4, 12, 10))
    bottom.pack(fill="x")
    progress = ttk.Progressbar(bottom, mode="indeterminate")
    progress.pack(fill="x", pady=(0, 4))
    ttk.Label(bottom, textvariable=status_var, font=("Segoe UI", 9, "bold")).pack(anchor="w")
    log_box = tk.Text(bottom, height=5, state="disabled", wrap="word", bg="#0F172A", fg="#E2E8F0", font=("Consolas", 9), relief="flat", padx=8, pady=6)
    log_box.pack(fill="x", pady=(4, 0))

    def append_log(message: str) -> None:
        def _write():
            log_box.configure(state="normal")
            log_box.insert("end", message + "\n")
            log_box.see("end")
            log_box.configure(state="disabled")
        root.after(0, _write)

    def refresh_status() -> None:
        text = server_var.get().strip()
        if not text:
            status_var.set("Selecciona la carpeta LoveRitmo-Server.")
            return
        try:
            ctx = load_target_context(Path(text))
            status_var.set(f"Destino listo: {ctx['overlay']}")
        except Exception as err:
            status_var.set(f"Aviso: {err}")

    def run_async(title: str, worker, on_done=None) -> None:
        if busy["value"]:
            messagebox.showinfo("Ocupado", "Espera a que termine la operación actual.")
            return
        busy["value"] = True
        status_var.set(title)
        progress.start(12)

        def target():
            try:
                res = worker()
            except Exception as err:
                msg = str(err)
                append_log(f"ERROR: {msg}")
                root.after(0, lambda msg=msg: (
                    progress.stop(),
                    busy.__setitem__("value", False),
                    status_var.set(f"Error: {msg}"),
                    messagebox.showerror("Error", msg),
                ))
                return

            def finish():
                progress.stop()
                busy["value"] = False
                refresh_status()
                if on_done:
                    on_done(res)

            root.after(0, finish)

        threading.Thread(target=target, daemon=True).start()

    # Cache compartida de iconos PNG en Tk para no re-leer disco
    icon_cache: dict[tuple[str, int, int], object] = {}

    def get_icon_from_media(media_root: Path, rel: Path, size: tuple[int, int]):
        key = (str(media_root / rel), size[0], size[1])
        if key in icon_cache:
            return icon_cache[key]
        try:
            png = read_qpack_first(media_root / rel)
            photo = _bytes_to_tk_photo(png, size)
            icon_cache[key] = photo
            return photo
        except Exception:
            return None

    # =========================================================================
    # Constructor reutilizable de navegador visual (usado en Tab 1 y Tab 2)
    # =========================================================================
    def build_browser_tab(parent_frame, *, is_donor: bool):
        state = {
            "records": [],
            "filtered": [],
            "src_index": None,
            "dst_index": None,
            "dst_files": set(),
            "dst_sns": set(),
            "media_root": None,
            "kind": 9,
            "gallery_page": 0,
            "gallery_page_size": 48,
            "selected_sns": [],
            "card_widgets": {},
            "preview_refs": [],
        }

        kind_var = tk.StringVar(value="Trajes / Conjuntos (9)")
        body_var = tk.StringVar(value="F2 - Mujer 2")
        part_var = tk.StringVar(value="Todas")
        search_var = tk.StringVar()
        only_new_var = tk.BooleanVar(value=True)
        only_valid_var = tk.BooleanVar(value=True)
        force_new_var = tk.BooleanVar(value=True)
        reassign_var = tk.BooleanVar(value=True)
        view_mode_var = tk.StringVar(value="gallery")

        # --- Fila de origen (solo en Tab 1) ---
        if is_donor:
            src_var = tk.StringVar(value=str(detected_source) if detected_source else "")
            row_src = ttk.Frame(parent_frame)
            row_src.pack(fill="x", pady=(0, 6))
            ttk.Label(row_src, text="Cliente donador:").pack(side="left")
            ttk.Entry(row_src, textvariable=src_var).pack(side="left", fill="x", expand=True, padx=6)

            def browse_src():
                chosen = filedialog.askdirectory(title="Selecciona cliente donador (ej. C:\\Game\\LoveSpace)")
                if chosen:
                    src_var.set(chosen)

            ttk.Button(row_src, text="Examinar…", command=browse_src).pack(side="left", padx=(0, 6))
        else:
            src_var = None

        # --- Fila de filtros ---
        flt = ttk.Frame(parent_frame)
        flt.pack(fill="x", pady=(0, 6))
        ttk.Label(flt, text="Categoría:").pack(side="left")
        kind_cb = ttk.Combobox(
            flt,
            textvariable=kind_var,
            state="readonly",
            width=22,
            values=["Trajes / Conjuntos (9)", "Ropa individual (1)", "Accesorios (7)"],
        )
        kind_cb.pack(side="left", padx=(4, 10))

        ttk.Label(flt, text="Cuerpo:").pack(side="left")
        body_cb = ttk.Combobox(
            flt,
            textvariable=body_var,
            state="readonly",
            width=16,
            values=list(BODY_FILTER_MAP.keys()),
        )
        body_cb.pack(side="left", padx=(4, 10))

        ttk.Label(flt, text="Parte:").pack(side="left")
        part_cb = ttk.Combobox(flt, textvariable=part_var, state="readonly", width=13, values=["Todas"])
        part_cb.pack(side="left", padx=(4, 10))

        ttk.Label(flt, text="Buscar:").pack(side="left")
        ttk.Entry(flt, textvariable=search_var).pack(side="left", fill="x", expand=True, padx=(4, 8))

        def load_catalog():
            kind_map = {
                "Trajes / Conjuntos (9)": 9,
                "Ropa individual (1)": 1,
                "Accesorios (7)": 7,
            }
            kind = kind_map[kind_var.get()]
            state["kind"] = kind
            srv_text = server_var.get().strip()
            src_text = src_var.get().strip() if is_donor and src_var else srv_text
            if not src_text:
                messagebox.showwarning("Falta ruta", "Indica la carpeta del cliente.")
                return

            def work():
                if is_donor:
                    sroot = Path(src_text).resolve(strict=True)
                    sexe = find_source_executable(sroot)
                    media = (sroot / "MediaPath").resolve(strict=True)
                else:
                    ctx = load_target_context(Path(src_text))
                    sexe = ctx["target_exe"]
                    media = ctx["overlay"]
                _, recs, _, _, _ = load_clothing_catalog(media, sexe, kind)
                sidx = MediaIndex(media)
                dst_files, dst_sns, didx = set(), set(), None
                if is_donor and srv_text:
                    try:
                        dctx = load_target_context(Path(srv_text))
                        _, drecs, _, _, _ = load_clothing_catalog(dctx["overlay"], dctx["target_exe"], kind)
                        dst_sns = {r["sn"] for r in drecs}
                        dst_files = {r["file"].strip().lower() for r in drecs if r["file"].strip()}
                        didx = MediaIndex(dctx["overlay"])
                    except Exception:
                        pass
                # Marcar disponibilidad rapida (icono y mesh) sin leer cada .gb aun
                for r in recs:
                    fn_low = r["file"].strip().lower()
                    icon, popup = sidx.find_icon_for(kind, fn_low)
                    has_mesh = bool(
                        sidx.find_by_filename(f"{fn_low}.gb.spak")
                        or sidx.find_by_filename(f"{fn_low}_1th.gb.spak")
                        or sidx.find_by_filename(f"{fn_low}_2th.gb.spak")
                        or sidx.by_stem_prefix.get(fn_low)
                    )
                    r["icon_rel"] = icon
                    r["popup_rel"] = popup
                    r["has_icon"] = icon is not None
                    r["has_mesh"] = has_mesh
                    if is_donor:
                        if fn_low and fn_low in dst_files:
                            r["status_tag"] = "Ya existe"
                        elif r["sn"] in dst_sns:
                            r["status_tag"] = "Colisión SN"
                        else:
                            r["status_tag"] = "Nuevo"
                    else:
                        orig_max = CLOTHING_KINDS[kind]["orig_max_sn"]
                        r["status_tag"] = "Importado" if r["sn"] > orig_max else "Original"
                return recs, sidx, didx, dst_files, dst_sns, media

            def done(res):
                recs, sidx, didx, dst_files, dst_sns, media = res
                state["records"] = recs
                state["src_index"] = sidx
                state["dst_index"] = didx
                state["dst_files"] = dst_files
                state["dst_sns"] = dst_sns
                state["media_root"] = media
                parts = sorted({r["part"] for r in recs if r["part"]})
                part_cb["values"] = ["Todas"] + parts
                if part_var.get() not in part_cb["values"]:
                    part_var.set("Todas")
                state["gallery_page"] = 0
                apply_filters()
                append_log(f"Cargados {len(recs)} items ({CLOTHING_KINDS[kind]['label']}) desde {media.parent.name}.")

            run_async("Descifrando catálogo e indexando iconos/mallas…", work, done)

        ttk.Button(flt, text="Cargar catálogo", style="Accent.TButton", command=load_catalog).pack(side="left")

        # --- Barra de opciones + modo de vista ---
        opt = ttk.Frame(parent_frame)
        opt.pack(fill="x", pady=(0, 6))
        only_new_text = "Solo ítems nuevos" if is_donor else "Solo importados (SN > original)"
        ttk.Checkbutton(opt, text=only_new_text, variable=only_new_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(opt, text="Solo completos (con ícono/malla)", variable=only_valid_var).pack(side="left", padx=(0, 10))
        if is_donor:
            ttk.Checkbutton(opt, text="SN secuencial sin huecos (recomendado)", variable=reassign_var).pack(side="left", padx=(0, 10))
            ttk.Checkbutton(opt, text="Marcar 'New' y comprable en tienda", variable=force_new_var).pack(side="left", padx=(0, 10))

        count_lbl = ttk.Label(opt, text="0 mostrados", foreground="#475569")
        count_lbl.pack(side="right")

        ttk.Radiobutton(opt, text="Lista", value="list", variable=view_mode_var).pack(side="right", padx=6)
        ttk.Radiobutton(opt, text="Galería visual", value="gallery", variable=view_mode_var).pack(side="right", padx=4)

        # --- Cuerpo dividido: Izquierda (Lista/Galería) + Derecha (Vista previa detallada) ---
        split = ttk.PanedWindow(parent_frame, orient="horizontal")
        split.pack(fill="both", expand=True)

        left_pane = ttk.Frame(split)
        split.add(left_pane, weight=3)

        right_pane = ttk.LabelFrame(split, text="Vista previa del ítem", padding=10, width=320)
        split.add(right_pane, weight=1)

        # Vista Lista
        list_frame = ttk.Frame(left_pane)
        cols = ("sn", "body", "part", "name", "file", "price", "state")
        tree = ttk.Treeview(list_frame, columns=cols, show="headings", selectmode="extended")
        for cid, label, width in (
            ("sn", "SN", 62),
            ("body", "Cuerpo", 58),
            ("part", "Parte", 95),
            ("name", "Nombre", 240),
            ("file", "Archivo", 125),
            ("price", "Precio", 90),
            ("state", "Estado", 95),
        ):
            tree.heading(cid, text=label)
            tree.column(cid, width=width, anchor="w" if cid in ("name", "file", "part") else "center")
        yscr = ttk.Scrollbar(list_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=yscr.set)
        tree.pack(side="left", fill="both", expand=True)
        yscr.pack(side="right", fill="y")

        # Vista Galeria (cuadricula con iconos reales)
        gallery_outer = ttk.Frame(left_pane)
        gal_nav = ttk.Frame(gallery_outer)
        gal_nav.pack(fill="x", pady=(0, 4))
        page_lbl = ttk.Label(gal_nav, text="Página 1 / 1")
        btn_prev = ttk.Button(gal_nav, text="◀ Anterior")
        btn_next = ttk.Button(gal_nav, text="Siguiente ▶")
        sel_count_lbl = ttk.Label(gal_nav, text="0 seleccionados", foreground="#2563EB", font=("Segoe UI", 9, "bold"))
        btn_prev.pack(side="left")
        btn_next.pack(side="left", padx=4)
        page_lbl.pack(side="left", padx=8)
        sel_count_lbl.pack(side="right")

        gal_canvas = tk.Canvas(gallery_outer, bg="#F8FAFC", highlightthickness=1, highlightbackground="#CBD5E1")
        gal_scroll = ttk.Scrollbar(gallery_outer, orient="vertical", command=gal_canvas.yview)
        gal_inner = ttk.Frame(gal_canvas)
        gal_window = gal_canvas.create_window((0, 0), window=gal_inner, anchor="nw")
        gal_canvas.configure(yscrollcommand=gal_scroll.set)
        gal_canvas.pack(side="left", fill="both", expand=True)
        gal_scroll.pack(side="right", fill="y")
        gal_inner.bind("<Configure>", lambda e: gal_canvas.configure(scrollregion=gal_canvas.bbox("all")))
        gal_canvas.bind("<Configure>", lambda e: gal_canvas.itemconfigure(gal_window, width=e.width))

        def _on_mousewheel(event):
            if view_mode_var.get() == "gallery":
                gal_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        gal_canvas.bind("<MouseWheel>", _on_mousewheel)

        # Panel derecho: preview grande + popup + detalles + acciones
        preview_box = tk.Frame(right_pane, bg="#F1F5F9", height=210, highlightbackground="#CBD5E1", highlightthickness=1)
        preview_box.pack(fill="x", pady=(0, 8))
        preview_box.pack_propagate(False)
        preview_img_lbl = tk.Label(preview_box, bg="#F1F5F9", text="Selecciona un ítem\npara ver su imagen", fg="#64748B", font=("Segoe UI", 9))
        preview_img_lbl.pack(expand=True)

        info_text = tk.Text(right_pane, height=12, wrap="word", bg="#FFFFFF", fg="#1E293B", relief="flat", font=("Segoe UI", 9))
        info_text.pack(fill="both", expand=True, pady=(0, 8))
        info_text.configure(state="disabled")

        act_frame = ttk.Frame(right_pane)
        act_frame.pack(fill="x")

        def update_preview(sn: int | None):
            state["preview_refs"].clear()
            if sn is None:
                preview_img_lbl.configure(image="", text="Selecciona un ítem\npara ver su imagen")
                return
            rec = next((r for r in state["records"] if r["sn"] == sn), None)
            if rec is None:
                return
            media = state["media_root"]
            rel = rec.get("popup_rel") or rec.get("icon_rel")
            photo = get_icon_from_media(media, rel, (180, 180)) if (media and rel) else None
            if photo is not None:
                state["preview_refs"].append(photo)
                preview_img_lbl.configure(image=photo, text="")
            else:
                preview_img_lbl.configure(image="", text="Sin miniatura PNG")

            assets = resolve_item_assets(state["kind"], rec["dict"], state["src_index"], state["dst_index"]) if state["src_index"] else {"files": []}
            lines = [
                f"Nombre: {rec['name']}",
                f"SN: {rec['sn']}   |   Estado: {rec['status_tag']}",
                f"Cuerpo: {rec['avatar_class']} ({BODY_SHORT.get(rec['avatar_class'], rec['avatar_class'])})",
                f"Parte: {rec['part']}   |   Archivo: {rec['file']}",
                f"Precio: {rec['price_perm']} {rec['currency']}  (Cond: {rec['condition']})",
                f"Descripción: {rec['desc']}",
                f"Archivos a copiar ({len(assets['files'])}):",
            ]
            for frel in assets["files"][:12]:
                lines.append(f"  • {frel}")
            if len(assets["files"]) > 12:
                lines.append(f"  … y {len(assets['files']) - 12} más")
            info_text.configure(state="normal")
            info_text.delete("1.0", "end")
            info_text.insert("1.0", "\n".join(lines))
            info_text.configure(state="disabled")

        def update_selection_label():
            sel_count_lbl.configure(text=f"{len(state['selected_sns'])} seleccionados")

        def refresh_card_borders():
            sel_set = set(state["selected_sns"])
            for sn, card in state["card_widgets"].items():
                if sn in sel_set:
                    card.configure(bg="#DBEAFE", highlightbackground="#2563EB", highlightthickness=2)
                else:
                    card.configure(bg="#FFFFFF", highlightbackground="#CBD5E1", highlightthickness=1)

        def on_card_click(sn: int, event=None):
            ctrl = bool(event and (event.state & 0x0004))
            if ctrl:
                if sn in state["selected_sns"]:
                    state["selected_sns"].remove(sn)
                else:
                    state["selected_sns"].append(sn)
            else:
                state["selected_sns"] = [sn]
            refresh_card_borders()
            update_selection_label()
            update_preview(sn)

        def render_gallery():
            for child in gal_inner.winfo_children():
                child.destroy()
            state["card_widgets"].clear()
            items = state["filtered"]
            psize = state["gallery_page_size"]
            total_pages = max(1, (len(items) + psize - 1) // psize)
            state["gallery_page"] = max(0, min(state["gallery_page"], total_pages - 1))
            start = state["gallery_page"] * psize
            chunk = items[start : start + psize]
            page_lbl.configure(text=f"Página {state['gallery_page'] + 1} / {total_pages}  (Ctrl+clic para selección múltiple)")
            cols_n = 4
            media = state["media_root"]
            sel_set = set(state["selected_sns"])
            for idx, r in enumerate(chunk):
                row_i, col_i = divmod(idx, cols_n)
                sn = r["sn"]
                is_sel = sn in sel_set
                card = tk.Frame(
                    gal_inner,
                    bg="#DBEAFE" if is_sel else "#FFFFFF",
                    highlightbackground="#2563EB" if is_sel else "#CBD5E1",
                    highlightthickness=2 if is_sel else 1,
                    width=195,
                    height=138,
                    cursor="hand2",
                )
                card.grid(row=row_i, column=col_i, padx=5, pady=5, sticky="nsew")
                card.grid_propagate(False)
                state["card_widgets"][sn] = card

                img_lbl = tk.Label(card, bg=card["bg"])
                if media and r.get("icon_rel"):
                    ph = get_icon_from_media(media, r["icon_rel"], (68, 68))
                    if ph is not None:
                        img_lbl.configure(image=ph)
                        img_lbl.image = ph
                    else:
                        img_lbl.configure(text="Sin icono", fg="#94A3B8")
                else:
                    img_lbl.configure(text="Sin icono", fg="#94A3B8")
                img_lbl.pack(pady=(6, 2))

                bshort = BODY_SHORT.get(r["avatar_class"], r["avatar_class"])
                title = (r["name"][:22] + "…") if len(r["name"]) > 23 else r["name"]
                txt_lbl = tk.Label(card, text=title, bg=card["bg"], fg="#0F172A", font=("Segoe UI", 8, "bold"))
                txt_lbl.pack()
                sub_color = "#16A34A" if r["status_tag"] in ("Nuevo", "Importado") else "#D97706" if "Colisión" in r["status_tag"] else "#64748B"
                sub_lbl = tk.Label(card, text=f"{bshort} · #{sn} · {r['status_tag']}", bg=card["bg"], fg=sub_color, font=("Segoe UI", 8))
                sub_lbl.pack()

                for w in (card, img_lbl, txt_lbl, sub_lbl):
                    w.bind("<Button-1>", lambda e, s=sn: on_card_click(s, e))

            for c in range(cols_n):
                gal_inner.columnconfigure(c, weight=1)
            gal_canvas.yview_moveto(0)

        def render_list():
            tree.delete(*tree.get_children())
            # Limitar insercion inicial si hay demasiados miles para mantener UI fluida
            for r in state["filtered"][:4000]:
                tree.insert("", "end", iid=str(r["sn"]), values=(
                    r["sn"],
                    BODY_SHORT.get(r["avatar_class"], r["avatar_class"]),
                    r["part"],
                    r["name"],
                    r["file"],
                    f"{r['price_perm']} {r['currency']}",
                    r["status_tag"],
                ))

        def on_tree_select(_event=None):
            sel = [int(x) for x in tree.selection()]
            state["selected_sns"] = sel
            update_selection_label()
            if sel:
                update_preview(sel[0])

        tree.bind("<<TreeviewSelect>>", on_tree_select)

        def switch_view(*_):
            if view_mode_var.get() == "gallery":
                list_frame.pack_forget()
                gallery_outer.pack(fill="both", expand=True)
                render_gallery()
            else:
                gallery_outer.pack_forget()
                list_frame.pack(fill="both", expand=True)
                render_list()

        def apply_filters(*_):
            b_target = BODY_FILTER_MAP.get(body_var.get())
            p_target = part_var.get()
            q = search_var.get().strip().casefold()
            only_new = only_new_var.get()
            only_valid = only_valid_var.get()

            filtered = []
            for r in state["records"]:
                if b_target is not None and r["avatar_class"] != b_target:
                    continue
                if p_target != "Todas" and r["part"] != p_target:
                    continue
                if only_new and r["status_tag"] not in ("Nuevo", "Colisión SN", "Importado"):
                    continue
                if only_valid and not (r.get("has_icon") and r.get("has_mesh")):
                    continue
                if q:
                    blob = f"{r['sn']} {r['name']} {r['file']} {r['desc']} {r['part']}".casefold()
                    if q not in blob:
                        continue
                filtered.append(r)

            state["filtered"] = filtered
            state["gallery_page"] = 0
            count_lbl.configure(text=f"{len(filtered)} mostrados (de {len(state['records'])})")
            switch_view()

        def prev_page():
            if state["gallery_page"] > 0:
                state["gallery_page"] -= 1
                render_gallery()

        def next_page():
            psize = state["gallery_page_size"]
            if (state["gallery_page"] + 1) * psize < len(state["filtered"]):
                state["gallery_page"] += 1
                render_gallery()

        btn_prev.configure(command=prev_page)
        btn_next.configure(command=next_page)

        for var in (body_var, part_var, search_var, only_new_var, only_valid_var):
            var.trace_add("write", apply_filters)
        view_mode_var.trace_add("write", switch_view)
        kind_cb.bind("<<ComboboxSelected>>", lambda _e: load_catalog())

        # Botones de accion
        def select_visible_page():
            if view_mode_var.get() == "gallery":
                sns = list(state["card_widgets"].keys())
            else:
                sns = [int(x) for x in tree.get_children()[:200]]
            state["selected_sns"] = sns
            refresh_card_borders()
            update_selection_label()
            if sns:
                update_preview(sns[0])

        def clear_selection():
            state["selected_sns"] = []
            tree.selection_remove(tree.selection())
            refresh_card_borders()
            update_selection_label()

        def pack_selected():
            sel = list(state["selected_sns"])
            if not sel:
                messagebox.showwarning("Sin selección", "Selecciona uno o más ítems.")
                return
            dest = filedialog.asksaveasfilename(
                title="Guardar paquete de ropa para enviar (.zip)",
                defaultextension=".zip",
                initialfile=f"LoveRitmo-Ropa-{CLOTHING_KINDS[state['kind']]['table']}.zip",
                filetypes=[("Paquete ZIP", "*.zip")],
            )
            if not dest:
                return
            kind = state["kind"]

            def work():
                return export_clothing_package(
                    Path(dest),
                    kind,
                    sel,
                    "client" if is_donor else "overlay",
                    source_root=Path(src_var.get().strip()) if is_donor and src_var else None,
                    target_root=Path(server_var.get().strip()),
                    log=append_log,
                )

            def done(res):
                mb = res["bytes"] / (1024 * 1024)
                messagebox.showinfo(
                    "Paquete creado",
                    f"Empaquetados {res['items']} ítems ({res['assets']} archivos, {mb:.2f} MB) en:\n{res['package']}",
                )

            run_async(f"Empaquetando {len(sel)} ítems…", work, done)

        if is_donor:
            def import_selected():
                sel = list(state["selected_sns"])
                if not sel:
                    messagebox.showwarning("Sin selección", "Selecciona uno o más ítems.")
                    return
                srv_text, src_text = server_var.get().strip(), src_var.get().strip()
                if not srv_text or not src_text:
                    messagebox.showwarning("Faltan rutas", "Indica el servidor destino y el cliente donador.")
                    return
                kind = state["kind"]
                reass = reassign_var.get()
                fnew = force_new_var.get()

                def work():
                    return import_clothing_from_client(
                        Path(srv_text),
                        Path(src_text),
                        kind,
                        sel,
                        reassign_collisions=reass,
                        force_new_condition=fnew,
                        log=append_log,
                    )

                def done(res):
                    imp = sum(1 for r in res if r.get("status") == "imported")
                    messagebox.showinfo("Importación completada", f"Se importaron {imp} ítems correctamente al juego y al catálogo.")
                    load_catalog()

                run_async(f"Importando {len(sel)} ítems al juego…", work, done)

            ttk.Button(act_frame, text="Importar seleccionados al juego", style="Accent.TButton", command=import_selected).pack(fill="x", pady=(0, 4))

        ttk.Button(act_frame, text="Empaquetar seleccionados (.zip)…", command=pack_selected).pack(fill="x", pady=(0, 4))
        row_sel = ttk.Frame(act_frame)
        row_sel.pack(fill="x")
        ttk.Button(row_sel, text="Marcar página", command=select_visible_page).pack(side="left", expand=True, fill="x", padx=(0, 3))
        ttk.Button(row_sel, text="Limpiar", command=clear_selection).pack(side="left", expand=True, fill="x", padx=(3, 0))

        switch_view()

    # Pestaña 1: Donador
    tab_donor = ttk.Frame(notebook, padding=10)
    notebook.add(tab_donor, text="1. Explorar e importar (Cliente donador)")
    build_browser_tab(tab_donor, is_donor=True)

    # Pestaña 2: Overlay actual
    tab_mine = ttk.Frame(notebook, padding=10)
    notebook.add(tab_mine, text="2. Mi cliente (Empaquetar para enviar)")
    build_browser_tab(tab_mine, is_donor=False)

    # Pestaña 3: Importar paquete .zip con vista previa de iconos del ZIP
    tab_zip = ttk.Frame(notebook, padding=10)
    notebook.add(tab_zip, text="3. Instalar paquete (.zip)")

    zip_var = tk.StringVar()
    z_reass_var = tk.BooleanVar(value=True)
    z_fnew_var = tk.BooleanVar(value=True)
    zip_manifest: dict = {"items": []}
    zip_photo_refs: list = []

    row_z = ttk.Frame(tab_zip)
    row_z.pack(fill="x", pady=(0, 6))
    ttk.Label(row_z, text="Paquete .zip:").pack(side="left")
    ttk.Entry(row_z, textvariable=zip_var).pack(side="left", fill="x", expand=True, padx=6)

    z_split = ttk.PanedWindow(tab_zip, orient="horizontal")
    z_split.pack(fill="both", expand=True)
    z_left = ttk.Frame(z_split)
    z_split.add(z_left, weight=3)
    z_right = ttk.LabelFrame(z_split, text="Vista previa del paquete", padding=10, width=320)
    z_split.add(z_right, weight=1)

    zcols = ("sn", "body", "part", "name", "file", "state")
    tree_zip = ttk.Treeview(z_left, columns=zcols, show="headings")
    for cid, label, width in (
        ("sn", "SN", 65),
        ("body", "Cuerpo", 65),
        ("part", "Parte", 95),
        ("name", "Nombre", 240),
        ("file", "Archivo", 125),
        ("state", "Estado", 150),
    ):
        tree_zip.heading(cid, text=label)
        tree_zip.column(cid, width=width, anchor="w" if cid in ("name", "file", "part") else "center")
    zscr = ttk.Scrollbar(z_left, orient="vertical", command=tree_zip.yview)
    tree_zip.configure(yscrollcommand=zscr.set)
    tree_zip.pack(side="left", fill="both", expand=True)
    zscr.pack(side="right", fill="y")

    z_prev_box = tk.Frame(z_right, bg="#F1F5F9", height=200, highlightbackground="#CBD5E1", highlightthickness=1)
    z_prev_box.pack(fill="x", pady=(0, 8))
    z_prev_box.pack_propagate(False)
    z_prev_lbl = tk.Label(z_prev_box, bg="#F1F5F9", text="Elige un ítem del ZIP", fg="#64748B")
    z_prev_lbl.pack(expand=True)
    z_info = tk.Text(z_right, height=10, wrap="word", bg="#FFFFFF", fg="#1E293B", relief="flat", font=("Segoe UI", 9))
    z_info.pack(fill="both", expand=True, pady=(0, 8))
    z_info.configure(state="disabled")

    def on_zip_select(_e=None):
        sel = tree_zip.selection()
        if not sel:
            return
        idx = int(sel[0])
        item = zip_manifest["items"][idx]
        zip_photo_refs.clear()
        rel = item.get("popup_rel") or item.get("icon_rel")
        shown = False
        if rel and zip_var.get().strip():
            try:
                with zipfile.ZipFile(zip_var.get().strip(), "r") as zf:
                    raw = zf.read(f"assets/{rel}")
                if raw.startswith(b"QPACK\0"):
                    length, offset = struct.unpack_from("<II", raw, 21 + 512)
                    png = raw[offset : offset + length]
                    ph = _bytes_to_tk_photo(png, (175, 175))
                    zip_photo_refs.append(ph)
                    z_prev_lbl.configure(image=ph, text="")
                    shown = True
            except Exception:
                pass
        if not shown:
            z_prev_lbl.configure(image="", text="Sin miniatura PNG")
        z_info.configure(state="normal")
        z_info.delete("1.0", "end")
        z_info.insert(
            "1.0",
            f"Nombre: {item['name']}\n"
            f"SN paquete: {item['sn']}  |  Estado: {item.get('state', '')}\n"
            f"Cuerpo: {item['avatar_class']}  |  Parte: {item['part']}\n"
            f"Archivo: {item['file']}  ({len(item.get('files', []))} recursos)",
        )
        z_info.configure(state="disabled")

    tree_zip.bind("<<TreeviewSelect>>", on_zip_select)

    def inspect_zip(path_str: str):
        srv = Path(server_var.get().strip()) if server_var.get().strip() else None

        def work():
            return inspect_clothing_package(Path(path_str), srv)

        def done(manifest):
            zip_manifest.clear()
            zip_manifest.update(manifest)
            tree_zip.delete(*tree_zip.get_children())
            for idx, item in enumerate(manifest["items"]):
                tree_zip.insert("", "end", iid=str(idx), values=(
                    item["sn"],
                    BODY_SHORT.get(item["avatar_class"], item["avatar_class"]),
                    item["part"],
                    item["name"],
                    item["file"],
                    item.get("state", "Nueva"),
                ))
            append_log(f"Paquete cargado ({manifest.get('kind_label')}): {len(manifest['items'])} ítems.")

        run_async("Leyendo paquete .zip…", work, done)

    def browse_zip():
        chosen = filedialog.askopenfilename(title="Selecciona paquete .zip de ropa", filetypes=[("Paquete ZIP", "*.zip")])
        if chosen:
            zip_var.set(chosen)
            inspect_zip(chosen)

    ttk.Button(row_z, text="Elegir .zip…", command=browse_zip).pack(side="left")

    ttk.Checkbutton(z_right, text="SN secuencial sin huecos (recomendado)", variable=z_reass_var).pack(anchor="w")
    ttk.Checkbutton(z_right, text="Marcar 'New' y comprable", variable=z_fnew_var).pack(anchor="w", pady=(0, 6))

    def install_zip():
        zp = zip_var.get().strip()
        sp = server_var.get().strip()
        if not zp or not sp:
            messagebox.showwarning("Faltan datos", "Elige el paquete .zip y la carpeta destino.")
            return

        def work():
            return import_clothing_package(
                Path(zp),
                Path(sp),
                reassign_collisions=z_reass_var.get(),
                force_new_condition=z_fnew_var.get(),
                log=append_log,
            )

        def done(res):
            imp = sum(1 for r in res if r.get("status") == "imported")
            skp = sum(1 for r in res if r.get("status") == "already_installed")
            messagebox.showinfo("Instalación completada", f"Importados: {imp}\nOmitidos (ya existían): {skp}")
            inspect_zip(zp)

        run_async("Instalando paquete .zip de ropa…", work, done)

    ttk.Button(z_right, text="Instalar paquete en el juego", style="Accent.TButton", command=install_zip).pack(fill="x")

    refresh_status()
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Gestor visual e importador de ropa para LoveRitmo-Server")
    sub = parser.add_subparsers(dest="command")

    p_gui = sub.add_parser("gui", help="Abrir interfaz grafica visual")
    p_gui.add_argument("--server", type=Path)
    p_gui.add_argument("--source", type=Path)

    p_imp = sub.add_parser("import-client", help="Importar items desde un cliente donador (LoveSpace)")
    p_imp.add_argument("--server", type=Path, required=True)
    p_imp.add_argument("--source", type=Path, required=True)
    p_imp.add_argument("--kind", type=int, choices=[1, 7, 9], required=True)
    p_imp.add_argument("--sn", type=int, nargs="+")
    p_imp.add_argument("--faltantes", action="store_true",
                       help="Importar las que al servidor le falten, en vez de dar los numeros con --sn")
    p_imp.add_argument("--solo-ver", action="store_true",
                       help="Decir cuales son y terminar, sin escribir nada")
    p_imp.add_argument("--tanda", type=int, default=500, metavar="N",
                       help="Cuantas prendas por pasada (500). Los archivos de cada pasada se juntan en memoria "
                            "antes de escribirlos, asi que de golpe no caben miles")
    p_imp.add_argument("--no-reassign", action="store_true")
    p_imp.add_argument("--force-new", action="store_true")

    p_cond = sub.add_parser("condicion", help="Cambiar la condicion (seccion de la tienda) de unas prendas")
    p_cond.add_argument("--server", type=Path, required=True)
    p_cond.add_argument("--kind", type=int, choices=[1, 7, 9], required=True)
    p_cond.add_argument("--poner", required=True, choices=list(SHOP_CONDITIONS),
                        help="Condicion a escribir: es lo que decide en que seccion de la tienda sale la prenda")
    cual = p_cond.add_mutually_exclusive_group(required=True)
    cual.add_argument("--sn", type=int, nargs="+", help="Los numeros exactos")
    cual.add_argument("--ultimos", type=int, metavar="N",
                      help="Las N ultimas instaladas (las de SN mas alto): la tienda ya las deja al final de su "
                           "seccion, asi que son las que tiene sentido marcar como novedad")
    cual.add_argument("--desde-sn", type=int, metavar="SN", help="Todas de ese numero en adelante")
    p_cond.add_argument("--solo-ver", action="store_true", help="Decir cuantas serian y terminar, sin escribir nada")

    p_exp = sub.add_parser("export-zip", help="Empaquetar items en un .zip")
    p_exp.add_argument("--out", type=Path, required=True)
    p_exp.add_argument("--kind", type=int, choices=[1, 7, 9], required=True)
    p_exp.add_argument("--sn", type=int, nargs="+", required=True)
    p_exp.add_argument("--from", dest="from_mode", choices=["client", "overlay"], required=True)
    p_exp.add_argument("--source", type=Path)
    p_exp.add_argument("--server", type=Path)

    p_izip = sub.add_parser("import-zip", help="Instalar un paquete .zip")
    p_izip.add_argument("--zip", type=Path, required=True)
    p_izip.add_argument("--server", type=Path, required=True)
    p_izip.add_argument("--no-reassign", action="store_true")
    p_izip.add_argument("--force-new", action="store_true")

    args = parser.parse_args()
    if args.command in (None, "gui"):
        return launch_gui(getattr(args, "server", None), getattr(args, "source", None))
    if args.command == "condicion":
        ctx = load_target_context(args.server)
        _, records, _, _, _ = load_clothing_catalog(ctx["overlay"], ctx["target_exe"], args.kind)
        actual = {rec["sn"]: rec["condition"] for rec in records}
        if args.sn:
            sns = sorted({int(s) for s in args.sn})
        elif args.ultimos is not None:
            if args.ultimos < 1:
                parser.error("--ultimos tiene que ser 1 o mas")
            sns = sorted(actual)[-args.ultimos:]
        else:
            sns = sorted(sn for sn in actual if sn >= args.desde_sn)
        if not sns:
            print("Ninguna prenda seleccionada: no hay nada que hacer.")
            return 0
        if args.solo_ver:
            # Que condicion tienen ahora: 'SoldOut' significa que alguien las saco de la venta a proposito.
            cuenta: dict[str, int] = {}
            for sn in sns:
                tiene = actual.get(sn, "(no esta en la tabla)")
                cuenta[tiene] = cuenta.get(tiene, 0) + 1
            print(json.dumps({"tipo": args.kind, "condicion": args.poner, "prendas": len(sns),
                              "sn_primero": sns[0], "sn_ultimo": sns[-1],
                              "condicion_actual": dict(sorted(cuenta.items(), key=lambda kv: -kv[1]))},
                             ensure_ascii=False, indent=2))
            return 0
        res = set_clothing_condition(args.server, args.kind, sns, args.poner, log=print)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.command == "import-client":
        if bool(args.sn) == bool(args.faltantes):
            parser.error("import-client necesita --sn o --faltantes, y no las dos a la vez")
        sns = args.sn or sns_que_faltan(args.server, args.source, args.kind)
        if not sns:
            print("Al servidor no le falta ninguna prenda de ese tipo: no hay nada que hacer.")
            return 0
        if args.faltantes:
            print(f"Al servidor le faltan {len(sns)} prendas del tipo {args.kind}.")
        if args.solo_ver:
            print(json.dumps({"tipo": args.kind, "faltan": len(sns), "sn": sns}, ensure_ascii=False))
            return 0
        if args.tanda < 1:
            parser.error("--tanda tiene que ser 1 o mas")
        # Por tandas: _apply_items_to_target junta en memoria los archivos de todo lo que le pasen antes de escribir
        # ninguno, y la ropa que le falta a un servidor puede pesar gigas (22 002 prendas = 2,7 GB medidos el
        # 23-dic-2026). Cada tanda deja el overlay y el catalogo completos, asi que cortar a medias no rompe nada.
        res = []
        tandas = -(-len(sns) // args.tanda)
        for numero, desde in enumerate(range(0, len(sns), args.tanda), 1):
            trozo = sns[desde:desde + args.tanda]
            if tandas > 1:
                print(f"--- tanda {numero} de {tandas}: {len(trozo)} prendas (SN {trozo[0]} a {trozo[-1]}) ---")
            res.extend(import_clothing_from_client(
                args.server,
                args.source,
                args.kind,
                trozo,
                reassign_collisions=not args.no_reassign,
                force_new_condition=args.force_new,
                log=print,
            ))
        if len(res) > 50:
            cuenta: dict[str, int] = {}
            for r in res:
                estado = r.get("status", "?")
                cuenta[estado] = cuenta.get(estado, 0) + 1
            print(json.dumps({"prendas": len(res), "por_estado": cuenta}, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.command == "export-zip":
        res = export_clothing_package(
            args.out,
            args.kind,
            args.sn,
            args.from_mode,
            source_root=args.source,
            target_root=args.server,
            log=print,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.command == "import-zip":
        res = import_clothing_package(
            args.zip,
            args.server,
            reassign_collisions=not args.no_reassign,
            force_new_condition=args.force_new,
            log=print,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
