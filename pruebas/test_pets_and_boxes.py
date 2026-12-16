import sqlite3
import struct
import unittest

from cliente import pet_fix
from servidor.comun.protocol import encode_change_equip, encode_room_player
from servidor.juego import pets, random_boxes, rooms, shop
from servidor.juego.avatar_inventory import (
    ACCESSORY_ITEM,
    NO_ITEM,
    change_composition,
    complete_outfit,
    equipped_extra_uids,
    purchased_inventory,
)
from servidor.juego.characters import CharacterStore
from servidor.juego.mail import MailStore
from servidor.juego.messenger import MessengerStore
from servidor.juego.shop_catalog import catalog, key


def _make_account(store, account=1):
    outfit = complete_outfit([0] * 5)
    creation = b"Tester".ljust(20, b"\x00") + struct.pack("<5I", *outfit)
    store.create(creation, account=account)
    return store


class TestPetsAndBoxes(unittest.TestCase):
    def test_retired_category_boxes_stay_hidden_and_open(self):
        items = catalog()
        retired_boxes = (214, 215, 232, 233, 234, 235, 236, 241, 242, 243, 995, 997, 999, 1000)
        for sn in retired_boxes:
            self.assertEqual(items[key(8, sn)]["condition"], "SoldOut")
            self.assertIn(sn, random_boxes.SHOP_BOX_KINDS)

        for sn in (*retired_boxes, 459, 494):
            store = _make_account(CharacterStore(":memory:"))
            mail = MailStore(store, MessengerStore(store.connection), prices=items)
            store.connection.execute(
                "INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                (9000 + sn, 1, 8, sn, 4, 0, 1000, 0, "beats", 2),
            )
            store.connection.commit()

            packets_one, detail_one = shop.use_item(
                store, struct.pack("<I", sn), account=1, mail=mail
            )
            self.assertEqual(detail_one["result"], "usado", msg=f"sn={sn} fallo: {detail_one}")
            self.assertEqual(packets_one[0][0], shop.SC_SEND_USEITEM)
            self.assertEqual(packets_one[0][1][:5], struct.pack("<IB", sn, 1))

    def test_client_patch_entries_for_evo_pets(self):
        pf_entries = pet_fix.pet_patch_entries()
        by_va = {va: bytes.fromhex(patched) for va, _o, patched, _d in pf_entries}
        fallback = by_va[pet_fix.FALLBACK_RDATA_VA]
        self.assertEqual(len(fallback), pet_fix.FALLBACK_RDATA_SIZE)
        self.assertEqual(fallback[0x31], 1)
        self.assertEqual(struct.unpack_from("<I", fallback, 0x3B)[0], 30 * 86400)
        self.assertEqual(len(by_va[pet_fix.CAVE_HEAD_VA]), 14)
        self.assertEqual(len(by_va[pet_fix.CAVE_TAIL_VA]), 12)
        for call_va in pet_fix.UNGUARDED_EVO_CALLS:
            self.assertIn(call_va, by_va)
            self.assertEqual(by_va[call_va][0], 0xE8)
        self.assertEqual(len(by_va[pet_fix.CAVE_PETNAME_A_VA]), 15)
        self.assertEqual(len(by_va[pet_fix.CAVE_PETNAME_B_VA]), 14)
        self.assertEqual(by_va[0x005DCC23][0], 0xE9)

    def test_pet_uid_key64_in_inventory_buy_and_mail_claim(self):
        store = _make_account(CharacterStore(":memory:"))
        store.connection.execute(
            "INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
            (2000010, 1, 7, 3927, 4, 0, 1000, 0, "beats", 1),
        )
        store.connection.execute(
            "INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
            (2000011, 1, 7, 110, 4, 0, 1000, 0, "beats", 1),
        )
        store.connection.commit()

        pages = purchased_inventory(store, 7, account=1)
        self.assertEqual(len(pages), 1)
        count = pages[0][0]
        self.assertEqual(count, 2)
        unpacked = {}
        offset = 1
        for _ in range(count):
            fields = ACCESSORY_ITEM.unpack_from(pages[0], offset)
            unpacked[fields[0]] = fields
            offset += ACCESSORY_ITEM.size
        # Mascota: primer u64 (item+0x25/+0x29) = uid; segundo u64 = 0
        self.assertEqual(unpacked[2000010][2], 2000010)
        self.assertEqual(unpacked[2000010][5], 0)
        # Accesorio no-mascota: conserva expires=0
        self.assertEqual(unpacked[2000011][2], 0)

        # Reclamo de regalo de mascota por correo (138 -> 139): primer u64 = uid, couple_uid = 0
        items = catalog()
        mail = MailStore(store, MessengerStore(store.connection), prices=items)
        mail.system_mail(1, b"Huevo", b"Tu mascota", 7, 3927, 4)
        mail_id = store.connection.execute("SELECT id FROM mail").fetchone()[0]
        [(_, payload139)] = mail.take(1, struct.pack("<QI", mail_id, 0))
        uid139, sn139, _st, _sh, key64_139, couple139 = struct.unpack_from("<IIBBQQ", payload139, 2)
        self.assertEqual((sn139, key64_139, couple139), (3927, uid139, 0))

        # Compra directa de mascota (104 -> 105): primer u64 (expires) = uid
        store.connection.execute("INSERT OR IGNORE INTO character_settings(account) VALUES (1)")
        store.connection.execute("UPDATE character_settings SET beat=5000000, cash=5000000 WHERE account=1")
        store.connection.commit()
        buy_prices = dict(items)
        entry_3376 = dict(items[key(7, 3376)], sell=True, condition="Default")
        buy_prices[key(7, 3376)] = entry_3376
        pay = 2 if entry_3376.get("currency") == "GMoney" else 3
        dur_code = 4
        reply105, detail105 = shop.buy(store, buy_prices, shop.REQUEST.pack(pay, 7, 3376, dur_code, 0, 0), account=1)
        self.assertEqual(detail105["result"], "comprado", msg=detail105)
        unpacked105 = shop.RESPONSE.unpack(reply105)
        self.assertEqual((unpacked105[0], unpacked105[3], unpacked105[7]), (shop.OK, 3376, unpacked105[2]))

    def test_pet_sync_rename_and_subcommands(self):
        store = _make_account(CharacterStore(":memory:"))
        # Insertar Chimuelo (3376) y M)Dragon Draco evolutivo (3927)
        store.connection.executemany(
            "INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (2000010, 1, 7, 3376, 4, 0, 1000, 0, "beats", 1),
                (2000011, 1, 7, 3927, 4, 0, 1000, 0, "beats", 1),
            ],
        )
        store.connection.commit()

        # sub=1 devuelve ambas mascotas con energia > 0
        replies, _ = pets.handle_packet(store, struct.pack("<BI", 1, 1), account=1)
        self.assertEqual(len(replies), 1)
        pkt_id, payload = replies[0]
        self.assertEqual(pkt_id, 289)
        sub, acct, count = struct.unpack_from("<BIB", payload, 0)
        self.assertEqual((sub, acct, count), (1, 1, 2))
        self.assertEqual(len(payload), 6 + 2 * 46)

        # sub=3 con bytes basura no imprimibles (bug [0xd5d964] sin parche) no corrompe el nombre
        garbage = b"BB\x0f\x00" + b"\x00" * 16
        replies, _ = pets.handle_packet(store, struct.pack("<BQI20s", 3, 2000011, 0, garbage), account=1)
        self.assertEqual(replies[0][0], 289)
        name_after_garbage = store.connection.execute(
            "SELECT name FROM character_pets WHERE uid=2000011"
        ).fetchone()[0]
        self.assertEqual(name_after_garbage, b"")

        # sub=3 valido de 29 bytes (<BQ20s>) guarda el nombre
        replies, _ = pets.handle_packet(store, struct.pack("<BQ20s", 3, 2000011, b"Draco"), account=1)
        self.assertEqual(replies[0], (289, struct.pack("<BQ20s", 3, 2000011, b"Draco".ljust(20, b"\x00"))))

        # sub=11 renombra y devuelve res=1; sub=6, 7, 10 devuelven res=1 y energia valida
        replies, _ = pets.handle_packet(store, struct.pack("<BQI20s", 11, 2000010, 3376, b"Chimuelo"), account=1)
        self.assertEqual(replies[0][1][:2], bytes((11, 1)))
        r6, _ = pets.handle_packet(store, struct.pack("<BQ", 6, 2000011), account=1)
        self.assertEqual(r6[0][1][:2], bytes((6, 1)))
        r7, _ = pets.handle_packet(store, struct.pack("<BQB", 7, 2000011, 1), account=1)
        self.assertEqual(r7[0][1][:2], bytes((7, 1)))
        r10, _ = pets.handle_packet(store, struct.pack("<BQ", 10, 2000011), account=1)
        self.assertGreater(struct.unpack_from("<I", r10[0][1], 9)[0], 0)

    def test_room_packets_include_pet_state_and_accessory_uids(self):
        store = _make_account(CharacterStore(":memory:"))
        store.connection.execute(
            "INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
            (2000020, 1, 7, 3927, 4, 0, 1000, 0, "beats", 1),
        )
        store.connection.commit()
        pets.register_pet(store, 1, 2000020, 3927, name=b"Ignis")

        # Equipar la mascota como accesorio via 109 (CS_CHANGE_EQUIPCOMPOSITION)
        # body_uid(1000001) + 5 prendas base + fullset_uid + 8 bytes cola + acc_count=1 + acc_uid=2000020
        base_uids = [1000002 + i for i in range(5)]
        payload_109 = struct.pack("<7I8sBI", 1000001, *base_uids, NO_ITEM, b"\x00" * 8, 1, 2000020)
        ok, detail = change_composition(store, payload_109, account=1)
        self.assertTrue(ok, msg=detail)

        fullset, acc_pairs = equipped_extra_uids(store, account=1)
        self.assertEqual(fullset, NO_ITEM)
        self.assertEqual(acc_pairs, [(3927, 2000020)])

        seat = rooms.Seat(
            account=1, slot=0, send=None, name=b"Tester",
            appearance=complete_outfit([0] * 5), level=1, experience=1,
        )
        seat.wear(store)
        self.assertEqual(seat.pet, (1, 1, b"Ignis"))

        pkt34 = rooms.Room.player_packets(seat)[0][1]
        self.assertEqual(struct.unpack_from("<IB", pkt34, 133), (1, 1))
        self.assertEqual(pkt34[138:158], b"Ignis".ljust(20, b"\x00"))
        acc_count_34 = pkt34[164]
        self.assertEqual(acc_count_34, 1)
        self.assertEqual(struct.unpack_from("<IQ", pkt34, 165), (3927, 2000020))

        pkt83 = encode_change_equip(
            seat.account, seat.name, seat.appearance, seat.whole_set, seat.accessory_uids, pet=seat.pet
        )
        # 4 (acct) + 28 (7*u32) = 32 -> pet_flag(u32), pet_step(u8), pet_name(20s)
        self.assertEqual(struct.unpack_from("<IB", pkt83, 32), (1, 1))
        self.assertEqual(pkt83[37:57], b"Ignis".ljust(20, b"\x00"))
        self.assertEqual(pkt83[57], 1)
        self.assertEqual(struct.unpack_from("<IQ", pkt83, 58), (3927, 2000020))

        # Compatibilidad con callers previos que pasan bare int en accessories sin pet
        compat_34 = encode_room_player(1, b"A", complete_outfit([0] * 5), accessories=(3376,))
        self.assertEqual(struct.unpack_from("<IQ", compat_34, 165), (3376, 0))


if __name__ == "__main__":
    unittest.main()
