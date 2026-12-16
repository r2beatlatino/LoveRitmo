"""La ropa del personaje es la misma antes de entrar a una sala, dentro de ella y para todos los que la ven.

Dos o mas clientes por red en 127.0.0.1. Cada uno lleva una `Screen`, que hace con cada paquete lo mismo que el
cliente original (direcciones del exe en cada rama), y se compara lo que DIBUJA cada uno, no solo los bytes.
Las pruebas corren con una tabla pequeña inventada (la de test_gameplay_personajes) y, si estan las tablas del
juego (LR_TABLAS o data/), tambien con prendas, conjunto y accesorio de verdad.
"""
import struct
import unittest
from unittest import mock

from pruebas import test_gameplay_personajes as small
from pruebas import test_private_server as base
from servidor.juego import avatar_inventory, shop_catalog
from servidor.juego.avatar_inventory import AVATAR_FORMS, SLOT_PARTS
from servidor.juego.characters import CharacterStore

NOTHING = 0xFFFFFFFF


class Screen:
    """Lista de jugadores del cliente ([0xd5cae4]) y la ropa con la que dibuja a cada uno."""

    def __init__(self, account, covers):
        self.account = account
        self.covers = covers      # conjunto -> partes que tapa (ItemTable_Set, bytes +0x25..+0x29)
        self.players = {}
        self.raw34 = {}           # ultimos bytes de apariencia de cada 34

    def feed(self, packets):
        for identifier, body in packets:
            if identifier == 14:                                   # 0x005e5668: personaje propio
                gender, form, *parts, whole, count = struct.unpack_from("<BI5IIB", body)
                self.players[self.account] = dict(slot=None, form=form, gender=gender, parts=parts, set=whole,
                                                  acc=struct.unpack_from(f"<{count}I", body, 30))
            elif (identifier == 26 and body[0] == 1) or (identifier == 28 and body[0] == 1):
                self.players.clear()                               # ResetPlayer 0x005f7a09 -> 0x00806e98
            elif identifier == 34:                                 # 0x005438b5
                account, = struct.unpack_from("<I", body)
                count = body[164]
                self.raw34[account] = body[10:11] + body[105:133] + body[164:165 + 12 * count]
                if account not in self.players:                    # 0x00543d55: si ya esta, no toca la ropa
                    form, *parts, whole = struct.unpack_from("<7I", body, 105)
                    self.players[account] = dict(slot=(body[5], body[4]), form=form, gender=body[10], parts=parts, set=whole,
                                                 acc=tuple(struct.unpack_from("<I", body, 165 + 12 * n)[0] for n in range(count)))
            elif identifier == 35:
                for account in [a for a, p in self.players.items() if p["slot"] == (body[1], body[0])]:
                    del self.players[account]
            elif identifier == 83:                                 # 0x00544b77
                account, form, *parts, whole = struct.unpack_from("<8I", body)
                self.change(account, form, parts, whole, [struct.unpack_from("<I", body, 58 + 12 * n)[0] for n in range(body[57])])
            elif identifier == 2010 and body[:4] == bytes(4):      # 0x0054582e
                select, account, form, *parts, whole = struct.unpack_from("<9I", body, 4)
                if select == 3 and account == self.account:        # 0x005451ff: el propio no se aplica
                    continue
                count, start = (52, 40) if select == 2 else (body[40], 41)
                self.change(account, form, parts, whole, struct.unpack_from(f"<{count}I", body, start))

    def change(self, account, form, parts, whole, accessories):
        player = self.players[account]
        hidden = self.covers.get(whole, ())
        player.update(form=form, set=whole, acc=tuple(sn for sn in accessories if sn != NOTHING),
                      parts=[old if part in hidden else sn for part, old, sn in zip(SLOT_PARTS, player["parts"], parts)])

    def drawn(self, account):
        """Lo que se ve: las partes que tapa el conjunto no se dibujan (0x006d96c2)."""
        player = self.players[account]
        hidden = self.covers.get(player["set"], ())
        return (player["form"], {part: sn for part, sn in zip(SLOT_PARTS, player["parts"]) if part not in hidden},
                player["set"], sorted(player["acc"]))


