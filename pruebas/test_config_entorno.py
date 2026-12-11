"""Configuracion por variables LR_* (pisan server.json y bastan sin el), audiencia del pase por
entorno, clave publica del portero escrita en una variable y raices de tablas (LR_TABLAS) y
estado (LR_ESTADO). Sin variables, todo igual que siempre.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import importlib.util
import ipaddress
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas.comun_plataforma import PUBLIC, ROOT, make_pass, platform_env
from servidor.comun import rutas, server_config
from servidor.login import enenos_pass


class EnvironmentConfigTests(unittest.TestCase):
    def test_without_variables_nothing_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(server_config.load(Path(folder) / "no-existe.json", {}), server_config.validate({}, {}))
            self.assertEqual(server_config.env_overrides({}), {})
            config = server_config.validate({}, {})
            self.assertEqual((config["mode"], config["enenos_game"], config["environment"], config["trusted_proxies"]),
                             ("local", "loveritmo", "", ()))
            self.assertEqual(config["accounts_database"], ROOT / "data" / "accounts.sqlite")
            # Vacias = sin cambio (docker compose pasa ${X:-} vacias).
            self.assertEqual(server_config.env_overrides({"LR_MODO": "", "LR_PUERTO_LOGIN": " "}), {})

    def test_variables_override_server_json(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "server.json"
            path.write_text(json.dumps({"mode": "public", "bind_address": "0.0.0.0", "public_address": "203.0.113.7",
                                        "login_port": 16101, "max_connections": 50}), encoding="utf-8")
            config = server_config.load(path, {"LR_PUERTO_LOGIN": "17101", "LR_PUERTO_JUEGO": "17102",
                                               "LR_PUERTO_CANJE": "17103", "LR_IP_PUBLICA": "198.51.100.30"})
            self.assertEqual((config["login_port"], config["game_port"], config["canje_port"]), (17101, 17102, 17103))
            self.assertEqual((config["public_address"], config["bind_address"], config["max_connections"]),
                             ("198.51.100.30", "0.0.0.0", 50))
            self.assertEqual(server_config.load(path, {})["login_port"], 16101)

    def test_starts_from_variables_alone(self):
        config = server_config.load_environment(platform_env(LR_ESCUCHA="0.0.0.0"))
        self.assertEqual((config["mode"], config["bind_address"], config["auth"]), ("public", "0.0.0.0", "enenos"))
        self.assertEqual((config["environment"], config["enenos_game"]), ("prueba", "loveritmo-prueba"))
        self.assertEqual(enenos_pass.parse_public_key(config["enenos_public_key"]), {"": PUBLIC})
        prod = server_config.load_environment(platform_env(LR_ENTORNO="prod", LR_MODO="publico"))
        self.assertEqual((prod["mode"], prod["enenos_game"]), ("public", "loveritmo"))
        chosen = server_config.load_environment(platform_env(LR_PASE_JUEGO="loveritmo-ensayo"))
        self.assertEqual(chosen["enenos_game"], "loveritmo-ensayo")

    def test_bad_values_are_rejected(self):
        for bad in ({"LR_PUERTO_LOGIN": "dieciseis"}, {"LR_ENTORNO": "produccion"}, {"LR_PROXIES": "proxy.local"},
                    {"LR_CLAVE_PUBLICA": "no-es-una-clave"}, {"LR_MODO": "abierto"}, {"LR_IP_PUBLICA": "juego.example"},
                    {"LR_PORTERO_URL": "http://inseguro.example"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                server_config.load_environment(platform_env(**bad))
        with self.assertRaises(ValueError):
            server_config.validate({"desconocida": 1}, {})

    def test_public_key_formats(self):
        jwk = {"kty": "OKP", "crv": "Ed25519", "alg": "EdDSA", "kid": "k1", "x": enenos_pass.b64u(PUBLIC)}
        for text in (enenos_pass.b64u(PUBLIC), PUBLIC.hex(), PUBLIC.hex().upper(), json.dumps({"keys": [jwk]}), json.dumps(jwk)):
            with self.subTest(text=text[:20]):
                self.assertEqual(list(enenos_pass.parse_public_key(text).values()), [PUBLIC])
        for text in ("", "abc", "00" * 31, json.dumps({"keys": []})):
            with self.assertRaises(ValueError):
                enenos_pass.parse_public_key(text)
        # El nombre que comparte la plataforma tambien vale; LR_CLAVE_PUBLICA gana si estan las dos.
        environ = platform_env(LR_CLAVE_PUBLICA="", R2_CUENTAS_CLAVE_PUBLICA=enenos_pass.b64u(PUBLIC))
        self.assertEqual(server_config.load_environment(environ)["enenos_public_key"], enenos_pass.b64u(PUBLIC))
        other = enenos_pass.public_key(bytes(32)).hex()
        environ = platform_env(R2_CUENTAS_CLAVE_PUBLICA=other)
        self.assertEqual(server_config.load_environment(environ)["enenos_public_key"], PUBLIC.hex())

    def test_audience_by_environment(self):
        keys = {"": PUBLIC}
        prueba = server_config.load_environment(platform_env())
        prod = server_config.load_environment(platform_env(LR_ENTORNO="prod"))
        self.assertEqual(enenos_pass.check_pass(make_pass("loveritmo-prueba"), keys, prueba["enenos_issuer"], prueba["enenos_game"])["sub"], "10000231")
        for config, token in ((prueba, make_pass("loveritmo")), (prod, make_pass("loveritmo-prueba"))):
            with self.assertRaises(enenos_pass.PassRejected):
                enenos_pass.check_pass(token, keys, config["enenos_issuer"], config["enenos_game"])

    def test_trusted_proxies(self):
        config = server_config.load_environment(platform_env(LR_PROXIES="172.16.0.0/12, 127.0.0.1"))
        self.assertEqual(config["trusted_proxies"], (ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("127.0.0.1/32")))
        self.assertEqual(server_config.validate({"trusted_proxies": ["10.0.0.0/8"]}, {})["trusted_proxies"],
                         (ipaddress.ip_network("10.0.0.0/8"),))


class RootTests(unittest.TestCase):
    def test_state_root(self):
        with tempfile.TemporaryDirectory() as folder:
            environ = {"LR_ESTADO": folder}
            config = server_config.validate({}, environ)
            self.assertEqual(config["accounts_database"], Path(folder) / "accounts.sqlite")
            self.assertEqual(config["characters_database"], Path(folder) / "characters.sqlite")
            self.assertEqual(config["enenos_jwks"], Path(folder) / "enenos-jwks.json")
            absolute = Path(folder) / "otra" / "c.sqlite"
            self.assertEqual(server_config.validate({"characters_database": str(absolute)}, environ)["characters_database"], absolute)
            self.assertEqual(rutas.carpeta_estado(environ), Path(folder))
        self.assertEqual(rutas.carpeta_estado({}), ROOT / "data")

    def test_table_root(self):
        self.assertEqual(rutas.tabla("songs.json", {}), ROOT / "evidence" / "songs.json")
        self.assertEqual(rutas.tabla("levels.json", {}), ROOT / "data" / "levels.json")
        with tempfile.TemporaryDirectory() as folder:
            for name in rutas.ORIGEN:
                self.assertEqual(rutas.tabla(name, {"LR_TABLAS": folder}), Path(folder) / name)

    def test_loaders_read_the_table_root(self):
        from servidor.juego import avatar_inventory, bots, shop_catalog
        from servidor.juego.room_runtime import RoomSession
        with tempfile.TemporaryDirectory() as folder:
            tables = Path(folder)
            (tables / "levels.json").write_text(json.dumps({str(n): n * 10 for n in range(1, 101)}), encoding="utf-8")
            (tables / "bots.json").write_text(json.dumps({"count": 9}), encoding="utf-8")
            (tables / "shop-items.json").write_text(json.dumps({"8:1": {"name": "prueba"}}), encoding="utf-8")
            (tables / "avatar-items.json").write_text(json.dumps({"7": {"class": "Form_00_Male"}}), encoding="utf-8")
            (tables / "songs.json").write_text(json.dumps([]), encoding="utf-8")
            with mock.patch.dict(os.environ, {"LR_TABLAS": folder}):
                spec = importlib.util.spec_from_file_location("progresion_tablas", ROOT / "servidor" / "juego" / "progression.py")
                progression = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(progression)
                self.assertEqual(progression.LEVEL_XP[3], 30)
                # Lee el bots.json de las tablas (invalido a proposito), no el de la raiz que recibe.
                with self.assertRaisesRegex(ValueError, "entre 0 y 5"):
                    bots.load_settings(Path(folder) / "no-es-la-raiz")
                for cached in (shop_catalog.catalog, avatar_inventory.avatar_items):
                    cached.cache_clear()
                try:
                    self.assertEqual(shop_catalog.catalog(), {"8:1": {"name": "prueba"}})
                    self.assertEqual(avatar_inventory.avatar_items(), {"7": {"class": "Form_00_Male"}})
                finally:
                    for cached in (shop_catalog.catalog, avatar_inventory.avatar_items):
                        cached.cache_clear()
                with mock.patch("servidor.juego.room_runtime.json.loads", side_effect=ValueError("leida")) as loads, \
                        mock.patch.object(Path, "read_text", lambda self, **kwargs: str(self)):
                    with self.assertRaises(ValueError):
                        RoomSession(None)
                    self.assertEqual(Path(loads.call_args[0][0]), tables / "songs.json")

    def test_login_layout_goes_to_the_state_root(self):
        from servidor.login.auth_protocol import record_layout
        with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as base:
            with mock.patch.dict(os.environ, {"LR_ESTADO": state}):
                record_layout(base, 1, b"alice\0secret1\0")
            self.assertTrue((Path(state) / "login-layout.ndjson").is_file())
            self.assertFalse((Path(base) / "evidence").exists())


if __name__ == "__main__":
    unittest.main()
