"""Tiempo conectado: la barra de tiempo del lobby (servidor/juego/tiempo_conectado.py, 774/775 y 2018/2019)."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import sqlite3
import struct
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.comun import server_config
from servidor.juego import mail, tiempo_conectado as tc

PERU = timezone(timedelta(hours=-5))
MONDAY_NOON = datetime(2026, 12, 7, 12, tzinfo=PERU).timestamp()


def ask(sub, event_id=tc.EVENT_ID, event_sn=tc.EVENT_SN):
    """2018 como lo manda el cliente: eco del 775 y el boton pulsado."""
    return struct.pack("<IBB", event_id, event_sn, sub)


def shown(level, seconds):
    return (tc.SC_REQ_USER_TIMEGAGE, struct.pack("<BBBI", tc.OPEN, tc.OK, level, seconds))


class Clock:
    def __init__(self, now=MONDAY_NOON):
        self.now = now

    def __call__(self):
        return self.now


class FakeMail:
    def __init__(self):
        self.sent, self.fail = [], False

    def system_mail(self, owner, title, text, kind, sn, duration=4):
        if self.fail:
            raise sqlite3.OperationalError("disco lleno")
        self.sent.append((owner, title, text, kind, sn, duration))
        return mail.SC_MSN_MAIL, b"aviso"


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.clock, self.mail = Clock(), FakeMail()
        self.store = tc.ConnectedTime(self.connection, mail=self.mail, clock=self.clock)

    def wait(self, seconds):
        self.clock.now += seconds

    def ask(self, sub, account=1, **echo):
        return self.store.request(account, ask(sub, **echo))[0]

    def fill(self, account=1):
        """Conectado lo justo para llenar el nivel."""
        self.store.start(account, "llenar")
        self.wait(1200)
        self.store.stop(account, "llenar")

    def test_counts_connected_time_and_tops_at_a_level(self):
        self.store.start(1, "a")
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 0)])
        self.wait(300.6)
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 300)])
        self.wait(0.6)   # los decimales de antes no se pierden
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 301)])
        self.wait(5000)
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 1200)])

    def test_two_connections_do_not_count_twice_and_nothing_is_lost(self):
        self.store.start(1, "canal1")
        self.wait(100)
        self.store.start(1, "canal2")   # otro canal o reconectar mientras la vieja se cierra
        self.wait(100)
        self.store.stop(1, "canal1")
        self.wait(100)
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 300)])
        self.store.stop(1, "canal2")
        self.store.stop(1, "canal2")    # cerrar dos veces no cambia nada
        self.assertEqual(self.store.row(1), (self.store.day(self.clock.now), 1, 300, 0))
        self.wait(5000)                 # desconectado: no cuenta
        self.store.start(1, "otra")
        self.wait(50)
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 350)])

    def test_step_up_and_its_errors(self):
        self.store.start(1, "a")
        self.wait(1199)
        self.assertEqual(self.ask(tc.TRY), [(2019, bytes((tc.TRY, tc.NEED_TIME)))])
        self.wait(1)
        self.assertEqual(self.ask(tc.TRY), [(2019, bytes((tc.TRY, tc.OK, 2)))])
        self.assertEqual(self.ask(tc.OPEN), [shown(2, 0)])
        for level in (3, 4, 5):
            self.wait(1200)
            self.assertEqual(self.ask(tc.TRY), [(2019, bytes((tc.TRY, tc.OK, level)))])
        self.wait(1200)
        self.assertEqual(self.ask(tc.TRY), [(2019, bytes((tc.TRY, tc.MAX_LEVEL)))])
        self.assertEqual(self.ask(tc.OPEN), [shown(5, 1200)])
        self.assertEqual(self.mail.sent, [])

    def test_claim_mails_beat_by_level_and_goes_back_to_level_one(self):
        self.store.start(1, "a")
        self.assertEqual(self.ask(tc.PRESENT), [(2019, bytes((tc.PRESENT, tc.NEED_TIME)))])
        for _ in range(2):
            self.wait(1200)
            self.ask(tc.TRY)
        self.wait(1200)
        self.assertEqual(self.ask(tc.PRESENT), [(2019, bytes((tc.PRESENT, tc.OK, 3))), (mail.SC_MSN_MAIL, b"aviso")])
        self.assertEqual(self.mail.sent, [(1, tc.MAIL_TITLE, tc.mail_text(3, 300), mail.BEAT, 300, 0)])
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 0)])
        self.assertEqual(self.store.row(1)[1:], (1, 0, 1))
        # Cobrar dos veces seguidas (el cliente bloquea el boton, pero por si acaso): falta tiempo.
        self.assertEqual(self.ask(tc.PRESENT), [(2019, bytes((tc.PRESENT, tc.NEED_TIME)))])
        self.assertEqual(len(self.mail.sent), 1)

    def test_five_gifts_a_day_and_a_new_day(self):
        for gift in range(5):
            self.fill()
            self.assertEqual(self.ask(tc.PRESENT)[0], (2019, bytes((tc.PRESENT, tc.OK, 1))))
        self.assertEqual([sent[4] for sent in self.mail.sent], [100] * 5)
        self.assertEqual(self.ask(tc.OPEN), [(2019, bytes((tc.OPEN, tc.DAY_DONE)))])
        self.fill()
        self.assertEqual(self.ask(tc.PRESENT), [(2019, bytes((tc.PRESENT, tc.DAY_DONE)))])
        self.assertEqual(self.ask(tc.TRY), [(2019, bytes((tc.TRY, tc.DAY_DONE)))])
        self.assertEqual(len(self.mail.sent), 5)
        # Al dia siguiente (hora de Peru, la del horario de bonos) todo vuelve a empezar.
        self.clock.now = datetime(2026, 12, 8, 0, 0, 1, tzinfo=PERU).timestamp()
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 0)])
        self.assertEqual(self.store.row(1)[1:], (1, 0, 0))

    def test_time_before_midnight_stays_in_the_old_day(self):
        self.clock.now = datetime(2026, 12, 7, 23, 50, tzinfo=PERU).timestamp()
        self.store.start(1, "a")
        self.wait(1200)   # 00:10 del martes
        self.assertEqual(self.ask(tc.OPEN), [shown(1, 600)])
        self.assertEqual(self.store.row(1)[0], "2026-12-08")

    def test_other_event_bad_shape_and_unknown_sub_are_answered(self):
        self.assertEqual(self.ask(tc.OPEN, event_id=0, event_sn=0), [(2019, bytes((tc.OPEN, tc.NOT_EVENT_TIME)))])
        self.assertEqual(self.ask(tc.OPEN, event_sn=2), [(2019, bytes((tc.OPEN, tc.NOT_EVENT_TIME)))])
        self.assertEqual(self.ask(7), [(2019, bytes((7, tc.ERROR)))])
        self.assertEqual(self.store.request(1, b"")[0], [(2019, bytes((tc.OPEN, tc.ERROR)))])
        self.assertEqual(self.store.request(1, ask(tc.PRESENT) + b"x")[0], [(2019, bytes((tc.PRESENT, tc.ERROR)))])

    def test_switched_off(self):
        self.store.enabled = False
        self.assertIsNone(self.store.offer())
        for sub in (tc.OPEN, tc.PRESENT, tc.TRY):
            self.assertEqual(self.ask(sub), [(2019, bytes((sub, tc.NOT_EVENT_TIME)))])
        self.store.enabled = True
        self.assertEqual(self.store.offer(), (775, b"\x01\x01\x00\x00\x00\x01"))

    def test_claim_is_all_or_nothing(self):
        self.fill()
        self.mail.fail = True
        self.assertEqual(self.ask(tc.PRESENT), [(2019, bytes((tc.PRESENT, tc.ERROR)))])
        self.assertEqual(self.store.row(1)[1:], (1, 1200, 0))
        self.mail.fail = False
        self.assertEqual(self.ask(tc.PRESENT)[0], (2019, bytes((tc.PRESENT, tc.OK, 1))))

    def test_settings_change_the_numbers(self):
        store = tc.ConnectedTime(self.connection, mail=self.mail, clock=self.clock, level_seconds=60, beat_per_level=250,
                                 gifts_per_day=1)
        store.start(2, "a")
        self.wait(60)
        store.request(2, ask(tc.TRY))
        self.wait(60)
        self.assertEqual(store.request(2, ask(tc.PRESENT))[0][0], (2019, bytes((tc.PRESENT, tc.OK, 2))))
        self.assertEqual(self.mail.sent[-1][4], 500)
        self.assertEqual(store.request(2, ask(tc.OPEN))[0], [(2019, bytes((tc.OPEN, tc.DAY_DONE)))])

    def test_the_window_counts_in_the_clients_1200_seconds(self):
        # El cliente calcula los minutos que faltan con los 1200 s de su tabla y solo deja cobrar al llegar a 0: con
        # otra duracion, los segundos van a esa escala.
        for level_seconds, waited, shown in ((600, 300, 600), (600, 600, 1200), (3600, 1800, 600), (3600, 3600, 1200)):
            store = tc.ConnectedTime(sqlite3.connect(":memory:"), mail=self.mail, clock=self.clock,
                                     level_seconds=level_seconds)
            store.start(3, "a")
            self.wait(waited)
            [(_, body)], _ = store.request(3, ask(tc.OPEN))
            self.assertEqual(struct.unpack("<BBBI", body), (tc.OPEN, tc.OK, 1, shown), level_seconds)
            store.stop(3, "a")


class ConfigTests(unittest.TestCase):
    def test_defaults_environment_and_limits(self):
        config = server_config.validate({})
        self.assertEqual([config[k] for k in ("connected_time", "connected_time_level_s", "connected_time_beat", "connected_time_gifts")],
                         [1, 1200, 100, 5])
        store = tc.ConnectedTime.from_config(sqlite3.connect(":memory:"), {"mode": "local"})
        self.assertEqual((store.enabled, store.level_seconds, store.beat_per_level, store.gifts_per_day), (True, 1200, 100, 5))
        config = server_config.validate(server_config.env_overrides({
            "LR_TIEMPO_CONECTADO": "0", "LR_TIEMPO_NIVEL_S": "600", "LR_TIEMPO_BEAT": "50", "LR_TIEMPO_REGALOS": "3"}))
        store = tc.ConnectedTime.from_config(sqlite3.connect(":memory:"), config)
        self.assertEqual((store.enabled, store.level_seconds, store.beat_per_level, store.gifts_per_day), (False, 600, 50, 3))
        for raw in ({"connected_time": 2}, {"connected_time_level_s": 0}, {"connected_time_beat": -1},
                    {"connected_time_gifts": 0}, {"connected_time_level_s": "1200"}):
            with self.assertRaises(ValueError):
                server_config.validate(raw)


class ServerTests(base.ServerTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.clock = Clock()
        self.server.timegauge.clock = self.clock
        self.server.timegauge.lobby_delay_s = 0.05

    async def enter(self, username="alice", password="secret1", character="Alicia"):
        """Alicia en el game server (crea el personaje la primera vez)."""
        client, _ = await self.login_as(username, password)
        client.close()
        game = base.FakeClient(self.server)
        await game.connect(self.ports[1])
        await game.send(5, username.encode() + b"\0")
        self.assertEqual(await game.receive(), (6, b"\x01\x00\x00"))
        if self.server.characters.get(self.alice) is None:
            await game.send(11, character.encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5))
            self.assertEqual((await game.receive())[0], 12)
        return game

    async def load(self, game, ask_gauge=True):
        """Final de la carga como en el juego: 774 (si lo pide), 122 y el ultimo, 2020 -> 2021."""
        if ask_gauge:
            await game.send(tc.CS_SEND_TIMEGAGE, b"\x01")
        await game.send(122, b"")
        await game.send(2020, b"")
        self.assertEqual(await game.receive(), (2021, b"\x00"))

    async def test_offer_goes_once_and_only_with_the_lobby(self):
        game = await self.enter()
        await self.load(game)
        self.assertEqual(await base.drain(game), [(775, tc.OFFER)])
        await game.send(2020, b"")   # otra vez el ultimo paquete de la carga: no se repite
        self.assertEqual(await base.drain(game), [(2021, b"\x00")])
        game.close()
        # Otra conexion sin 774 (cambio de canal): el cliente ya tiene el boton, no se manda.
        game = await self.enter()
        await self.load(game, ask_gauge=False)
        self.assertEqual(await base.drain(game), [])
        game.close()

    async def test_offer_waits_for_the_lobby_after_a_room(self):
        songs = Path(self.directory.name) / "songs.json"
        songs.write_text(json.dumps([{"ID": 100, "BPM": 120, "Second": 90, "StartDelayTime": 0}]), encoding="utf-8")
        self.server.songs_path, self.server.music_catalog = songs, base.FakeCatalog()
        bots = mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []})
        bots.start()
        self.addCleanup(bots.stop)
        game = await self.enter()
        await game.send(tc.CS_SEND_TIMEGAGE, b"\x01")
        await game.send(122, b"")
        await game.send(2020, b"")
        await game.send(25, base.create_room_body())   # entra en una sala antes de la espera
        packets = await base.drain(game)
        self.assertNotIn(775, [identifier for identifier, _ in packets])
        await game.send(30, b"")
        packets = await base.drain(game)
        self.assertEqual([p for p in packets if p[0] in (31, 775)], [(31, b"\x01"), (775, tc.OFFER)])
        game.close()

    async def test_no_offer_after_leaving_the_lobby_or_switched_off(self):
        game = await self.enter()
        await self.load(game)
        await game.send(183, b"")   # tienda: otra pantalla
        self.assertEqual(await base.drain(game), [])
        game.close()
        self.server.timegauge.enabled = False
        game = await self.enter()
        await self.load(game)
        self.assertEqual(await base.drain(game), [])
        await game.send(2018, ask(tc.OPEN))
        self.assertEqual(await game.receive(), (2019, bytes((tc.OPEN, tc.NOT_EVENT_TIME))))
        game.close()

    async def test_count_claim_by_mail_and_keep_time_when_disconnected(self):
        game = await self.enter()
        account = self.alice
        await game.send(122, b"")
        await base.drain(game, 0.1)
        self.clock.now += 1200
        await game.send(2018, ask(tc.TRY))
        self.assertEqual(await game.receive(), (2019, bytes((tc.TRY, tc.OK, 2))))
        self.clock.now += 1200
        await game.send(2018, ask(tc.PRESENT))
        self.assertEqual(await game.receive(), (2019, bytes((tc.PRESENT, tc.OK, 2))))
        identifier, notice = await game.receive()
        self.assertEqual((identifier, struct.unpack_from("<II", notice, len(notice) - 8)), (mail.SC_MSN_MAIL, (mail.BEAT, 200)))
        row = self.server.characters.connection.execute(
            "SELECT type, item_kind, item_sn, item_state FROM mail WHERE owner = ?", (account,)).fetchall()
        self.assertEqual(row, [(mail.GIFT, mail.BEAT, 200, mail.PENDING)])
        await game.send(2018, ask(tc.OPEN))
        self.assertEqual(await game.receive(), shown(1, 0))
        # Un 2018 raro se contesta y no corta la conexion.
        await game.send(2018, b"\x01\x00")
        self.assertEqual(await game.receive(), (2019, bytes((tc.OPEN, tc.ERROR))))
        self.clock.now += 500
        game.close()
        self.assertTrue(await base.wait_for_condition(lambda: account not in self.server.timegauge.holders))
        self.assertEqual(self.server.timegauge.row(account)[1:], (1, 500, 1))
        self.clock.now += 3000   # desconectado
        game = await self.enter()
        await game.send(122, b"")
        await base.drain(game, 0.1)
        self.clock.now += 100
        await game.send(2018, ask(tc.OPEN))
        self.assertEqual(await game.receive(), shown(1, 600))
        game.close()

    async def test_diary_connection_gauge_answers_level_one(self):
        game = await self.enter()
        await game.send(1502, b"\x03\x0a\x00\x00\x00")
        self.assertEqual(await game.receive(), (1503, b"\x03\x0a\x00\x00\x00\x00\x01"))
        game.close()


if __name__ == "__main__":
    unittest.main()