class ClothesEverywhere:
    """Las mismas pruebas con cualquier tabla: `outfit()` deja lista la ropa de los jugadores."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.tables()
        self.store = self.server.characters
        self.screens = {}
        self.server.guard.max_per_ip = 12

    def dress(self, account):
        """Ropa comprada, conjunto y accesorios puestos con el 109 que manda el inventario."""
        give = small.give
        first = account * 1000000
        shirt = give(self.store, account, 1, self.SHIRT)
        whole = give(self.store, account, 9, self.SET)
        hats = [give(self.store, account, 7, sn) for sn in self.ACCESSORIES]
        return (struct.pack("<7I", first + 1, first + 2, first + 3, shirt, first + 5, first + 6, whole)
                + bytes(8) + bytes((len(hats),)) + struct.pack(f"<{len(hats)}I", *hats))

    @property
    def worn(self):
        parts = list(self.BASIC)
        parts[SLOT_PARTS.index("Tunic")] = self.SHIRT
        return (self.FORM + 1, {part: sn for part, sn in zip(SLOT_PARTS, parts) if part not in self.COVERS}, self.SET,
                sorted(self.ACCESSORIES))

    @property
    def plain(self):
        return self.FORM + 1, dict(zip(SLOT_PARTS, self.BASIC)), NOTHING, []

    async def player(self, *user, dressed=False):
        client = await self.enter(*user, appearance=self.BASIC)
        self.clients.append(client)
        account = self.accounts.connection.execute("SELECT id FROM accounts WHERE username = ?", (user[0],)).fetchone()[0]
        client.account = account
        client.screen = self.screens[account] = Screen(account, {self.SET: self.COVERS})
        if dressed:
            await client.send(109, self.dress(account))
            self.assertIn((110, b"\x01"), await base.drain(client))
        await client.send(13, b"")
        await self.look_around(client)
        return client

    async def look_around(self, *clients):
        for client in clients or self.clients:
            client.screen.feed(await base.drain(client))

    async def create(self, client, mode=1):
        await client.send(25, base.create_room_body(mode=mode))
        await self.look_around()

    async def go(self, client, room_id=1):
        await client.send(base.TEST_JOIN, struct.pack("<I", room_id) + bytes(8))
        await self.look_around()

    def same_for_all(self, state, clients, **expected):
        """Cada cliente de la sala dibuja a cada jugador igual que se dibuja a si mismo."""
        for account, look in expected.items():
            account = getattr(self, account)
            for client in clients:
                with self.subTest(state=state, player=account, seen_by=client.account):
                    self.assertEqual(client.screen.drawn(account), look)

    async def test_owner_keeps_the_set_and_the_accessories_on_entering(self):
        """El fallo: al crear la sala, el 34 del dueño iba sin conjunto y sin accesorios."""
        alice = await self.player("alice", "secret1", "Alicia", dressed=True)
        self.assertEqual(alice.screen.drawn(self.alice), self.worn)          # antes de entrar (14)
        await self.create(alice)
        self.assertEqual(alice.screen.drawn(self.alice), self.worn)          # dentro (34 propio)

    async def test_every_client_receives_the_same_bytes(self):
        alice = await self.player("alice", "secret1", "Alicia", dressed=True)
        bob = await self.player("bob_2", "secret2", "Roberto", dressed=True)
        await self.create(alice)
        await self.go(bob)
        for account in (self.alice, self.bob):
            self.assertEqual(alice.screen.raw34[account], bob.screen.raw34[account])
        # Y es lo mismo que el 14 de antes de entrar: genero, cuerpo, cinco partes y conjunto.
        for client in (alice, bob):
            self.assertEqual(client.screen.raw34[client.account][:29], self.store.equipment(client.account)[:29])

    async def test_same_look_in_every_state(self):
        alice = await self.player("alice", "secret1", "Alicia", dressed=True)
        bob = await self.player("bob_2", "secret2", "Roberto")
        saved = [self.store.connection.execute(f"SELECT * FROM {table}").fetchall()
                 for table in ("character_equipped", "character_equipment_extra")]
        both = dict(alice=self.worn, bob=self.plain)
        await self.create(alice)
        await self.go(bob)
        self.same_for_all("dentro", (alice, bob), **both)
        # Una cancion entera: empezar, terminar y volver.
        self.room = self.server.rooms.get(1)
        await bob.send(40, b"\x01")
        await self.look_around()
        await alice.send(42, b"")
        await self.look_around()
        self.assertTrue(self.room.session.started)
        self.same_for_all("al empezar", (alice, bob), **both)
        for identifier in (80, 84):
            for client in (alice, bob):
                await client.send(identifier, b"")
            await self.look_around()
        self.same_for_all("al terminar", (alice, bob), **both)
        # Cambio de sala: ahora crea Roberto y Alicia es la invitada.
        for client in (bob, alice):
            await client.send(30, b"")
        await self.look_around()
        self.assertEqual(alice.screen.drawn(self.alice), self.worn)
        await self.create(bob)
        await self.go(alice, self.server.rooms.room_of(self.bob).id)
        self.same_for_all("otra sala", (alice, bob), **both)
        # Alicia pasa a mirar y vuelve a entrar alguien: los espectadores tambien van con su ropa.
        await alice.send(36, b"")
        await self.look_around()
        self.accounts.create("carla", "secret3")
        carla = await self.player("carla", "secret3", "Carla")
        await self.go(carla, self.server.rooms.room_of(self.bob).id)
        self.same_for_all("espectadora", (alice, bob, carla), **both)
        # Reconexion.
        alice.close()
        self.clients.remove(alice)
        await base.wait_for_condition(lambda: self.server.rooms.room_of(self.alice) is None)
        await self.look_around()
        login, _ = await self.login_as("alice", "secret1")
        login.close()
        again = base.FakeClient(self.server)
        await again.connect(self.ports[1])
        await again.send(5, b"alice\0")
        await again.receive()
        again.account, again.screen = self.alice, Screen(self.alice, {self.SET: self.COVERS})
        self.clients.append(again)
        await again.send(13, b"")
        await self.look_around()
        self.assertEqual(again.screen.drawn(self.alice), self.worn)
        await self.go(again, self.server.rooms.room_of(self.bob).id)
        self.same_for_all("al reconectar", (again, bob, carla), **both)
        self.assertEqual(saved, [self.store.connection.execute(f"SELECT * FROM {table}").fetchall()
                                 for table in ("character_equipped", "character_equipment_extra")])

    async def test_changing_clothes_inside_the_room(self):
        alice = await self.player("alice", "secret1", "Alicia")
        bob = await self.player("bob_2", "secret2", "Roberto")
        await self.create(alice)
        await self.go(bob)
        await alice.send(109, self.dress(self.alice))
        await self.look_around(bob)
        self.assertEqual(bob.screen.drawn(self.alice), self.worn)            # 83
        first = self.alice * 1000000
        await alice.send(109, struct.pack("<7I", first + 1, *range(first + 2, first + 7), NOTHING) + bytes(9))
        await self.look_around(bob)
        self.assertEqual(bob.screen.drawn(self.alice), self.plain)           # se quita el conjunto: vuelve la ropa

    async def test_closing_the_minishop_keeps_the_outfit(self):
        """El cliente guarda al cerrar la mini tienda lo que lleva su personaje EN LA SALA (2009 sel 3): si el 34
        lo habia dejado sin conjunto, el conjunto tambien se perdia en la base."""
        alice = await self.player("alice", "secret1", "Alicia", dressed=True)
        bob = await self.player("bob_2", "secret2", "Roberto")
        await self.create(alice)
        await self.go(bob)
        own = alice.screen.players[self.alice]
        await alice.send(2009, small.minishop(self.alice, own["form"] - 1, own["parts"], own["set"], own["acc"]))
        await self.look_around()
        self.same_for_all("mini tienda", (alice, bob), alice=self.worn, bob=self.plain)
        self.assertEqual(avatar_inventory.equipped_extra(self.store, self.alice), (self.SET, list(self.ACCESSORIES)))

    async def test_trying_clothes_and_closing_gives_the_outfit_back_to_the_others(self):
        alice = await self.player("alice", "secret1", "Alicia", dressed=True)
        bob = await self.player("bob_2", "secret2", "Roberto")
        await self.create(alice)
        await self.go(bob)
        door = lambda state: bytes((1, 0, 0, 0, 1, 0, 0, 0, 0, 0, state))
        await alice.send(2009, door(4))
        await alice.send(2009, small.preview(self.alice, self.FORM, self.BASIC))
        await self.look_around(bob)
        self.assertEqual(bob.screen.drawn(self.alice), self.plain)           # se lo esta probando
        await alice.send(2009, door(3))
        packets = await base.drain(bob)
        bob.screen.feed(packets)
        self.assertEqual(bob.screen.drawn(self.alice), self.worn)
        self.assertEqual(packets[-1], (2010, door(3)))
        # Abrir y cerrar sin probarse nada no manda ropa.
        await alice.send(2009, door(4))
        await alice.send(2009, door(3))
        self.assertEqual(await base.drain(bob), [(2010, door(4)), (2010, door(3))])

    async def test_bots_look_the_same_to_the_owner_and_to_the_guest(self):
        profiles = [dict(name="Bot", form=AVATAR_FORMS[self.FORM], level=1, accuracy=1.0, appearance=list(self.BASIC))]
        with mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 1, "profiles": profiles}):
            alice = await self.player("alice", "secret1", "Alicia")
            bob = await self.player("bob_2", "secret2", "Roberto")
            await self.create(alice)
            await self.go(bob)
        bot = next(account for account in alice.screen.players if account >= 1000)
        self.assertEqual(alice.screen.drawn(bot), self.plain)
        self.assertEqual(alice.screen.raw34[bot], bob.screen.raw34[bot])


class SmallTableTests(ClothesEverywhere, small.RoomCase):
    FORM = small.GIRL
    BASIC = small.factory(small.GIRL)
    SHIRT = small.new(small.GIRL, 2)
    SET, COVERS = small.SET_GIRL, ("Tunic", "Pants")      # lo que tapan 456 de los 918 conjuntos: deja pelo y zapatos
    ACCESSORIES = (small.HAT, small.WINGS)

    def tables(self):
        small.use_fake_tables(self)


class RealTableTests(ClothesEverywhere, small.RoomCase):
    SET, COVERS = 608, ("Tunic", "Pants")

    def tables(self):
        from servidor.comun.rutas import tabla
        if not (tabla("avatar-items.json").is_file() and tabla("shop-items.json").is_file()):
            self.skipTest("sin las tablas del juego (avatar-items.json y shop-items.json)")
        items = shop_catalog.catalog()
        form = items["9:608"]["avatar_class"]
        self.FORM = AVATAR_FORMS.index(form)
        self.BASIC = list(avatar_inventory.basic_body_clothing()[form])
        self.SHIRT = next(entry["sn"] for entry in items.values() if entry["kind"] == 1 and entry["part"] == "Tunic"
                          and entry["avatar_class"] == form and entry["sn"] not in self.BASIC)
        self.ACCESSORIES = tuple([entry["sn"] for entry in items.values() if entry["kind"] == 7
                                  and entry["avatar_class"] in (form, "Common")][:2])


class FilterTests(unittest.TestCase):
    """Que el filtro de prendas no quite las buenas."""

    def test_without_the_clothing_table_the_saved_clothes_stay(self):
        with mock.patch.object(avatar_inventory, "avatar_items", lambda: {}), \
             mock.patch.object(shop_catalog, "catalog", lambda: {}):
            store = CharacterStore(":memory:")
            self.addCleanup(store.connection.close)
            store.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", *range(1, 6)), 10)
            shirt = small.give(store, 10, 1, 77)
            first = 10 * 1000000
            store.set_equipped([first + 2, first + 3, shirt, first + 5, first + 6], 10)
            self.assertEqual(store.current_appearance(10), [1, 2, 77, 4, 5])

    def test_real_clothes_sets_and_accessories_pass_the_filter(self):
        from servidor.comun.rutas import tabla
        if not (tabla("avatar-items.json").is_file() and tabla("shop-items.json").is_file()):
            self.skipTest("sin las tablas del juego (avatar-items.json y shop-items.json)")
        basic = avatar_inventory.basic_body_clothing()
        lost = []
        for sn, entry in avatar_inventory.avatar_items().items():
            outfit = list(basic[entry["class"]])
            outfit[SLOT_PARTS.index(entry["part"])] = int(sn)
            if avatar_inventory.complete_outfit(outfit) != outfit:
                lost.append(sn)
        self.assertEqual(lost, [])
        for kind, text in ((9, "set"), (7, "accessory")):
            for entry in shop_catalog.catalog().values():
                if entry["kind"] == kind and entry.get("avatar_class") not in (*AVATAR_FORMS, "Common"):
                    self.fail(f"{text} {entry['sn']} con un cuerpo desconocido")


if __name__ == "__main__":
    unittest.main()
