"""Maneja un Love Bit de prueba SIN usar el mouse, el teclado ni la pantalla de quien esta en la PC.

La ventana nace fuera de todos los monitores, muda y sin tomar el foco; los clics y las teclas son mensajes a ESA ventana
(PostMessage) y las fotos salen solo de ella (PrintWindow), aunque este tapada. El exe del disco no se toca: los parches
se escriben en memoria con las mismas funciones de cliente/lanzar_firmado.py.

  python herramientas/manejar_juego.py abrir --cliente <carpeta con el exe original> [--teclas izq=A,...] [--aslr]
  python herramientas/manejar_juego.py <pid> foto salida.png
  python herramientas/manejar_juego.py <pid> clic 512 384          (coordenadas del area de juego; `doble`, `derecho`)
  python herramientas/manejar_juego.py <pid> mover 512 384
  python herramientas/manejar_juego.py <pid> tecla 13 [ms]         (13 Enter, 27 Esc, 32 Espacio, 37-40 flechas)
  python herramientas/manejar_juego.py <pid> texto "hola"
  python herramientas/manejar_juego.py <pid> tamano 1600 900
  python herramientas/manejar_juego.py <pid> bloques               (comprueba los bloques en memoria)
  python herramientas/manejar_juego.py <pid> silenciar             (al abrir ya se hace solo)
  python herramientas/manejar_juego.py <pid> cerrar                (solo un LoveRitmo.exe abierto por esta herramienta)

--aslr fuerza en el proceso la proteccion de Windows que ocupaba 0xdb0000 (ver cliente/huecos.py).
"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import argparse
import ctypes
import ctypes.wintypes as w
import json
import subprocess
import tempfile
import time
from pathlib import Path

from cliente import lanzar_firmado as lanzar

u32 = ctypes.WinDLL("user32", use_last_error=True)
g32 = ctypes.WinDLL("gdi32")
k32 = lanzar.k32
u32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
u32.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
u32.GetForegroundWindow.restype = w.HWND
u32.GetDC.restype = w.HDC
u32.GetDC.argtypes = [w.HWND]
u32.ReleaseDC.argtypes = [w.HWND, w.HDC]
u32.PrintWindow.argtypes = [w.HWND, w.HDC, w.UINT]
g32.CreateCompatibleDC.restype = w.HDC
g32.CreateCompatibleDC.argtypes = [w.HDC]
g32.CreateCompatibleBitmap.restype = w.HBITMAP
g32.CreateCompatibleBitmap.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]
g32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]
g32.GetDIBits.argtypes = [w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.UINT]
g32.DeleteObject.argtypes = [w.HGDIOBJ]
g32.DeleteDC.argtypes = [w.HDC]
k32.OpenProcess.restype = w.HANDLE
k32.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
try:
    u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except AttributeError:
    pass

# El juego se centra solo, pide el foco y lee el cursor de Windows en cada cuadro (0x9a0adb). En ESE proceso, y solo ahi,
# estas funciones lo dejan afuera, quieto y con un cursor propio (`raton`, que las ordenes escriben desde otro proceso).
QUIETO = """
const u = n => Process.getModuleByName('user32.dll').getExportByName(n);
const X = ptr(%d), Y = ptr(%d), HIJA = 0x40000000;
const hija = h => (new NativeFunction(u('GetWindowLongW'), 'int32', ['pointer', 'int'], 'stdcall')(h, -16) & HIJA) !== 0;
for (const n of ['CreateWindowExW', 'CreateWindowExA'])
  Interceptor.attach(u(n), { onEnter(a) {
    if (a[3].toUInt32() & HIJA) return;
    a[0] = ptr((a[0].toUInt32() | 0x08000000) >>> 0);   // WS_EX_NOACTIVATE
    a[4] = X; a[5] = Y;
  } });
