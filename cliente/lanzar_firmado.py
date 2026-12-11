"""Abre el LoveRitmo.exe ORIGINAL (firmado, sin tocar en disco) y le aplica los parches EN MEMORIA.

Prototipo de lo que haria el lanzador: el archivo queda byte por byte igual al de Softnyx (la firma
Authenticode sigue valida) y los mismos cambios de apply_lab_patch.py (modo de login, IP del servidor,
arreglo de la pareja, XIGNCODE apagado y, si se pide, vsync) se escriben en el proceso antes de que
corra su primera instruccion.

  python cliente/lanzar_firmado.py --cliente client-firmado --server-ip 127.0.0.1 [--fps vsync] [-- -windowed]
"""
if __package__ in (None, ""):
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import argparse
import ctypes
import ctypes.wintypes as w
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pefile

from cliente.apply_lab_patch import ORIGINAL_SHA256, patch

CREATE_SUSPENDED = 0x00000004
PAGE_EXECUTE_READWRITE = 0x40
k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
                ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
                ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
                ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


def parches_en_memoria(original, server_ip, fps):
    """Lista [(VA, bytes)] = diferencia entre el original y lo que produce apply_lab_patch.py."""
    data = original.read_bytes()
    with tempfile.TemporaryDirectory() as carpeta:
        copia = Path(carpeta) / "LoveRitmo.exe"
        shutil.copyfile(original, copia)
        manifest = patch(original, copia, server_ip=server_ip, fps=fps)
        parcheado = copia.read_bytes()
    if len(parcheado) != len(data):
        raise ValueError("El parche cambio el tamaño del exe: no se puede llevar a memoria")
    pe = pefile.PE(data=data, fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    if pe.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError("El exe usa ASLR: este prototipo asume base fija")
    tramos, i = [], 0
    while i < len(data):
        if data[i] != parcheado[i]:
            j = i
            while j < len(data) and data[j] != parcheado[j]:
                j += 1
            rva = pe.get_rva_from_offset(i)
            if rva is None:
                raise ValueError(f"Diferencia fuera de las secciones (offset {i:#x})")
            tramos.append((base + rva, parcheado[i:j]))
            i = j
        else:
            i += 1
    return tramos, manifest


def escribir(proceso, va, contenido):
    viejo = w.DWORD()
    if not k32.VirtualProtectEx(proceso, ctypes.c_void_p(va), len(contenido), PAGE_EXECUTE_READWRITE, ctypes.byref(viejo)):
        raise ctypes.WinError(ctypes.get_last_error())
    escritos = ctypes.c_size_t()
    ok = k32.WriteProcessMemory(proceso, ctypes.c_void_p(va), contenido, len(contenido), ctypes.byref(escritos))
    k32.VirtualProtectEx(proceso, ctypes.c_void_p(va), len(contenido), viejo.value, ctypes.byref(w.DWORD()))
    if not ok or escritos.value != len(contenido):
        raise ctypes.WinError(ctypes.get_last_error())
    leido = ctypes.create_string_buffer(len(contenido))
    k32.ReadProcessMemory(proceso, ctypes.c_void_p(va), leido, len(contenido), ctypes.byref(escritos))
    if leido.raw != contenido:
        raise RuntimeError(f"La memoria en {va:#x} no quedo como se escribio")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cliente", type=Path, required=True, help="carpeta con el LoveRitmo.exe ORIGINAL")
    parser.add_argument("--server-ip", default="127.0.0.1")
    parser.add_argument("--fps", choices=("libre", "vsync"), default="vsync")
    parser.add_argument("argumentos", nargs="*", help="argumentos del juego (por ejemplo -windowed)")
    args = parser.parse_args()
    exe = (args.cliente / "LoveRitmo.exe").resolve(strict=True)
    if hashlib.sha256(exe.read_bytes()).hexdigest() != ORIGINAL_SHA256:
        raise SystemExit("El LoveRitmo.exe de esa carpeta no es el original admitido (¿esta parcheado en disco?).")
    tramos, manifest = parches_en_memoria(exe, args.server_ip, args.fps)

    linea = subprocess.list2cmdline([str(exe)] + args.argumentos)
    si = STARTUPINFO(); si.cb = ctypes.sizeof(si)
    pi = PROCESS_INFORMATION()
    if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(linea), None, None, False, CREATE_SUSPENDED,
                              None, str(exe.parent), ctypes.byref(si), ctypes.byref(pi)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for va, contenido in tramos:
            escribir(pi.hProcess, va, contenido)
    except Exception:
        k32.TerminateProcess(pi.hProcess, 1)
        raise
    k32.ResumeThread(pi.hThread)
    k32.CloseHandle(pi.hThread); k32.CloseHandle(pi.hProcess)
    print(json.dumps({"pid": pi.dwProcessId, "exe_sha256": ORIGINAL_SHA256, "exe_en_disco": "original sin tocar",
                      "parches_en_memoria": [{"va": hex(va), "bytes": contenido.hex()} for va, contenido in tramos],
                      "fps": args.fps, "server_ip": args.server_ip}, indent=1))


if __name__ == "__main__":
    main()
