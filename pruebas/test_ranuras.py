"""Ranuras de personaje de Cuenta Eñeños (dos por Eñeños ID), el genero elegido en el launcher y el archivo de
personajes (nada se borra): canje con ranura y genero, la ranura 2 creada la primera vez, el genero ignorado
con personaje, GET personajes, POST personajes/archivar (ok, ajeno, conectado, pareja), el nombre liberado,
archivados y restaurar, «borrar» del panel que archiva, y la migracion de una base vieja.

Sin la instalacion del juego ni las tablas de data/: el catalogo de ropa se reemplaza por uno vacio, asi el
sexo sale del genero guardado en la cuenta.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import os
import sqlite3
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from pruebas.test_panel_gestion import ALICE_EID, BOB_EID, QUIEN, PanelTestCase
from servidor.juego.characters import CharacterStore
from servidor.login import enenos_pass
from servidor.login.accounts import ARCHIVADA_MOTIVO, AccountStore
from servidor.login.enenos_canje import CanjeServer

EID = 10000231


def creacion(nombre):
    return nombre.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5)


def sin_catalogo(test):
    """El catalogo de ropa vacio (el de data/ puede no estar, o estar): el sexo sale de la cuenta."""
    parche = mock.patch("servidor.juego.avatar_inventory.avatar_items", lambda: {})
    parche.start()
    test.addCleanup(parche.stop)


def claims(eid=EID):
    return {"sub": str(eid), "jti": "jti-" + os.urandom(6).hex(), "exp": int(time.time()) + 300}


class CanjeRanurasTests(base.TicketGateTestCase):
    auth = {"auth": "enenos", "enenos_portero_url": base.PORTERO_URL}
    keys = base.portero_keys()

    async def asyncSetUp(self):
        await super().asyncSetUp()
        sin_catalogo(self)
        self.canje.close()
        await self.canje.wait_closed()
        servidor = CanjeServer(self.config, self.accounts, self.keys, lambda *a, **k: None,
                               has_character=lambda account: self.server.characters.get(account) is not None)
        self.canje = await asyncio.start_server(servidor.handle, "127.0.0.1", 0)
        self.canje_port = self.canje.sockets[0].getsockname()[1]

    async def canjear(self, **extra):
        return await self.http("POST", "/canje", {"pase": base.make_pass(), **extra})

    async def test_canje_con_ranura_y_genero(self):
        status, dos = await self.canjear(ranura=2, genero="f")
        self.assertEqual((status, dos["ranura"], dos["usuario"], len(dos["ticket"])), (200, 2, f"e{EID}_2", 10))
        cuenta2 = self.accounts.slots(EID)[2]
        self.assertEqual(self.accounts.gender(cuenta2), 1)
        # Sin ranura: la 1 (el launcher de antes), otra cuenta.
        status, uno = await self.canjear()
        self.assertEqual((status, uno["ranura"], uno["usuario"]), (200, 1, f"e{EID}"))
        cuenta1 = self.accounts.slots(EID)[1]
        self.assertNotEqual(cuenta1, cuenta2)
        self.assertEqual(self.accounts.gender(cuenta1), 0)
        self.assertEqual(self.accounts.enenos_id(cuenta2), EID)
        self.assertEqual(self.accounts.slot_of(cuenta2), (EID, 2))
        # El ticket entra a la cuenta de ESA ranura y el juego ofrece crear una chica (6 = (1, genero, 0)).
        status, dos = await self.canjear(ranura=2)
        client, body = await self.direct_login(dos["ticket"])
        self.assertEqual((body[0], struct.unpack_from("<I", body, 1)[0]), (1, cuenta2))
        client.close()
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, dos["ticket"].encode() + b"\0")
        self.assertEqual(await game.receive(), (6, b"\x01\x01\x00"))
        game.close()

    async def test_ranura_2_se_crea_la_primera_vez(self):
        antes = len(self.accounts.list())
        self.assertEqual(self.accounts.slots(EID), {})
        await self.canjear(ranura=2)
        cuenta2 = self.accounts.slots(EID)[2]
        self.assertEqual(self.accounts.slots(EID), {2: cuenta2})
        await self.canjear(ranura=2, genero="m")
        self.assertEqual((self.accounts.slots(EID), len(self.accounts.list())), ({2: cuenta2}, antes + 1))
        self.assertEqual(self.accounts.gender(cuenta2), 0)
        await self.canjear(ranura=1)
        self.assertEqual(len(self.accounts.list()), antes + 2)
        self.assertEqual([fila[4] for fila in self.accounts.enenos_slots()], [1, 2])

    async def test_genero_ignorado_con_personaje(self):
        await self.canjear(genero="m")
        cuenta = self.accounts.slots(EID)[1]
        self.server.characters.create(creacion("Kai"), cuenta)
        status, respuesta = await self.canjear(genero="f")
        self.assertEqual((status, respuesta["ranura"]), (200, 1))
        self.assertEqual(self.accounts.gender(cuenta), 0)
        # Sin personaje se puede cambiar cuantas veces quiera antes de crearlo.
        await self.canjear(ranura=2, genero="f")
        await self.canjear(ranura=2, genero="m")
        self.assertEqual(self.accounts.gender(self.accounts.slots(EID)[2]), 0)

    async def test_ranura_y_genero_invalidos(self):
        pase = base.make_pass()
        for malo in (0, 3, "2", True):  # la puerta frena 10 pedidos por minuto e IP
            with self.subTest(ranura=malo):
                self.assertEqual(await self.http("POST", "/canje", {"pase": pase, "ranura": malo}), (400, {"error": "ranura_invalida"}))
        for malo in ("x", 1):
            with self.subTest(genero=malo):
                self.assertEqual(await self.http("POST", "/canje", {"pase": pase, "genero": malo}), (400, {"error": "genero_invalido"}))
        # El pase no se gasto con los pedidos mal armados; ranura null = 1.
        status, respuesta = await self.http("POST", "/canje", {"pase": pase, "ranura": None, "genero": None})
        self.assertEqual((status, respuesta["ranura"]), (200, 1))
        self.assertEqual(self.accounts.slots(EID), {1: self.accounts.slots(EID)[1]})

    async def test_suspendida_por_cualquier_ranura(self):
        await self.canjear(ranura=1)
        self.accounts.ban(f"e{EID}", 3600, "prueba")
        self.assertEqual(await self.canjear(ranura=2), (403, {"error": "cuenta_suspendida"}))
        self.assertEqual(self.accounts.slots(EID).get(2), None)


class RanurasPanelTestCase(PanelTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        sin_catalogo(self)
        # La segunda ranura de Alicia: otra cuenta del mismo Eñeños ID.
        self.alice2 = self.accounts.create("alice_dos", "secret3", gender=1)
        self.accounts.link_slot(ALICE_EID, self.alice2, 2)

    def archivo(self, cuenta):
        return self.server.characters.connection.execute(
            "SELECT nombre, enenos_id, ranura, quien, origen, motivo, restaurado FROM personajes_archivados WHERE account = ? ORDER BY id DESC",
            (cuenta,)).fetchone()


class PersonajesTests(RanurasPanelTestCase):
    async def test_personajes(self):
        self.assertEqual(await self.get(f"personajes?enenos_id={ALICE_EID}"), (200, {"personajes": [], "maximo": 2}))
        self.personaje(self.alice, "Alicia")
        self.personaje(self.alice2, "Alita")
        self.server.characters.set_level(7, self.alice2)
        status, datos = await self.get(f"personajes?enenos_id={ALICE_EID}")
        self.assertEqual(status, 200)
        self.assertEqual(datos, {"maximo": 2, "personajes": [
            {"id": self.alice, "nick": "Alicia", "sexo": "m", "nivel": 1, "conectado": False, "ranura": 1},
            {"id": self.alice2, "nick": "Alita", "sexo": "f", "nivel": 7, "conectado": False, "ranura": 2}]})
        # Bob no tiene personaje; un Eñeños ID sin cuentas tampoco.
        self.assertEqual((await self.get(f"personajes?enenos_id={BOB_EID}"))[1]["personajes"], [])
        self.assertEqual((await self.get("personajes?enenos_id=42"))[1], {"personajes": [], "maximo": 2})
        for malo in ("", "abc", "0"):
            self.assertEqual((await self.get(f"personajes?enenos_id={malo}"))[0], 400)
        self.assertEqual((await self.get("personajes"))[0], 400)
        self.assertIn("personajes", (await self.get("capacidades"))[1]["acciones"])

    async def test_buscar_ficha_y_conectados_muestran_la_ranura(self):
        self.personaje(self.alice2, "Alita")
        filas = (await self.get(f"buscar?q={ALICE_EID}"))[1]["filas"]
        self.assertEqual([(f["id"], f["enenos_id"], f["ranura"]) for f in filas], [(self.alice, ALICE_EID, 1), (self.alice2, ALICE_EID, 2)])
        ficha = (await self.get(f"ficha/{self.alice2}"))[1]
        self.assertEqual((ficha["enenos_id"], ficha["ranura"], ficha["archivado"]), (ALICE_EID, 2, False))
        self.assertEqual(self.server.gestion.enenos_de(self.alice2), ALICE_EID)   # GM del chat: las dos cuentas son de la persona
        juego = await self.enter("alice_dos", "secret3", "Alita")
        await base.wait_for_condition(lambda: self.alice2 in self.server.lobby.members)
        fila = (await self.get("conectados"))[1]["filas"][0]
        self.assertEqual((fila["id"], fila["enenos_id"], fila["ranura"]), (self.alice2, ALICE_EID, 2))
        juego.close()


class ArchivarTests(RanurasPanelTestCase):
    async def test_archivar_ok_y_nombre_liberado(self):
        self.personaje(self.alice, "Alicia")
        self.personaje(self.alice2, "Alita")
        self.server.characters.update_profile({**self.server.characters.profile(self.alice), "cash": 50}, self.alice)
        status, respuesta = await self.http("POST", "personajes/archivar", {"enenos_id": ALICE_EID, "id": self.alice},
                                            {"X-Ficha-Interna": "ficha-de-prueba-123", "X-Coordinador-Quien": f"launcher:{ALICE_EID}", "X-R2": "1"})
        self.assertEqual((status, respuesta), (200, {"ok": True}))
        # Ya no es un personaje vivo, pero nada se borro: lo suyo sigue con su numero de cuenta.
        self.assertIsNone(self.server.characters.get(self.alice))
        con = self.server.characters.connection
        self.assertEqual(con.execute("SELECT cash FROM character_settings WHERE account = ?", (self.alice,)).fetchone(), (50,))
        self.assertEqual(self.archivo(self.alice), ("Alicia", ALICE_EID, 1, f"launcher:{ALICE_EID}", "launcher",
                                                     "pedido por el jugador desde el launcher", 0))
        self.assertEqual((await self.get(f"personajes?enenos_id={ALICE_EID}"))[1]["personajes"][0]["id"], self.alice2)
        # La ranura 1 quedo libre y la cuenta archivada no entra.
        self.assertEqual(self.accounts.slots(ALICE_EID), {2: self.alice2})
        self.assertEqual(self.accounts.connection.execute("SELECT ban_reason FROM accounts WHERE id = ?", (self.alice,)).fetchone()[0], ARCHIVADA_MOTIVO)
        client, body = await self.login_as("alice", "secret1")
        self.assertNotEqual(body[0], 1)
        client.close()
        self.assertEqual(self.accounts.connection.execute("SELECT hasta > 0, motivo FROM enenos_ranuras WHERE account = ?", (self.alice,)).fetchone(),
                         (1, "pedido por el jugador desde el launcher"))
        # El nombre se libero: otro personaje lo puede usar.
        self.assertIsNone(self.server.characters.account_by_name(b"Alicia"))
        self.personaje(self.bob, "Alicia")
        self.assertEqual(self.server.characters.account_by_name(b"ALICIA"), self.bob)
        # El proximo canje de la ranura 1 crea una cuenta nueva y vacia.
        self.accounts.redeem_pass(claims(ALICE_EID), "203.0.113.9", 120, 10, 1)
        nueva = self.accounts.slots(ALICE_EID)[1]
        self.assertNotIn(nueva, (self.alice, self.alice2))
        self.assertIsNone(self.server.characters.get(nueva))
        self.assertEqual(self.auditoria()[-1], (f"launcher:{ALICE_EID}", "launcher", "archivar", self.alice))
        # La ficha del archivado lo dice.
        ficha = (await self.get(f"ficha/{self.alice}"))[1]
        self.assertEqual((ficha["archivado"], ficha["enenos_id"], ficha["nick"]), (True, ALICE_EID, "Alicia"))

    async def test_archivar_ajeno_o_sin_personaje_es_404(self):
        self.personaje(self.alice, "Alicia")
        self.personaje(self.bob, "Roberto")
        for cuerpo in ({"enenos_id": BOB_EID, "id": self.alice}, {"enenos_id": ALICE_EID, "id": self.bob},
                       {"enenos_id": ALICE_EID, "id": self.alice2}, {"enenos_id": ALICE_EID, "id": 999}):
            with self.subTest(cuerpo=cuerpo):
                self.assertEqual((await self.post("personajes/archivar", cuerpo))[0], 404)
        self.assertEqual((await self.post("personajes/archivar", {"id": self.alice}))[0], 400)
        self.assertIsNotNone(self.server.characters.get(self.alice))
        self.assertIsNotNone(self.server.characters.get(self.bob))

    async def test_archivar_conectado_o_con_pareja_es_409(self):
        self.personaje(self.alice, "Alicia")
        self.personaje(self.bob, "Roberto")
        with self.server.characters.connection as con:
            con.execute("INSERT INTO couples(a, b, created) VALUES (?, ?, 0)", (self.alice, self.bob))
        status, error = await self.post("personajes/archivar", {"enenos_id": ALICE_EID, "id": self.alice})
        self.assertEqual(status, 409)
        self.assertIn("pareja", error["error"])
        with self.server.characters.connection as con:
            con.execute("DELETE FROM couples")
        juego = await self.enter("alice", "secret1", "Alicia")
        await base.wait_for_condition(lambda: self.alice in self.server.lobby.members)
        status, error = await self.post("personajes/archivar", {"enenos_id": ALICE_EID, "id": self.alice})
        self.assertEqual(status, 409)
        self.assertIn("conectado", error["error"])
        juego.close()
        self.assertIsNotNone(self.server.characters.get(self.alice))
        self.assertEqual(self.accounts.slots(ALICE_EID)[1], self.alice)

    async def test_borrar_del_panel_archiva(self):
        self.personaje(self.alice, "Alicia")
        copias = []
        self.server.gestion.copia = copias.append
        self.assertEqual((await self.post("borrar", {"id": self.alice, "confirmar": "Otra"}))[0], 400)
        self.assertEqual(await self.post("borrar", {"id": self.alice, "confirmar": "alicia"}),
                         (200, {"ok": True, "copia": True, "archivado": True}))
        self.assertEqual(copias, ["antes-de-borrar"])
        self.assertEqual(self.archivo(self.alice)[3:6], (QUIEN, "panel", "borrado desde el panel"))
        self.assertEqual(self.auditoria()[-1], (QUIEN, "panel", "archivar", self.alice))

    async def test_borrar_una_cuenta_propia_le_deja_el_usuario(self):
        # Bob no es de Cuenta Eñeños en esta prueba: su usuario y contraseña pasan a una cuenta nueva.
        with self.accounts.connection:
            self.accounts.connection.execute("DELETE FROM enenos_ranuras WHERE account = ?", (self.bob,))
        self.personaje(self.bob, "Roberto")
        self.assertEqual((await self.post("borrar", {"id": self.bob, "confirmar": "Roberto"}))[0], 200)
        client, body = await self.login_as("bob_2", "secret2")
        self.assertEqual(body[0], 1)
        nueva = struct.unpack_from("<I", body, 1)[0]
        client.close()
        self.assertNotEqual(nueva, self.bob)
        self.assertIsNone(self.server.characters.get(nueva))
        self.assertEqual(self.accounts.username(self.bob), f"_a{self.bob}")
        # Sin ranura no se restaura.
        self.assertEqual((await self.post("restaurar", {"id": self.bob, "ranura": 1}))[0], 409)


class RestaurarTests(RanurasPanelTestCase):
    async def archivar_alicia(self):
        self.personaje(self.alice, "Alicia")
        self.assertEqual((await self.post("personajes/archivar", {"enenos_id": ALICE_EID, "id": self.alice}))[0], 200)

    async def test_archivados_y_restaurar_en_otra_ranura(self):
        await self.archivar_alicia()
        status, datos = await self.get(f"archivados?enenos_id={ALICE_EID}")
        self.assertEqual(status, 200)
        fila = datos["filas"][0]
        self.assertEqual({k: fila[k] for k in ("id", "nick", "nivel", "enenos_id", "ranura", "nombre_libre", "quien", "origen")},
                         {"id": self.alice, "nick": "Alicia", "nivel": 1, "enenos_id": ALICE_EID, "ranura": 1,
                          "nombre_libre": True, "quien": QUIEN, "origen": "launcher"})
        self.assertEqual((await self.get(f"archivados?enenos_id={BOB_EID}"))[1], {"filas": []})
        # La ranura 2 tiene personaje: ocupada.
        self.personaje(self.alice2, "Alita")
        status, error = await self.post("restaurar", {"id": self.alice, "ranura": 2})
        self.assertEqual(status, 409)
        self.assertIn("ocupada", error["error"])
        for malo in ({"id": self.alice, "ranura": 3}, {"id": self.alice}):
            self.assertEqual((await self.post("restaurar", malo))[0], 400)
        self.assertEqual((await self.post("restaurar", {"id": self.bob, "ranura": 1}))[0], 404)
        # La ranura 1 esta libre: vuelve, con todo lo suyo, y entra de nuevo.
        self.assertEqual(await self.post("restaurar", {"id": self.alice, "ranura": 1}), (200, {"ok": True, "id": self.alice, "ranura": 1}))
        self.assertEqual(self.server.characters.profile(self.alice)["name"], "Alicia")
        self.assertEqual(self.accounts.slots(ALICE_EID), {1: self.alice, 2: self.alice2})
        self.assertEqual(self.archivo(self.alice)[6] > 0, True)
        self.assertEqual((await self.get(f"archivados?enenos_id={ALICE_EID}"))[1], {"filas": []})
        client, body = await self.login_as("alice", "secret1")
        self.assertEqual((body[0], struct.unpack_from("<I", body, 1)[0]), (1, self.alice))
        client.close()
        self.assertEqual(self.auditoria()[-1], (QUIEN, "panel", "restaurar", self.alice))
        # Ya no esta archivado.
        self.assertEqual((await self.post("restaurar", {"id": self.alice, "ranura": 1}))[0], 404)

    async def test_restaurar_reemplaza_una_cuenta_vacia(self):
        await self.archivar_alicia()
        self.accounts.redeem_pass(claims(ALICE_EID), "203.0.113.9", 120, 10, 1)
        vacia = self.accounts.slots(ALICE_EID)[1]
        self.assertEqual((await self.post("restaurar", {"id": self.alice, "ranura": 1}))[0], 200)
        self.assertEqual(self.accounts.slots(ALICE_EID)[1], self.alice)
        self.assertIsNone(self.accounts.slot_of(vacia))
        # Su ticket de ese canje ya no sirve.
        self.assertEqual(self.accounts.connection.execute("SELECT MAX(expires) FROM tickets WHERE account = ?", (vacia,)).fetchone()[0], 0)

    async def test_restaurar_con_el_nombre_tomado(self):
        await self.archivar_alicia()
        self.personaje(self.bob, "ALICIA")
        status, error = await self.post("restaurar", {"id": self.alice, "ranura": 1})
        self.assertEqual(status, 409)
        self.assertIn("nombre", error["error"])
        self.assertFalse((await self.get(f"archivados?enenos_id={ALICE_EID}"))[1]["filas"][0]["nombre_libre"])
        self.assertIsNone(self.server.characters.get(self.alice))
        self.assertIsNone(self.accounts.slot_of(self.alice))


class MigracionTests(unittest.TestCase):
    """Una base de cuentas de antes (una cuenta por Eñeños ID, en enenos_links) con un personaje en e<uid>."""

    def test_base_vieja(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "accounts.sqlite"
            vieja = sqlite3.connect(ruta)
            with vieja:
                # El esquema de antes de las ranuras (sin enenos_ranuras ni gender).
                vieja.execute("""CREATE TABLE accounts (
                    id INTEGER PRIMARY KEY CHECK(id >= 10), username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    salt BLOB NOT NULL, secret_hash BLOB NOT NULL, created REAL NOT NULL,
                    banned_until REAL NOT NULL DEFAULT 0, ban_reason TEXT NOT NULL DEFAULT '',
                    last_login REAL NOT NULL DEFAULT 0, last_ip TEXT NOT NULL DEFAULT '')""")
                vieja.execute("""CREATE TABLE enenos_links (
                    enenos_id INTEGER PRIMARY KEY, account INTEGER NOT NULL UNIQUE REFERENCES accounts(id),
                    name TEXT NOT NULL DEFAULT '', linked REAL NOT NULL)""")
                vieja.execute("INSERT INTO accounts(id, username, salt, secret_hash, created) VALUES (10, ?, x'00', x'00', 1)", (f"e{EID}",))
                vieja.execute("INSERT INTO accounts(id, username, salt, secret_hash, created) VALUES (11, 'local', x'00', x'00', 1)")
                vieja.execute("INSERT INTO enenos_links VALUES (?, 10, 'Lunita', 5)", (EID,))
            vieja.close()
            personajes = CharacterStore(str(Path(carpeta) / "characters.sqlite"))
            personajes.create(creacion("Lunita"), 10)
            personajes.close()
            for _ in range(2):  # abrirla dos veces no duplica nada
                store = AccountStore(str(ruta))
                self.assertEqual(store.slots(EID), {1: 10})
                self.assertEqual((store.enenos_id(10), store.slot_of(10), store.enenos_id(11)), (EID, (EID, 1), None))
                self.assertEqual(store.enenos_links(), [(EID, f"e{EID}", "Lunita", 10)])
                self.assertEqual(store.gender(10), 0)
                store.close()
            store = AccountStore(str(ruta))
            # Sin ranura sigue entrando a la misma cuenta (la del personaje); la ranura 2 es otra.
            usuario, _, _ = store.redeem_pass(claims(), "203.0.113.9", 120, 10)
            self.assertEqual((usuario, store.slots(EID)), (f"e{EID}", {1: 10}))
            usuario, _, _ = store.redeem_pass(claims(), "203.0.113.9", 120, 10, 2, 1)
            self.assertEqual(usuario, f"e{EID}_2")
            self.assertEqual(store.slots(EID), {1: 10, 2: 12})
            self.assertEqual((store.gender(12), store.gender(10)), (1, 0))
            self.assertEqual(store.connection.execute("SELECT account FROM enenos_links").fetchall(), [(10,)])
            store.close()
            personajes = CharacterStore(str(Path(carpeta) / "characters.sqlite"))
            self.assertEqual(personajes.profile(10)["name"], "Lunita")
            personajes.close()


if __name__ == "__main__":
    unittest.main()
