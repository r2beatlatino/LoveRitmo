"""Registro de eventos en un hilo aparte: ni un disco lento ni una consola en pausa frenan las partidas.

El servidor anota cada paquete que entra y sale. Escrito desde el mismo hilo que reparte los juicios, abrir el archivo y
vaciar la salida estandar por cada linea se sumaba al tiempo que tarda un juicio en llegar al ultimo de la sala.
"""
import atexit
import json
import queue
import sys
import threading
import time

QUEUE_LIMIT = 50_000    # lineas pendientes; con mas se descartan (y se anota cuantas) en vez de crecer sin fin


class LogWriter:
    def __init__(self, path=None):
        self.path = path
        self.lines = queue.Queue(QUEUE_LIMIT)
        self.dropped = 0
        self.thread = threading.Thread(target=self._run, name="registro", daemon=True)
        self.thread.start()
        atexit.register(self.close)   # si el arranque falla, las ultimas lineas tambien se escriben

    def write(self, line):
        try:
            self.lines.put_nowait(line)
        except queue.Full:
            self.dropped += 1

    def close(self, timeout=5):
        """Escribe lo pendiente y termina el hilo."""
        atexit.unregister(self.close)
        if self.thread.is_alive():
            try:
                self.lines.put(None, timeout=timeout)
            except queue.Full:
                return
            self.thread.join(timeout)

    def _run(self):
        running = True
        while running:
            batch = [self.lines.get()]
            while len(batch) < 1000:
                try:
                    batch.append(self.lines.get_nowait())
                except queue.Empty:
                    break
            if None in batch:
                batch, running = batch[:batch.index(None)], False
            dropped, self.dropped = self.dropped, 0
            if dropped:
                batch.append(json.dumps({"time": time.time(), "event": "log_dropped", "lines": dropped}))
            if batch:
                self._emit("\n".join(batch) + "\n")

    def _emit(self, text):
        # Primero el archivo: la salida estandar puede quedar parada (consola de Windows con texto seleccionado).
        if self.path:
            try:
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(text)
            except OSError as error:
                print(f"registro: no se pudo escribir {self.path.name}: {error}", file=sys.stderr)
        try:
            sys.stdout.write(text)
            sys.stdout.flush()
        except (OSError, ValueError):
            pass   # sin salida estandar (proceso sin consola): queda el archivo
