"""Pruebas de monedas iniciales (500 000 Beats, 1000 estrellas, 500 corazones) al crear personaje."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import struct
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.comun import server_config
from servidor.juego.characters import CharacterStore
from servidor.main import LabServer

REGISTRY = Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json"


class StartingBeatUnitTests(unittest.TestCase):
    def test_server_config_defaults_and_honors_env(self):
        cfg = server_config.validate({"mode": "local"})
        self.assertEqual((cfg["starting_beat"], cfg["starting_points"], cfg["starting_hearts"]), (500_000, 1_000, 500))
        pub = server_config.validate({
            "mode": "public",
            "bind_address": "127.0.0.1",
            "public_address": "198.51.100.20",
        })
        self.assertEqual((pub["starting_beat"], pub["starting_points"], pub["starting_hearts"]), (500_000, 1_000, 500))
        env_cfg = server_config.validate({
            "mode": "local",
            **server_config.env_overrides({
                "LR_BEAT_INICIAL": "750000",
                "LR_ESTRELLAS_INICIALES": "2500",
                "LR_CORAZONES_INICIALES": "800",
            }),
        })
        self.assertEqual((env_cfg["starting_beat"], env_cfg["starting_points"], env_cfg["starting_hearts"]),
                         (750_000, 2_500, 800))
        for bad in ("starting_beat", "starting_points", "starting_hearts"):
            with self.assertRaises(ValueError):
                server_config.validate({"mode": "local", bad: -1})

    def test_character_store_grants_starting_currencies_once_to_new_characters(self):
        store = CharacterStore(":memory:")
        body = struct.pack("<20s5I", b"Nuevo", 1, 2, 3, 4, 5)
        store.create(
            body,
            account=10,
            starting_beat=CharacterStore.STARTING_BEAT,
            starting_points=CharacterStore.STARTING_POINTS,
            starting_hearts=CharacterStore.STARTING_HEARTS,
        )
        profile = store.profile(10)
        self.assertEqual((profile["beat"], profile["points"], profile["hearts"]), (500_000, 1_000, 500))
        # Re-calling create for an existing character does not double-grant.
        store.create(
            body,
            account=10,
            starting_beat=CharacterStore.STARTING_BEAT,
            starting_points=CharacterStore.STARTING_POINTS,
            starting_hearts=CharacterStore.STARTING_HEARTS,
        )
        profile = store.profile(10)
        self.assertEqual((profile["beat"], profile["points"], profile["hearts"]), (500_000, 1_000, 500))
        store.close()


class StartingBeatServerTests(base.ServerTestCase):
    async def asyncSetUp(self):
        with mock.patch("pruebas.test_private_server.public_config", lambda **kw: server_config.validate({
            "score_percent": 100,
            "mode": "public",
            "bind_address": "127.0.0.1",
            "public_address": "198.51.100.20",
            "beat_lounge": 0,
            **kw,
        })):
            await super().asyncSetUp()

    async def test_new_player_receives_starting_currencies_on_character_creation(self):
        self.assertEqual((self.server.starting_beat, self.server.starting_points, self.server.starting_hearts),
                         (500_000, 1_000, 500))
        nuevo_id = self.accounts.create("nuevo", "secret1")
        client, _ = await self.login_as("nuevo", "secret1")
        client.close()
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, b"nuevo\0")
        self.assertEqual(await game.receive(), (6, b"\x01\x00\x00"))
        await game.send(11, b"NuevoJug".ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
        self.assertEqual(await game.receive(), (12, struct.pack("<IB", nuevo_id, 1)))
        profile = self.server.characters.profile(nuevo_id)
        self.assertEqual((profile["beat"], profile["points"], profile["hearts"]), (500_000, 1_000, 500))
        # Al pedir sus datos (8 -> 9 y 10), el paquete 10 lleva 500 000 Beats, 1000 estrellas y 500 corazones.
        await game.send(8, b"")
        self.assertEqual(await game.receive(), (9, b"\x01"))
        ident, detail = await game.receive()
        self.assertEqual(ident, 10)
        self.assertEqual(struct.unpack_from("<III", detail, 45), (500_000, 1_000, 500))
        game.close()

    async def test_local_mode_server_defaults_to_500k_beats_1000_stars_500_hearts(self):
        srv = LabServer(REGISTRY, database=":memory:")
        try:
            self.assertEqual((srv.starting_beat, srv.starting_points, srv.starting_hearts), (500_000, 1_000, 500))
        finally:
            srv.characters.connection.close()


if __name__ == "__main__":
    unittest.main()
