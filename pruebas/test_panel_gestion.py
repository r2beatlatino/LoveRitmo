"""Gestion desde el panel del Coordinador («contrato1», servidor/gestion/panel.py) y comandos de GM del chat
(servidor/gestion/comandos.py): la puerta (ficha -> 404, X-R2 -> 403), buscar, ficha, monedas que nunca
quedan en negativo, nivel, apodo, avisar, echar, borrar, la ropa (catalogo, dar, quitar, vestir y cuerpo), la
auditoria, los bots por panel y por .bots y los permisos de GM que da el Coordinador.

Sin la instalacion del juego: progression se sustituye (como en test_private_server) y las fichas de los
bots son de prueba (el catalogo de ropa no esta en GitHub).
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import contextlib
import io
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from pruebas.comun_plataforma import free_ports, platform_env
from servidor import main as servidor_main
from servidor.comun import server_config
from servidor.comun.transport import read_packet
from servidor.gestion.panel import Panel
from servidor.gestion.permisos import Permisos
from servidor.juego import rooms

FICHA = "ficha-de-prueba-123"
QUIEN = "coordinador:ana"
ALICE_EID, BOB_EID = 10000231, 10000777
PERFILES = [{"name": name, "form": "Form_00_Male", "level": 10, "accuracy": 100, "appearance": [1, 2, 3, 4, 5]}
            for name in ("Luna", "Kai", "Mika", "Ren", "Sora")]


def cabeceras(post=False, ficha=FICHA, **extra):
    datos = {"X-Ficha-Interna": ficha, "X-Coordinador-Quien": QUIEN} if ficha is not None else {}
    if post:
        datos["X-R2"] = "1"
    datos.update(extra)
    return datos


class PanelTestCase(base.ServerTestCase):
    """Un servidor publico con Alicia (Eñeños ID ALICE_EID) y Bob (BOB_EID) y la puerta del panel abierta."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        with self.accounts.connection:
            for eid, account in ((ALICE_EID, self.alice), (BOB_EID, self.bob)):
                self.accounts.link_slot(eid, account)
        self.events = []
        self.server.event = lambda kind, **fields: self.events.append((kind, fields))
        self.panel = Panel(self.server.gestion, FICHA, "prueba")
        self.puerta = await asyncio.start_server(self.panel.handle, "127.0.0.1", 0)
        self.puerto = self.puerta.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.puerta.close()
        await self.puerta.wait_closed()
        await super().asyncTearDown()

    async def http(self, metodo, ruta, cuerpo=None, headers=None, puerto=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", puerto or self.puerto)
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else b""
        extra = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
        writer.write(f"{metodo} /interno/panel/{ruta} HTTP/1.1\r\nHost: x\r\n{extra}Content-Length: {len(datos)}\r\n\r\n".encode() + datos)
        await writer.drain()
        respuesta = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        cabeza, _, resto = respuesta.partition(b"\r\n\r\n")
        return int(cabeza.split()[1]), json.loads(resto)

    async def get(self, ruta):
        return await self.http("GET", ruta, headers=cabeceras())

    async def post(self, ruta, cuerpo):
        return await self.http("POST", ruta, cuerpo, cabeceras(post=True))

    def personaje(self, account, nombre):
        self.server.characters.create(nombre.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), account)

    async def enter(self, username, password, character):
        client, _ = await self.login_as(username, password)
        client.close()
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, username.encode() + b"\0")
        identificador, cuerpo = await game.receive()
        # 6 = (1, genero, 0); el genero sale de las tablas de ropa si estan en data/ (con las del juego puede ser 1)
        self.assertEqual((identificador, cuerpo[0], cuerpo[2], len(cuerpo)), (6, 1, 0, 3))
        if self.server.characters.get(self.accounts.connection.execute(
                "SELECT id FROM accounts WHERE username = ?", (username,)).fetchone()[0]) is None:
            await game.send(11, character.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
            self.assertEqual((await game.receive())[0], 12)
        return game

    def auditoria(self):
        return self.server.characters.connection.execute(
            "SELECT quien, origen, accion, cuenta FROM gestion_auditoria ORDER BY id").fetchall()


class PuertaTests(PanelTestCase):
    async def test_sin_ficha_es_404(self):
        for headers in ({}, cabeceras(ficha="otra-ficha"), cabeceras(ficha="")):
            with self.subTest(headers=headers):
                self.assertEqual(await self.http("GET", "capacidades", headers=headers), (404, {"error": "No encontrado."}))
                # Un POST sin ficha tampoco dice que existe (404, no 403).
                self.assertEqual((await self.http("POST", "moneda", {"id": self.alice}, headers))[0], 404)
        # Un servidor sin ficha configurada no abre nada a nadie, ni con una ficha vacia.
        cerrada = Panel(self.server.gestion, "", "prueba")
        self.assertEqual((await cerrada.despachar("GET", "/interno/panel/capacidades", {"X-Ficha-Interna": ""}))[0], 404)
        self.assertEqual((await cerrada.despachar("GET", "/interno/panel/capacidades", {}))[0], 404)
        # Rutas que no existen (o no implementadas) tambien 404.
        self.assertEqual((await self.get("mute"))[0], 404)
        self.assertEqual((await self.http("GET", "../salud", headers=cabeceras()))[0], 404)

    async def test_post_sin_x_r2_es_403(self):
        self.personaje(self.alice, "Alicia")
        status, respuesta = await self.http("POST", "moneda", {"id": self.alice, "moneda": "cash", "cantidad": 5}, cabeceras())
        self.assertEqual((status, respuesta), (403, {"error": "Falta la cabecera de confirmación."}))
        self.assertEqual(self.server.characters.profile(self.alice)["cash"], 0)
        self.assertEqual(self.auditoria(), [])
        # Cuerpo que no es un objeto JSON.
        self.assertEqual((await self.http("POST", "moneda", [1, 2], cabeceras(post=True)))[0], 400)

    async def test_capacidades_y_salud(self):
        status, capacidades = await self.get("capacidades")
        self.assertEqual(status, 200)
        self.assertEqual((capacidades["juego"], capacidades["version"], capacidades["entorno"]), ("loveritmo", 1, "test"))
        self.assertEqual(capacidades["acciones"], ["ver", "aviso", "echar", "moneda", "nivel", "apodo", "borrar", "bots", "item/dar", "item/quitar", "personajes", "horario"])
        self.assertEqual([m["id"] for m in capacidades["monedas"]], ["cash", "bonus_cash", "beat", "points", "hearts", "exp"])
        self.assertEqual(Panel(self.server.gestion, FICHA, "prod").capacidades()["entorno"], "live")
        status, salud = await self.get("salud")
        self.assertEqual((status, salud["en_linea"], salud["jugando"]), (200, True, 0))
        self.assertIn("Salas abiertas", [d["nombre"] for d in salud["detalle"]])
        self.assertEqual(await self.get("salas"), (200, {"filas": []}))


class PersonasTests(PanelTestCase):
    async def test_buscar_por_apodo_id_y_enenos(self):
        self.personaje(self.alice, "Alicia")
        status, todos = await self.get("buscar?q=")
        self.assertEqual(status, 200)
        # Bob tiene cuenta Eñeños pero todavia no creo personaje: tambien aparece.
        self.assertEqual([(f["id"], f["nick"], f["enenos_id"]) for f in todos["filas"]],
                         [(self.alice, "Alicia", ALICE_EID), (self.bob, "", BOB_EID)])
        self.assertEqual(todos["filas"][1]["resumen"], "Sin personaje")
        for q in ("ali", "ALICIA", str(self.alice), str(ALICE_EID), f"e{ALICE_EID}", f"%23{ALICE_EID}"):
            with self.subTest(q=q):
                status, encontrados = await self.get(f"buscar?q={q}")
                self.assertEqual([f["id"] for f in encontrados["filas"]], [self.alice])
        self.assertFalse(encontrados["filas"][0]["conectado"])
        self.assertIn("Nivel 1", encontrados["filas"][0]["resumen"])
        self.assertEqual((await self.get("buscar?q=nadie"))[1], {"filas": []})

    async def test_ficha(self):
        # Ropa que existe en el juego: con sus tablas en data/, un SN que no es de esa parte se cambia por el de fabrica.
        self.server.characters.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", 25, 24, 598, 28, 31), self.alice)
        status, ficha = await self.get(f"ficha/{self.alice}")
        self.assertEqual(status, 200)
        self.assertEqual((ficha["id"], ficha["nick"], ficha["enenos_id"], ficha["conectado"], ficha["baneado"]),
                         (self.alice, "Alicia", ALICE_EID, False, False))
        campos = {c["nombre"]: c["valor"] for c in ficha["campos"]}
        self.assertEqual((campos["Nivel"], campos["Pareja"], campos["Fam"]), (1, "-", "-"))
        self.assertIn("Pelo 25", campos["Ropa puesta"])
        self.assertEqual(ficha["monedas"], {"cash": 0, "bonus_cash": 0, "beat": 0, "points": 0, "hearts": 0, "exp": 0})
        self.assertEqual(ficha["apariencia"]["prendas"][4], {"parte": "Zapatos", "id": 31})
        self.assertEqual(ficha["movimientos"], [])
        # Sin contraseñas, hashes ni usuarios en la respuesta.
        texto = json.dumps(ficha)
        for prohibido in ("secret", "salt", "hash", "alice"):
            self.assertNotIn(prohibido, texto.lower())
        self.assertEqual({c["nombre"]: c["valor"] for c in (await self.get(f"ficha/{self.bob}"))[1]["campos"]}, {"Personaje": "Sin crear"})
        for malo in ("999", "abc", "0", "-1"):
            self.assertEqual((await self.get(f"ficha/{malo}"))[0], 404)

    async def test_moneda_nunca_deja_negativo_y_queda_en_la_auditoria(self):
        self.personaje(self.alice, "Alicia")
        status, hecho = await self.post("moneda", {"id": self.alice, "moneda": "hearts", "cantidad": 20})
        self.assertEqual((status, hecho["antes"], hecho["despues"], hecho["en_vivo"]), (200, 0, 20, False))
        status, error = await self.post("moneda", {"id": self.alice, "moneda": "hearts", "cantidad": -21})
        self.assertEqual((status, error), (400, {"error": "Saldo insuficiente: la operación dejaría el saldo en negativo."}))
        self.assertEqual(self.server.characters.profile(self.alice)["hearts"], 20)
        self.assertEqual((await self.post("moneda", {"id": self.alice, "moneda": "hearts", "cantidad": "-20"}))[1]["despues"], 0)
        for malo in ({"moneda": "oro", "cantidad": 5}, {"moneda": "cash", "cantidad": 0}, {"moneda": "cash", "cantidad": True},
                     {"moneda": "cash", "cantidad": 1.5}, {"moneda": "cash", "cantidad": "x"}, {"moneda": "cash"},
                     {"moneda": "cash", "cantidad": 2147483648}):
            with self.subTest(malo=malo):
                status, error = await self.post("moneda", {"id": self.alice, **malo})
                self.assertEqual(status, 400)
                self.assertIsInstance(error["error"], str)
        self.assertEqual((await self.post("moneda", {"id": 999, "moneda": "cash", "cantidad": 5}))[0], 404)
        self.assertEqual((await self.post("moneda", {"id": self.bob, "moneda": "cash", "cantidad": 5}))[0], 409)
        self.assertEqual(self.server.characters.profile(self.alice)["cash"], 0)
        # La experiencia tambien es una moneda: sube el nivel con la tabla de niveles.
        status, hecho = await self.post("moneda", {"id": self.alice, "moneda": "exp", "cantidad": 550})
        self.assertEqual((hecho["despues"], hecho["nivel"]), (550, 5))
        # Solo lo que cambio queda en la auditoria, con quien lo pidio.
        self.assertEqual(self.auditoria(), [(QUIEN, "panel", "moneda", self.alice)] * 3)
        movimientos = (await self.get(f"ficha/{self.alice}"))[1]["movimientos"]
        self.assertEqual([m["que"] for m in movimientos], ["exp +550 (0 → 550)", "hearts -20 (20 → 0)", "hearts +20 (0 → 20)"])
        self.assertEqual({m["quien"] for m in movimientos}, {QUIEN})
        self.assertIn("gestion", [kind for kind, _ in self.events])

    async def test_moneda_llega_en_vivo(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        status, hecho = await self.post("moneda", {"id": self.alice, "moneda": "cash", "cantidad": 300})
        self.assertEqual((status, hecho["en_vivo"]), (200, True))
        self.assertNotIn("nota", hecho)
        self.assertEqual(await alice.receive(), (136, struct.pack("<5I", 300, 0, 0, 0, 0)))
        # La experiencia en el lobby no tiene paquete: se guarda y lo dice.
        status, hecho = await self.post("moneda", {"id": self.alice, "moneda": "exp", "cantidad": 10})
        self.assertEqual((hecho["en_vivo"], hecho["nota"]), (False, "Quedó guardado: el jugador lo verá al volver a entrar."))
        alice.close()

    async def test_nivel_y_apodo(self):
        self.personaje(self.alice, "Alicia")
        self.personaje(self.bob, "Roberto")
        status, hecho = await self.post("nivel", {"id": self.alice, "nivel": 50})
        self.assertEqual((status, hecho["antes"]["nivel"], hecho["despues"]["nivel"]), (200, 1, 50))
        self.assertEqual(self.server.characters.level(self.alice), 50)
        for malo in (0, 100, "x", None):
            self.assertEqual((await self.post("nivel", {"id": self.alice, "nivel": malo}))[0], 400)
        self.assertEqual(await self.post("apodo", {"id": self.alice, "apodo": "roberto"}), (409, {"error": "Ese apodo ya lo usa otro personaje."}))
        for malo in ("", " Ali", "x" * 20, "Ali\x01", "名字", 5):
            self.assertEqual((await self.post("apodo", {"id": self.alice, "apodo": malo}))[0], 400, malo)
        status, hecho = await self.post("apodo", {"id": self.alice, "apodo": "Alicia Ñ"})
        self.assertEqual((status, hecho["antes"], hecho["despues"]), (200, "Alicia", "Alicia Ñ"))
        self.assertEqual(self.server.characters.account_by_name("ALICIA Ñ".encode("cp1252")), self.alice)
        self.assertIsNone(self.server.characters.account_by_name(b"Alicia"))
        self.assertEqual([fila[2] for fila in self.auditoria()], ["nivel", "apodo"])

    async def test_conectados_aviso_y_echar(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        status, conectados = await self.get("conectados")
        self.assertEqual(status, 200)
        fila = conectados["filas"][0]
        self.assertEqual((fila["id"], fila["nick"], fila["enenos_id"], fila["donde"], fila["ip"]),
                         (self.alice, "Alicia", ALICE_EID, "lobby", "127.0.0.1"))
        self.assertIsInstance(fila["desde"], int)
        self.assertEqual((await self.post("aviso", {"texto": "Mantenimiento en 5 minutos", "a": "todos"}))[1], {"ok": True, "llego_a": 1})
        identifier, body = await alice.receive()
        self.assertEqual((identifier, body[0], body[1:6], body[21:24]), (561, 0xFF, b"Aviso", bytes((1, 0, 0))))
        self.assertTrue(body.endswith(b"Mantenimiento en 5 minutos"))
        self.assertEqual((await self.post("aviso", {"texto": "hola", "a": "uno", "id": self.bob}))[1], {"ok": True, "llego_a": 0})
        self.assertEqual((await self.post("aviso", {"texto": "", "a": "todos"}))[0], 400)
        self.assertEqual((await self.post("aviso", {"texto": "x", "a": "algunos"}))[0], 400)
        self.assertEqual(await self.post("echar", {"id": self.alice, "motivo": "prueba"}), (200, {"ok": True}))
        self.assertTrue(await alice.closed())
        self.assertEqual((await self.post("echar", {"id": self.alice}))[0], 404)
        # Su sesion vencio: no vuelve a entrar sin pasar otra vez por el login.
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, b"alice\0")
        self.assertEqual(await game.receive(), (6, b"\x00\x00\x00"))
        game.close()
        self.assertEqual([fila[2] for fila in self.auditoria()], ["aviso", "aviso", "echar"])

    async def test_borrar(self):
        self.personaje(self.alice, "Alicia")
        self.personaje(self.bob, "Roberto")
        copias = []
        self.server.gestion.copia = copias.append
        self.server.characters.update_profile({**self.server.characters.profile(self.alice), "cash": 50}, self.alice)
        self.assertEqual((await self.post("borrar", {"id": self.alice, "confirmar": "Otra"}))[0], 400)
        with self.server.characters.connection as con:
            con.execute("INSERT INTO couples(a, b, created) VALUES (?, ?, 0)", (self.alice, self.bob))
        status, error = await self.post("borrar", {"id": self.alice, "confirmar": "alicia"})
        self.assertEqual(status, 409)
        self.assertIn("pareja", error["error"])
        with self.server.characters.connection as con:
            con.execute("DELETE FROM couples")
        alice = await self.enter("alice", "secret1", "Alicia")
        self.assertEqual((await self.post("borrar", {"id": self.alice, "confirmar": "Alicia"}))[0], 409)
        alice.close()
        await base.wait_for_condition(lambda: self.alice not in self.server.online)
        self.assertEqual(copias, [])
        self.assertEqual(await self.post("borrar", {"id": self.alice, "confirmar": "Alicia"}), (200, {"ok": True, "copia": True, "archivado": True}))
        self.assertEqual(copias, ["antes-de-borrar"])
        self.assertIsNone(self.server.characters.get(self.alice))
        # Borrar = archivar (test_ranuras.py): nada se borra, lo suyo sigue guardado.
        self.assertEqual(self.server.characters.connection.execute("SELECT cash FROM character_settings WHERE account = ?", (self.alice,)).fetchone(), (50,))
        self.assertIsNotNone(self.server.characters.get(self.bob))
        # La ranura queda libre para otro personaje y la ficha dice que esta archivado.
        self.assertIsNone(self.accounts.slot_of(self.alice))
        self.assertTrue((await self.get(f"ficha/{self.alice}"))[1]["archivado"])
        self.assertEqual(self.auditoria()[-1], (QUIEN, "panel", "archivar", self.alice))


def _ropa_de_prueba():
    """Tablas chicas de ropa (las del juego no estan en GitHub): avatar-items.json y shop-items.json."""
    tienda, avatar = {}, {}

    def objeto(kind, sn, nombre, clase, parte="", genero=None, condicion="Default"):
        genero = genero or (clase.rsplit("_", 1)[1] if clase.endswith(("_Male", "_Female")) else "")
        tienda[f"{kind}:{sn}"] = dict(kind=kind, sn=sn, name=nombre, gender=genero, avatar_class=clase, part=parte,
                                      condition=condicion, sell=True, currency="Cash", dates="ALL", prices=[1, 2, 3, 4])
        if kind == 1:
            avatar[str(sn)] = {"part": parte, "class": clase, "gender": genero}

    for inicio, forma in ((101, "Form_00_Male"), (201, "Form_00_Female"), (301, "Form_01_Male")):
        for i, parte in enumerate(("Head", "Face", "Tunic", "Pants", "Shoes")):
            objeto(1, inicio + i, f"Básico {parte} {forma}", forma, parte, condicion="Basic")
    objeto(1, 110, "Gorra roja", "Form_00_Male", "Head")
    objeto(1, 111, "Camisa azul", "Form_00_Male", "Tunic")
    objeto(1, 210, "Moño rosa", "Form_00_Female", "Head")
    objeto(1, 310, "Gorra adulta", "Form_01_Male", "Head")
    objeto(7, 110, "Alas del diablo", "Form_00_Male", "Back_Back")          # mismo numero que la gorra
    objeto(7, 5, "Lentes negros", "Common", "Face_Eye", genero="Male")
    objeto(7, 6, "Lentes de chica", "Common", "Face_Eye", genero="Female")
    objeto(7, 7, "Lentes de sol", "Common", "Face_Eye", genero="Male")
    for n in range(60):
        objeto(7, 500 + n, f"Pin {n}", "Common", "Chest_Neck", genero="Male")
    objeto(9, 1, "Traje hip hop", "Form_00_Male")
    objeto(9, 2, "Vestido largo", "Form_00_Female")
    objeto(8, 4, "Cuerpo adulto", "Form_01_Male")
    return tienda, avatar


class RopaTestCase(PanelTestCase):
    """Alicia: chico (Form_00_Male) con la ropa de creacion 101-105; Bob: chica sin personaje."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        from servidor.juego import avatar_inventory, shop_catalog
        tienda, avatar = _ropa_de_prueba()
        for patch in (mock.patch.object(shop_catalog, "catalog", lambda: tienda),
                      mock.patch.object(avatar_inventory, "avatar_items", lambda: avatar)):
            patch.start()
            self.addCleanup(patch.stop)
        avatar_inventory.basic_body_clothing.cache_clear()
        self.addCleanup(avatar_inventory.basic_body_clothing.cache_clear)
        self.server.characters.create("Alicia".encode().ljust(20, b"\0") + struct.pack("<5I", 101, 102, 103, 104, 105), self.alice)
        self.base = self.alice * 1000000 + 2

    def ropa(self):
        return self.server.characters.current_appearance(self.alice)

    async def inventario(self):
        return {f["uid"]: f for f in (await self.get(f"ficha/{self.alice}"))[1]["inventario"]}


class RopaTests(RopaTestCase):
    async def test_puerta(self):
        # Sin ficha: 404 (como si no existiera); POST sin X-R2: 403 y no cambia nada.
        self.assertEqual((await self.http("GET", f"catalogo?q=gorra&id={self.alice}", headers=cabeceras(ficha="otra")))[0], 404)
        for ruta, cuerpo in (("item/dar", {"id": self.alice, "item_sn": 110}), ("item/quitar", {"id": self.alice, "uid": self.base}),
                             ("ropa/poner", {"id": self.alice, "uids": [self.base]}), ("cuerpo", {"id": self.alice, "forma": "Form_00_Female"})):
            with self.subTest(ruta=ruta):
                self.assertEqual((await self.http("POST", ruta, cuerpo, cabeceras(ficha=None, **{"X-R2": "1"})))[0], 404)
                self.assertEqual(await self.http("POST", ruta, cuerpo, cabeceras()), (403, {"error": "Falta la cabecera de confirmación."}))
        self.assertEqual(self.auditoria(), [])
        self.assertEqual(self.ropa(), [101, 102, 103, 104, 105])

    async def test_catalogo(self):
        status, datos = await self.get("catalogo?q=gorra")
        self.assertEqual(status, 200)
        self.assertEqual(datos["filas"], [
            {"item_sn": 310, "nombre": "Gorra adulta", "parte": "Head", "genero": "m", "cuerpo": "Form_01_Male"},
            {"item_sn": 110, "nombre": "Gorra roja", "parte": "Head", "genero": "m", "cuerpo": "Form_00_Male"}])
        # Por numero: el 110 es una gorra y unas alas (cada tipo tiene sus numeros).
        filas = (await self.get("catalogo?q=110"))[1]["filas"]
        self.assertEqual([(f["item_sn"], f["parte"]) for f in filas], [(7000110, "Accesorio"), (110, "Head")])
        # El item_sn del panel es unico: accesorios 7 000 000 + SN y conjuntos 9 000 000 + SN.
        self.assertEqual([f["nombre"] for f in (await self.get("catalogo?q=7000110"))[1]["filas"]], ["Alas del diablo"])
        self.assertEqual([f["nombre"] for f in (await self.get("catalogo?q=110&parte=Accesorio"))[1]["filas"]], ["Alas del diablo"])
        # Con id: solo lo que ese personaje puede usar (chico, cuerpo 1): ni lo de chica ni lo del cuerpo adulto.
        nombres = [f["nombre"] for f in (await self.get(f"catalogo?q=o&id={self.alice}&parte=Head"))[1]["filas"]]
        self.assertIn("Gorra roja", nombres)
        self.assertNotIn("Moño rosa", nombres)
        self.assertNotIn("Gorra adulta", nombres)
        lentes = [f["nombre"] for f in (await self.get(f"catalogo?q=lentes&id={self.alice}"))[1]["filas"]]
        self.assertEqual(lentes, ["Lentes de sol", "Lentes negros"])
        conjuntos = (await self.get(f"catalogo?parte=fullset&id={self.alice}"))[1]["filas"]
        self.assertEqual(conjuntos, [{"item_sn": 9000001, "nombre": "Traje hip hop", "parte": "Fullset", "genero": "m", "cuerpo": "Form_00_Male"}])
        # Tope de 50.
        self.assertEqual(len((await self.get("catalogo?q=pin"))[1]["filas"]), 50)
        self.assertEqual((await self.get("catalogo?parte=Sombrero"))[0], 400)
        self.assertEqual((await self.get("catalogo?q=x&id=999"))[0], 404)
        self.assertEqual((await self.get(f"catalogo?q=x&id={self.bob}"))[0], 409)   # sin personaje

    async def test_dar(self):
        status, hecho = await self.post("item/dar", {"id": self.alice, "item_sn": 110})
        self.assertEqual((status, hecho["ok"], hecho["en_vivo"]), (200, True, False))
        self.assertNotIn("nota", hecho)
        gorra = hecho["uid"]
        inventario = await self.inventario()
        self.assertEqual(inventario[gorra], {"uid": gorra, "item_sn": 110, "nombre": "Gorra roja", "parte": "Head", "puesto": False})
        self.assertEqual(inventario[self.base], {"uid": self.base, "item_sn": 101, "nombre": "Básico Head Form_00_Male",
                                                 "parte": "Head", "puesto": True})
        # Ya la tiene para siempre: 409. Tambien la ropa de creacion.
        self.assertEqual((await self.post("item/dar", {"id": self.alice, "item_sn": 110}))[0], 409)
        self.assertEqual((await self.post("item/dar", {"id": self.alice, "item_sn": 101}))[0], 409)
        # Las alas (accesorio 110) son otra cosa: 7000110.
        alas = (await self.post("item/dar", {"id": self.alice, "item_sn": 7000110}))[1]["uid"]
        self.assertEqual((await self.inventario())[alas]["item_sn"], 7000110)
        # Con plazo: vence.
        status, hecho = await self.post("item/dar", {"id": self.alice, "item_sn": 9000001, "dias": 7})
        self.assertEqual(status, 200)
        vence = (await self.inventario())[hecho["uid"]]["vence"]
        self.assertAlmostEqual(vence, self.server.gestion.clock() + 7 * 86400, delta=5)
        self.assertEqual((await self.post("item/dar", {"id": self.alice, "item_sn": 7000005}))[0], 200)
        for malo, codigo in (({"item_sn": 210}, 400),                         # de chica
                             ({"item_sn": 310}, 400),                         # de otro cuerpo
                             ({"item_sn": 7000006}, 400),                     # accesorio de chica
                             ({"item_sn": 999}, 400), ({"item_sn": 5}, 400),  # no existe como ropa (el 5 es accesorio)
                             ({"item_sn": 8000004}, 400), ({"item_sn": 9000999}, 400),   # un cuerpo no es ropa
                             ({"item_sn": 111, "dias": 0}, 400),
                             ({"item_sn": "x"}, 400), ({}, 400)):
            with self.subTest(malo=malo):
                self.assertEqual((await self.post("item/dar", {"id": self.alice, **malo}))[0], codigo)
        self.assertEqual((await self.post("item/dar", {"id": 999, "item_sn": 111}))[0], 404)
        self.assertEqual((await self.post("item/dar", {"id": self.bob, "item_sn": 111}))[0], 409)
        self.assertEqual(self.auditoria(), [(QUIEN, "panel", "item/dar", self.alice)] * 4)
        self.assertEqual((await self.get(f"ficha/{self.alice}"))[1]["movimientos"][-1]["que"],
                         f"dar pelo «Gorra roja» (110) permanente, uid {gorra}")

    async def test_poner_y_quitar_lo_puesto(self):
        gorra = (await self.post("item/dar", {"id": self.alice, "item_sn": 110}))[1]["uid"]
        traje = (await self.post("item/dar", {"id": self.alice, "item_sn": 9000001}))[1]["uid"]
        lentes = (await self.post("item/dar", {"id": self.alice, "item_sn": 7000005}))[1]["uid"]
        sol = (await self.post("item/dar", {"id": self.alice, "item_sn": 7000007}))[1]["uid"]
        status, hecho = await self.post("ropa/poner", {"id": self.alice, "uids": [gorra, traje, lentes]})
        self.assertEqual((status, hecho["ok"], hecho["en_vivo"]), (200, True, False))
        self.assertEqual(set(hecho["puestos"]), {gorra, self.base + 1, self.base + 2, self.base + 3, self.base + 4, traje, lentes})
        self.assertEqual(self.ropa(), [110, 102, 103, 104, 105])
        inventario = await self.inventario()
        self.assertTrue(inventario[gorra]["puesto"] and inventario[traje]["puesto"] and inventario[lentes]["puesto"])
        self.assertFalse(inventario[self.base]["puesto"])
        # Otros lentes en el mismo lugar reemplazan a los primeros; el resto sigue puesto.
        hecho = (await self.post("ropa/poner", {"id": self.alice, "uids": [sol]}))[1]
        self.assertEqual(set(hecho["puestos"]) & {lentes, sol, traje, gorra}, {sol, traje, gorra})
        for malo in ([999], [gorra, self.base], ["x"], [], "uid"):
            with self.subTest(malo=malo):
                self.assertEqual((await self.post("ropa/poner", {"id": self.alice, "uids": malo}))[0], 400)
        # Quitar la gorra puesta: vuelve la prenda de creacion de esa parte; nunca queda sin pelo.
        status, hecho = await self.post("item/quitar", {"id": self.alice, "uid": gorra})
        self.assertEqual((status, hecho), (200, {"ok": True, "en_vivo": False}))
        self.assertEqual(self.ropa(), [101, 102, 103, 104, 105])
        self.assertEqual(self.server.characters.equipped(self.alice), [self.base + slot for slot in range(5)])
        inventario = await self.inventario()
        self.assertNotIn(gorra, inventario)
        self.assertTrue(inventario[self.base]["puesto"])
        # El conjunto y el accesorio puestos tambien se sacan de lo puesto.
        await self.post("item/quitar", {"id": self.alice, "uid": traje})
        await self.post("item/quitar", {"id": self.alice, "uid": sol})
        self.assertEqual(self.server.characters.equipment(self.alice)[25:30], struct.pack("<IB", 0xFFFFFFFF, 0))
        # Lo de creacion no se quita; lo que no tiene, 404.
        self.assertEqual((await self.post("item/quitar", {"id": self.alice, "uid": self.base}))[0], 409)
        self.assertEqual((await self.post("item/quitar", {"id": self.alice, "uid": gorra}))[0], 404)
        self.assertEqual((await self.post("item/quitar", {"id": self.alice, "uid": "x"}))[0], 400)
        acciones = [fila[2] for fila in self.auditoria()]
        self.assertEqual(acciones, ["item/dar"] * 4 + ["ropa/poner"] * 2 + ["item/quitar"] * 3)
        self.assertIn("(lo tenía puesto)", (await self.get(f"ficha/{self.alice}"))[1]["movimientos"][0]["que"])

    async def test_en_vivo(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        status, hecho = await self.post("item/dar", {"id": self.alice, "item_sn": 111})
        self.assertEqual((status, hecho["en_vivo"]), (200, True))
        camisa = hecho["uid"]
        identificador, cuerpo = await alice.receive()
        self.assertEqual(identificador, 2006)
        self.assertEqual(struct.unpack_from("<BBIIBBQ", cuerpo), (1, 1, camisa, 111, 0, 1, 0))
        self.assertEqual((len(cuerpo), struct.unpack_from("<I", cuerpo, 35)[0]), (39, 1))
        # Quitar algo que no tiene puesto: el 128 se lo saca al momento.
        hecho = (await self.post("item/quitar", {"id": self.alice, "uid": camisa}))[1]
        self.assertEqual(hecho, {"ok": True, "en_vivo": True})
        self.assertEqual(await alice.receive(), (128, struct.pack("<BBBI", 1, 1, 1, camisa)))
        # Vestir o quitar lo puesto con el jugador adentro: queda guardado y lo dice.
        gorra = (await self.post("item/dar", {"id": self.alice, "item_sn": 110}))[1]["uid"]
        await alice.receive()
        hecho = (await self.post("ropa/poner", {"id": self.alice, "uids": [gorra]}))[1]
        self.assertEqual((hecho["en_vivo"], hecho["nota"]), (False, "Quedó guardado: se verá al volver a entrar."))
        hecho = (await self.post("item/quitar", {"id": self.alice, "uid": gorra}))[1]
        self.assertEqual(hecho, {"ok": True, "en_vivo": False, "nota": "Quedó guardado: se verá al volver a entrar."})
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(read_packet(alice.reader, alice.codec), 0.3)
        # El cuerpo solo se cambia desconectado.
        self.assertEqual((await self.post("cuerpo", {"id": self.alice, "forma": "Form_00_Female"}))[0], 409)
        alice.close()

    async def test_cuerpo(self):
        gorra = (await self.post("item/dar", {"id": self.alice, "item_sn": 110}))[1]["uid"]
        await self.post("ropa/poner", {"id": self.alice, "uids": [gorra]})
        # Con ropa de chico comprada no pasa a chica: quedaria sin poder usarla.
        status, error = await self.post("cuerpo", {"id": self.alice, "forma": "Form_00_Female"})
        self.assertEqual(status, 409)
        self.assertIn(str(gorra), error["error"])
        await self.post("item/quitar", {"id": self.alice, "uid": gorra})
        # Con pareja tampoco cambia de genero.
        with mock.patch.object(self.server.couples, "couple_of", return_value=object()):
            self.assertEqual((await self.post("cuerpo", {"id": self.alice, "forma": "Form_00_Female"}))[0], 409)
        status, hecho = await self.post("cuerpo", {"id": self.alice, "forma": "Form_00_Female"})
        self.assertEqual((status, hecho), (200, {"ok": True, "antes": "Form_00_Male", "despues": "Form_00_Female", "en_vivo": False}))
        self.assertEqual(self.ropa(), [201, 202, 203, 204, 205])
        ficha = (await self.get(f"ficha/{self.alice}"))[1]
        self.assertEqual((ficha["apariencia"]["cuerpo"], ficha["apariencia"]["sexo"]), ("Form_00_Female", "f"))
        self.assertEqual([f["nombre"] for f in (await self.get(f"catalogo?q=mo%C3%B1o&id={self.alice}"))[1]["filas"]], ["Moño rosa"])
        self.assertEqual((await self.post("cuerpo", {"id": self.alice, "forma": "Form_00_Female"}))[1]["despues"], "Form_00_Female")
        for malo in ("Form_09_Male", "", None):
            self.assertEqual((await self.post("cuerpo", {"id": self.alice, "forma": malo}))[0], 400)
        self.assertEqual([fila[2] for fila in self.auditoria()][-1], "cuerpo")


class BotsTestCase(PanelTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        songs = Path(self.directory.name) / "songs.json"
        songs.write_text(json.dumps([{"ID": 100, "BPM": 120, "Second": 90, "StartDelayTime": 0}]), encoding="utf-8")
        self.server.songs_path = songs
        self.server.music_catalog = base.FakeCatalog()
        self.server.room_stage = "full"
        self.server.modes = {**self.server.modes, base.TEST_JOIN: 1}
        self.server.bot_profiles = lambda: [dict(p) for p in PERFILES]
        self.server.config["gm_enenos"] = (ALICE_EID,)
        for patch in (mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []}),
                      mock.patch.object(rooms, "CS_JOIN_ROOM", base.TEST_JOIN)):
            patch.start()
            self.addCleanup(patch.stop)

    async def two_players_in_a_room(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        bob = await self.enter("bob_2", "secret2", "Roberto")
        await alice.send(25, base.create_room_body())
        await base.drain(alice)
        await bob.send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
        await base.drain(bob)
        await base.drain(alice)
        return alice, bob

    @staticmethod
    def system(packets):
        return [body[24:].decode("cp1252") for identifier, body in packets if identifier == 48 and body[3:10] == b"Sistema"]


class BotsTests(BotsTestCase):
    async def test_bots_por_panel(self):
        alice, bob = await self.two_players_in_a_room()
        status, hecho = await self.post("bots", {"sala": 1, "cantidad": 2, "precision": 90})
        self.assertEqual((status, hecho), (200, {"ok": True, "sala": 1, "antes": 0, "bots": 2, "precision": [90]}))
        for client in (alice, bob):
            packets = await base.drain(client)
            self.assertEqual([i for i, _ in packets], [34, 41, 34, 41])
            self.assertEqual([struct.unpack_from("<I", b)[0] for i, b in packets if i == 34], [1002, 1003])
        room = self.server.rooms.get(1)
        self.assertEqual(sorted(room.session.bots), [2, 3])
        self.assertEqual({p["accuracy"] for p in room.session.bots.values()}, {90})
        self.assertIsNotNone(room.bot_task)
        sala = (await self.get("salas"))[1]["filas"][0]
        self.assertEqual((sala["sala"], sala["jugadores"], sala["bots"], sala["libres"], sala["dueno"]), (1, 2, 2, 4, "Alicia"))
        # Quien entra despues ve a los bots (los del panel son bots de la sala como los de siempre).
        self.assertEqual(room.session.bot_join_packets(None)[0][0], 34)
        # Sacar uno: 35 y 88 como cuando se va alguien.
        self.assertEqual((await self.post("bots", {"sala": 1, "cantidad": 1}))[1]["bots"], 1)
        self.assertEqual(await base.drain(alice), [(35, b"\x03\x00"), (88, b"\x03\x00\x02")])
        await base.drain(bob)
        for malo, codigo in (({"sala": 99, "cantidad": 1}, 404), ({"sala": 1, "cantidad": 6}, 400),
                             ({"sala": 1, "cantidad": 1, "precision": 101}, 400), ({"cantidad": 1}, 400)):
            with self.subTest(malo=malo):
                self.assertEqual((await self.post("bots", malo))[0], codigo)
        # Sin lugar: los puestos cerrados no cuentan.
        room.closed.update(range(4, 8))
        status, error = await self.post("bots", {"sala": 1, "cantidad": 3})
        self.assertEqual((status, error["error"]), (409, "No hay lugar: quedan 1 puestos libres en la sala."))
        room.closed.clear()
        # Modos donde los bots no juegan (Fiesta de parejas).
        room.session.mode = 3
        self.assertEqual((await self.post("bots", {"sala": 1, "cantidad": 2}))[0], 409)
        room.session.mode = 1
        # En plena partida no se tocan (y para empezar, Bob tiene que estar listo).
        await bob.send(40, b"\x01")
        await base.drain_until(alice, lambda p: any(i == 41 for i, _ in p))
        await alice.send(42, b"")
        await base.drain(alice)
        status, error = await self.post("bots", {"sala": 1, "cantidad": 0})
        self.assertEqual((status, error["error"]), (409, "La partida ya empezó: los bots solo se ponen o se sacan en la sala de espera."))
        self.assertEqual(room.session.bot_count, 1)
        bots = [fila for fila in self.auditoria() if fila[2] == "bots"]
        self.assertEqual(bots, [(QUIEN, "panel", "bots", None)] * 2)
        alice.close()
        bob.close()


class ComandoBotsTests(BotsTestCase):
    async def test_comando_de_gm(self):
        alice, bob = await self.two_players_in_a_room()
        await alice.send(47, base.chat(".bots 3 80"))
        mine = await base.drain_until(alice, lambda p: any(i == 48 for i, _ in p))
        self.assertEqual([i for i, _ in mine], [34, 41] * 3 + [48])
        self.assertEqual(self.system(mine), ["Sala 1: de 0 a 3 bots, precisión 80."])
        # El comando no llega al chat de los demas: Bob solo ve entrar a los bots.
        theirs = await base.drain(bob)
        self.assertEqual([i for i, _ in theirs], [34, 41] * 3)
        room = self.server.rooms.get(1)
        self.assertEqual((room.session.bot_count, {p["accuracy"] for p in room.session.bots.values()}), (3, {80}))
        await alice.send(47, base.chat(".bots"))
        self.assertEqual(self.system(await base.drain(alice)), ["Sala 1: 3 bots (precisión 80). Uso: .bots <cantidad 0-5> [precisión 0-100]"])
        await alice.send(47, base.chat(".bots muchos"))
        self.assertEqual(self.system(await base.drain(alice)), ["Uso: .bots <cantidad 0-5> [precisión 0-100]"])
        await alice.send(47, base.chat(".BOTS 0"))
        mine = await base.drain(alice)
        self.assertEqual([i for i, _ in mine], [35, 88] * 3 + [48])
        self.assertEqual(self.system(mine), ["Sala 1: de 3 a 0 bots."])
        self.assertEqual(room.session.bot_count, 0)
        await base.drain(bob)
        # Queda en la auditoria como el GM (su Eñeños ID) y por el chat.
        self.assertEqual([fila for fila in self.auditoria() if fila[2] == "bots"], [(f"gm:{ALICE_EID}", "chat", "bots", None)] * 2)
        # El chat normal sigue llegando a todos.
        await alice.send(47, base.chat(".botsitos no es un comando"))
        self.assertEqual((await bob.receive())[0], 48)
        alice.close()
        bob.close()

    async def test_bots_salen_al_pasar_a_un_modo_de_parejas(self):
        # Los modos de parejas no admiten bots (set_bots los rechaza): al cambiar a uno con el 68 se van.
        alice, bob = await self.two_players_in_a_room()
        await alice.send(47, base.chat(".bots 2"))
        await base.drain_until(alice, lambda p: any(i == 48 for i, _ in p))
        await base.drain(bob)
        room = self.server.rooms.get(1)
        self.assertEqual(room.session.bot_count, 2)
        await alice.send(68, struct.pack("<BBI6BHHBB", 3, 1, room.session.song_id, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0))
        mine = await base.drain(alice)
        self.assertEqual((room.session.mode, room.session.bot_count, room.session.bots), (3, 0, {}))
        self.assertEqual([i for i, _ in mine], [69, 112, 112] + [35, 88] * 2)
        self.assertEqual([i for i, _ in await base.drain(bob)], [69, 112, 112] + [35, 88] * 2)
        self.assertEqual(room.session.teams, {0: 1, 1: 1})
        alice.close()
        bob.close()

    async def test_comando_de_quien_no_es_gm(self):
        alice, bob = await self.two_players_in_a_room()
        await bob.send(47, base.chat(".bots 2"))
        self.assertEqual(self.system(await base.drain(bob)), ["Ese comando es solo para los GM."])
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(read_packet(alice.reader, alice.codec), 0.5)
        self.assertEqual(self.server.rooms.get(1).session.bot_count, 0)
        self.assertEqual(self.auditoria(), [])
        # Sin GM configurados (LR_GM_ENENOS vacia), nadie.
        self.server.config["gm_enenos"] = ()
        await alice.send(47, base.chat(".bots 2"))
        self.assertEqual(self.system(await base.drain(alice)), ["Ese comando es solo para los GM."])
        alice.close()
        bob.close()

    async def test_comando_fuera_de_una_sala(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        await alice.send(47, base.chat(".bots 2"))
        identifier, body = await alice.receive()
        self.assertEqual((identifier, body[3:10]), (48, b"Sistema"))
        self.assertTrue(body.endswith("Entre a una sala para usar .bots.".encode("cp1252")))
        alice.close()


class CoordinadorFalso:
    """El servicio de cuentas del Coordinador (GET /cuentas/interno/permisos/<eid>?juego=...) en un hilo."""

    def __init__(self, permisos):
        import http.server
        import threading
        import urllib.parse
        self.permisos, self.pedidos = permisos, []
        falso = self

        class Manejador(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                partes = urllib.parse.urlsplit(self.path)
                falso.pedidos.append((partes.path, urllib.parse.parse_qs(partes.query), self.headers.get("X-Ficha-Interna")))
                eid = partes.path.rsplit("/", 1)[-1]
                datos = falso.permisos.get(int(eid)) if eid.isdigit() else None
                if self.headers.get("X-Ficha-Interna") != FICHA or datos is None:
                    codigo, cuerpo = 404, {"error": "No encontrado."}
                else:
                    codigo, cuerpo = 200, {"uid": f"u{eid}", **datos}
                crudo = json.dumps(cuerpo).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(crudo)))
                self.end_headers()
                self.wfile.write(crudo)

            def log_message(self, *args):
                pass

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.base = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def cerrar(self):
        self.http.shutdown()
        self.http.server_close()


class PermisosGmTests(BotsTestCase):
    """Quien puede usar .bots lo asigna el Coordinador (servidor/gestion/permisos.py)."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.config["gm_enenos"] = ()   # la lista fija ya no decide: con Coordinador se le pregunta a el
        self.coordinador = CoordinadorFalso({ALICE_EID: {"admin": True, "acciones": []},
                                             BOB_EID: {"admin": False, "acciones": ["ver", "moneda"]}})
        self.addCleanup(self.coordinador.cerrar)
        self.server.gestion.permisos = Permisos(self.coordinador.base, FICHA, "loveritmo-prueba")

    async def test_permisos_del_coordinador(self):
        permisos = self.server.gestion.permisos
        self.assertEqual(await permisos.puede(ALICE_EID, "bots"), (True, None))        # admin
        self.assertEqual(await permisos.puede(BOB_EID, "bots"), (False, None))         # moderador sin «bots»
        self.assertEqual(await permisos.puede(4242, "bots"), (False, None))            # el Coordinador no lo conoce (404)
        ruta, query, ficha = self.coordinador.pedidos[0]
        self.assertEqual((ruta, query, ficha), (f"/cuentas/interno/permisos/{ALICE_EID}", {"juego": ["loveritmo-prueba"]}, FICHA))
        # Moderador al que le asignan «bots»: puede, pero la respuesta anterior queda 60 s en la cache.
        self.coordinador.permisos[BOB_EID]["acciones"].append("bots")
        pedidos = len(self.coordinador.pedidos)
        self.assertEqual(await permisos.puede(BOB_EID, "bots"), (False, None))
        self.assertEqual(len(self.coordinador.pedidos), pedidos)
        permisos.cache.clear()
        self.assertEqual(await permisos.puede(BOB_EID, "bots"), (True, None))
        # Caido: no es GM y se avisa; el fallo no queda guardado como «no».
        caido = Permisos("http://127.0.0.1:1", FICHA, "loveritmo", timeout=0.5)
        self.assertEqual(await caido.puede(ALICE_EID, "bots"), (False, "No se pudo comprobar el permiso, intente de nuevo."))
        # Sin URL o sin ficha no hay Coordinador: queda la lista de respaldo.
        self.assertFalse(Permisos("", FICHA, "loveritmo").activo)
        self.assertFalse(Permisos(self.coordinador.base, "", "loveritmo").activo)

    async def test_bots_por_chat_segun_el_coordinador(self):
        alice, bob = await self.two_players_in_a_room()
        await alice.send(47, base.chat(".bots 1"))
        mine = await base.drain_until(alice, lambda p: any(i == 48 for i, _ in p))
        self.assertEqual(self.system(mine), ["Sala 1: de 0 a 1 bots, precisión 100."])
        await base.drain(bob)
        await bob.send(47, base.chat(".bots 2"))
        self.assertEqual(self.system(await base.drain_until(bob, lambda p: any(i == 48 for i, _ in p))), ["Ese comando es solo para los GM."])
        # El Coordinador se cae: ni el admin puede, y se le avisa.
        self.server.gestion.permisos = Permisos("http://127.0.0.1:1", FICHA, "loveritmo", timeout=0.5)
        await alice.send(47, base.chat(".bots 0"))
        self.assertEqual(self.system(await base.drain_until(alice, lambda p: any(i == 48 for i, _ in p))),
                         ["No se pudo comprobar el permiso, intente de nuevo."])
        self.assertEqual(self.server.rooms.get(1).session.bot_count, 1)
        alice.close()
        bob.close()


class ConfigPanelTests(unittest.TestCase):
    def test_variables_del_panel_y_los_gm(self):
        config = server_config.load_environment(platform_env(LR_PUERTO_PANEL="17104", LR_GM_ENENOS="10000231, 42;7"))
        self.assertEqual((config["panel_port"], config["panel_address"], config["gm_enenos"]), (17104, "127.0.0.1", (7, 42, 10000231)))
        self.assertEqual(server_config.load_environment(platform_env(LR_PANEL_ESCUCHA="0.0.0.0"))["panel_address"], "0.0.0.0")
        cerrado = server_config.load_environment(platform_env())
        self.assertEqual((cerrado["panel_port"], cerrado["gm_enenos"], cerrado["permisos_url"]), (0, (), ""))
        permisos = server_config.load_environment(platform_env(LR_PERMISOS_URL="http://cuentas:8080/"))
        self.assertEqual(permisos["permisos_url"], "http://cuentas:8080")
        # R2_CUENTAS_URL (la del compose del Coordinador) gana a su alias.
        ambas = server_config.load_environment(platform_env(LR_PERMISOS_URL="http://otro:1", R2_CUENTAS_URL="http://cuentas:48195"))
        self.assertEqual(ambas["permisos_url"], "http://cuentas:48195")
        self.assertEqual(Permisos(ambas["permisos_url"], FICHA, "loveritmo-prueba").url(ALICE_EID),
                         f"http://cuentas:48195/cuentas/interno/permisos/{ALICE_EID}?juego=loveritmo-prueba")
        for malo in ({"LR_PUERTO_PANEL": "80"}, {"LR_PUERTO_PANEL": "16101"}, {"LR_PUERTO_PANEL": "panel"},
                     {"LR_GM_ENENOS": "ana"}, {"LR_GM_ENENOS": "0"}, {"LR_PANEL_ESCUCHA": "interno"},
                     {"LR_PERMISOS_URL": "cuentas:8080"}, {"R2_CUENTAS_URL": "ftp://cuentas"}):
            with self.subTest(malo=malo), self.assertRaises(ValueError):
                server_config.load_environment(platform_env(**malo))


class ArranquePanelTests(unittest.IsolatedAsyncioTestCase):
    """run() abre la puerta solo con LR_PUERTO_PANEL y la ficha (R2_CUENTAS_FICHA_INTERNA)."""

    async def arrancar(self, ficha):
        from servidor.juego import avatar_inventory, shop_catalog
        caches = (shop_catalog.catalog, avatar_inventory.avatar_items, avatar_inventory.basic_body_clothing)
        for cached in caches:
            cached.cache_clear()
        try:
            with tempfile.TemporaryDirectory() as state, tempfile.TemporaryDirectory() as tables:
                (Path(tables) / "music-catalog.json").write_text(json.dumps({"entries": {}}), encoding="utf-8")
                login, game, canje, panel = free_ports(4)
                environ = platform_env(LR_ESTADO=state, LR_TABLAS=tables, LR_PUERTO_LOGIN=str(login), LR_PUERTO_JUEGO=str(game),
                                       LR_PUERTO_CANJE=str(canje), LR_PUERTO_PANEL=str(panel), R2_CUENTAS_FICHA_INTERNA=ficha)
                stop = asyncio.Event()
                with mock.patch.dict(os.environ, environ), contextlib.redirect_stdout(io.StringIO()):
                    task = asyncio.create_task(servidor_main.run(servidor_main.parse_args([]), stop))
                    try:
                        for _ in range(100):
                            try:
                                reader, writer = await asyncio.open_connection("127.0.0.1", game)
                                writer.close()
                                break
                            except OSError:
                                await asyncio.sleep(0.05)
                        try:
                            reader, writer = await asyncio.open_connection("127.0.0.1", panel)
                        except OSError:
                            return None
                        writer.write(f"GET /interno/panel/capacidades HTTP/1.1\r\nX-Ficha-Interna: {ficha}\r\n\r\n".encode())
                        await writer.drain()
                        respuesta = await asyncio.wait_for(reader.read(), 5)
                        writer.close()
                        return json.loads(respuesta.partition(b"\r\n\r\n")[2])
                    finally:
                        stop.set()
                        await asyncio.wait_for(task, 15)
        finally:
            for cached in caches:
                cached.cache_clear()

    async def test_abre_solo_con_ficha(self):
        capacidades = await self.arrancar(FICHA)
        self.assertEqual((capacidades["juego"], capacidades["entorno"]), ("loveritmo", "test"))
        self.assertIsNone(await self.arrancar(""))


if __name__ == "__main__":
    unittest.main()
