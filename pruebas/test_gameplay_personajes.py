"""Pelo y equipamiento, listo obligatorio y cancion al azar al crear la sala.

La ropa usa un catalogo inventado (no hace falta el juego). Un SN es 1000 * (cuerpo + 1) + parte: parte 1..5 es la
ropa de fabrica (cabeza, cara, torso, pantalon, zapatos) y 11..15 la de la tienda.
"""
import json
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import avatar_inventory, rooms, shop, shop_catalog
from servidor.juego.avatar_inventory import AVATAR_FORMS, BODY_ITEMS, SLOT_PARTS
from servidor.juego.characters import CharacterStore
from servidor.juego.room_runtime import RoomSession, star_groups

NOTHING = 0xFFFFFFFF
BOY, GIRL, LADY = (AVATAR_FORMS.index(form) for form in ("Form_00_Male", "Form_00_Female", "Form_01_Female"))
SET_GIRL, SET_LADY, HAT, WINGS = 608, 609, 110, 111


def factory(form):
    return [1000 * (form + 1) + part for part in range(1, 6)]


def new(form, slot):
    return 1000 * (form + 1) + 11 + slot


def fake_tables():
    clothing, items = {}, {}
    for index, form in enumerate(AVATAR_FORMS):
        gender = form.rsplit("_", 1)[1]
        for slot, part in enumerate(SLOT_PARTS):
            for sn, condition in ((factory(index)[slot], "Basic"), (new(index, slot), "New")):
                clothing[str(sn)] = {"part": part, "class": form, "gender": gender}
                items[f"1:{sn}"] = dict(kind=1, sn=sn, part=part, avatar_class=form, gender=gender, condition=condition)
        items[f"8:{BODY_ITEMS[form]}"] = dict(kind=8, sn=BODY_ITEMS[form], part="", avatar_class=form, gender=gender,
                                              condition="New", dates="DateType")
    for sn, form in ((SET_GIRL, GIRL), (SET_LADY, LADY)):
        items[f"9:{sn}"] = dict(kind=9, sn=sn, avatar_class=AVATAR_FORMS[form], gender="Female")
    for sn in (HAT, WINGS):
        items[f"7:{sn}"] = dict(kind=7, sn=sn, avatar_class="Common", gender="2")
    return clothing, items


def use_fake_tables(test):
    clothing, items = fake_tables()
    for target, name, value in ((avatar_inventory, "avatar_items", clothing), (shop_catalog, "catalog", items),
                                (shop, "catalog", items)):
        patch = mock.patch.object(target, name, lambda value=value: value)
        patch.start()
        test.addCleanup(patch.stop)
    avatar_inventory.basic_body_clothing.cache_clear()
    test.addCleanup(avatar_inventory.basic_body_clothing.cache_clear)


def give(store, account, kind, sn, expires=0):
    uid = store.connection.execute("SELECT COALESCE(MAX(uid), 3000000) + 1 FROM character_shop_items").fetchone()[0]
    with store.connection:
        store.connection.execute("INSERT INTO character_shop_items VALUES (?,?,?,?,4,?,0,0,'cash',1)", (uid, account, kind, sn, expires))
    return uid


def minishop(account, form, parts, whole_set=NOTHING, accessories=()):
    """2009 selector 3 como lo escribe el cliente (0x005a07b9): cuerpo, cabeza, cara, torso, pantalon, zapatos."""
    return (struct.pack("<10IB", 0, 3, account, form + 1, *parts, whole_set, len(accessories))
            + struct.pack(f"<{len(accessories)}I", *accessories))


def preview(account, form, parts, whole_set=NOTHING, accessories=()):
    return (struct.pack("<10I", 0, 2, account, form + 1, *parts, whole_set)
            + struct.pack("<52I", *accessories, *[NOTHING] * (52 - len(accessories))))


