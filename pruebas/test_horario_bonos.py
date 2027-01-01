"""Horario semanal de bonos (servidor/juego/bonus_schedule.py, documentacion/BONOS.md)."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import copy
import json
import sqlite3
import struct
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from pruebas import test_bonos
from pruebas import test_private_server as base
from pruebas.test_panel_gestion import QUIEN, PanelTestCase, cabeceras
from servidor import main
from servidor.juego import bonus_schedule, shout

SCORE = test_bonos.SCORE   # 72 de Exp y 360 de Beat para el primer puesto
MONDAY = datetime(2026, 12, 7, tzinfo=timezone(timedelta(hours=-5)))


def at(day, hour, minute=0):
    """Hora Unix del dia (0 = lunes) a esa hora de Peru."""
    return (MONDAY + timedelta(days=day, hours=hour, minutes=minute)).timestamp()


def shout_text(payload):
    """Texto de un 561 de difusion (el rotulo grande del altavoz)."""
    prefix = shout.encode_broadcast(b"Aviso", shout.SCOPE_SERVER, 0, 0, b"")
    assert payload[:len(prefix) - 1] == prefix[:-1]
    return payload[len(prefix):].decode("cp1252")


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.now = at(0, 3)
        self.schedule = bonus_schedule.BonusSchedule(self.connection, clock=lambda: self.now)

    def kind(self, *moment):
        bonus = self.schedule.current(at(*moment))
        return bonus and (bonus["tipo"], bonus["exp"], bonus["beat"])

    def test_approved_week_hour_by_hour(self):
        golden, weekend = ("golden", 0, 0), ("finde", 50, 25)
        exp, beat = ("exp", 50, 0), ("beat", 0, 25)
        night = {21: golden, 22: golden}
        saturday = dict.fromkeys((11, 12, *range(16, 24)), weekend)
        week = [{12: exp, 13: exp, **night}, {12: beat, 13: beat, **night}, {12: exp, 13: exp, **night},
                {12: beat, 13: beat, **night}, dict.fromkeys(range(19, 24), weekend), saturday, saturday]
        for day, hours in enumerate(week):
            self.assertEqual([self.kind(day, hour, 30) for hour in range(24)], [hours.get(hour) for hour in range(24)])
        self.assertEqual(self.schedule.weekly_hours(), {"exp": 37, "beat": 37, "evento": 41})

    def test_edges_and_peru_time(self):
        self.assertEqual([self.kind(0, 20, 59), self.kind(0, 21)], [None, ("golden", 0, 0)])
        self.assertEqual(bonus_schedule.fixed_prize(self.schedule.current(at(0, 21))), (1000, 1000, 100))
        self.assertEqual([bonus_schedule.fixed_prize(bonus) for bonus in (None, self.schedule.current(at(5, 17)))], [(0, 0, 0)] * 2)
        self.assertEqual([self.kind(0, 22, 59) is None, self.kind(0, 23)], [False, None])
        self.assertEqual([self.kind(6, 23, 59), self.kind(7, 0)], [("finde", 50, 25), None])
        utc = datetime(2026, 12, 8, 2, 30, tzinfo=timezone.utc).timestamp()   # martes en UTC, lunes 21:30 en Peru
        self.assertEqual(self.schedule.current(utc)["tipo"], "golden")

    def test_announces_once_at_start_change_and_end(self):
        self.assertIsNone(self.schedule.change(at(0, 11, 59)))
        self.assertEqual(self.schedule.change(at(0, 12)), "¡Bono de EXP activo! EXP +50 % hasta las 14:00 (hora de Perú).")
        self.assertIsNone(self.schedule.change(at(0, 13)))
        self.assertEqual(self.schedule.change(at(0, 14)), "Terminó el bono de EXP. La EXP y el Beat vuelven a lo normal.")
        text = self.schedule.change(at(0, 21, 0))
        self.assertEqual(text, "¡Golden Time activo! +1000 EXP, +1000 Beat y +100 estrellas por canción hasta las 23:00 (hora de Perú).")
        self.assertEqual(self.schedule.until(at(4, 20)), "00:00")
        # Todos los avisos caben en el rotulo (120 bytes).
        for day in range(7):
            for hour in range(24):
                self.assertLessEqual(len((self.schedule.active_text(at(day, hour)) or "").encode("cp1252")), 120)
        # Tambien con todo al maximo: entonces se va la zona horaria, no el final de la frase.
        self.schedule.save({"tipos": {**self.schedule.plan["tipos"], "golden": {**bonus_schedule.MAX_PERCENT, **bonus_schedule.FIXED}}}, "x")
        text = self.schedule.active_text(at(0, 21))
        self.assertTrue(text.endswith(" y +1000 estrellas por canción hasta las 23:00."), text)
        self.assertLessEqual(len(text.encode("cp1252")), 120)

    def test_schedule_saved_before_fixed_prizes(self):
        # Un horario guardado antes: sus dias quedan y las cantidades fijas ocupan el lugar de los porcentajes de Golden.
        old = copy.deepcopy(bonus_schedule.FACTORY)
        old["tipos"]["golden"], old["tipos"]["beat"] = {"exp": 300, "beat": 150}, {"exp": 0, "beat": 30}
        old["dias"]["jueves"] = [[0, 24, "golden"]]
        with self.connection:
            self.connection.execute("INSERT INTO bonus_schedule VALUES (1, ?, 'coordinador:ana', 5)", (json.dumps(old),))
        self.schedule.load()
        self.assertEqual((self.schedule.factory, self.schedule.author, self.schedule.saved_at), (False, "coordinador:ana", 5))
        self.assertEqual(self.schedule.plan["dias"]["jueves"], [[0, 24, "golden"]])
        self.assertEqual(self.schedule.plan["tipos"]["beat"], {"exp": 0, "beat": 30})
        self.assertEqual(self.schedule.plan["tipos"]["golden"], bonus_schedule.FACTORY["tipos"]["golden"])
        # Un panel que no conoce los campos nuevos no los borra; uno que si, los cambia y se pueden poner en 0.
        kinds = {kind: {"exp": v["exp"], "beat": v["beat"]} for kind, v in self.schedule.plan["tipos"].items()}
        self.schedule.save({"tipos": kinds}, "x")
        self.assertEqual(bonus_schedule.fixed_prize(self.schedule.current(at(3, 5))), (1000, 1000, 100))
        kinds["golden"].update(exp_fijo=0, beat_fijo=500, estrellas=0)
        self.schedule.save({"tipos": kinds}, "x")
        again = bonus_schedule.BonusSchedule(self.connection)
        self.assertEqual(bonus_schedule.fixed_prize(again.current(at(3, 5))), (0, 500, 0))
        self.assertIn("activo! +500 Beat por canción hasta", again.active_text(at(3, 5)))

    def test_saved_schedule_survives_and_factory_comes_back(self):
        plan = copy.deepcopy(self.schedule.plan)
        plan["dias"]["lunes"] = [["22:30", 24, "exp"], [3, "4:00".zfill(5), "golden"]]
        plan["tipos"]["golden"] = {"exp": 100, "beat": 0}
        self.schedule.save(plan, "coordinador:ana")
        again = bonus_schedule.BonusSchedule(self.connection, clock=lambda: self.now)
        self.assertEqual((again.factory, again.author, again.saved_at), (False, "coordinador:ana", int(self.now)))
        self.assertEqual(again.plan["dias"]["lunes"], [[3, "04:00", "golden"], ["22:30", 24, "exp"]])
        self.assertEqual(again.current()["exp"], 100)
        self.assertIsNone(again.change())                      # reiniciar a mitad de un bono no lo anuncia otra vez
        again.save({"activo": False}, "coordinador:ana")       # solo apagar: lo demas queda igual
        self.assertEqual((again.current(), again.plan["dias"]["lunes"][0][2]), (None, "golden"))
        again.restore()
        self.assertEqual((again.factory, again.plan), (True, bonus_schedule.FACTORY))
        # Una fila ilegible no tumba el servidor.
        with self.connection:
            self.connection.execute("INSERT INTO bonus_schedule VALUES (1, '[]', 'x', 0)")
        self.assertTrue(bonus_schedule.BonusSchedule(self.connection).factory)

    def test_bad_schedules_are_refused(self):
        def day(*slots):
            return {"dias": {"lunes": [list(slot) for slot in slots]}}
        kinds = copy.deepcopy(bonus_schedule.FACTORY["tipos"])
        bad = [{"activo": 1}, {"dias": []}, {"dias": {"miércoles": []}}, {"dias": {"lunes": None}}, {"tipos": {}},
               day((12, 12, "exp")), day((22, 25, "exp")), day((-1, 2, "exp")), day((1, 2, "coin")), day((1, 2, ["exp"])),
               day((1, 2)), day((1, 3, "exp"), (2, 4, "beat")), day(("12:60", 14, "exp")), day((1.5, 2, "exp")),
               {"tipos": {**kinds, "exp": {"exp": 301, "beat": 0}}}, {"tipos": {**kinds, "beat": {"exp": 0, "beat": -1}}},
               {"tipos": {**kinds, "exp": {"exp": "50", "beat": 0}}},
               *({"tipos": {**kinds, "golden": {**kinds["golden"], field: value}}}
                 for field in bonus_schedule.FIXED for value in (-1, 10000, "5", True, None))]
        for changes in bad:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.schedule.save(changes, "x")
        self.assertTrue(self.schedule.factory)


class ScheduleRoomTests(test_bonos.BonusRoomTests):
    def clock(self, *moment):
        self.server.schedule.clock = lambda: at(*moment)

    async def test_golden_time_prize_and_panel(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        stars = {account: self.server.characters.profile(account)["points"] for account in (self.alice, self.bob)}
        self.clock(0, 22, 59)
        await self.clients_start(alice, bob)
        self.clock(0, 23, 1)                                   # cuenta la hora en que empezo la cancion
        header, records = await self.finish((alice, bob), {0: SCORE, 1: 0})
        self.assertEqual(struct.unpack_from("<HH", header, 1), (0, 0))
        self.assertEqual(struct.unpack_from("<HHH", header, 6), (1000, 1000, 100))
        self.assertEqual([self.prize(r) for r in records], [(1072, 1360), (0, 0)])
        self.assertEqual([struct.unpack_from("<I", r, 21)[0] for r in records], [1 << 9, 0])
        self.assertEqual(struct.unpack_from("<III", records[0], 25), (0, 0, 0))
        _, records = await self.play((alice, bob), {0: SCORE, 1: 0})   # la siguiente ya empezo fuera de hora
        self.assertEqual((self.prize(records[0]), records[0][21:25]), ((72, 360), bytes(4)))
        # Estrellas: solo quien gano premio (el cliente las suma con el bit 9 de su registro) y solo la primera cancion.
        self.assertEqual([self.server.characters.profile(a)["points"] - before for a, before in stars.items()], [100, 0])
        alice.close()
        bob.close()

    async def clients_start(self, *clients):
        await clients[0].send(42, b"")
        for client in clients:
            await base.drain(client)

    async def finish(self, clients, scores):
        self.server.rooms.rooms[1].session.scores.update(scores)
        for client in clients:
            await client.send(80, b"")
        bodies = [dict(await base.drain_until(client, lambda p: any(i == 81 for i, _ in p)))[81] for client in clients]
        body = bodies[0]
        return body[:27], [body[27 + 78 * i:27 + 78 * (i + 1)] for i in range(body[26])]

    async def test_golden_time_is_not_multiplied(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.clock(0, 21)
        self.give(self.alice, 246)
        self.give(self.alice, 9, 5)
        await alice.send(1504, struct.pack("<I", 246))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        _, records = await self.play((alice, bob), {0: SCORE, 1: 0})
        # Exp: 72 x (1 + 1) x 2 + 1000; Beat: 360 x (1 + 1) + 1000. Lo fijo no se cuenta como del superpoder.
        self.assertEqual((self.prize(records[0]), struct.unpack_from("<III", records[0], 25)), ((1288, 1720), (360, 144, 0)))
        alice.close()
        bob.close()

    async def test_weekend_adds_to_superpower_then_cap_then_doubler(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.clock(5, 17)
        self.give(self.alice, 246)
        self.give(self.alice, 9, 5)
        await alice.send(1504, struct.pack("<I", 246))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        header, records = await self.play((alice, bob), {0: SCORE, 1: 0})
        self.assertEqual((struct.unpack_from("<HH", header, 1), bytes(header[6:12])), ((50, 25), bytes(6)))
        # Exp: 72 x (1 + 0.5 + 1) x 2 = 360; Beat: 360 x (1 + 0.25 + 1) = 810. Del superpoder: 144 y 360.
        self.assertEqual((self.prize(records[0]), struct.unpack_from("<III", records[0], 25)), ((360, 810), (360, 144, 0)))
        self.assertEqual(struct.unpack_from("<I", records[0], 21)[0], 1 << 3)
        alice.close()
        bob.close()

    async def test_everyone_is_told_and_newcomers_once(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.clock(0, 21)
        await self.server.announce_bonus()
        golden = "¡Golden Time activo! +1000 EXP, +1000 Beat y +100 estrellas por canción hasta las 23:00 (hora de Perú)."
        for client in (alice, bob):
            self.assertEqual([(i, shout_text(body)) for i, body in await self.until(client, shout.SC_MEGAPHONE)], [(shout.SC_MEGAPHONE, golden)])
        await self.server.announce_bonus()
        self.assertEqual(await base.drain(alice), [])
        with mock.patch.object(main, "SCHEDULE_WELCOME_S", 0):
            await alice.send(main.CS_SEND_GOLDENTIME, b"\x01")    # ya lo vio
            self.assertEqual([i for i, _ in await self.until(alice, main.SC_SEND_GOLDENTIME)], [main.SC_SEND_GOLDENTIME])
            # Un dia despues empieza otro Golden Time con Alicia fuera: al entrar le toca el aviso otra vez.
            self.clock(0, 23)
            await self.server.announce_bonus()
            with mock.patch.object(self.server.lobby, "members", {}):
                self.clock(1, 21)
                await self.server.announce_bonus()
            await base.drain(alice)
            await alice.send(main.CS_SEND_GOLDENTIME, b"\x01")
            self.assertEqual([i for i, _ in await self.until(alice, shout.SC_MEGAPHONE)], [main.SC_SEND_GOLDENTIME, shout.SC_MEGAPHONE])
        alice.close()
        bob.close()


for _name in dir(test_bonos.BonusRoomTests):
    if _name.startswith("test_"):
        setattr(ScheduleRoomTests, _name, None)


class SchedulePanelTests(PanelTestCase):
    async def test_read_change_turn_off_and_restore(self):
        status, state = await self.http("GET", "horario", headers=cabeceras())
        self.assertEqual((status, state["activo"], state["de_fabrica"], state["ahora"], state["hora"]), (200, True, True, None, "lunes 03:00"))
        self.assertEqual(state["horas"], {"exp": 37, "beat": 37, "evento": 41})
        self.assertEqual(state["dias"]["viernes"], [[19, 24, "finde"]])
        tipos = {kind: {"exp": v["exp"], "beat": v["beat"]} for kind, v in state["tipos"].items()}
        tipos["golden"]["exp"] = 100
        status, state = await self.http("POST", "horario", {"tipos": tipos, "dias": {**state["dias"], "lunes": [[2, 5, "golden"]]}}, cabeceras(post=True))
        self.assertEqual((status, state["ok"], state["de_fabrica"], state["por"]), (200, True, False, QUIEN))
        self.assertEqual((state["ahora"]["tipo"], state["ahora"]["exp"], state["ahora"]["hasta"]), ("golden", 100, "05:00"))
        self.assertEqual(self.server.bonuses.event()["exp"], 100)            # se aplica al momento
        self.assertEqual([state["ahora"][field] for field in ("exp_fijo", "beat_fijo", "estrellas")], [1000, 1000, 100])
        self.assertEqual(state["maximos"], {"exp": 300, "beat": 150, "exp_fijo": 9999, "beat_fijo": 9999, "estrellas": 1000})
        status, state = await self.http("POST", "horario", {"activo": False}, cabeceras(post=True))
        self.assertEqual((status, state["activo"], state["ahora"], state["dias"]["lunes"]), (200, False, None, [[2, 5, "golden"]]))
        status, state = await self.http("POST", "horario", {"restablecer": True}, cabeceras(post=True))
        self.assertEqual((status, state["de_fabrica"], state["activo"], state["por"]), (200, True, True, None))
        rows = self.server.gestion.auditoria.ultimas()
        self.assertEqual([(row["quien"], row["accion"]) for row in rows[:3]], [(QUIEN, "horario")] * 3)

    async def test_bad_requests_change_nothing(self):
        for body in ({}, {"dias": {"lunes": [[5, 2, "exp"]]}}, {"activo": "no"}, {"restablecer": "si"}):
            status, reply = await self.http("POST", "horario", body, cabeceras(post=True))
            self.assertEqual((status, list(reply)), (400, ["error"]))
        self.assertEqual((await self.http("POST", "horario", {"activo": False}, cabeceras()))[0], 403)
        self.assertEqual((await self.http("GET", "horario"))[0], 404)
        self.assertTrue(self.server.schedule.factory)


if __name__ == "__main__":
    unittest.main()