Interceptor.attach(u('SetWindowPos'), { onEnter(a) {
  if (hija(a[0])) return;
  a[2] = X; a[3] = Y; a[6] = ptr((a[6].toUInt32() | 0x10) >>> 0);
} });
Interceptor.attach(u('MoveWindow'), { onEnter(a) { if (!hija(a[0])) { a[1] = X; a[2] = Y; } } });
Interceptor.attach(u('ShowWindow'), { onEnter(a) { if ([1, 5, 9, 10].includes(a[1].toInt32())) a[1] = ptr(8); } });
for (const n of ['SetForegroundWindow', 'BringWindowToTop'])
  Interceptor.replace(u(n), new NativeCallback(() => 1, 'int', ['pointer'], 'stdcall'));
// Un cartel no se muestra (saldria en la pantalla): se anota y se contesta que si.
globalThis.carteles = [];
for (const n of ['MessageBoxW', 'MessageBoxA', 'MessageBoxExW', 'MessageBoxExA'])
  Interceptor.replace(u(n), new NativeCallback((h, t) => {
    if (carteles.length < 20) carteles.push(t.isNull() ? '' : n.endsWith('W') ? t.readUtf16String() : t.readAnsiString());
    return 1;
  }, 'int', n.includes('Ex') ? ['pointer', 'pointer', 'pointer', 'uint', 'uint16'] : ['pointer', 'pointer', 'pointer', 'uint'], 'stdcall'));