class HairTests(unittest.TestCase):
    """Los caminos que dejaban al personaje sin pelo."""

    ACCOUNT = 10

    def setUp(self):
        use_fake_tables(self)
        self.store = CharacterStore(":memory:")
        self.addCleanup(self.store.connection.close)

    def create(self, parts):
        self.store.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", *parts), self.ACCOUNT)

    def expire(self, uid, expires=1):
        with self.store.connection:
            self.store.connection.execute("UPDATE character_shop_items SET expires = ? WHERE uid = ?", (expires, uid))

    def rows(self):
        return [self.store.connection.execute(f"SELECT * FROM {table}").fetchall()
                for table in ("characters", "character_equipped", "character_equipment_extra", "character_shop_items")]

    def base_uids(self):
        return [self.ACCOUNT * 1000000 + 2 + slot for slot in range(5)]

    def test_character_created_without_hair_wears_the_factory_one(self):
        for bad in (0, NOTHING, 999999, factory(GIRL)[1]):   # vacio, vacio, desconocido, una cara
            with self.subTest(head=bad):
                store = CharacterStore(":memory:")
                self.addCleanup(store.connection.close)
                store.create(b"Alicia".ljust(20, b"\0") + struct.pack("<5I", bad, *factory(GIRL)[1:]), self.ACCOUNT)
                before = store.get(self.ACCOUNT)
                self.assertEqual(store.current_appearance(self.ACCOUNT), factory(GIRL))
                self.assertEqual(struct.unpack_from("<7I", store.equipment(self.ACCOUNT), 1)[1:6], tuple(factory(GIRL)))
                self.assertEqual(store.get(self.ACCOUNT), before)   # lo guardado no se toca

    def test_empty_outfit_becomes_a_dressed_boy(self):
        self.assertEqual(avatar_inventory.complete_outfit([0] * 5), factory(BOY))

    def test_expired_hair_gives_back_only_the_factory_hair(self):
        self.create(factory(GIRL))
        hair = give(self.store, self.ACCOUNT, 1, new(GIRL, 0), int(time.time()) + 3600)
        top = give(self.store, self.ACCOUNT, 1, new(GIRL, 2))
        uids = self.base_uids()
        self.store.set_equipped([hair, uids[1], top, uids[3], uids[4]], self.ACCOUNT)
        worn = factory(GIRL)
        worn[0], worn[2] = new(GIRL, 0), new(GIRL, 2)
        self.assertEqual(self.store.current_appearance(self.ACCOUNT), worn)
        self.expire(hair)
        before = self.rows()
        worn[0] = factory(GIRL)[0]
        self.assertEqual(self.store.current_appearance(self.ACCOUNT), worn)   # el torso comprado sigue puesto
        self.assertEqual(self.store.worn_parts(self.ACCOUNT)[0][0], uids[0])
        self.assertEqual(self.rows(), before)
        self.expire(hair, 0)   # si lo renueva, vuelve solo
        self.assertEqual(self.store.current_appearance(self.ACCOUNT)[0], new(GIRL, 0))

    def test_inventory_marks_as_worn_the_same_clothes_the_others_see(self):
        self.create(factory(GIRL))
        hair = give(self.store, self.ACCOUNT, 1, new(GIRL, 0), int(time.time()) + 3600)
        self.store.set_equipped([hair, *self.base_uids()[1:]], self.ACCOUNT)
        worn = []
        real = avatar_inventory.inventory_record

        def record(uid, item_sn, *args, **kwargs):
            if kwargs.get("selected"):
                worn.append(item_sn)
            return real(uid, item_sn, *args, **kwargs)
        with mock.patch.object(avatar_inventory, "inventory_record", record):
            avatar_inventory.clothing_inventory(self.store, self.ACCOUNT)
            self.assertEqual(sorted(worn), sorted([new(GIRL, 0), *factory(GIRL)[1:]]))
            self.expire(hair)
            worn.clear()
            avatar_inventory.clothing_inventory(self.store, self.ACCOUNT)
            self.assertEqual(sorted(worn), sorted(factory(GIRL)))

    def test_bought_body_keeps_its_own_hair_and_its_expiry_goes_back(self):
        self.create(factory(GIRL))
        body = give(self.store, self.ACCOUNT, 8, BODY_ITEMS["Form_01_Female"], int(time.time()) + 3600)
        hair = give(self.store, self.ACCOUNT, 1, new(LADY, 0), int(time.time()) + 3600)
        whole = give(self.store, self.ACCOUNT, 9, SET_LADY)
        hat = give(self.store, self.ACCOUNT, 7, HAT)
        starters = {sn: uid for uid, sn in avatar_inventory.body_starter_items(self.store, self.ACCOUNT)}
        composition = (struct.pack("<7I", body, hair, *[starters[sn] for sn in factory(LADY)[1:]], whole)
                       + bytes(8) + struct.pack("<BI", 1, hat))
        saved, detail = avatar_inventory.change_composition(self.store, composition, self.ACCOUNT)
        self.assertTrue(saved, detail)
        self.assertEqual(self.store.current_appearance(self.ACCOUNT), [new(LADY, 0), *factory(LADY)[1:]])
        self.assertEqual(avatar_inventory.equipped_extra(self.store, self.ACCOUNT), (SET_LADY, [HAT]))
        self.expire(hair)   # el pelo basico de ese cuerpo, no el del cuerpo con que se creo
        self.assertEqual(self.store.current_appearance(self.ACCOUNT), factory(LADY))
        # Vence el cuerpo: vuelve el de creacion con su pelo, sin el conjunto del otro cuerpo, y nada se borra.
        self.expire(body)
        before = self.rows()
        self.assertEqual(self.store.current_appearance(self.ACCOUNT), factory(GIRL))
        self.assertEqual(avatar_inventory.equipped_extra(self.store, self.ACCOUNT), (NOTHING, [HAT]))
        self.assertEqual(self.rows(), before)

    def test_every_packet_uses_head_then_face(self):
        from servidor.comun.protocol import encode_change_equip, encode_room_player
        from servidor.juego.couple import encode_member
        self.create(factory(GIRL))
        keys = struct.pack("<7I", GIRL + 1, *factory(GIRL), NOTHING)
        self.assertEqual(self.store.equipment(self.ACCOUNT)[1:29], keys)                                         # 14
        self.assertEqual(encode_room_player(1, b"A", factory(GIRL))[105:133], keys)                             # 34
        self.assertEqual(encode_change_equip(1, b"A", factory(GIRL))[4:32], keys)                               # 83
        self.assertIn(keys, avatar_inventory.character_info(self.store, b"Alicia", self.ACCOUNT))                # 554
        self.assertEqual(encode_member(1, b"A", factory(GIRL))[25:53], keys)                                    # 273 sub 5
        self.assertEqual(avatar_inventory.encode_minishop_equip(1, factory(GIRL)), minishop(1, GIRL, factory(GIRL)))  # 2010

    def test_accessories_of_the_others_carry_their_eight_extra_bytes(self):
        from servidor.comun.protocol import encode_change_equip, encode_room_player
        worn = struct.pack("<BIQIQ", 2, HAT, 0, WINGS, 0)
        self.assertEqual(encode_room_player(1, b"A", factory(GIRL), accessories=(HAT, WINGS))[164:], worn + bytes(9))
        self.assertEqual(encode_change_equip(1, b"A", factory(GIRL), NOTHING, (HAT, WINGS))[-len(worn):], worn)

    def test_preview_refuses_empty_and_misplaced_parts(self):
        problem = avatar_inventory.minishop_preview_problem
        good = factory(GIRL)
        self.assertIsNone(problem(preview(1, GIRL, good, SET_GIRL, (HAT,))))
        self.assertEqual(problem(preview(1, GIRL, [0, *good[1:]])), "prenda_desconocida")
        self.assertEqual(problem(preview(1, GIRL, [good[1], good[0], *good[2:]])), "parte_incorrecta")
        self.assertEqual(problem(preview(1, GIRL, good, 0)), "set_desconocido")
        self.assertEqual(problem(preview(1, GIRL, good, NOTHING, (0,))), "accesorio_desconocido")

    def test_minishop_saves_the_same_as_the_inventory(self):
        self.create(factory(GIRL))
        top, whole, hat = (give(self.store, self.ACCOUNT, kind, sn) for kind, sn in ((1, new(GIRL, 2)), (9, SET_GIRL), (7, HAT)))
        outfit = factory(GIRL)
        outfit[2] = new(GIRL, 2)
        saved, detail = avatar_inventory.equip_minishop(self.store, minishop(self.ACCOUNT, GIRL, outfit, SET_GIRL, (HAT,)), self.ACCOUNT)
        self.assertTrue(saved, detail)
        from_room = self.rows()
        with self.store.connection:
            self.store.connection.execute("DELETE FROM character_equipped")
            self.store.connection.execute("DELETE FROM character_equipment_extra")
        uids = self.base_uids()
        composition = (struct.pack("<7I", self.ACCOUNT * 1000000 + 1, *uids[:2], top, *uids[3:], whole)
                       + bytes(8) + struct.pack("<BI", 1, hat))
        saved, detail = avatar_inventory.change_composition(self.store, composition, self.ACCOUNT)
        self.assertTrue(saved, detail)
        self.assertEqual(self.rows(), from_room)
        # Lo que no compro no se guarda, ni cambia lo que llevaba.
        outfit[0] = new(GIRL, 0)
        saved, detail = avatar_inventory.equip_minishop(self.store, minishop(self.ACCOUNT, GIRL, outfit), self.ACCOUNT)
        self.assertEqual((saved, detail["reason"]), (False, "prenda_no_poseida"))
        self.assertEqual(self.rows(), from_room)


