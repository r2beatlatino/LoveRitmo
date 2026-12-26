"""Mascotas evolutivas: comida, evolucion, «Evolucion de mascota» (SN 754) y su bono y EXP en el 81 (servidor/juego/pets.py).
Con catalogos de prueba: no hacen falta las tablas del juego."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import contextlib
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_bonos, test_bonos_equipo
from pruebas import test_private_server as base
from pruebas.test_pets_and_boxes import _make_account, _synthetic_tables
from servidor.juego import bonuses, couple, fam, pets, rewards, shop, shop_catalog
from servidor.juego.avatar_inventory import basic_body_clothing
from servidor.juego.characters import CharacterStore
from servidor.juego.shop_catalog import key

NOW = 1_800_000_000
DAY = 86400
SCORE = test_bonos.SCORE
UID = 2000011
# pet_evolution_info de 3927 (M)Dragon Draco) y de una de prueba con Fam; corazones de 1, 7 y 30 dias.
DRACO = [[30, 30, 0, 0], [35, 35, 25, 0], [40, 40, 30, 0], [45, 45, 35, 0]]
FAMILIAR = [[0, 0, 0, 100]] * 4
EVOLUTION_ITEM = {"sn": 754, "kind": 8, "name": "Evolucion de mascota", "avatar_class": "Common", "part": "",
                  "gender": "1", "condition": "SoldOut", "currency": "Cash", "dates": "NoneDateType",
                  "prices": [2300] * 4, "sell": True, "server_sn": 754, "max_quantity": 100, "minimum_level": 0,
                  "heart": "No"}


@contextlib.contextmanager
def evolutive_catalog():
    avatar, items = _synthetic_tables()
    items[key(7, 3927)].update(evolution=DRACO, hearts=[24, 48, 96])
    items[key(8, 754)] = dict(EVOLUTION_ITEM)
    with (
        mock.patch("servidor.juego.avatar_inventory.avatar_items", lambda: avatar),
        mock.patch("servidor.juego.avatar_inventory.event_inventory", lambda store, account: b""),
        mock.patch("servidor.juego.shop_catalog.catalog", lambda: items),
        mock.patch("servidor.juego.pets.catalog", lambda: items),
        mock.patch("servidor.juego.shop.catalog", lambda: items),
    ):
        basic_body_clothing.cache_clear()
        try:
            yield items
        finally:
            basic_body_clothing.cache_clear()


class PetTests(unittest.TestCase):
    def setUp(self):
        context = evolutive_catalog()
        self.items = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.store = _make_account(CharacterStore(":memory:"))
        self.addCleanup(self.store.close)
        with self.store.connection:
            self.store.connection.executemany("INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)", [
                (UID, 1, 7, 3927, 4, 0, NOW, 0, "cash", 1),        # evolutiva
                (2000010, 1, 7, 3376, 4, 0, NOW, 0, "cash", 1)])   # mascota normal
        pets.sync_owned_pets(self.store, 1, now=NOW)

    def send(self, *fields, fmt="<BQ", now=NOW, **kwargs):
        return pets.handle_packet(self.store, struct.pack(fmt, *fields), 1, now=now, **kwargs)

    def set_pet(self, **values):
        with self.store.connection:
            for column, value in values.items():
                self.store.connection.execute(f"UPDATE character_pets SET {column}=? WHERE uid=?", (value, UID))

    def pet(self, *columns):
        return self.store.connection.execute(f"SELECT {', '.join(columns)} FROM character_pets WHERE uid=?",
                                             (UID,)).fetchone()

    def set_hearts(self, hearts):
        with self.store.connection:
            self.store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            self.store.connection.execute("UPDATE character_settings SET hearts=? WHERE account=1", (hearts,))

    def give_evolution(self, quantity=1):
        with self.store.connection:
            self.store.connection.execute("INSERT INTO character_shop_items VALUES (3000754, 1, 8, 754, 1, 0, 0, 0, 'beat', ?)",
                                          (quantity,))

    def left_754(self):
        row = self.store.connection.execute("SELECT quantity FROM character_shop_items WHERE item_sn=754").fetchone()
        return row and row[0]

    # Comida (288 sub=7 / sub=10 y val_e del sub=1)

    def test_feeding_charges_the_hearts_of_the_option_and_adds_its_days(self):
        self.set_hearts(100)
        [(identifier, body)], room = self.send(7, UID, 2, fmt="<BQB")
        # <BBQBII>: 7, resultado, uid, paso, segundos de comida, saldo de corazones (antes iban la EXP y la comida).
        self.assertEqual((identifier, room), (289, []))
        self.assertEqual(struct.unpack("<BBQBII", body), (7, 1, UID, 1, (30 + 7) * DAY, 52))
        [(_, body)], _ = self.send(7, UID, 1, fmt="<BQB", now=NOW + DAY)
        self.assertEqual(struct.unpack("<BBQBII", body), (7, 1, UID, 1, (30 + 7) * DAY, 28))
        # Sin corazones bastantes, nada cambia y se contesta igual.
        [(_, body)], _ = self.send(7, UID, 3, fmt="<BQB")
        self.assertEqual(struct.unpack("<BBQBII", body), (7, 0, UID, 1, (30 + 8) * DAY, 28))
        self.assertEqual(self.pet("food_until"), (NOW + 38 * DAY,))

    def test_hungry_pet_eats_from_now(self):
        self.set_hearts(24)
        [(_, body)], _ = self.send(7, UID, 1, fmt="<BQB", now=NOW + 40 * DAY)
        self.assertEqual(struct.unpack("<BBQBII", body), (7, 1, UID, 1, DAY, 0))

    def test_invalid_food_requests_are_answered_with_failure(self):
        self.set_hearts(500)
        for fields, fmt in (((7, UID, 0), "<BQB"), ((7, UID, 4), "<BQB"), ((7, UID), "<BQ"), ((7, 999, 1), "<BQB")):
            [(_, body)], _ = self.send(*fields, fmt=fmt)
            self.assertEqual(struct.unpack_from("<BB", body), (7, 0), fields)
        self.assertEqual(self.store.profile(1)["hearts"], 500)

    def test_food_runs_out_in_the_check_and_the_list(self):
        [(_, body)], _ = self.send(10, UID, now=NOW + 10 * DAY)
        self.assertEqual(struct.unpack("<BQI", body), (10, UID, 20 * DAY))
        [(_, body)], _ = self.send(10, UID, now=NOW + 31 * DAY)
        self.assertEqual(struct.unpack("<BQI", body), (10, UID, 0))
        [(_, body)], _ = self.send(10, 999)
        self.assertEqual(struct.unpack("<BQI", body), (10, 999, 0))
        # sub=1: val_d = cumpleaños (AAAAMMDD) y val_e = segundos que quedan.
        [(_, body)], _ = pets.handle_packet(self.store, struct.pack("<BI", 1, 1), 1, now=NOW + 31 * DAY)
        entries = {entry[0]: entry for entry in pets._PET_ENTRY_STRUCT.iter_unpack(body[6:])}
        self.assertEqual(entries[UID][-2:], (pets.birthday(NOW), 0))
        self.assertTrue(19000101 < entries[UID][-2] < 99991231)

    def test_ordinary_pets_never_go_hungry_and_do_not_eat(self):
        # Sin fila en pet_evolution_info: con 0 el cliente abriria la ventana de comida y buscaria su coste.
        later = NOW + 90 * DAY
        [(_, body)], _ = self.send(10, 2000010, now=later)
        self.assertEqual(struct.unpack("<BQI", body), (10, 2000010, pets.DEFAULT_PET_ENERGY))
        [(_, body)], _ = pets.handle_packet(self.store, struct.pack("<BI", 1, 1), 1, now=later)
        entries = {entry[0]: entry for entry in pets._PET_ENTRY_STRUCT.iter_unpack(body[6:])}
        self.assertEqual((entries[2000010][-1], entries[UID][-1]), (pets.DEFAULT_PET_ENERGY, 0))
        self.set_hearts(100)
        [(_, body)], _ = self.send(7, 2000010, 1, fmt="<BQB", now=later)
        self.assertEqual(struct.unpack("<BBQBII", body), (7, 0, 2000010, 1, pets.DEFAULT_PET_ENERGY, 100))

    # Evolucion (288 sub=6)

    def test_evolving_needs_the_item_and_the_exp(self):
        self.set_pet(exp=2500)
        # Sin «Evolucion de mascota»: no.
        [(_, body)], room = self.send(6, UID)
        self.assertEqual((struct.unpack("<BBIQIB", body), room), ((6, 0, 1, UID, 3927, 1), []))
        # Sin la EXP del paso siguiente: no, y no se gasta.
        self.give_evolution(2)
        self.set_pet(exp=2499)
        [(_, body)], _ = self.send(6, UID)
        self.assertEqual(struct.unpack("<BBIQIB", body), (6, 0, 1, UID, 3927, 1))
        self.assertEqual(self.left_754(), 2)
        # Mascota que no es evolutiva: no.
        [(_, body)], _ = self.send(6, 2000010)
        self.assertEqual(struct.unpack_from("<BB", body), (6, 0))

    def test_evolving_spends_one_and_sets_exp_and_food_like_the_client(self):
        self.give_evolution(2)
        self.set_pet(exp=3000, food_until=NOW + 5)
        replies, room = self.send(6, UID)
        # El SN de la mascota va en el u32 (antes iba la EXP) y el paso nuevo es el siguiente.
        self.assertEqual(replies[-1], (289, struct.pack("<BBIQIB", 6, 1, 1, UID, 3927, 2)))
        self.assertIn((shop.SC_ITEM_DELETE, b"\x01\x00"), replies)          # el inventario se pone al dia
        self.assertEqual(room, [])
        self.assertEqual(self.left_754(), 1)
        # EXP en el umbral del paso nuevo (se pierde lo que sobraba) y 30 dias de comida.
        self.assertEqual(self.pet("step", "exp", "food_until"), (2, 2500, NOW + 30 * DAY))
        # La ultima se borra del inventario.
        self.set_pet(exp=10000)
        replies, _ = self.send(6, UID)
        self.assertEqual(replies[0], (shop.SC_ITEM_DELETE, struct.pack("<BBBI", 1, 1, 8, 3000754)))
        self.assertEqual((replies[-1], self.left_754()), ((289, struct.pack("<BBIQIB", 6, 1, 1, UID, 3927, 3)), None))

    def test_evolving_keeps_food_already_paid(self):
        self.give_evolution()
        self.set_pet(exp=2500, food_until=NOW + 90 * DAY)
        self.send(6, UID)
        self.assertEqual(self.pet("step", "food_until"), (2, NOW + 90 * DAY))

    def test_no_step_past_four(self):
        self.give_evolution()
        self.set_pet(step=4, exp=pets.PET_MAX_EXP)
        [(_, body)], _ = self.send(6, UID)
        self.assertEqual(struct.unpack("<BBIQIB", body), (6, 0, 1, UID, 3927, 4))
        self.assertEqual(self.left_754(), 1)

    def test_steps_out_of_range_never_reach_the_client(self):
        for stored, sent in ((0, 1), (9, 4)):
            self.set_pet(step=stored)
            [(_, body)], _ = pets.handle_packet(self.store, struct.pack("<BI", 1, 1), 1, now=NOW)
            entries = {entry[0]: entry for entry in pets._PET_ENTRY_STRUCT.iter_unpack(body[6:])}
            self.assertEqual(entries[UID][3], sent)
            self.assertEqual(pets.equipped_pet_info(self.store, 1, [(3927, UID)])[1], sent)
            self.assertEqual(pets.worn_pet(self.store, 1, [(3927, UID)])[2], sent)

    def test_the_room_hears_of_it_only_if_the_pet_is_worn(self):
        class Seat:
            accessory_uids = [(3927, UID)]
            def wear(self, store):
                pass

        class Room:
            def __init__(self, present):
                self.seen, self.present_seats = [], present
            def present(self):
                return self.present_seats
            def look_changed(self, seat):
                self.seen.append(seat)
                return (83, b"")

        notice = (289, struct.pack("<BBIQIB", 6, 1, 1, UID, 3927, 2))
        seat, other = Seat(), Seat()
        self.give_evolution(3)
        # En la sala de espera: el dueño lo recibe una vez, con los demas de su sala.
        self.set_pet(exp=2500)
        room = Room([other, seat])
        replies, packets = self.send(6, UID, room=room, seat=seat)
        self.assertEqual((notice in replies, packets, room.seen), (False, [notice], [seat]))
        # En los resultados (no esta en la sala de espera): a el directamente y a los que si estan.
        self.set_pet(step=1, exp=2500)
        replies, packets = self.send(6, UID, room=Room([other]), seat=seat)
        self.assertEqual((replies[-1], packets), (notice, [notice]))
        # Sin la mascota puesta: solo el dueño.
        self.set_pet(step=1, exp=2500)
        seat.accessory_uids = []
        replies, packets = self.send(6, UID, room=Room([other, seat]), seat=seat)
        self.assertEqual((replies[-1], packets), (notice, []))

    # EXP de la mascota, datos y migracion

    def test_song_exp_is_added_up_to_the_last_step(self):
        self.assertEqual((pets.song_exp_gain(0, 800), pets.song_exp_gain(27000, 800), pets.song_exp_gain(27500, 800)),
                         (800, 500, 0))
        self.set_pet(exp=27000)
        pets.save_song_exp(self.store, {1: (UID, 800), 2: (UID, 50)})
        self.assertEqual(self.pet("step", "exp"), (1, pets.PET_MAX_EXP))      # no sube de paso sola
        pets.save_song_exp(self.store, {})

    def test_worn_pet_for_the_bonus_hook(self):
        self.assertEqual(pets.worn_pet(self.store, 1, [(110, 5), (3927, UID)]), (UID, 3927, 1, 0, NOW + 30 * DAY))
        self.assertIsNone(pets.worn_pet(self.store, 1, [(110, 5)]))

    def test_old_databases_get_a_food_deadline_and_a_birthday(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE character_pets (uid INTEGER PRIMARY KEY, account INTEGER NOT NULL, "
                           "item_sn INTEGER NOT NULL, name BLOB NOT NULL DEFAULT X'', step INTEGER NOT NULL DEFAULT 1, "
                           "state INTEGER NOT NULL DEFAULT 1, exp INTEGER NOT NULL DEFAULT 0, "
                           "val_d INTEGER NOT NULL DEFAULT 0, val_e INTEGER NOT NULL DEFAULT 2592000)")
        connection.execute("CREATE TABLE character_shop_items (uid INTEGER PRIMARY KEY, purchased INTEGER)")
        connection.executemany("INSERT INTO character_pets (uid, account, item_sn, step, val_e) VALUES (?, 1, 3927, ?, ?)",
                               [(1, 0, 1000), (2, 3, 2592000)])
        connection.execute("INSERT INTO character_shop_items VALUES (1, ?)", (NOW - 400 * DAY,))
        pets.ensure_table(connection, now=NOW)
        self.assertEqual(connection.execute("SELECT uid, step, val_d, food_until FROM character_pets ORDER BY uid").fetchall(),
                         [(1, 1, pets.birthday(NOW - 400 * DAY), NOW + 1000), (2, 3, pets.birthday(NOW), NOW + 30 * DAY)])
        pets.ensure_table(connection, now=NOW + 5)                            # una sola vez
        self.assertEqual(connection.execute("SELECT food_until FROM character_pets WHERE uid=1").fetchone(), (NOW + 1000,))

    def test_catalog_keeps_the_rows_of_pet_evolution_info(self):
        header = {1: "ItemSN", 2: "Bonus_Exp", 3: "Bonus_Beat", 4: "Bonus_Love", 5: "Bonus_Fam", 6: "Pet_Step",
                  7: "Heart_Day", 8: "Heart_Week", 9: "Heart_Month"}
        table = [header] + [dict(zip(header, map(str, (3927, *bonus, step, 24, 48, 96))))
                            for step, bonus in zip((4, 2, 1, 3), (DRACO[3], DRACO[1], DRACO[0], DRACO[2]))]
        table.append(dict(zip(header, ("3927", "9", "9", "9", "9", "5", "1", "1", "1"))))     # paso que no existe
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "MediaPath/PARAM/pet_evolution_info.slk.spak")
            source.parent.mkdir(parents=True)
            source.write_bytes(b"")
            with mock.patch.object(shop_catalog, "rows", lambda text: table):
                found = shop_catalog._pet_evolution(Path(folder), lambda path, exe: "")
            self.assertEqual(shop_catalog._pet_evolution(Path(folder, "nada"), None), {})
        self.assertEqual(found, {3927: dict(evolution=DRACO, hearts=[24, 48, 96])})

    # «Evolucion de mascota» (SN 754) en la tienda

    def test_evolution_item_is_sold_for_beat_only(self):
        with self.store.connection:
            self.store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            self.store.connection.execute("UPDATE character_settings SET beat=200000, cash=100000 WHERE account=1")
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(3, 8, 754, 1, 0, 0), 1, now=NOW)
        self.assertEqual((reply[0], detail["result"]), (shop.NOBUY, "moneda_incompatible"))
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(2, 8, 754, 1, 0, 0), 1, now=NOW)
        self.assertEqual((reply[0], detail["result"], detail["price"]), (shop.OK, "comprado", shop.PET_EVOLUTION_PRICE))
        self.assertEqual(self.store.profile(1)["beat"], 200000 - 120000)
        self.assertEqual(self.left_754(), 1)
        # Con 80.000 no llega para otra; con el precio de la configuracion, si.
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(2, 8, 754, 1, 0, 0), 1, now=NOW)
        self.assertEqual((reply[0], detail["result"]), (shop.NOMONEY, "saldo_insuficiente"))
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(2, 8, 754, 1, 0, 0), 1, now=NOW,
                                 evolution_price=50000)
        self.assertEqual((reply[0], self.store.profile(1)["beat"], self.left_754()), (shop.OK, 30000, 2))
        # Los demas objetos agotados siguen sin venderse.
        self.items[key(8, 822)] = dict(EVOLUTION_ITEM, sn=822, server_sn=822)
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(2, 8, 822, 1, 0, 0), 1, now=NOW)
        self.assertEqual(detail["result"], "no_en_venta")

    def test_evolution_item_needs_a_catalog_with_evolutions(self):
        with self.store.connection:
            self.store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
            self.store.connection.execute("UPDATE character_settings SET beat=200000 WHERE account=1")
        del self.items[key(7, 3927)]["evolution"]     # catalogo anterior a la version 8
        reply, detail = shop.buy(self.store, self.items, shop.REQUEST.pack(2, 8, 754, 1, 0, 0), 1, now=NOW)
        self.assertEqual((reply[0], detail["result"], self.store.profile(1)["beat"]), (shop.NOBUY, "sin_evolucion", 200000))

    def test_one_evolutive_pet_of_each_kind(self):
        request = dict(payment=3, item_type=7, item_sn=3927, duration=4, coupon=0, coupon_uid=0)
        self.assertEqual(shop.check(self.store, self.items, request, 1, now=NOW)[1:], ("mascota_repetida", shop.NOBUY))
        with self.store.connection:
            self.store.connection.execute("DELETE FROM character_shop_items WHERE uid=?", (UID,))
        self.assertNotEqual(shop.check(self.store, self.items, request, 1, now=NOW)[1], "mascota_repetida")


class PetBonusStoreTests(unittest.TestCase):
    def test_bonus_of_the_step_and_food(self):
        store = bonuses.BonusStore(CharacterStore(":memory:"))
        store.items = lambda: {key(7, 3927): {"part": "Pet", "evolution": DRACO}, key(7, 3376): {"part": "Pet"}}
        store.pet = lambda account: (UID, 3927, 2, 100, NOW + DAY)
        self.assertEqual(store.pet_bonus(1, now=NOW),
                         dict(uid=UID, sn=3927, step=2, exp=100, fed=True, bonuses=[35, 35, 25, 0]))
        self.assertFalse(store.pet_bonus(1, now=NOW + DAY)["fed"])
        store.pet = lambda account: (UID, 3927, 9, 100, 0)
        self.assertEqual(store.pet_bonus(1, now=NOW)["bonuses"], DRACO[3])
        store.pet = lambda account: (UID, 3376, 1, 0, NOW + DAY)                 # no evolutiva
        self.assertIsNone(store.pet_bonus(1, now=NOW))
        store.pet = lambda account: None
        self.assertIsNone(store.pet_bonus(1, now=NOW))
        # Sin gancho no hay mascota: las salas que no lo conectan siguen igual.
        self.assertIsNone(bonuses.BonusStore(CharacterStore(":memory:")).pet_bonus(1))


class PetRoomTests(test_bonos.BonusRoomTests):
    songs = test_bonos_equipo.TeamBonusTests.songs
    plain = test_bonos_equipo.TeamBonusTests.plain
    raised = staticmethod(test_bonos_equipo.TeamBonusTests.raised)

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server.bonuses.items = lambda: {key(7, 3927): {"part": "Pet", "evolution": DRACO},
                                             key(7, 6001): {"part": "Pet", "evolution": FAMILIAR}}

    def wear(self, sn=3927, step=2, exp=100, fed=True):
        future = 4_000_000_000 if fed else 1
        self.server.bonuses.pet = lambda account: (UID, sn, step, exp, future) if account == self.alice else None

    async def test_worn_pet_pays_its_step_and_grows_with_the_song(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.wear()
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(first, 35, 35), second])
        # 74: la EXP base de la cancion, solo en el registro del dueño.
        self.assertEqual([struct.unpack_from("<I", r, 74)[0] for r in records], [first[0], 0])
        self.assertEqual(self.server.rooms.rooms[1].session.pet_exp, {self.alice: (UID, first[0])})
        alice.close()
        bob.close()

    async def test_hungry_pet_still_pays_but_does_not_grow(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.wear(fed=False)
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(first, 35, 35), second])
        self.assertEqual([struct.unpack_from("<I", r, 74)[0] for r in records], [0, 0])
        self.assertEqual(self.server.rooms.rooms[1].session.pet_exp, {self.alice: (UID, 0)})
        alice.close()
        bob.close()

    async def test_full_pet_does_not_grow(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.wear(step=4, exp=pets.PET_MAX_EXP)
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        self.assertEqual(self.prize(records[0]), self.raised(self.plain()[0], 45, 45))
        self.assertEqual(struct.unpack_from("<I", records[0], 74)[0], 0)
        alice.close()
        bob.close()

    async def test_pet_fam_counts_only_with_the_fam(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.wear(sn=6001)
        self.server.bonuses.fam = lambda account: (7, 1)
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        # El Bonus_Fam de la evolucion es un % sobre SONG_POINTS: el +100 de FAMILIAR dobla lo de la cancion.
        self.assertEqual([struct.unpack_from("<I", r, 17)[0] for r in records],
                         [fam.SONG_POINTS * 200 // 100, fam.SONG_POINTS])
        self.server.bonuses.fam = lambda account: (7, 1) if account == self.alice else None
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        self.assertEqual([struct.unpack_from("<I", r, 17)[0] for r in records], [0, 0])
        alice.close()
        bob.close()

    async def test_pet_love_goes_to_the_couple_exp(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        with self.server.characters.connection:
            self.server.characters.connection.execute("INSERT INTO couples (a, b, created) VALUES (?, ?, 0)",
                                                      (self.alice, self.bob))
        self.wear()                                                                  # +25 % de Amor
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        gain = (couple.EXP_PER_GAME + couple.EXP_SONG_FACTOR * (first[0] + second[0])) * 125 // 100
        self.assertEqual([struct.unpack_from("<h", r, 11)[0] for r in records], [gain, gain])
        alice.close()
        bob.close()


# Las pruebas heredadas ya corren en RoomTests y en BonusRoomTests.
for _name in [*dir(base.RoomTests), *vars(test_bonos.BonusRoomTests)]:
    if _name.startswith("test_"):
        setattr(PetRoomTests, _name, None)


if __name__ == "__main__":
    unittest.main()
