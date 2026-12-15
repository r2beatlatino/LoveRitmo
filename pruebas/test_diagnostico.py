"""Huella del codigo y registro de diagnostico por partida (LR_DIAGNOSTICO)."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
import unittest
from pathlib import Path

from pruebas.test_gameplay_sincronizacion import GameTests as _Game
from servidor import main
from servidor.comun import server_config, version


class FingerprintTests(unittest.TestCase):
    def test_changes_with_the_code_and_not_with_the_folder(self):
        def tree(folder, text):
            (Path(folder) / "juego").mkdir()
            (Path(folder) / "juego" / "a.py").write_bytes(text)
            (Path(folder) / "notas.txt").write_bytes(folder.encode())
            return version.huella(Path(folder))
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two, tempfile.TemporaryDirectory() as other:
            self.assertEqual(tree(one, b"x = 1\n"), tree(two, b"x = 1\n"))
            self.assertNotEqual(version.huella(Path(one)), tree(other, b"x = 2\n"))

    def test_the_server_announces_it(self):
        self.assertEqual(main.BUILD, version.huella())
        self.assertRegex(main.BUILD, r"^[0-9a-f]{12}$")


class ConfigTests(unittest.TestCase):
    def test_off_unless_asked(self):
        self.assertEqual(server_config.DEFAULTS["match_diagnostics"], 0)
        self.assertEqual(server_config.env_overrides({"LR_DIAGNOSTICO": "1"}), {"match_diagnostics": 1})
        self.assertEqual(server_config.env_overrides({"LR_DIAGNOSTICO": ""}), {})


class TraceTests(_Game):
    async def test_summary_of_a_whole_match(self):
        self.server.rooms.diagnostics = True
        clients = await self.playing(await self.waiting_room(2))
        await clients[0].send(72, bytes(5))                  # tamaño que el servidor no admite
        await clients[0].send(47, bytes((0, 4)) + b"hola")
        for client in clients:
            await client.send(80, b"")
        for client in clients:
            self.assertTrue(await self.only(client, 81, 0.4))
        (fields,) = [fields for kind, fields in self.events if kind == "match_trace"]
        self.assertEqual((fields["reason"], fields["mode"]), ("resultados", 1))
        self.assertEqual(set(fields["puestos"]), {"0", "1"})
        for slot in "01":
            self.assertEqual([count for name, count in fields["puestos"][slot]["enviado"].items() if name.startswith("81/")], [1])
        self.assertIn("72/5", fields["rechazados"])
        text = json.dumps(fields)
        for private in ("Alicia", "Roberto", "alice", b"hola".hex(), "127.0.0.1"):
            self.assertNotIn(private, text)

    async def test_who_leaves_in_the_middle_is_noted(self):
        self.server.rooms.diagnostics = True
        clients = await self.playing(await self.waiting_room(2))
        await clients[1].send(30, b"")
        await self.only(clients[0], 35, 0.3)
        (fields,) = [fields for kind, fields in self.events if kind == "match_left"]
        self.assertEqual((fields["slot"], fields["mode"]), (1, 1))

    async def test_nothing_when_it_is_off(self):
        clients = await self.playing(await self.waiting_room(2))
        for client in clients:
            await client.send(80, b"")
        await self.only(clients[0], 81, 0.4)
        self.assertIsNone(self.room.trace)
        self.assertFalse([kind for kind, _ in self.events if kind.startswith("match_")])


class PacketSizeTests(_Game):
    async def test_a_wrong_size_is_logged(self):
        # 151 (bomba): 7 bytes exactos; con otro largo el cliente corta la conexion.
        (client,) = await self.waiting_room(1, mode=4)
        self.room.seats[0].send.post(151, bytes(8))
        self.room.seats[0].send.post(151, bytes(7))
        sizes = [(fields["identifier"], fields["payload_bytes"], fields["client_size"], fields["mode"])
                 for kind, fields in self.events if kind == "packet_size_mismatch"]
        self.assertEqual(sizes, [(151, 8, 7, 4)])

    async def test_refusals_outside_the_rooms_have_the_size_of_the_client(self):
        client = await self.enter(0)
        self.server.characters.connection.execute("UPDATE character_settings SET hearts = 0")
        await client.send(298, bytes(2))
        self.assertEqual(await self.only(client, 299, 0.3), [bytes(7)])
        await client.send(211, bytes(5))
        self.assertEqual(await self.only(client, 212, 0.3), [b"\x01\x00"])


del _Game

if __name__ == "__main__":
    unittest.main()