class RoomCase(base.RoomTests):
    """Servidor y clientes simulados de RoomTests, sin repetir sus pruebas y sin el listo automatico."""

    AUTO_READY = False

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.clients = []

    async def asyncTearDown(self):
        for client in self.clients:
            client.close()
        await super().asyncTearDown()

    async def people(self, count, appearance=(1, 2, 3, 4, 5), mode=1):
        """`count` jugadores dentro de la sala 1; el primero es el dueño."""
        self.server.guard.max_per_ip = 2 * count + 4
        users = [("alice", "secret1", "Alicia"), ("bob_2", "secret2", "Roberto")]
        for number in range(2, count):
            self.accounts.create(f"extra{number}", "secret9")
            users.append((f"extra{number}", "secret9", f"Extra{number}"))
        for index, user in enumerate(users[:count]):
            client = await self.enter(*user, appearance=appearance)
            self.clients.append(client)
            if index == 0:
                await client.send(25, base.create_room_body(mode=mode))
                await base.drain_until(client, lambda packets: any(p[0] == 69 for p in packets))
            else:
                await self.join(client)
        await self.drain_all()
        self.room = self.server.rooms.get(1)
        return self.clients

    async def newcomer(self, appearance=(1, 2, 3, 4, 5)):
        self.accounts.create("carla", "secret3")
        self.clients.append(await self.enter("carla", "secret3", "Carla", appearance=appearance))
        return await self.join(self.clients[-1])

    async def join(self, client):
        await client.send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
        return await base.drain_until(client, lambda packets: any(p[0] == 69 for p in packets))

    async def ready(self, client, value=1):
        await client.send(40, bytes((value,)))
        return await base.drain_until(client, lambda packets: packets)

    async def everyone_ready(self):
        for client in self.clients[1:]:
            await self.ready(client)
        await self.drain_all()

    async def play(self, results=True):
        """El dueño empieza, todos terminan y, con results, cierran los resultados."""
        await self.clients[0].send(42, b"")
        started = await self.drain_all()
        for client in self.clients:
            await client.send(80, b"")
        for client in self.clients:   # con el PC cargado, el 81 puede tardar mas que la espera de drain
            await base.drain_until(client, lambda packets: any(p[0] == 81 for p in packets))
        if results:
            for client in self.clients:
                await client.send(84, b"")
            await self.drain_all()
        return started

    async def drain_all(self):
        return [await base.drain(client) for client in self.clients]

    def ready_slots(self):
        return [slot for slot, seat in sorted(self.room.seats.items()) if seat.ready]


