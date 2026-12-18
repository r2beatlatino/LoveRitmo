"""Colecciones del Diario (servidor/juego/colecciones.py): 2022 -> 2023 con clientes simulados.

En la CI no están las tablas del juego: las pruebas usan tablas sintéticas (SYLK escrito aquí). Si las tablas
generadas existen (data/ o LR_TABLAS), la última prueba comprueba además su forma.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import json
import os
import sqlite3
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import colecciones, mail as mail_module, random_boxes
from servidor.juego.characters import CharacterStore

REQ, ANS = colecciones.CS_REQ_COLLECTION, colecciones.SC_SEND_COLLECTION
INFO_HEADER = ("id", "theme", "order", "item_type", "man1_sn", "man2_sn", "man3_sn", "man4_sn",
               "woman1_sn", "woman2_sn", "woman3_sn", "woman4_sn", "icon", "gray icon", "get")
REWARD_HEADER = ("id", "theme", "enable", "text(200)", "icon", "sender", "message", "item_m_type", "item_m_sn",
                 "item_m_owner", "item_f_type", "item_f_sn", "item_f_owner", "receive")


def sylk(table):
    """SYLK mínimo, con celdas de texto y de número como las tablas del juego."""
    lines = ["ID;PWXL;N;E"]
    for y, row in enumerate(table, 1):
        for x, value in enumerate(row, 1):
            lines.append(f'C;Y{y};X{x};K"{value}"' if isinstance(value, str) else f"C;Y{y};X{x};K{value}")
    return "\n".join(lines + ["E"])


def synthetic_tables():
    """Tema 1: 3 máscaras (SN 101-103 de hombre, 201-203 de mujer), premio ropa sin caducidad.
    Tema 2: 2 máscaras (SN 301-302), premio mascota de 30 días. Tema 3: en la tabla pero apagado."""
    info = [INFO_HEADER]
    for row_id, (theme, order, man, woman) in enumerate(
            [(1, 1, 101, 201), (1, 2, 102, 202), (1, 3, 103, 203), (2, 1, 301, 0), (2, 2, 302, 0), (3, 1, 401, 0)], 1):
        info.append((row_id, theme, order, 1, man, 0, 0, 0, woman, 0, 0, 0, f"t{theme}_{order}.png", f"t{theme}_{order}_off.png", 0))
    reward = [REWARD_HEADER,
              (1, 1, "Yes", "Tema uno", "t1.png", "LoveRitmo", "¡Felicidades!", 1, 900, 4, 1, 901, 4, 0),
              (2, 2, "Yes", "Tema dos", "t2.png", "LoveRitmo", "¡Felicidades!", 7, 950, 3, 7, 951, 3, 0),
              (3, 3, "No", "Tema tres", "t3.png", "LoveRitmo", "¡Felicidades!", 7, 960, 3, 7, 961, 3, 0)]
    return colecciones.parse(sylk(info), sylk(reward))


def give(server, account, sn, kind=1, expires=0):
    """Objeto en el inventario (expires en el pasado = caducado)."""
    connection = server.characters.connection
    with connection:
        uid = connection.execute("SELECT MAX(COALESCE(MAX(uid), 2999999) + 1, 3000000) FROM character_shop_items").fetchone()[0]
        connection.execute("INSERT INTO character_shop_items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (uid, account, kind, sn, 2, expires, int(time.time()), 0, "beat", 1))
    return uid


def register(theme, order, sn, kind=1):
    return struct.pack("<BBBBI", 3, theme, order, kind, sn)


class ParseTests(unittest.TestCase):
    def test_tables_from_sylk(self):
        data = synthetic_tables()
        tables = colecciones.Tables(json.loads(json.dumps(data)))   # como queda en collections.json
        self.assertEqual(sorted(tables.themes), [1, 2, 3])
        self.assertEqual([tables.active(theme) for theme in (1, 2, 3, 4)], [True, True, False, False])
        self.assertEqual(sorted(tables.slots(1)), [1, 2, 3])
        self.assertTrue(tables.matches(1, 2, 1, 202))      # la máscara de mujer cuenta igual
        self.assertFalse(tables.matches(1, 2, 1, 203))     # otro orden
        self.assertFalse(tables.matches(1, 2, 7, 202))     # otro tipo
        self.assertEqual(tables.slots_of(1, 301), [(2, 1)])
        self.assertEqual(tables.slots_of(1, 401), [])      # tema apagado
        self.assertEqual(tables.prize(2, "Female"), [7, 951, 3])
        self.assertEqual(tables.prize(2, None), [7, 950, 3])
        self.assertEqual(data["temas"]["1"]["mensaje"], "¡Felicidades!")

    def test_missing_tables_give_no_themes(self):
        self.assertEqual(colecciones.parse("", ""), {"temas": {}})
        self.assertFalse(colecciones.Tables({}))
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"LR_TABLAS": folder}):
                colecciones.load.cache_clear()
                self.addCleanup(colecciones.load.cache_clear)
                self.assertEqual(colecciones.load(), {})
                Path(folder, colecciones.DATA_FILE).write_text(json.dumps(synthetic_tables()), encoding="utf-8")
                colecciones.load.cache_clear()
                self.assertEqual(sorted(colecciones.Tables(colecciones.load()).themes), [1, 2, 3])
                Path(folder, colecciones.DATA_FILE).write_text("{roto", encoding="utf-8")
                colecciones.load.cache_clear()
                self.assertEqual(colecciones.load(), {})

    def test_build_without_game_tables(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(colecciones.build(Path(folder), lambda *args: self.fail("no hay tablas")), {"temas": {}})


class StoreTests(unittest.TestCase):
    def test_migration_on_existing_database(self):
        """Una base de antes (sin las tablas de colección) las recibe al arrancar, y lo guardado se queda."""
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "characters.sqlite")
            store = CharacterStore(path)
            store.create(b"Alicia".ljust(20, b"\0") + bytes(20), 7)
            store.close()
            store = CharacterStore(path)
            names = lambda: {row[0] for row in store.connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertNotIn("coleccion_casillas", names())
            store_c = colecciones.Colecciones(store.connection, tables=synthetic_tables())
            self.assertTrue({"coleccion_casillas", "coleccion_premios", "coleccion_vistos"} <= names())
            store_c.mark_seen(7, [1, 2, 99])
            store.close()
            store = CharacterStore(path)
            self.assertEqual(colecciones.Colecciones(store.connection, tables=synthetic_tables()).seen(7), {1, 2})
            store.close()


class CollectionTests(base.ServerTestCase):
    enter = base.LobbyTests.enter   # solo el ayudante: las pruebas del lobby no se repiten aquí

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.events = []
        self.server.event = lambda *args, **fields: self.events.append((args, fields))
        self.server.colecciones.tables = colecciones.Tables(synthetic_tables())
        self.client = await self.enter("alice", "secret1", "Alicia")
        self.addCleanup(self.client.close)

    async def ask(self, body, client=None):
        client = client or self.client
        await client.send(REQ, body)
        return await client.receive()

    def mails(self, account):
        return self.server.characters.connection.execute(
            "SELECT title, text, item_kind, item_sn, item_duration, item_state FROM mail WHERE owner = ? AND item_kind != 0",
            (account,)).fetchall()

    async def test_seen_themes_are_kept_between_sessions(self):
        self.assertEqual(await self.ask(b"\x01"), (ANS, bytes((1, 0))))
        # El 4 no tiene respuesta: lo siguiente que llega es la del 1. Los temas inventados no se guardan.
        await self.client.send(REQ, bytes((4, 4, 1, 2, 3, 77)))
        self.assertEqual(await self.ask(b"\x01"), (ANS, bytes((1, 3, 1, 2, 3))))
        self.assertEqual(self.server.colecciones.seen(self.alice), {1, 2, 3})

    async def test_register_complete_and_claim_once(self):
        give(self.server, self.alice, 301)
        self.assertEqual(await self.ask(register(2, 1, 301)), (ANS, bytes((3, 1, 2, 1))))
        self.assertEqual(await self.ask(b"\x05\x02\x01"), (ANS, bytes((5, 0, 2))))     # falta una casilla
        give(self.server, self.alice, 302)                                               # llega por correo
        self.assertEqual(await self.ask(register(2, 2, 302)), (ANS, bytes((3, 1, 2, 2))))
        detail = [fields for args, fields in self.events if args == ("coleccion",)][-1]
        self.assertTrue(detail["complete"])
        await self.client.send(REQ, b"\x05\x02\x02")
        self.assertEqual(await self.client.receive(), (ANS, bytes((5, 1, 2))))
        self.assertEqual((await self.client.receive())[0], mail_module.SC_MSN_MAIL)        # aviso del correo
        title, text, kind, sn, duration, state = self.mails(self.alice)[0]
        self.assertEqual((kind, sn, duration, state), (7, 950, 3, mail_module.PENDING))
        self.assertEqual((title, text), ("Premio de la colección 2".encode("cp1252"), "¡Felicidades!".encode("cp1252")))
        # Una sola vez por personaje.
        self.assertEqual(await self.ask(b"\x05\x02\x02"), (ANS, bytes((5, 0, 2))))
        self.assertEqual(len(self.mails(self.alice)), 1)
        me = struct.pack("<I", self.alice)
        self.assertEqual(await self.ask(b"\x02" + me), (ANS, b"\x02" + me + bytes((2, 2, 1, 2, 2, 1, 2))))

    async def test_invalid_slots_answer_zero(self):
        give(self.server, self.alice, 101)
        give(self.server, self.alice, 401)
        cases = [(register(77, 1, 101), (77, 1)),    # tema que no está en la tabla
                 (register(1, 9, 101), (1, 9)),      # orden que no existe
                 (register(1, 2, 101), (1, 2)),      # el objeto es de otra casilla
                 (register(1, 1, 101, kind=7), (1, 1)),   # otro tipo
                 (register(1, 3, 103), (1, 3)),      # no lo tiene ni lo tuvo
                 (register(3, 1, 401), (3, 1)),      # tema apagado
                 (b"\x03\x01\x01", (1, 1))]          # paquete corto: igual se contesta (libera el gestor)
        for body, (theme, order) in cases:
            with self.subTest(body=body.hex()):
                self.assertEqual(await self.ask(body), (ANS, bytes((3, 0, theme, order))))
        self.assertEqual(await self.ask(register(1, 1, 101)), (ANS, bytes((3, 1, 1, 1))))
        # Repetida: ok = 0, para que el cliente no repita el cartel de «colección completa».
        self.assertEqual(await self.ask(register(1, 1, 101)), (ANS, bytes((3, 0, 1, 1))))
        self.assertEqual(self.server.colecciones.registered(self.alice), {(1, 1)})

    async def test_masks_already_owned_count_and_stay_after_expiry(self):
        # Antes de las colecciones: una vigente, una caducada (la fila queda, pero ya no la tiene: no cuenta) y la de
        # mujer de la tercera casilla.
        give(self.server, self.alice, 101)
        give(self.server, self.alice, 102, expires=int(time.time()) - 86400)
        uid = give(self.server, self.alice, 203)
        self.assertEqual(await self.ask(b"\x01"), (ANS, bytes((1, 0))))
        # Lo registrado se queda aunque el objeto ya no esté.
        with self.server.characters.connection:
            self.server.characters.connection.execute("DELETE FROM character_shop_items WHERE uid = ?", (uid,))
        me = struct.pack("<I", self.alice)
        self.assertEqual(await self.ask(b"\x02" + me), (ANS, b"\x02" + me + bytes((2, 1, 1, 1, 3, 0))))
        # Con la segunda vigente, el tema se completa al cobrar.
        give(self.server, self.alice, 102)
        self.server.colecciones.gender = lambda account: "Female"
        await self.client.send(REQ, b"\x05\x01\x03")
        self.assertEqual(await self.client.receive(), (ANS, bytes((5, 1, 1))))
        self.assertEqual((await self.client.receive())[0], mail_module.SC_MSN_MAIL)
        self.assertEqual(self.mails(self.alice)[0][2:5], (1, 901, 4))    # el de mujer, sin caducidad

    async def test_other_players_diary(self):
        bob = await self.enter("bob_2", "secret2", "Roberto")
        self.addCleanup(bob.close)
        give(self.server, self.bob, 301)
        give(self.server, self.bob, 202)
        other = struct.pack("<I", self.bob)
        self.assertEqual(await self.ask(b"\x02" + other), (ANS, b"\x02" + other + bytes((2, 1, 2, 2, 1, 0))))
        detail = [fields for args, fields in self.events if args == ("coleccion",)][-1]
        self.assertFalse(detail["own"])
        nobody = struct.pack("<I", 123456)
        self.assertEqual(await self.ask(b"\x02" + nobody), (ANS, b"\x02" + nobody + b"\0\0"))
        # Mirar el diario de otro no le cobra nada ni registra nada en el mío.
        self.assertEqual(self.server.colecciones.registered(self.alice), set())

    async def test_without_tables_everything_is_empty(self):
        self.server.colecciones.tables = colecciones.Tables({})
        give(self.server, self.alice, 101)
        me = struct.pack("<I", self.alice)
        await self.client.send(REQ, bytes((4, 1, 1)))
        self.assertEqual(await self.ask(b"\x01"), (ANS, bytes((1, 0))))
        self.assertEqual(await self.ask(b"\x02" + me), (ANS, b"\x02" + me + b"\0\0"))
        self.assertEqual(await self.ask(register(1, 1, 101)), (ANS, bytes((3, 0, 1, 1))))
        self.assertEqual(await self.ask(b"\x05\x01\x03"), (ANS, bytes((5, 0, 1))))
        self.assertEqual(self.mails(self.alice), [])

    async def test_claim_is_undone_if_the_mail_fails(self):
        for sn in (301, 302):
            give(self.server, self.alice, sn)
        with mock.patch.object(self.server.mail, "deliver", side_effect=sqlite3.OperationalError("disco lleno")):
            self.assertIsNone(self.server.colecciones.claim(self.alice, 2))
        self.assertEqual(self.server.colecciones.claimed(self.alice), set())
        self.assertIsNotNone(self.server.colecciones.claim(self.alice, 2))
        self.assertEqual(self.server.colecciones.claimed(self.alice), {2})

    async def test_claim_saved_with_its_mail_answers_one_even_if_the_notice_fails(self):
        # El correo hace su propio commit, que guarda tambien el cobro: si algo falla despues, el premio ya esta en el
        # buzon y se contesta ok = 1 (sin el aviso), no ok = 0 con el boton pidiendolo otra vez.
        for sn in (301, 302):
            give(self.server, self.alice, sn)
        real = self.server.mail.system_mail
        def then_fail(*args, **kwargs):
            real(*args, **kwargs)
            raise ValueError("aviso roto")
        with mock.patch.object(self.server.mail, "system_mail", side_effect=then_fail):
            self.assertEqual(self.server.colecciones.claim(self.alice, 2), colecciones.NO_NOTICE)
        self.assertEqual((self.server.colecciones.claimed(self.alice), len(self.mails(self.alice))), ({2}, 1))
        self.assertIsNone(self.server.colecciones.claim(self.alice, 2))

    def test_prize_is_only_the_one_of_the_gender(self):
        tables = colecciones.Tables({"temas": {"1": {"casillas": {"1": [1, [101]]}, "premio": {"Male": [1, 900, 4]}}}})
        self.assertIsNone(tables.prize(1, "Female"))
        self.assertIsNotNone(tables.prize(1, "Male"))

    async def test_unknown_selector_has_no_answer(self):
        await self.client.send(REQ, b"\x09")
        await self.client.send(REQ, b"\x02\x01")     # 2 corto: sin id no se puede contestar sin riesgo
        self.assertEqual(await self.ask(b"\x01"), (ANS, bytes((1, 0))))
        unimplemented = [fields for args, fields in self.events if args == ("unimplemented",)]
        self.assertEqual([fields["identifier"] for fields in unimplemented], [REQ, REQ])


class GeneratedTablesTests(unittest.TestCase):
    """Con las tablas generadas en esta PC (no en la CI): los 3 temas y las mismas máscaras que dan las cajas."""

    def test_generated_tables_match_the_mask_boxes(self):
        colecciones.load.cache_clear()
        self.addCleanup(colecciones.load.cache_clear)
        tables = colecciones.Tables(colecciones.load())
        if not tables:
            self.skipTest("sin collections.json (se genera al preparar el juego)")
        self.assertEqual({theme: len(tables.slots(theme)) for theme in tables.themes}, {1: 18, 2: 10, 3: 14})
        self.assertTrue(all(tables.active(theme) for theme in (1, 2, 3)))
        for theme, ranges in ((1, random_boxes._ANIMAL_MASK1_RANGES), (2, random_boxes._SEA_MASK_RANGES),
                              (3, random_boxes._ANIMAL_MASK2_RANGES)):
            boxed = {sn for numbers in ranges.values() for sn in numbers}
            listed = {sn for _kind, sns in tables.slots(theme).values() for sn in sns}
            self.assertEqual(boxed, listed)


if __name__ == "__main__":
    unittest.main()