globalThis.raton = Memory.alloc(8);
raton.writePointer(X); raton.add(4).writePointer(Y);
Interceptor.replace(u('GetCursorPos'), new NativeCallback(p => {
  p.writeU32(raton.readU32()); p.add(4).writeU32(raton.add(4).readU32()); return 1;
}, 'int', ['pointer'], 'stdcall'));
// El juego encierra el cursor en su ventana (ClipCursor, 0x006c7e2a y 0x006ca73c), lo captura y toma el foco en cada clic
// (0x009a0690...), y pone un gancho de teclado para todo Windows (WH_KEYBOARD_LL, 0x006c64f9). Nada de eso sale de aqui:
// el mouse, el foco y el teclado son de la persona. `frenados` cuenta lo que se paro.
// La cuenta queda en memoria (un u32 por funcion) para poder leerla cuando el guion ya se solto del juego.
globalThis.frenados = Memory.alloc(4 * 32); globalThis.nombres = []; globalThis.guardados = [];
const nada = (n, ret, tipos, valor) => {
  const f = Process.getModuleByName('user32.dll').findExportByName(n); if (f === null) return;
  const c = frenados.add(4 * nombres.length); nombres.push(n);
  const cb = new NativeCallback(() => { c.writeU32(c.readU32() + 1); return valor; }, ret, tipos, 'stdcall');
  guardados.push(cb); Interceptor.replace(f, cb);
};
const P0 = ptr(0);
nada('ClipCursor', 'int', ['pointer'], 1);
nada('SetCursorPos', 'int', ['int', 'int'], 1);
nada('SetCapture', 'pointer', ['pointer'], P0);
nada('ReleaseCapture', 'int', [], 1);
nada('SetFocus', 'pointer', ['pointer'], P0);
nada('SetActiveWindow', 'pointer', ['pointer'], P0);
nada('SwitchToThisWindow', 'void', ['pointer', 'int'], undefined);
nada('AttachThreadInput', 'int', ['uint', 'uint', 'int'], 1);
nada('BlockInput', 'int', ['int'], 1);
nada('keybd_event', 'void', ['uint8', 'uint8', 'uint', 'pointer'], undefined);
nada('mouse_event', 'void', ['uint', 'uint', 'uint', 'uint', 'pointer'], undefined);
nada('SendInput', 'uint', ['uint', 'pointer', 'int'], 0);
nada('SetWindowsHookExW', 'pointer', ['int', 'pointer', 'pointer', 'uint'], P0);
nada('SetWindowsHookExA', 'pointer', ['int', 'pointer', 'pointer', 'uint'], P0);
nada('GetAsyncKeyState', 'int16', ['int'], 0);
nada('GetKeyState', 'int16', ['int'], 0);
rpc.exports = { raton() { return raton.toUInt32(); }, carteles() { return carteles; }, frenados() { return [frenados.toUInt32(), nombres]; } };
"""

REGISTRO = Path(tempfile.gettempdir()) / "lovebit_prueba.json"   # los procesos que abrio esta herramienta
SIN_FOCO = 0x0010 | 0x0004   # SWP_NOACTIVATE | SWP_NOZORDER


def afuera():
    """Un punto a la derecha de todos los monitores."""
    g = u32.GetSystemMetrics
    return g(76) + g(78) + 200, g(77) + 50


def ventanas(pid):
    halladas = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    def una(h, _):
        dueno = w.DWORD()
        u32.GetWindowThreadProcessId(h, ctypes.byref(dueno))
        if dueno.value == pid and u32.IsWindowVisible(h):
            titulo = ctypes.create_unicode_buffer(128)
            u32.GetWindowTextW(h, titulo, 128)
            halladas.append((h, titulo.value))
        return True
    u32.EnumWindows(una, 0)
    return halladas


def juego(pid):
    for h, titulo in ventanas(pid):
        if titulo.startswith(("Love Bit", "Love Ritmo")):
            return h
    raise SystemExit(f"el proceso {pid} no tiene la ventana del juego: {[t for _, t in ventanas(pid)]}")


class InicioEx(ctypes.Structure):
    _fields_ = [("base", lanzar.STARTUPINFO), ("atributos", ctypes.c_void_p)]


def abrir(args):
    exe = (args.cliente / "LoveRitmo.exe").resolve(strict=True)
    for intento in range(20):                                # el que se acaba de cerrar tarda un momento en irse
        abiertos = subprocess.run(["tasklist", "/FI", "IMAGENAME eq LoveRitmo.exe", "/NH"], capture_output=True, text=True, errors="replace")
        if "LoveRitmo.exe" not in abiertos.stdout:
            break
        time.sleep(0.5)
    else:
        raise SystemExit("ya hay un Love Bit abierto (el juego solo admite uno): no se abre otro")
    teclas = None
    if args.teclas:
        from cliente.teclas import leer_teclas
        teclas = leer_teclas(args.teclas)
    ventana = tuple(int(v) for v in args.ventana.split("x")) if args.ventana else None
    tramos, bloques, _ = lanzar.parches_en_memoria(exe, "127.0.0.1", "vsync", "original", "libre", ventana, teclas=teclas,
                                                   server_port=args.server_port)
    si = InicioEx()
    si.base.cb = ctypes.sizeof(si)
    si.base.dwX, si.base.dwY = (v & 0xFFFFFFFF for v in afuera())
    si.base.dwFlags, si.base.wShowWindow = 0x4 | 0x1, 4      # USEPOSITION | USESHOWWINDOW, SW_SHOWNOACTIVATE
    bandera = lanzar.CREATE_SUSPENDED | 0x00080000           # EXTENDED_STARTUPINFO_PRESENT
    n = ctypes.c_size_t()
    k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(n))
    lista = ctypes.create_string_buffer(n.value)
    politica = ctypes.c_ulonglong((1 << 16) if args.aslr else 0)     # BOTTOM_UP_ASLR_ALWAYS_ON
    k32.InitializeProcThreadAttributeList(lista, 1, 0, ctypes.byref(n))
    if not k32.UpdateProcThreadAttribute(lista, 0, ctypes.c_size_t(0x20007), ctypes.byref(politica), ctypes.c_size_t(8), None, None):
        raise ctypes.WinError(ctypes.get_last_error())
    si.atributos = ctypes.addressof(lista)
    pi = lanzar.PROCESS_INFORMATION()
    if not k32.CreateProcessW(None, ctypes.create_unicode_buffer(f'"{exe}" -windowed'), None, None, False, bandera, None,
                              str(exe.parent), ctypes.byref(si), ctypes.byref(pi)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        lanzar.aplicar(pi.hProcess, tramos, bloques)
        if args.marco:
            lanzar.cargar_dll_al_arrancar(pi.hProcess, Path(lanzar.__file__).resolve().parent / "lrmarco" / "lrmarco.dll")
    except Exception:
        k32.TerminateProcess(pi.hProcess, 1)
        raise
    import frida
    sesion = frida.attach(pi.dwProcessId)
    guion = sesion.create_script(QUIETO % tuple(v & 0xFFFFFFFF for v in afuera()))
    guion.load()
    raton = guion.exports_sync.raton()
    foco = u32.GetForegroundWindow()
    k32.ResumeThread(pi.hThread)
    pid, vistas, robo = pi.dwProcessId, {}, False
    REGISTRO.write_text(json.dumps({"pid": pid, "raton": raton, "bloques": [[va, b.hex()] for va, _, b in bloques]}), encoding="utf-8")
    inicio = time.monotonic()
    fin, callado, aparecio = inicio + args.espera, 0, None
    while time.monotonic() < fin and k32.WaitForSingleObject(pi.hProcess, 0):
        callado = callado or silenciar(pid)
        for h, titulo in ventanas(pid):                      # tambien los carteles de error: nada en la pantalla
            r = w.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            if r.left < afuera()[0] - 100:
                u32.SetWindowPos(h, None, *afuera(), 0, 0, SIN_FOCO | 0x0001)
                vistas[titulo] = [r.left, r.top]
            else:
                vistas.setdefault(titulo, "nacio afuera")
            robo |= u32.GetForegroundWindow() == h
            if aparecio is None and titulo.startswith(("Love Bit", "Love Ritmo")):
                aparecio = round(time.monotonic() - inicio, 1)
                fin = min(fin, time.monotonic() + args.despues)
        time.sleep(0.05)
    vivo, carteles = bool(k32.WaitForSingleObject(pi.hProcess, 0)), None
    if vivo:
        carteles = guion.exports_sync.carteles()
        guion.eternalize()                                   # sigue en el juego aunque esta orden termine
        sesion.detach()
    print(json.dumps({"pid": pid, "abierto": vivo, "segundos_hasta_la_ventana": aparecio, "ventanas": vistas, "tomo_el_foco": robo, "silenciado": bool(callado), "carteles": carteles, "foco_de_antes": foco == u32.GetForegroundWindow(),
                      "bloques": [[hex(va), t] for va, t, _ in bloques]}, ensure_ascii=False))


def mover(h, x, y):
    pid, punto = w.DWORD(), w.POINT(int(x), int(y))
    u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    guardado = json.loads(REGISTRO.read_text(encoding="utf-8"))
    if guardado["pid"] != pid.value:
        raise SystemExit("ese proceso no lo abrio esta herramienta")
    u32.ClientToScreen(h, ctypes.byref(punto))
    proceso = k32.OpenProcess(0x0438, False, pid.value)
    lanzar.escribir(proceso, guardado["raton"], bytes(punto))
    k32.CloseHandle(proceso)
    u32.PostMessageW(h, 0x200, 0, (int(y) << 16) | (int(x) & 0xFFFF))
    time.sleep(0.15)


def silenciar(pid):
    """Apaga el sonido de ese proceso en el mezclador de Windows. -> cuantas salidas de audio suyas habia."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown, POINTER
    P, D, I = POINTER, w.DWORD, ctypes.c_int

    def interfaz(nombre, iid, metodos, base=IUnknown):
        return type(nombre, (base,), {"_iid_": GUID(iid), "_methods_": [COMMETHOD([], HRESULT, n, *((["in"], t) for t in ts)) for n, *ts in metodos]})
    Volumen = interfaz("ISimpleAudioVolume", "{87CE5498-68D6-44E5-9215-6DA47EF883D8}", [
        ("SetMasterVolume", ctypes.c_float, ctypes.c_void_p), ("GetMasterVolume", P(ctypes.c_float)), ("SetMute", w.BOOL, ctypes.c_void_p)])
    nada = ctypes.c_void_p
    Sesion = interfaz("IAudioSessionControl2", "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}", [
        ("GetState", P(I)), ("GetDisplayName", nada), ("SetDisplayName", nada, nada), ("GetIconPath", nada), ("SetIconPath", nada, nada),
        ("GetGroupingParam", nada), ("SetGroupingParam", nada, nada), ("Registrar", nada), ("Desregistrar", nada),
        ("GetSessionIdentifier", nada), ("GetSessionInstanceIdentifier", nada), ("GetProcessId", P(D))])
    Lista = interfaz("IAudioSessionEnumerator", "{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}", [("GetCount", P(I)), ("GetSession", I, P(P(IUnknown)))])
    Gestor = interfaz("IAudioSessionManager2", "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}", [
        ("GetAudioSessionControl", nada, D, nada), ("GetSimpleAudioVolume", nada, D, nada), ("GetSessionEnumerator", P(P(Lista)))])
    Aparato = interfaz("IMMDevice", "{D666063F-1587-4E43-81F1-B948E807363F}", [("Activate", P(GUID), D, nada, P(P(Gestor)))])
    Aparatos = interfaz("IMMDeviceEnumerator", "{A95664D2-9614-4F35-A746-DE8DB63617E6}", [
        ("EnumAudioEndpoints", I, D, nada), ("GetDefaultAudioEndpoint", I, I, P(P(Aparato)))])
    comtypes.CoInitialize()
    todos = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=Aparatos)
    aparato, gestor, lista, n, hechas = P(Aparato)(), P(Gestor)(), P(Lista)(), I(), 0
    todos.GetDefaultAudioEndpoint(0, 1, ctypes.byref(aparato))
    aparato.Activate(ctypes.byref(Gestor._iid_), 23, None, ctypes.byref(gestor))
    gestor.GetSessionEnumerator(ctypes.byref(lista))
    lista.GetCount(ctypes.byref(n))
    for i in range(n.value):
        cruda, dueno = P(IUnknown)(), D()
        lista.GetSession(i, ctypes.byref(cruda))
        cruda.QueryInterface(Sesion).GetProcessId(ctypes.byref(dueno))
        if dueno.value == pid:
            cruda.QueryInterface(Volumen).SetMute(True, None)
            hechas += 1
    return hechas