for _name in dir(base.RoomTests):
    if _name.startswith("test_"):
        setattr(RoomCase, _name, None)


class ReadyTests(RoomCase):
    async def start_needs_everyone(self, count):
        clients = await self.people(count)
        await clients[0].send(42, b"")
        self.assertEqual(await clients[0].receive(), (43, b"\x02"))   # suelta la espera del cliente
        for client in clients[1:-1]:
            await self.ready(client)
        await self.drain_all()
        await clients[0].send(42, b"")
        self.assertEqual(await self.drain_all(), [[(43, b"\x02")], *[[]] * (count - 1)])   # a los demas, nada
        self.assertFalse(self.room.session.started)
        await self.ready(clients[-1])
        await self.drain_all()
        await clients[0].send(42, b"")
        self.assertEqual(await self.drain_all(), [[(43, b"\x01"), (44, b"")]] * count)
        self.assertTrue(self.room.session.started)

    async def test_two_players(self):
        await self.start_needs_everyone(2)

    async def test_four_players(self):
        await self.start_needs_everyone(4)

    async def test_six_players(self):
        await self.start_needs_everyone(6)

    async def test_master_alone_starts(self):
        [master] = await self.people(1)
        await master.send(42, b"")
        self.assertEqual(await base.drain(master), [(43, b"\x01"), (44, b"")])

    async def test_a_stuck_game_is_released_without_losing_the_marks(self):
        """Nadie termino la cancion y todos volvieron a la sala: el listo cuenta y las marcas coinciden con el servidor."""
        alice, bob, carla = await self.people(3)
        for client in (bob, carla):
            await self.ready(client)
        await alice.send(42, b"")
        await self.drain_all()
        self.assertTrue(self.room.session.started)
        mark = (41, struct.pack("<BBI", 1, 1, self.bob))
        self.assertEqual(await self.ready(bob), [mark])
        self.assertEqual(self.ready_slots(), [1])
        with base.mock.patch.object(base.rooms, "PLAYING_IDLE_S", 0):
            await alice.send(42, b"")   # suelta la partida colgada, pero falta Carla
            seen = await self.drain_all()
            self.assertIn((43, b"\x02"), seen[0])
            self.assertFalse(self.room.session.started)
            self.assertNotIn(mark, seen[1])
            # Carla vuelve: recibe la marca de Bob y la suya, una vez cada una. A Bob no se le invierte la propia.
            got = await self.ready(carla)
            self.assertEqual([body[1] for identifier, body in got if identifier == 41], [1, 2])
            self.assertNotIn(mark, await base.drain(bob))
            await alice.send(42, b"")
            self.assertIn((44, b""), await base.drain(carla))

    async def test_mark_is_a_toggle_and_repeats_do_not_flip_it(self):
        alice, bob, carla = await self.people(3)
        mark = (41, struct.pack("<BBI", 1, 1, self.bob))
        self.assertEqual(await self.ready(bob), [mark])
        self.assertEqual([await base.drain(alice), await base.drain(carla)], [[mark], [mark]])
        # Repetido: solo se contesta a quien lo pide (su cliente espera el 41); los demas invertirian la marca.
        self.assertEqual(await self.ready(bob), [mark])
        self.assertEqual([await base.drain(alice), await base.drain(carla)], [[], []])
        self.assertEqual(self.ready_slots(), [1])
        self.assertEqual(await self.ready(bob, 2), [mark])
        self.assertEqual([await base.drain(alice), await base.drain(carla)], [[mark], [mark]])
        self.assertEqual(self.ready_slots(), [])

    async def test_newcomer_sees_who_is_ready_and_has_to_confirm(self):
        alice, bob = await self.people(2)
        await self.ready(bob)
        await self.drain_all()
        joined = await self.newcomer()
        self.assertEqual({body[4]: body[8] for identifier, body in joined if identifier == 34}, {0: 0, 1: 1, 2: 0})
        self.assertNotIn(41, [identifier for identifier, _ in joined])
        await self.drain_all()
        await alice.send(42, b"")
        self.assertEqual(await alice.receive(), (43, b"\x02"))

    async def test_new_master_is_not_asked_and_the_old_one_is(self):
        alice, bob = await self.people(2)
        await self.ready(bob)
        await self.drain_all()
        await alice.send(175, bytes((1, 1, 0)))
        self.assertIn(86, [identifier for identifier, _ in await base.drain(bob)])
        await base.drain(alice)
        self.assertEqual(self.ready_slots(), [])
        await bob.send(42, b"")
        self.assertEqual(await bob.receive(), (43, b"\x02"))
        await self.ready(alice)
        await self.drain_all()
        await bob.send(42, b"")
        self.assertEqual(await self.drain_all(), [[(43, b"\x01"), (44, b"")]] * 2)

    async def test_people_leaving_stop_blocking_and_the_heir_can_start(self):
        alice, bob, carla, dario = await self.people(4)
        await self.ready(bob)
        await self.ready(dario)
        await self.drain_all()
        carla.close()   # se corta sin confirmar
        await base.drain_until(alice, lambda packets: any(p[0] == 35 for p in packets))
        self.assertEqual(self.room.not_ready(), [])
        alice.close()
        await base.drain_until(bob, lambda packets: any(p[0] == 86 for p in packets))
        self.assertEqual((self.room.master, self.ready_slots()), (1, [3]))
        await bob.send(42, b"")
        self.assertEqual(await base.drain(bob), [(43, b"\x01"), (44, b"")])

    async def test_watchers_and_bots_are_not_asked(self):
        alice, bob, carla = await self.people(3)
        await self.ready(bob)
        await self.ready(carla)
        await self.drain_all()
        await carla.send(36, b"")
        # El 37 conserva la marca en el cliente al cambiar de puesto: se quita antes.
        self.assertEqual([identifier for identifier, _ in await base.drain(alice)][:2], [41, 37])
        self.assertEqual((len(self.room.watchers), self.ready_slots()), (1, [1]))
        with mock.patch.dict(self.room.session.bots, {5: {"name": "Bot"}}):
            self.assertEqual(self.room.not_ready(), [])
        await carla.send(36, b"")   # vuelve a jugar: otra vez sin confirmar
        await self.drain_all()
        self.assertEqual([seat.slot for seat in self.room.not_ready()], [2])

    async def test_every_match_asks_again(self):
        alice, _bob, _carla = await self.people(3)
        for _match in range(2):
            await self.everyone_ready()
            started = await self.play()
            self.assertEqual([packets[-1] for packets in started], [(44, b"")] * 3)
            self.assertEqual(self.ready_slots(), [])
            await alice.send(42, b"")
            packets = await base.drain_until(alice, lambda packets: any(p[0] == 43 for p in packets))
            self.assertEqual(packets[-1], (43, b"\x02"))

    async def test_who_is_still_in_the_results_gets_the_marks_when_back(self):
        alice, bob = await self.people(2)
        await self.everyone_ready()
        await self.play(results=False)
        await bob.send(84, b"")
        await base.drain(bob)
        await self.ready(bob)
        # Al volver, el cliente borra las marcas de los ocho puestos: lo que llegue antes se pierde.
        self.assertEqual(await base.drain(alice), [])
        await alice.send(84, b"")
        self.assertNotIn(41, [identifier for identifier, _ in await base.drain(alice)])
        await alice.send(87, bytes((7, 0, 3)))   # ya esta en la sala de espera
        self.assertEqual([identifier for identifier, _ in await base.drain(alice)], [41, 88])
        await alice.send(42, b"")
        self.assertEqual([p[0] for p in await base.drain(alice)][-2:], [43, 44])

    async def test_marks_arrive_even_if_the_client_sends_nothing(self):
        with mock.patch.object(rooms, "RETURN_SETTLE_S", 1.0):
            alice, bob = await self.people(2)
            await self.everyone_ready()
            await self.play(results=False)
            await bob.send(84, b"")
            await base.drain(bob)
            await self.ready(bob)
            await alice.send(84, b"")
            packets = await base.drain_until(alice, lambda packets: any(p[0] == 41 for p in packets))
            self.assertEqual([p for p in packets if p[0] == 41], [(41, struct.pack("<BBI", 1, 1, self.bob))])

    async def test_who_joined_during_the_results_comes_again_with_the_mark(self):
        # Prod, 2026-12-21: alguien entro a la sala mientras los demas estaban en los resultados y se puso listo. Su 34
        # llega a quien sigue en los resultados, pero ese cliente no lo guarda, y el 41 de un puesto que no conoce lo
        # cerraba (0x00537fee, ACCESS_VIOLATION).
        alice, bob = await self.people(2)
        await self.everyone_ready()
        await self.play(results=False)
        await self.newcomer()
        carla = self.clients[-1]
        await self.ready(carla)
        await base.drain(alice)
        await base.drain(bob)
        await alice.send(84, b"")
        await base.drain(alice)
        await alice.send(87, bytes((7, 0, 3)))   # ya esta en la sala de espera
        packets = await base.drain(alice)
        seat = next(s for s in self.room.members() if s.name.startswith(b"Carla"))
        joins = [body for identifier, body in packets if identifier == 34]
        self.assertEqual([(struct.unpack_from("<I", body)[0], body[4], body[8]) for body in joins], [(seat.account, seat.slot, 1)])
        # La marca ya va en el 34: un 41 la invertiria.
        self.assertNotIn((41, struct.pack("<BBI", 1, seat.slot, seat.account)), packets)
        self.assertLess([p[0] for p in packets].index(34), [p[0] for p in packets].index(88))

    async def back_to_the_room(self, client):
        """Cierra los resultados y hace algo ya en la sala de espera. Devuelve todo lo que recibio."""
        await client.send(84, b"")
        packets = await base.drain(client)
        await client.send(87, bytes((7, 0, 3)))
        return packets + await base.drain(client)

    async def test_who_left_during_the_results_is_told_only_once(self):
        # El cliente borra el puesto con el 35 que le llega en los resultados (0x0085fd29): repetirlo lo cierra.
        alice, _bob, carla = await self.people(3)
        await self.everyone_ready()
        await self.play(results=False)
        carla.close()
        await base.drain_until(alice, lambda packets: any(p[0] == 35 for p in packets))
        packets = await self.back_to_the_room(alice)
        self.assertNotIn(35, [identifier for identifier, _ in packets])
        self.assertNotIn(34, [identifier for identifier, _ in packets])
        self.assertIn((88, bytes((2, 0, rooms.SLOT_OPEN))), packets)

    async def test_who_dropped_in_the_middle_of_a_song_is_told_only_once(self):
        # Prod, 2026-12-26: a uno se le corto la conexion en plena cancion; al volver, el segundo 35 cerro al otro
        # (0x0057c559, ACCESS_VIOLATION).
        alice, bob = await self.people(2)
        await self.everyone_ready()
        await alice.send(42, b"")
        await self.drain_all()
        bob.close()
        told = await base.drain_until(alice, lambda packets: any(p[0] == 35 for p in packets))
        self.assertIn((35, bytes((1, 0))), told)
        await alice.send(80, b"")
        await base.drain(alice)
        packets = await self.back_to_the_room(alice)
        self.assertNotIn(35, [identifier for identifier, _ in packets])

    async def test_who_dropped_and_came_back_to_the_same_seat_is_shown_again(self):
        alice, bob = await self.people(2)
        await self.everyone_ready()
        await self.play(results=False)
        room = self.room
        seat = room.seat_of(self.bob)
        packets = room.leave(self.bob)
        await room.deliver(room.others(seat), packets)
        room.seats[seat.slot] = seat   # la misma cuenta, otra vez en el mismo puesto
        await base.drain(alice)
        packets = await self.back_to_the_room(alice)
        self.assertNotIn(35, [identifier for identifier, _ in packets])
        self.assertEqual([body[4] for identifier, body in packets if identifier == 34], [seat.slot])

    async def bots(self, count, names=("Luna", "Sol")):
        await self.room.deliver(self.room.members(), self.room.set_bots(count, [
            {"name": name, "level": 1, "appearance": [1, 2, 3, 4, 5], "accuracy": 80} for name in names]))

    async def test_a_bot_taken_out_while_someone_returns_is_gone_once(self):
        alice, _bob = await self.people(2)
        await self.bots(1)
        await self.everyone_ready()
        await self.play(results=False)
        await alice.send(84, b"")
        await base.drain(alice)
        await self.bots(0)
        self.assertEqual(await base.drain(alice), [])   # aun esta volviendo
        await alice.send(87, bytes((7, 0, 3)))
        packets = await base.drain(alice)
        self.assertEqual([body for identifier, body in packets if identifier == 35], [bytes((2, 0))])
        self.assertNotIn(2, [body[1] for identifier, body in packets if identifier == 41])

    async def test_a_bot_added_during_the_results_arrives_before_its_mark(self):
        # El 34 que llega en los resultados no le queda: sin repetirlo, el 41 de un puesto vacio lo cierra (0x00537fee).
        alice, _bob = await self.people(2)
        await self.everyone_ready()
        await self.play(results=False)
        await self.bots(1)
        await base.drain(alice)
        packets = await self.back_to_the_room(alice)
        self.assertEqual([i for i, body in packets if i == 34 and body[4] == 2 or i == 41 and body[1] == 2], [34, 41])

    async def test_a_bot_added_while_someone_returns_arrives_before_its_mark(self):
        alice, _bob = await self.people(2)
        await self.everyone_ready()
        await self.play(results=False)
        await alice.send(84, b"")
        await base.drain(alice)
        await self.bots(1)
        self.assertEqual(await base.drain(alice), [])
        await alice.send(87, bytes((7, 0, 3)))
        packets = await base.drain(alice)
        self.assertEqual([i for i, body in packets if i == 34 and body[4] == 2 or i == 41 and body[1] == 2], [34, 41])

    async def test_disconnect_in_the_middle_of_a_match(self):
        alice, bob, carla = await self.people(3)
        await self.everyone_ready()
        await alice.send(42, b"")
        await self.drain_all()
        carla.close()
        await base.drain_until(alice, lambda packets: any(p[0] == 35 for p in packets))
        for client in (alice, bob):
            await client.send(80, b"")
        await base.drain(alice)
        await base.drain(bob)
        self.assertEqual([seat.slot for seat in self.room.not_ready()], [1])
        await alice.send(42, b"")
        self.assertEqual((await base.drain(alice))[-1], (43, b"\x02"))

    async def test_team_cannot_change_while_ready(self):
        alice, bob = await self.people(2, mode=2)
        await self.ready(bob)
        team = self.room.session.teams[1]
        await bob.send(111, bytes((3 - team,)))
        await self.drain_all()
        self.assertEqual((self.room.session.teams[1], self.ready_slots()), (team, [1]))


