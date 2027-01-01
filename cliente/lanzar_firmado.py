"""Abre el LoveRitmo.exe ORIGINAL (firmado, sin tocar en disco) y le aplica los parches EN MEMORIA.

Prototipo de lo que haria el lanzador: el archivo queda byte por byte igual al de Softnyx (la firma
Authenticode sigue valida) y los mismos cambios de apply_lab_patch.py (modo de login, IP del servidor,
arreglo de la pareja, XIGNCODE apagado y, si se pide, vsync) se escriben en el proceso antes de que
corra su primera instruccion.

  python cliente/lanzar_firmado.py --cliente client-firmado --server-ip 127.0.0.1 [--fps vsync] [-- -windowed]
  python cliente/lanzar_firmado.py --cliente client-plana --musica plana -- -windowed   (documentacion/MUSICA_SIN_LLAVES.md)
  python cliente/lanzar_firmado.py --cliente client-firmado --teclas izq=A,arr=W,der=D,aba=S,esp=Espacio -- -windowed   (documentacion/TECLAS.md)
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

from cliente.apply_lab_patch import ORIGINAL_SHA256, PUERTO_DE_FABRICA, patch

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


def parches_en_memoria(original, server_ip, fps, resolucion="original", interfaz="wide", ventana=None, musica="cifrada", teclas=None, server_port=PUERTO_DE_FABRICA):
    """(tramos [(VA, bytes)], bloques [(VA, tamano, bytes)], manifiesto): la diferencia entre el original y lo que
    produce apply_lab_patch.py. Los bloques de pantalla libre, teclas y pantallas del inicio van en huecos del propio exe
    (cliente/huecos.py; el del inicio, en la cola de .data que no esta en el archivo, sale de los "bytes" de su cambio);
    el HUD `.lrwide` sigue en una seccion nueva despues del exe."""
    data = original.read_bytes()
    with tempfile.TemporaryDirectory() as carpeta:
        copia = Path(carpeta) / "LoveRitmo.exe"
        shutil.copyfile(original, copia)
        fin = pefile.PE(data=data, fast_load=True).OPTIONAL_HEADER.SizeOfImage
        rva_64k = (fin + 0xFFFF) & ~0xFFFF  # VirtualAllocEx reserva en bloques de 64 KB
        manifest = patch(original, copia, resolution=resolucion, server_ip=server_ip, fps=fps, hud_section_rva=rva_64k, interface=interfaz, window=ventana, musica=musica, teclas=teclas, server_port=server_port)
        parcheado = copia.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    if pe.OPTIONAL_HEADER.DllCharacteristics & 0x40:
        raise ValueError("El exe usa ASLR: este prototipo asume base fija")
    con_hueco = [e for e in [manifest["display"], *manifest["changes"]] if "hueco" in e]
    en_huecos = [e["hueco"] for e in con_hueco]
    nuevas = []
    for e in con_hueco:
        va, tamano = e["hueco"]
        rva = va - base
        en_archivo = rva + tamano <= pe.OPTIONAL_HEADER.SizeOfHeaders or any(
            s.VirtualAddress <= rva and rva + tamano <= s.VirtualAddress + s.SizeOfRawData for s in pe.sections)
        if not en_archivo:
            # Cola de la seccion que no esta en el archivo (huecos.LOGO): el cambio trae sus bytes.
            contenido = bytes.fromhex(e["bytes"])
            if len(contenido) != tamano:
                raise ValueError(f"El bloque de {va:#x} no trae sus {tamano} bytes")
        else:
            offset = pe.get_offset_from_rva(va - base)
            contenido = parcheado[offset:offset + tamano]
        nuevas.append((va, tamano, contenido))
    # Secciones NUEVAS (el parche panoramico agrega .lrwide al final): se reservan en el proceso.
    if len(parcheado) != len(data):
        nombres = {s.Name for s in pe.sections}
        for s in pefile.PE(data=parcheado, fast_load=True).sections:
            if s.Name not in nombres:
                cuerpo = parcheado[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData]
                nuevas.append((base + s.VirtualAddress, max(s.Misc_VirtualSize, len(cuerpo)), cuerpo))
    # Las cabeceras (tabla de secciones, SizeOfImage...) solo importan al cargador: no se copian.
    cabeceras = pe.OPTIONAL_HEADER.SizeOfHeaders
    tramos, i = [], cabeceras
    while i < len(data):
        if data[i] != parcheado[i]:
            j = i
            while j < len(data) and data[j] != parcheado[j]:
                j += 1
            rva = pe.get_rva_from_offset(i)
            if rva is None:
                raise ValueError(f"Diferencia fuera de las secciones (offset {i:#x})")
            if not any(va <= base + rva < va + tamano for va, tamano in en_huecos):
                tramos.append((base + rva, parcheado[i:j]))
            i = j
        else:
            i += 1
    return tramos, nuevas, manifest


def revisar_musica_plana(cliente):
    """Con --musica plana el cliente lee el .snb tal cual: tiene que ser un Ogg completo (empieza con OggS).
    Con la carpeta recifrada de siempre no sonaria ninguna cancion. Devuelve (planos, los que no lo son)."""
    bkg = cliente / "MediaPath" / "Sound" / "BKG"
    planos, otros = 0, []
    for archivo in sorted(bkg.glob("*.snb")) if bkg.is_dir() else []:
        with archivo.open("rb") as f:
            if f.read(4) == b"OggS":
                planos += 1
            else:
                otros.append(archivo.name)
    return planos, otros


def en_el_exe(proceso, va, tamano):
    """Deja usable (codigo y datos) un hueco del propio exe: esa memoria ya es del juego, no se reserva nada."""
    if not k32.VirtualProtectEx(proceso, ctypes.c_void_p(va), tamano, PAGE_EXECUTE_READWRITE, ctypes.byref(w.DWORD())):
        raise ctypes.WinError(ctypes.get_last_error())


def reservar(proceso, va, tamano, contenido):
    MEM_COMMIT_RESERVE = 0x3000
    k32.VirtualAllocEx.restype = ctypes.c_void_p
    k32.VirtualAllocEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
    obtenido = k32.VirtualAllocEx(proceso, ctypes.c_void_p(va), tamano, MEM_COMMIT_RESERVE, PAGE_EXECUTE_READWRITE)
    if obtenido != va:
        raise RuntimeError(f"No se pudo reservar la seccion nueva en {va:#x} (obtenido {obtenido})")
    escribir(proceso, va, contenido)


def aplicar(proceso, tramos, nuevas):
    """Escribe en el proceso (suspendido) lo que devuelve parches_en_memoria."""
    for va, tamano, contenido in nuevas:
        if va < FIN_DEL_EXE:
            en_el_exe(proceso, va, tamano)
            escribir(proceso, va, contenido)
        else:
            reservar(proceso, va, tamano, contenido)
    for va, contenido in tramos:
        escribir(proceso, va, contenido)


ENTRADA = 0x00A3DD9B                   # punto de entrada del exe: call 0xa51128 / jmp 0xa3dbbb
ENTRADA_ORIGINAL = bytes.fromhex("e888330100")
LOADLIBRARYW_IAT = 0x00AC82D4
FIN_DEL_EXE = 0x00DA2000               # 0x400000 + SizeOfImage


def cargar_dll_al_arrancar(proceso, dll):
    """El exe carga `dll` antes que nada: la primera llamada del punto de entrada pasa por un trampolin
    que hace LoadLibraryW (por la tabla de importaciones del propio exe) y sigue con la llamada original."""
    import struct
    k32.VirtualAllocEx.restype = ctypes.c_void_p
    k32.VirtualAllocEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
    base = k32.VirtualAllocEx(proceso, None, 0x1000, 0x3000, PAGE_EXECUTE_READWRITE)
    if not base or base > 0x7FFF0000:
        raise RuntimeError("No se pudo reservar memoria para cargar la DLL")
    ruta = (str(dll) + "\0").encode("utf-16le")
    if len(ruta) > 0x400:
        raise RuntimeError("Ruta de la DLL demasiado larga")
    trampolin = base + 0x400
    codigo = (b"\x60\x9c\x68" + struct.pack("<I", base) + b"\xff\x15" + struct.pack("<I", LOADLIBRARYW_IAT)
              + b"\x9d\x61\xe9" + struct.pack("<i", 0x00A51128 - (trampolin + 15 + 5)))
    escribir(proceso, base, ruta.ljust(0x400, b"\0") + codigo)
    leido = ctypes.create_string_buffer(5)
    k32.ReadProcessMemory(proceso, ctypes.c_void_p(ENTRADA), leido, 5, None)
    if leido.raw != ENTRADA_ORIGINAL:
        raise RuntimeError("El punto de entrada del exe no es el esperado")
    escribir(proceso, ENTRADA, b"\xe8" + struct.pack("<i", trampolin - (ENTRADA + 5)))
    return base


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


def sin_bordes(pid, ancho, alto, espera=60):
    """Ventana sin marco del tamano exacto, centrada (cubre la pantalla si coinciden): el monitor no
    cambia de modo ni de Hz, a diferencia de la pantalla completa de Direct3D 9."""
    import time
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SetWindowLongW.argtypes = [w.HWND, ctypes.c_int, w.LONG]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    try:
        u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    fin = time.monotonic() + espera
    while time.monotonic() < fin:
        hallada = []
        def visitar(h, _):
            dueno = w.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(dueno))
            if dueno.value == pid and u.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(64); u.GetWindowTextW(h, b, 64)
                if b.value.startswith(("Love Bit", "Love Ritmo")):
                    hallada.append(h)
            return True
        u.EnumWindows(EnumProc(visitar), 0)
        if hallada:
            h = hallada[0]
            time.sleep(1.5)
            u.SetWindowLongW(h, -16, 0x10000000 | 0x80000000)  # WS_VISIBLE | WS_POPUP
            x = max(0, (u.GetSystemMetrics(0) - ancho) // 2); y = max(0, (u.GetSystemMetrics(1) - alto) // 2)
            u.SetWindowPos(h, None, x, y, ancho, alto, 0x0020 | 0x0040)  # FRAMECHANGED | SHOWWINDOW
            r = w.RECT(); u.GetClientRect(h, ctypes.byref(r))
            return {"ventana": "sin bordes", "area": [r.right, r.bottom], "pos": [x, y], "hwnd": h}
        time.sleep(0.25)
    return {"ventana": "no aparecio"}


def franjas_negras(pid, juego):
    """Fondo negro en toda la pantalla, siempre justo detras del juego (para 4:3 grande en un monitor
    panoramico). No se activa, no va a la barra de tareas y termina cuando se cierra el juego."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    g = ctypes.WinDLL("gdi32")
    LRESULT = ctypes.c_ssize_t
    WndProc = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    u.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]; u.DefWindowProcW.restype = LRESULT
    u.CreateWindowExW.restype = w.HWND
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    u.GetForegroundWindow.restype = w.HWND
    u.SetForegroundWindow.argtypes = [w.HWND]
    g.GetStockObject.restype = w.HGDIOBJ

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("proc", WndProc), ("extra", ctypes.c_int), ("wextra", ctypes.c_int),
                    ("instance", w.HINSTANCE), ("icon", w.HICON), ("cursor", w.HANDLE), ("brush", w.HBRUSH),
                    ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]

    def proc(h, msg, wp, lp):
        if msg == 0x0021:            # WM_MOUSEACTIVATE: un clic en la franja devuelve el foco al juego
            u.SetForegroundWindow(juego)
            return 3                 # MA_NOACTIVATE
        return u.DefWindowProcW(h, msg, wp, lp)
    proc_c = WndProc(proc)
    clase = WNDCLASSW(proc=proc_c, brush=g.GetStockObject(4), name="LoveRitmoFranjas")  # BLACK_BRUSH
    u.RegisterClassW(ctypes.byref(clase))
    ancho, alto = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    fondo = u.CreateWindowExW(0x08000000 | 0x00000080, "LoveRitmoFranjas", "", 0x80000000,  # NOACTIVATE|TOOLWINDOW, POPUP
                              0, 0, ancho, alto, None, None, None, None)
    k32.OpenProcess.restype = w.HANDLE
    k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    proceso = k32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    u.SetWindowPos(fondo, juego, 0, 0, ancho, alto, 0x0010 | 0x0040)  # NOACTIVATE | SHOWWINDOW
    msg = w.MSG()
    while k32.WaitForSingleObject(proceso, 0) != 0:
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.TranslateMessage(ctypes.byref(msg)); u.DispatchMessageW(ctypes.byref(msg))
        if u.GetForegroundWindow() == juego:
            u.SetWindowPos(fondo, juego, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # justo detras del juego
        k32.Sleep(100)
    u.DestroyWindow(fondo)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cliente", type=Path, required=True, help="carpeta con el LoveRitmo.exe ORIGINAL")
    parser.add_argument("--server-ip", default="127.0.0.1")
    parser.add_argument("--server-port", type=int, default=PUERTO_DE_FABRICA,
                        help="puerto de login (por defecto 16101; el juego no usa el PORT de NetSetup.ini)")
    parser.add_argument("--fps", choices=("libre", "vsync"), default="vsync")
    parser.add_argument("--resolucion", default="original", help="clave de display_adapter.SIZES (original, 1080p, ...)")
    parser.add_argument("--interfaz", choices=("wide", "centered", "libre"), default="wide",
                        help="wide: HUD recolocado de Hysteria; centered: interfaz original en 4:3 al centro y escena a lo ancho")
    parser.add_argument("--sin-bordes", action="store_true", help="ventana sin marco del tamano exacto (sin cambiar el modo del monitor)")
    parser.add_argument("--franjas-negras", action="store_true", help="con --sin-bordes: fondo negro a los costados si la ventana no cubre la pantalla (4:3 grande)")
    parser.add_argument("--ventana", metavar="ANCHOxALTO",
                        help="con --interfaz libre: tamano inicial del area de juego (cualquiera; por defecto 1024x768)")
    parser.add_argument("--escala", metavar="ANCHOxALTO",
                        help="el juego dibuja en 1024x768 de fabrica y lrescala.dll escala la imagen a una ventana de este tamano")
    parser.add_argument("--relleno-negro", action="store_true", help="con --escala: costados negros en vez de la imagen desenfocada")
    parser.add_argument("--musica", choices=("cifrada", "plana"), default="cifrada",
                        help="plana: cada .snb de MediaPath\\Sound\\BKG es un Ogg completo; el cliente no pide llaves (documentacion/MUSICA_SIN_LLAVES.md)")
    parser.add_argument("--teclas", metavar="izq=A,arr=W,der=D,aba=S,esp=Espacio",
                        help="teclas de juego (A-Z, 0-9, flechas o Espacio); las flechas siguen andando (documentacion/TECLAS.md)")
    parser.add_argument("argumentos", nargs="*", help="argumentos del juego (por ejemplo -windowed)")
    args = parser.parse_args()
    exe = (args.cliente / "LoveRitmo.exe").resolve(strict=True)
    if hashlib.sha256(exe.read_bytes()).hexdigest() != ORIGINAL_SHA256:
        raise SystemExit("El LoveRitmo.exe de esa carpeta no es el original admitido (¿esta parcheado en disco?).")
    if args.musica == "plana":
        planos, otros = revisar_musica_plana(exe.parent)
        if not planos:
            raise SystemExit(f"--musica plana: MediaPath\\Sound\\BKG de {exe.parent} no tiene Ogg planos. Genera la carpeta con "
                             "herramientas/musica_plana.py y apunta MediaPath a ella (documentacion/MUSICA_SIN_LLAVES.md).")
        if otros:
            print(json.dumps({"aviso": "sin Ogg plano (no sonaran)", "archivos": otros}, ensure_ascii=False), flush=True)
    # Boton Tienda sin la estrella 80% (documentacion/SIN_CASH.md): imagenes nuevas junto a las de fabrica; si no se
    # pueden armar, el parche deja el boton de fabrica.
    from cliente.boton_tienda import fabricar as fabricar_boton_tienda
    try:
        boton_listo = fabricar_boton_tienda(exe.parent / "MediaPath")
    except OSError:
        boton_listo = False
    if not boton_listo:
        print(json.dumps({"aviso": "boton Tienda de fabrica (no se pudieron armar las imagenes sin la estrella 80%)"},
                         ensure_ascii=False), flush=True)
    # Panel del lobby sin el apartado de Cash (documentacion/SIN_CASH.md): igual, imagenes nuevas junto a las de
    # fabrica; si no se pueden armar, el parche deja el panel de fabrica (con la palabra "Cash" y el boton dorado).
    from cliente.panel_sin_cash import fabricar as fabricar_panel
    try:
        panel_listo = fabricar_panel(exe.parent / "MediaPath")
    except OSError:
        panel_listo = False
    if not panel_listo:
        print(json.dumps({"aviso": "panel de fabrica (no se pudo armar la imagen sin el apartado de Cash)"},
                         ensure_ascii=False), flush=True)
    dll = None
    if args.escala:
        import os, re, tempfile
        if not re.fullmatch(r"\d{3,5}x\d{3,5}", args.escala):
            raise SystemExit("--escala va como ANCHOxALTO, por ejemplo 1600x900")
        dll = (Path(__file__).resolve().parent / "lrescala" / "lrescala.dll").resolve(strict=True)
        args.resolucion = "original"   # el juego no sale de su tamano de fabrica
        os.environ["LR_ESCALA"] = args.escala + (";sinbordes" if args.sin_bordes else "") + (";negro" if args.relleno_negro else "")
        os.environ["LR_ESCALA_LOG"] = str(Path(tempfile.gettempdir()) / "lrescala.log")
        args.sin_bordes = False        # lo hace la DLL
    ventana = None
    if args.ventana:
        ancho, alto = (int(v) for v in args.ventana.lower().split("x"))
        ventana = (ancho, alto)
    # Sin bordes: el juego arranca chico (una ventana con marco del tamano de la pantalla no entra y D3D no
    # crea el dispositivo) y despues se agranda; el modo libre se recalcula solo en el reinicio.
    inicial = None if (args.sin_bordes and args.interfaz == "libre") else ventana
    if args.sin_bordes and not dll:
        # El "marco de adentro" (como R2Beat 2013): franja de arriba para mover la ventana y el titulo al pasar.
        dll = (Path(__file__).resolve().parent / "lrmarco" / "lrmarco.dll").resolve(strict=True)
    teclas = None
    if args.teclas:
        from cliente.teclas import leer_teclas
        try:
            teclas = leer_teclas(args.teclas)
        except ValueError as error:
            raise SystemExit(f"--teclas: {error}")
    tramos, nuevas, manifest = parches_en_memoria(exe, args.server_ip, args.fps, args.resolucion, args.interfaz, inicial,
                                                  musica=args.musica, teclas=teclas, server_port=args.server_port)

    linea = subprocess.list2cmdline([str(exe)] + args.argumentos)
    si = STARTUPINFO(); si.cb = ctypes.sizeof(si)
    pi = PROCESS_INFORMATION()
    if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(linea), None, None, False, CREATE_SUSPENDED,
                              None, str(exe.parent), ctypes.byref(si), ctypes.byref(pi)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        aplicar(pi.hProcess, tramos, nuevas)
        if dll:
            cargar_dll_al_arrancar(pi.hProcess, dll)
    except Exception:
        k32.TerminateProcess(pi.hProcess, 1)
        raise
    k32.ResumeThread(pi.hThread)
    k32.CloseHandle(pi.hThread); k32.CloseHandle(pi.hProcess)
    print(json.dumps({"pid": pi.dwProcessId, "exe_sha256": ORIGINAL_SHA256, "exe_en_disco": "original sin tocar",
                      "parches_en_memoria": len(tramos), "bytes_parcheados": sum(len(c) for _, c in tramos),
                      "secciones_nuevas": [{"va": hex(va), "tamano": tamano} for va, tamano, _ in nuevas],
                      "fps": args.fps, "resolucion": args.resolucion, "server_ip": args.server_ip,
                      "escala": args.escala, "musica": args.musica, "teclas": teclas}, indent=1), flush=True)
    if args.sin_bordes:
        from cliente.display_adapter import SIZES
        if args.interfaz == "libre":
            u = ctypes.WinDLL("user32"); u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            tamano = ventana or (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
        else:
            tamano = SIZES[args.resolucion]
        ventana = sin_bordes(pi.dwProcessId, *tamano)
        juego = ventana.pop("hwnd", None)
        print(json.dumps(ventana), flush=True)
        if args.franjas_negras and juego:
            franjas_negras(pi.dwProcessId, juego)


if __name__ == "__main__":
    main()
