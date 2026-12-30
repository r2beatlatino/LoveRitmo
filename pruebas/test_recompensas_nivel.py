import asyncio
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from servidor.juego import bonuses, couple, fam, level_rewards, mail, room_runtime, rooms, wedding
from servidor.juego.characters import CharacterStore
from servidor.juego.messenger import MessengerStore
from servidor.main import LabServer


class LevelRewardsUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "test.sqlite")
        self.chars = CharacterStore(self.db)
        self.chars.create(struct.pack("<20s5I", b"Alice", 1, 1, 1, 1, 1), 1)
        self.chars.create(struct.pack("<20s5I", b"Bob", 2, 2, 2, 2, 2), 2)
        self.msn = MessengerStore(self.chars.connection)
        self.mail = mail.MailStore(self.chars, self.msn, {
            "8:26": {"kind": 8, "sn": 26, "dates": "NoneDateType", "server_sn": 26, "single_quantity": 1},
            "8:30": {"kind": 8, "sn": 30, "dates": "NoneDateType", "server_sn": 30, "single_quantity": 1},
            "8:246": {"kind": 8, "sn": 246, "dates": "NoneDateType", "server_sn": 246, "single_quantity": 1},
            "8:351": {"kind": 8, "sn": 351, "dates": "NoneDateType", "server_sn": 351, "single_quantity": 1},
            "7:3590": {"kind": 7, "sn": 3590, "dates": "A|B|C", "server_sn": 3590, "single_quantity": 1, "part": "Pet"},
            "9:658": {"kind": 9, "sn": 658, "dates": "ALL", "server_sn": 658, "single_quantity": 1},
        })
        self.clock_now = [1_700_000_000]
        self.couples = couple.CoupleStore(self.chars.connection, clock=lambda: self.clock_now[0])
        self.wedding = wedding.WeddingExtras(self.couples, self.chars, self.mail, clock=lambda: self.clock_now[0])
        self.rewards = level_rewards.LevelRewardStore(self.chars, self.mail, clock=lambda: self.clock_now[0])

    def tearDown(self):
        self.chars.connection.close()
        self.tmp.cleanup()

    def test_personal_rewards_and_idempotency(self):
        notices = self.rewards.grant_personal(1, 1, 5)
        # Levels 2,3,4,5 Beats + Level 5 Hearts = 5 mails.
        self.assertEqual(len(notices), 5)
        inbox = self.mail.inbox(1)
        self.assertEqual([(m["item_kind"], m["item_sn"]) for m in inbox], [
            (mail.BEAT, 1000),
            (mail.BEAT, 1500),
            (mail.BEAT, 2000),
            (mail.BEAT, 2500),
            (mail.HEARTS, 5),
        ])
        # Calling again never duplicates.
        self.assertEqual(self.rewards.grant_personal(1, 1, 5), [])

    def test_couple_and_days_rewards_and_stackable_mail_take(self):
        with self.chars.connection:
            self.chars.connection.execute(
                "INSERT INTO couples (a, b, created) VALUES (?, ?, ?)",
                (1, 2, self.clock_now[0]),
            )
        c = self.couples.couple_of(1)
        notices = self.rewards.grant_couple(c, 1, 4)
        # Each member: lv2 (5000B), lv3 (10000B, 5 expr), lv4 (30000B, 5H) -> 5 per person = 10 total.
        self.assertEqual(len(notices), 10)
        inbox_a = self.mail.inbox(1)
        expr_mails = [m for m in inbox_a if m["item_kind"] == 8]
        self.assertEqual(len(expr_mails), 1)
        self.assertEqual(expr_mails[0]["item_quantity"], 5)
        # Claim stackable expressions mail and check quantity == 5 in inventory.
        res = self.mail.take(1, struct.pack("<QI", expr_mails[0]["id"], expr_mails[0]["id"]))
        self.assertEqual(res[0][0], mail.SC_SEND_PRESENTITEM)
        self.assertEqual(res[0][1][0], mail.TAKEN)
        row = self.chars.connection.execute(
            "SELECT quantity FROM character_shop_items WHERE account = 1 AND item_type = 8 AND item_sn = ?",
            (expr_mails[0]["item_sn"],),
        ).fetchone()
        self.assertEqual(row[0], 5)
        # Days milestone: 0 on creation day, 1d after 1 full day, 22d after 22 days.
        self.assertEqual(self.rewards.grant_couple_days(c), [])
        self.clock_now[0] += 86400
        self.assertEqual(len(self.rewards.grant_couple_days(c)), 4)  # 2 prizes x 2 players
        self.clock_now[0] += 21 * 86400
        day22 = self.rewards.grant_couple_days(c)
        self.assertEqual(len(day22), 4)
        self.assertEqual(self.rewards.grant_couple_days(c), [])

    def test_wedding_ring_progression_and_selection(self):
        with self.chars.connection:
            self.chars.connection.execute(
                "INSERT INTO couples (a, b, created, married, wedding_date) VALUES (?, ?, ?, 1, ?)",
                (1, 2, self.clock_now[0], self.clock_now[0]),
            )
        # At 0 wedding exp -> level 1, max ring 1.
        old, new, exp = self.wedding.add_exp(1, 16000)
        self.assertEqual((old, new, exp), (1, 5, 16000))
        state = self.wedding.state(1)
        self.assertEqual(wedding.ring(state["wedding_exp"]), 3)
        # Default selected_ring = max unlocked ring (3); after choosing 2, it persists.
        self.assertEqual(wedding.selected_ring(state), 3)
        self.assertEqual(self.wedding.choose_ring(1, 2), 2)
        # Choosing beyond unlocked (12) is rejected cleanly.
        self.assertIsNone(self.wedding.choose_ring(1, 12))
        state = self.wedding.state(1)
        payload = self.wedding.apply_info(bytes(375), 1)
        self.assertEqual(payload[34], 5)
        self.assertEqual(struct.unpack_from("<I", payload, 35)[0], 16000)
        self.assertEqual(payload[40], 2)
        seat = LabServer.apply_couple_to_seat(rooms.Seat(1, 0, None, b"Alice", [1, 2, 3, 4, 5], 1, 1), state)
        self.assertEqual(seat.couple_flag, 1)
        self.assertEqual(seat.wedding_ring, 2)

        # Grant wedding level rewards 2..5 and verify Super Love Power x5 mail claims cleanly.
        w_notices = self.rewards.grant_wedding(state, old, new)
        self.assertTrue(len(w_notices) >= 8)
        slp = [m for m in self.mail.inbox(1) if m["item_kind"] == 8 and m["item_sn"] == 351]
        self.assertEqual(len(slp), 1)
        self.assertEqual(slp[0]["item_quantity"], 5)
        self.mail.take(1, struct.pack("<QI", slp[0]["id"], slp[0]["id"]))
        qty = self.chars.connection.execute(
            "SELECT quantity FROM character_shop_items WHERE account = 1 AND item_type = 8 AND item_sn = 351"
        ).fetchone()[0]
        self.assertEqual(qty, 5)

    def test_fam_level_rewards_and_stories_active(self):
        fstore = fam.FamStore(self.chars, clock=lambda: self.clock_now[0])
        with self.chars.connection:
            self.chars.connection.execute(
                "INSERT INTO fams (id, name, upper_name, master, level, points, created, story_idx, story_progress) "
                "VALUES (7, X'4C6F7665', X'4C4F5645', 1, 10, ?, ?, 1, 100)",
                (fam.LEVEL_POINTS[10], self.clock_now[0]),
            )
            self.chars.connection.execute(
                "INSERT INTO fam_members (account, fam, class, joined) VALUES (1, 7, ?, 0), (2, 7, ?, 0)",
                (fam.MASTER, fam.MEMBER),
            )
        # Verify Fam story (2083 + 470/0x13) is active and awards points.
        pts_before = fstore.fam(7)["points"]
        self.assertEqual(fam.STORIES[0]["target"], 10)
        res = fstore.request(1, fam.CS_GENERIC, bytes((fam.SUB_STORY_REWARD,)) + struct.pack("<H", 1), lambda a: True)
        self.assertGreater(fstore.fam(7)["points"], pts_before)
        self.assertEqual(res[0][2][:2], bytes((fam.SUB_STORY_REWARD, 1)))

        # Verify Fam upgrade (470/4) to level 11 grants Leggins rojas to both members.
        up = fstore.request(1, fam.CS_GENERIC, bytes((fam.SUB_UPGRADE,)), lambda a: True)
        self.assertEqual(up[0][2], bytes((fam.SUB_UPGRADE, 1)))
        updated = fstore.fam(7)
        self.assertEqual(updated["level"], 11)
        fam_notices = self.rewards.grant_fam(updated, fstore.accounts(7), lambda a: "Form_00_Male" if a == 1 else "Form_01_Female")
        self.assertEqual(len(fam_notices), 2)
        self.assertEqual([(m["item_kind"], m["item_sn"], m["item_duration"]) for m in self.mail.inbox(1)], [(9, 658, 4)])
        self.assertEqual([(m["item_kind"], m["item_sn"], m["item_duration"]) for m in self.mail.inbox(2)], [(9, 661, 4)])
        self.assertEqual(self.rewards.grant_fam(updated, fstore.accounts(7), lambda a: "Form_00_Male"), [])


class ServerCoupleWeddingIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.songs_path = Path(self.tmp.name) / "songs.json"
        self.songs_path.write_text("[]", encoding="utf-8")
        registry = Path(__file__).resolve().parents[1] / "servidor" / "packet_contracts.json"
        self.server = LabServer(registry, database=":memory:")
        self.server.event = lambda *a, **kw: None
        self.server.characters.create(struct.pack("<20s5I", b"Esposo", 1, 1, 1, 1, 1), 1)
        self.server.characters.create(struct.pack("<20s5I", b"Esposa", 2, 2, 2, 2, 2), 2)
        now = int(self.server.couples.clock())
        with self.server.characters.connection:
            self.server.characters.connection.execute(
                "INSERT INTO couples (a, b, created, married, wedding_date, wedding_exp) VALUES (?, ?, ?, 1, ?, 5000)",
                (1, 2, now - 86400, now - 86400),
            )

    async def asyncTearDown(self):
        self.server.characters.connection.close()
        self.tmp.cleanup()

    async def test_couple_modify_persists_married_ring_and_couple_results_adds_wedding_exp(self):
        sent = []
        async def send(ident, payload):
            sent.append((ident, payload))
        # Level 3 wedding_exp=5000 unlocks ring 2. Send 272/6 (SEL_MODIFY) selecting ring 2 in byte 37.
        body = bytearray(couple.MODIFY_SIZE)
        body[0] = couple.SEL_MODIFY
        for i, sn in enumerate(couple.DEFAULT_DECO):
            struct.pack_into("<I", body, 1 + 8 * i, sn)
        struct.pack_into("<IB", body, 33, 1, 2)
        ok = await self.server.couple_packet(1, couple.CS_SEND_NEWCOUPLE, bytes(body), send, lambda *a, **kw: None)
        self.assertTrue(ok)
        self.assertEqual(self.server.wedding.state(1)["wedding_ring"], 2)

        # Request 272/5 (SEL_INFO) for Esposo and inspect 273/5 bytes 34, 35..38, 40.
        sent.clear()
        await self.server.couple_packet(1, couple.CS_SEND_NEWCOUPLE, bytes((couple.SEL_INFO,)) + b"Esposo".ljust(20, b"\0"), send, lambda *a, **kw: None)
        info_payload = next(p for ident, p in sent if ident == couple.SC_SEND_NEWCOUPLE and p[0] == couple.SEL_INFO)
        self.assertEqual(info_payload[34], 3)
        self.assertEqual(struct.unpack_from("<I", info_payload, 35)[0], 5000)
        self.assertEqual(info_payload[40], 2)

        # Playing a song together in couple_results adds wedding_exp & sends rewards.
        seat1 = rooms.Seat(1, 0, send, b"Esposo", [1, 1, 1, 1, 1], 1, 1)
        with mock.patch("servidor.juego.bots.validate_settings", return_value={"count": 0, "profiles": []}):
            session = room_runtime.RoomSession(None, songs_path=self.songs_path)
        room = rooms.Room(1, session, seat1)
        room.seats[1] = rooms.Seat(2, 1, send, b"Esposa", [2, 2, 2, 2, 2], 1, 1)
        room.session.humans = {0: {"account": 1}, 1: {"account": 2}}
        room.session.ranks = {0: 1, 1: 2}
        room.session.couple_gain = {1: 3700}
        await self.server.couple_results(room)
        # 5000 + 3700 = 8700 (level 4 in wedding_level), 3700 >= 3675 (level 3 in couple_level).
        state = self.server.wedding.state(1)
        self.assertEqual(state["wedding_exp"], 8700)
        self.assertEqual(wedding.wedding_level(state["wedding_exp"]), 4)
        # Level 2,3,4 wedding rewards + Level 2,3 couple rewards + Day 1 milestone should be in mailbox.
        inbox = self.server.mail.inbox(1)
        titles = {m["title"] for m in inbox}
        self.assertIn(b"Nivel de esposos 4", titles)
        self.assertIn(b"Nivel de pareja 3", titles)
        self.assertIn(b"Aniversario pareja 1d", titles)

    async def test_super_love_power_gives_two_to_three_thousand_and_stacks_with_buffs(self):
        with mock.patch("servidor.juego.bots.validate_settings", return_value={"count": 0, "profiles": []}):
            session = room_runtime.RoomSession(None, songs_path=self.songs_path)
        session.bonuses = self.server.bonuses
        self.server.bonuses.worn = lambda acc: (3694,) if acc == 1 else ()  # Amor +30%
        session.humans = {i: {"account": i + 1} for i in range(6)}  # 6-player room
        session.ranks = {i: i + 1 for i in range(6)}
        session.base_exp = {0: 100, 1: 100}
        session.power_sn = 351
        session.song_power(bytearray(24))
        session.team_bonuses((0, 0))
        # Power alone in 6-player room (~2500) + buffs stack cleanly above 300% cap.
        self.assertGreaterEqual(session.couple_power[0], 2000)
        self.assertLessEqual(session.couple_power[0], 3000)
        self.assertGreater(session.couple_gain[1], session.couple_power[0])


if __name__ == "__main__":
    unittest.main()