class RoomClothesTests(RoomCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        use_fake_tables(self)
        self.store = self.server.characters

    @staticmethod
    def look(packets, account):
        """Las siete claves (cuerpo..conjunto) y los accesorios del ultimo 34 de esa cuenta."""
        body = [body for identifier, body in packets if identifier == 34 and struct.unpack_from("<I", body)[0] == account][-1]
        return struct.unpack_from("<7I", body, 105), [struct.unpack_from("<I", body, 165 + 12 * n)[0] for n in range(body[164])]

    async def test_minishop_outfit_is_kept_everywhere(self):
        alice, bob = await self.people(2, appearance=factory(GIRL))
        give(self.store, self.alice, 1, new(GIRL, 0))
        for kind, sn in ((9, SET_GIRL), (7, HAT), (7, WINGS)):
            give(self.store, self.alice, kind, sn)
        outfit = [new(GIRL, 0), *factory(GIRL)[1:]]
        request = minishop(self.alice, GIRL, outfit, SET_GIRL, (HAT, WINGS))
        await alice.send(2009, request)
        self.assertEqual([await alice.receive(), await bob.receive()], [(2010, request)] * 2)
        self.assertEqual(self.store.current_appearance(self.alice), outfit)
        worn = ((GIRL + 1, *outfit, SET_GIRL), [HAT, WINGS])
        self.assertEqual(self.look(await self.newcomer(factory(GIRL)), self.alice), worn)   # quien entra despues
        await self.everyone_ready()
        await self.play()
        self.assertEqual(self.room.seats[0].appearance, outfit)
        # Se reconecta y vuelve a entrar.
        alice.close()
        await base.drain_until(bob, lambda packets: any(p[0] == 86 for p in packets))
        login, _ = await self.login_as("alice", "secret1")
        login.close()
        self.clients[0] = alice = base.FakeClient(self.server)
        await alice.connect(self.ports[1])
        await alice.send(5, b"alice\0")
        await alice.receive()
        self.assertEqual(self.look(await self.join(alice), self.alice), worn)

    async def test_trying_clothes_on_is_only_a_preview(self):
        alice, bob = await self.people(2, appearance=factory(GIRL))
        trying = [new(GIRL, 0), *factory(GIRL)[1:]]
        shown = (2010, preview(self.alice, GIRL, trying))
        await alice.send(2009, shown[1])
        self.assertEqual([await alice.receive(), await bob.receive()], [shown] * 2)
        self.assertEqual(self.store.current_appearance(self.alice), factory(GIRL))
        self.assertEqual(self.room.seats[0].appearance, factory(GIRL))
        # Cierra con la prenda sin comprar: todos vuelven a ver lo guardado, con su pelo.
        await alice.send(2009, minishop(self.alice, GIRL, trying))
        back = (2010, minishop(self.alice, GIRL, factory(GIRL)))
        self.assertEqual([await alice.receive(), await bob.receive()], [back] * 2)
        self.assertIsNone(self.store.equipped(self.alice))

    async def test_clothes_changed_while_another_is_in_the_results_arrive_later(self):
        alice, bob = await self.people(2, appearance=factory(GIRL))
        hair = give(self.store, self.alice, 1, new(GIRL, 0))
        await self.everyone_ready()
        await self.play(results=False)
        await alice.send(84, b"")
        first = self.alice * 1000000
        await alice.send(109, struct.pack("<7I", first + 1, hair, *range(first + 3, first + 7), NOTHING) + bytes(9))
        self.assertIn((110, b"\x01"), await base.drain(alice))
        self.assertEqual(await base.drain(bob), [])
        await bob.send(84, b"")
        await base.drain(bob)
        await bob.send(40, b"\x01")
        packets = await base.drain(bob)
        self.assertEqual([identifier for identifier, _ in packets], [83, 41])
        self.assertEqual(struct.unpack_from("<6I", packets[0][1], 4), (GIRL + 1, new(GIRL, 0), *factory(GIRL)[1:]))

    async def test_newcomer_knows_who_is_in_the_minishop(self):
        _alice, bob = await self.people(2, appearance=factory(GIRL))
        await bob.send(2009, bytes((1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 4)))
        await self.drain_all()
        joined = await self.newcomer(factory(GIRL))
        self.assertEqual({body[4]: body[7] for identifier, body in joined if identifier == 34}, {0: 0, 1: 1, 2: 0})


class RandomSongTests(unittest.TestCase):
    """«Al azar entre todas» al crear la sala."""

    SONGS = [{"ID": 100, "BPM": 80, "Difficulty": 2}, {"ID": 200, "BPM": 130, "Difficulty": 5},
             {"ID": 300, "BPM": 180, "Difficulty": 9}, {"ID": 400, "BPM": 400, "Difficulty": 10}]

    def setUp(self):
        use_fake_tables(self)   # la sala viste a los bots aunque no haya ninguno

    def session(self, mode=1, songs=SONGS):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "songs.json"
        path.write_text(json.dumps(songs), encoding="utf-8")
        return RoomSession(SimpleNamespace(entries={f"0:{song['ID']}": {} for song in songs}), mode=mode, songs_path=path)

    @staticmethod
    def request(song, selector=1, stars=0, low=70, high=310):
        return struct.pack("<BBI6BHHBB", 1, 1, song, 1, 1, 1, selector, stars, 0, low, high, 0, 0)

    def test_room_is_born_with_random_of_all_and_a_real_song(self):
        chosen = set()
        for _ in range(80):
            info = self.session().info()
            self.assertEqual((info[9], info[10], struct.unpack_from("<HH", info, 12)), (1, 0, (70, 310)))
            chosen.add(struct.unpack_from("<I", info, 2)[0])
        self.assertEqual(chosen, {100, 200, 300, 400})

    def test_every_mode_is_born_random(self):
        # Con una concreta, el cliente no deja empezar los modos 31 y 32 (0x005404dd).
        for mode in range(1, 33):
            self.assertEqual(self.session(mode).info()[9], 1, mode)

    def test_start_keeps_the_song_the_master_drew(self):
        session = self.session()
        info = session.change(self.request(300))
        self.assertEqual((session.song_id, info[9]), (300, 1))
        self.assertEqual([identifier for identifier, _ in session.start()], [43, 44])
        self.assertEqual(session.song_id, 300)

    def test_next_match_gets_another_song_before_the_start(self):
        session = self.session()
        self.assertEqual([identifier for identifier, _ in session.start()], [43, 44])
        for _ in range(10):
            before = session.song_id
            session.abandon()
            packets = session.start()
            self.assertEqual([identifier for identifier, _ in packets], [69, 43, 44])
            self.assertEqual((struct.unpack_from("<I", packets[0][1], 2)[0], packets[0][1][9]), (session.song_id, 1))
            self.assertNotEqual(session.song_id, before)

    def test_a_concrete_song_stays(self):
        session = self.session()
        self.assertEqual(session.change(self.request(200, selector=0))[9], 0)
        for _ in range(3):
            self.assertEqual([identifier for identifier, _ in session.start()], [43, 44])
            self.assertEqual(session.song_id, 200)
            session.abandon()
        with self.assertRaises(ValueError):
            session.change(self.request(999, selector=0))
        self.assertEqual(session.song_id, 200)

    def test_a_drawn_song_the_server_lacks_is_replaced_within_the_same_limits(self):
        session = self.session()
        for song in (999, 1, 0):
            for _ in range(10):
                session.change(self.request(song, stars=12))
                self.assertEqual(session.song_id, 200)   # dificultad 5-6
                session.change(self.request(song, low=170, high=200))
                self.assertEqual(session.song_id, 300)
        session.change(self.request(999, selector=3))   # una lista del cliente: se conserva su seleccion
        self.assertIn(session.song_id, session.songs)
        self.assertEqual(session.info()[9], 3)

    def test_star_groups_follow_the_client(self):
        self.assertEqual([sorted(star_groups(level)) for level in (0, 1, 2, 3, 4, 6, 8, 10)],
                         [[0], [0, 1], [0, 2], [0, 3, 11], [0, 4, 11], [0, 6, 12], [0, 8, 13], [0, 10, 14]])

    def test_a_server_without_songs_still_refuses(self):
        session = self.session(songs=[])
        self.assertIsNone(session.info())
        self.assertEqual(session.start(), [(43, b"\x02")])


class RandomSongRoomTests(RoomCase):
    def lobby(self):
        """(seleccion, cancion) del 197, lo que se ve en la lista de salas."""
        return struct.unpack_from("<BI", self.room.detail_packet()[1], 6)

    async def test_same_random_song_for_all_and_the_master_can_change_it(self):
        alice, bob = await self.people(2)
        session = self.room.session
        self.assertEqual((session.info()[9], self.lobby()), (1, (1, 0)))
        played = []
        for _match in range(3):
            await self.everyone_ready()
            sent = [[p for p in packets if p[0] in (43, 44, 69)] for packets in await self.play()]
            self.assertEqual(sent[0], sent[1])
            self.assertEqual([identifier for identifier, _ in sent[0]], [69, 43, 44] if played else [43, 44])
            played.append(session.song_id)
        self.assertTrue(all(one != other for one, other in zip(played, played[1:])), played)
        request = bytearray(session.request)
        request[2:6], request[9] = struct.pack("<I", 200), 0
        await bob.send(68, bytes(request))   # no es el dueño
        await self.drain_all()
        self.assertEqual(session.request[9], 1)
        await alice.send(68, bytes(request))
        for packets in await self.drain_all():
            self.assertIn((69, bytes(request) + bytes(4)), packets)
        self.assertEqual(self.lobby(), (0, 200))


del _name

if __name__ == "__main__":
    unittest.main()