def clic(h, x, y, boton="izquierdo", veces=1):
    lp = (int(y) << 16) | (int(x) & 0xFFFF)
    baja, sube, estado = (0x204, 0x205, 2) if boton == "derecho" else (0x201, 0x202, 1)
    mover(h, x, y)
    for i in range(veces):
        u32.PostMessageW(h, baja if i == 0 else 0x203, estado, lp)
        time.sleep(0.08)
        u32.PostMessageW(h, sube, 0, lp)
        time.sleep(0.05)


def tecla(h, vk, ms=50):
    codigo = u32.MapVirtualKeyW(int(vk), 0) << 16
    u32.PostMessageW(h, 0x100, int(vk), 1 | codigo)
    time.sleep(float(ms) / 1000)
    u32.PostMessageW(h, 0x101, int(vk), ctypes.c_long(0xC0000001 | codigo).value)


def foto(h, salida, intentos=12):
    from PIL import Image
    r = w.RECT()
    u32.GetClientRect(h, ctypes.byref(r))
    ancho, alto = r.right, r.bottom
    dc = u32.GetDC(h)
    mem = g32.CreateCompatibleDC(dc)
    bmp = g32.CreateCompatibleBitmap(dc, ancho, alto)
    g32.SelectObject(mem, bmp)
    u32.PrintWindow(h, mem, 3)     # area de juego, con lo que dibuja Direct3D
    cabecera = (ctypes.c_uint32 * 10)(40, ancho, (-alto) & 0xFFFFFFFF, 0x200001)
    datos = ctypes.create_string_buffer(ancho * alto * 4)
    g32.GetDIBits(mem, bmp, 0, alto, datos, ctypes.byref(cabecera), 0)
    imagen = Image.frombuffer("RGBA", (ancho, alto), datos.raw, "raw", "BGRA", 0, 1).convert("RGB")
    imagen.save(salida)
    g32.DeleteDC(mem)
    g32.DeleteObject(bmp)
    u32.ReleaseDC(h, dc)
    if intentos > 1 and not imagen.getbbox():      # entre dos cuadros Windows la da toda negra
        time.sleep(0.25)
        return foto(h, salida, intentos - 1)
    return ancho, alto


