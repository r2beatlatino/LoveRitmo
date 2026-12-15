"""Pelo y equipamiento de los personajes.

La ropa usa un catalogo inventado (no hace falta el juego). Un SN es 1000 * (cuerpo + 1) + parte: parte 1..5 es la
ropa de fabrica (cabeza, cara, torso, pantalon, zapatos) y 11..15 la de la tienda.
"""
import struct
import time
import unittest
from unittest import mock

from pruebas import test_private_server  # noqa: F401  (niveles de prueba si no hay tablas)
from servidor.juego import avatar_inventory, shop, shop_catalog
from servidor.juego.avatar_inventory import AVATAR_FORMS, BODY_ITEMS, SLOT_PARTS
from servidor.juego.characters import CharacterStore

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


if __name__ == "__main__":
    unittest.main()
