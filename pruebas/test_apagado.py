"""El servidor entero arrancado solo con variables (sin server.json): GET /salud con los jugadores
en linea, sin el servidor de musica en un contenedor y apagado limpio (SIGTERM en Linux): cierra
las conexiones y hace el respaldo de cierre.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import contextlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pruebas.comun_plataforma import REGISTRY, ROOT, free_ports, platform_env
from servidor import main as servidor_main
from servidor.main import LabServer


class LoadConfigTests(unittest.TestCase):
    def test_variables_or_server_json(self):
        # Sin --config ni variables: el laboratorio de siempre.
        self.assertIsNone(servidor_main.load_config(None, {}))
        config = servidor_main.load_config(None, platform_env())
        self.assertEqual((config["mode"], config["environment"], config["enenos_game"]), ("public", "prueba", "loveritmo-prueba"))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(json.dumps({"mode": "public", "bind_address": "0.0.0.0", "public_address": "203.0.113.7"}), encoding="utf-8")
            self.assertEqual(servidor_main.load_config(path, {})["login_port"], 16101)
            self.assertEqual(servidor_main.load_config(path, {"LR_PUERTO_LOGIN": "17101"})["login_port"], 17101)


class OnlineCountTests(unittest.TestCase):
    def test_counts_open_game_connections(self):
        server = LabServer(REGISTRY, database=":memory:")
        try:
            open_writer = mock.Mock(is_closing=lambda: False)
            closing_writer = mock.Mock(is_closing=lambda: True)
            server.online.update({10: open_writer, 11: closing_writer, 12: open_writer})
            self.assertEqual(server.online_count(), 2)
        finally:
            server.characters.close()
            server.tutorials.close()


class ShutdownTests(unittest.IsolatedAsyncioTestCase):
    """El servidor entero desde las variables, sin server.json, y su apagado limpio."""

    async def test_runs_from_variables_and_shuts_down_cleanly(self):
        from servidor.juego import avatar_inventory, shop_catalog
        caches = (shop_catalog.catalog, avatar_inventory.avatar_items, avatar_inventory.basic_body_clothing)
        def clear_caches():
            for cached in caches:
                cached.cache_clear()
        clear_caches()
        self.addCleanup(clear_caches)
        with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as tables, tempfile.TemporaryDirectory() as media:
            (Path(tables) / "music-catalog.json").write_text(json.dumps({"entries": {}}), encoding="utf-8")
            login, game, canje, music = free_ports(4)
            environ = platform_env(LR_ESTADO=state, LR_TABLAS=tables, LR_PUERTO_LOGIN=str(login),
                                   LR_PUERTO_JUEGO=str(game), LR_PUERTO_CANJE=str(canje))
            log = Path(state) / "registro.ndjson"
            stop = asyncio.Event()
            with mock.patch.dict(os.environ, environ), contextlib.redirect_stdout(io.StringIO()):
                args = servidor_main.parse_args(["--log", str(log), "--media-root", media, "--bkg-port", str(music)])
                self.assertEqual(args.music_catalog, Path(tables) / "music-catalog.json")
                task = asyncio.create_task(servidor_main.run(args, stop))
                try:
                    health = None
                    for _ in range(100):
                        try:
                            reader, writer = await asyncio.open_connection("127.0.0.1", canje)
                        except OSError:
                            await asyncio.sleep(0.05)
                            continue
                        writer.write(b"GET /salud HTTP/1.1\r\nHost: x\r\n\r\n")
                        await writer.drain()
                        health = json.loads((await asyncio.wait_for(reader.read(), 5)).partition(b"\r\n\r\n")[2])
                        writer.close()
                        break
                    self.assertEqual(health, {"ok": True, "juego": "loveritmo", "entorno": "prueba", "en_linea": 0})
                    # En un contenedor (LR_ENTORNO) la musica no se sirve aunque haya MediaPath.
                    with self.assertRaises(OSError):
                        probe = socket.create_connection(("127.0.0.1", music), timeout=1)
                        probe.close()
                    # Un cliente conectado: el apagado lo cierra antes de guardar.
                    reader, writer = await asyncio.open_connection("127.0.0.1", login)
                    await asyncio.sleep(0.1)
                    stop.set()
                    await asyncio.wait_for(task, 15)
                    self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
                    writer.close()
                finally:
                    # Si algo falla, el servidor se apaga igual (y suelta las bases de la carpeta temporal).
                    stop.set()
                    if not task.done():
                        await asyncio.wait_for(task, 15)
            events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            kinds = [event["event"] for event in events]
            self.assertIn("shutdown", kinds)
            self.assertNotIn("bkg-http", [event.get("scope") for event in events])
            stopped = next(event for event in events if event["event"] == "stopped")
            self.assertGreaterEqual(stopped["connections_closed"], 1)
            closing = {event["database"] for event in events if event["event"] == "backup" and event["reason"] == "cierre"}
            self.assertEqual(closing, {"personajes", "cuentas"})
            self.assertTrue((Path(state) / "accounts.sqlite").is_file())
            self.assertTrue((Path(state) / "characters.sqlite").is_file())
            self.assertEqual(len(list((Path(state) / "backups").glob("servidor-cuentas-*.sqlite"))) >= 1, True)

    @unittest.skipIf(os.name == "nt", "SIGTERM: solo en Linux (el contenedor)")
    def test_sigterm_closes_and_backs_up(self):
        with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as tables:
            (Path(tables) / "music-catalog.json").write_text(json.dumps({"entries": {}}), encoding="utf-8")
            (Path(tables) / "levels.json").write_text(json.dumps({str(n): n * 100 for n in range(1, 101)}), encoding="utf-8")
            login, game, canje = free_ports(3)
            environ = {**os.environ, **platform_env(LR_ESTADO=state, LR_TABLAS=tables, LR_PUERTO_LOGIN=str(login),
                                                    LR_PUERTO_JUEGO=str(game), LR_PUERTO_CANJE=str(canje)),
                       "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
            process = subprocess.Popen([sys.executable, str(ROOT / "servidor" / "main.py")], env=environ,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
            try:
                lines = []
                deadline = time.time() + 30
                while time.time() < deadline:
                    line = process.stdout.readline()
                    if not line:
                        break
                    lines.append(line)
                    if '"scope": "login-server"' in line:
                        break
                self.assertTrue(any('"scope": "login-server"' in line for line in lines), "".join(lines))
                process.send_signal(signal.SIGTERM)
                output, _ = process.communicate(timeout=30)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            self.assertEqual(process.returncode, 0, output)
            events = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
            self.assertIn("shutdown", [event["event"] for event in events])
            self.assertEqual({event["database"] for event in events if event["event"] == "backup" and event.get("reason") == "cierre"},
                             {"personajes", "cuentas"})


if __name__ == "__main__":
    unittest.main()