def bloques(pid):
    """El codigo y la tabla siguen en su lugar con el juego andando (los datos de pantalla, al principio, cambian solos)."""
    guardado = json.loads(REGISTRO.read_text(encoding="utf-8"))
    if guardado["pid"] != pid:
        raise SystemExit("ese proceso no lo abrio esta herramienta")
    proceso = k32.OpenProcess(0x0410, False, pid)
    salida = []
    for va, esperado in guardado["bloques"]:
        esperado = bytes.fromhex(esperado)
        leido = ctypes.create_string_buffer(len(esperado))
        if not k32.ReadProcessMemory(proceso, va, leido, len(esperado), None):
            raise ctypes.WinError(ctypes.get_last_error())
        distintos = [i for i in range(len(esperado)) if leido.raw[i] != esperado[i]]
        salida.append({"va": hex(va), "bytes": len(esperado), "distintos": len(distintos),
                       "desde_hasta": [distintos[0], distintos[-1]] if distintos else None})
    k32.CloseHandle(proceso)
    return salida


def cerrar(pid):
    if json.loads(REGISTRO.read_text(encoding="utf-8"))["pid"] != pid:
        raise SystemExit("ese proceso no lo abrio esta herramienta")
    proceso = k32.OpenProcess(0x00100001, False, pid)
    if proceso:
        k32.TerminateProcess(proceso, 0)
        k32.WaitForSingleObject(proceso, 5000)
        k32.CloseHandle(proceso)


