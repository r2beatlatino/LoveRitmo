"""Contador de FPS para Love Ritmo: lo muestra en el titulo de la ventana ("Love Ritmo - 165 FPS").

Cuenta los cuadros que el juego entrega a la placa: cada uno pasa por una llamada de presentacion del
kernel grafico en win32u.dll (en esta PC, NtDxgkSubmitPresentToHwQueue; segun el driver puede ser
otra NtGdiDdDDIPresent*). Se enganchan todas las de ese tipo y se usa la que mas se repite. El titulo se
cambia una vez por segundo desde un temporizador aparte, nunca desde el hilo que dibuja.
No toca el exe en disco: Frida engancha esas funciones en memoria solo mientras el juego esta abierto.

  python herramientas/contador_fps.py --pid <LoveRitmo.exe> [--log fps.ndjson]
"""
import argparse
import json
import time

import frida

JS = r"""
const user32 = Process.getModuleByName('user32.dll');
const FindWindowW = new NativeFunction(user32.getExportByName('FindWindowW'), 'pointer', ['pointer', 'pointer']);
const SetWindowTextW = new NativeFunction(user32.getExportByName('SetWindowTextW'), 'int', ['pointer', 'pointer']);
const clase = Memory.allocUtf16String('Direct3DWindowClass');
const cuenta = {};
let anterior = {}, peor = {};
const win32u = Process.getModuleByName('win32u.dll');
for (const e of win32u.enumerateExports()) {
  if (e.type !== 'function' || !/^Nt(Dxgk|GdiDdDDI).*Present/.test(e.name)) continue;
  try {
    Interceptor.attach(e.address, { onEnter() {
      const ahora = Date.now();
      cuenta[e.name] = (cuenta[e.name] || 0) + 1;
      if (anterior[e.name]) peor[e.name] = Math.max(peor[e.name] || 0, ahora - anterior[e.name]);
      anterior[e.name] = ahora;
    } });
  } catch (err) {}
}
let inicio = Date.now(), ventana = ptr(0);
setInterval(() => {
  const ahora = Date.now(), ms = ahora - inicio;
  let nombre = null;
  for (const k in cuenta) if (nombre === null || cuenta[k] > cuenta[nombre]) nombre = k;
  const fps = nombre ? Math.round(cuenta[nombre] * 1000 / ms) : 0;
  const peorMs = nombre ? (peor[nombre] || 0) : 0;
  if (ventana.isNull()) ventana = FindWindowW(clase, ptr(0));
  if (!ventana.isNull()) SetWindowTextW(ventana, Memory.allocUtf16String('Love Ritmo - ' + fps + ' FPS  (peor cuadro ' + peorMs + ' ms)'));
  send({fps: fps, peor_ms: peorMs, via: nombre, t: ahora});
  for (const k in cuenta) cuenta[k] = 0;
  peor = {}; inicio = ahora;
}, 1000);
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--log", help="NDJSON con un registro por segundo")
    args = parser.parse_args()
    sesion = frida.attach(args.pid)
    fin = []
    sesion.on("detached", lambda *a: fin.append(True))

    def mensaje(m, _):
        if m.get("type") == "send" and args.log:
            with open(args.log, "a", encoding="utf-8") as f:
                f.write(json.dumps(m["payload"]) + "\n")
        elif m.get("type") == "error":
            print(m.get("description"))

    script = sesion.create_script(JS)
    script.on("message", mensaje)
    script.load()
    print(json.dumps({"contador_fps": "activo", "pid": args.pid}), flush=True)
    while not fin:  # termina solo cuando se cierra el juego
        time.sleep(1)


if __name__ == "__main__":
    main()