def main():
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        pid, orden, resto = int(sys.argv[1]), sys.argv[2], sys.argv[3:]
        if orden == "cerrar":
            return cerrar(pid)
        if orden == "bloques":
            return print(json.dumps(bloques(pid)))
        if orden == "silenciar":
            return print(silenciar(pid))
        h = juego(pid)
        if orden == "foto":
            print("%dx%d" % foto(h, resto[0]))
        elif orden == "clic":
            clic(h, *resto[:2])
        elif orden == "doble":
            clic(h, *resto[:2], veces=2)
        elif orden == "derecho":
            clic(h, *resto[:2], boton="derecho")
        elif orden == "mover":
            mover(h, *resto[:2])
        elif orden == "tecla":
            tecla(h, *resto)
        elif orden == "texto":
            for c in resto[0]:
                u32.PostMessageW(h, 0x102, ord(c), 1)
                time.sleep(0.03)
        elif orden == "tamano":
            r, area = w.RECT(), w.RECT()
            u32.GetWindowRect(h, ctypes.byref(r))
            u32.GetClientRect(h, ctypes.byref(area))
            u32.SetWindowPos(h, None, 0, 0, int(resto[0]) + r.right - r.left - area.right,
                             int(resto[1]) + r.bottom - r.top - area.bottom, SIN_FOCO | 0x0002)
        else:
            raise SystemExit(f"orden desconocida: {orden}")
        return
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("orden", choices=("abrir",))
    parser.add_argument("--cliente", type=Path, required=True)
    parser.add_argument("--teclas")
    parser.add_argument("--ventana", metavar="ANCHOxALTO")
    parser.add_argument("--server-port", type=int, default=lanzar.PUERTO_DE_FABRICA)
    parser.add_argument("--aslr", action="store_true", help="fuerza la proteccion de Windows que mueve la memoria al azar")
    parser.add_argument("--marco", action="store_true", help="carga lrmarco.dll al arrancar, como la ventana sin bordes")
    parser.add_argument("--espera", type=float, default=90, help="segundos que se espera la ventana")
    parser.add_argument("--despues", type=float, default=12, help="segundos que se vigila el juego una vez abierto")
    abrir(parser.parse_args())


if __name__ == "__main__":
    main()
