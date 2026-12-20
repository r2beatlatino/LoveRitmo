"""Misiones diarias (servidor/juego/misiones_diarias.py, paquetes 294/295/297) con tablas de prueba: en la CI no hay
tablas del juego, así que las misiones, los premios y el catálogo de esta prueba son inventados."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import random
import sqlite3
import struct
import unittest
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from unittest import mock

from pruebas import test_private_server as base
from servidor.comun import server_config
from servidor.juego import misiones_diarias as md
from servidor.juego import rewards
from servidor.juego.rewards import level_for_experience

PERU = timezone(timedelta(hours=-5))
MONDAY_NOON = datetime(2026, 12, 7, 12, tzinfo=PERU).timestamp()
WEEK = 7 * 86400


def quest(pattern, targets, goal, prize):
    return {"patron": pattern, "objetivos": targets + [0] * (10 - len(targets)), "meta": goal, "premio": prize, "activa": True}


def same(items):
    return {"Male": items, "Female": items}


DATA = {
    "diarias": {
        "1": quest(md.MUSIC, [1, 1, 500], 3, 6),          # 3 canciones de cualquier BPM: 214 + 215
        "2": quest(md.COLLECT, [0], 200, 195),            # 200 WOW: cupón
        "3": quest(md.FIGURE, [1, 2, 2, 2], 1, 1),        # 4 cuerpos: 216 + 1000 EXP
        "4": quest(md.USER, [0, 7, 7], 1, 2),             # con alguien de nivel 7: 217
        "5": quest(md.MUSIC, [0, 100], 1, 7),             # la canción 100 (la tiene el servidor): 218 + 2000 EXP
        "6": quest(md.MUSIC, [1, 100, 130], 1, 6),        # BPM 100-130: 214 + 215
        "7": quest(md.COLLECT, [1], 1000, 3),             # 1000 Beats: 215 + 500 EXP
        "24": quest(md.EMOTION, [1, 74], 1, 5),           # emoción que se vende en Beat: 214 + 216
        "21": quest(md.EMOTION, [0, 42], 3, 5),           # emoción de Cash: su paquete se compra en Beat con sin Cash
        # fuera del sorteo
        "20": quest(md.FIGURE, [0, 4, 0, 4], 1, 5),       # 8 cuerpos
        "26": quest(md.EMOTION, [0, 623], 1, 5),          # emoción que no se vende (no esta en la tienda)
        "22": quest(md.COUPLE, [], 1, 6),                 # pareja
        "23": quest(md.MUSIC, [0, 999], 3, 6),            # canción que el servidor no tiene
        "25": quest(md.MUSIC, [1, 1, 500], 3, 99),        # premio que no está en la tabla
    },
    "premios": {
        "1": same([[8, 216, 1], [101, 1000, 1]]),
        "2": same([[8, 217, 1]]),
        "3": same([[8, 215, 1], [101, 500, 1]]),
        "5": same([[8, 214, 1], [8, 216, 1]]),
        "6": same([[8, 214, 1], [8, 215, 1]]),
        "7": same([[8, 218, 1], [101, 2000, 1]]),
        "195": same([[15, 2, 2]]),
    },
    "generales": {"74": "SoloEmotion", "42": "DualEmotion", "43": "DualEmotion", "150": "UserInfoSkin",
                  "151": "UserInfoSkin", "623": "CoupleDualEmotion", "7": "None"},
}
POOL = [1, 2, 3, 4, 5, 6, 7, 21, 24]


def item(kind, sn, **fields):
    entry = dict(kind=kind, sn=sn, name=f"{kind}:{sn}", gender="1", avatar_class="Common", part="", sell=True,
                 condition="Default", currency="GMoney", dates="A|B|C", prices=[100, 200, 300, 0], server_sn=sn,
                 max_quantity=0, single_quantity=1, minimum_level=0)
    entry.update(fields)
    return f"{kind}:{sn}", entry


CATALOG = dict((
    item(8, 74),                                                              # emoción en Beat: la única de 216
    item(8, 42, currency="Cash", condition="SoldOut", dates="NoneDateType"),  # emoción de Cash, agotada
    item(8, 43, currency="Cash", dates="NoneDateType", server_sn=42),         # su paquete «(5)»: no es premio
    item(8, 150, currency="Cash"),                                            # skin del perfil: la única de 217
    item(8, 151, condition="SoldOut"),                                        # agotada: no sale
    item(8, 623, currency="Cash", condition="SoldOut"),                       # emoción de pareja agotada: no es de la lista
    item(8, 7, currency="Cash", dates="NoneDateType"),                        # «Restaurar Nivel»: no es de la lista
    item(1, 500, part="Head", avatar_class="Form_00_Male", gender="Male"),    # prenda de chico con 7 días: la de 218
    item(1, 501, part="Head", avatar_class="Form_00_Female", gender="Female"),
    item(1, 502, part="Head", avatar_class="Form_00_Male", gender="Male", dates="D"),     # solo permanente
    item(1, 503, part="Head", avatar_class="Form_01_Male", gender="Male"),    # de un cuerpo que no tiene
    item(1, 504, part="Head", avatar_class="Form_00_Male", gender="Male", minimum_level=50),
    item(15, 2, currency="Cash", dates="ALL", condition="Default"),          # cupón del 30 %
    item(8, 336, currency="Cash", dates="ALL", condition="Time"),            # SP_Corazón x10, en lugar del cupón
))
MALE, FEMALE = (1, 2, 3, 4, 5), (11, 12, 13, 14, 15)
PARTS = ("Head", "Face", "Tunic", "Pants", "Shoes")
AVATAR = {**{str(sn): {"class": "Form_00_Male", "part": part, "gender": "Male"} for sn, part in zip(MALE, PARTS)},
          **{str(sn): {"class": "Form_00_Female", "part": part, "gender": "Female"} for sn, part in zip(FEMALE, PARTS)},
          "500": {"class": "Form_00_Male", "part": "Head", "gender": "Male"},
          "501": {"class": "Form_00_Female", "part": "Head", "gender": "Female"}}


@lru_cache(maxsize=1)
def fake_avatar_items():
    return AVATAR


class Clock:
    def __init__(self, now=MONDAY_NOON):
        self.now = now

    def __call__(self):
        return self.now


def progress(pattern, index, daily=1):
    return struct.pack("<BIBI", md.PROGRESS, pattern, daily, index)


def collect(index, amount, daily=1):
    return struct.pack("<BIBIII", md.PROGRESS, md.COLLECT, daily, index, 1, amount)


def answer(pattern, index, result, counter, daily=1):
    return md.SC_SEND_QUEST, struct.pack("<BIBBI4I", md.PROGRESS, pattern, daily, result, index, counter, 0, 0, 0)


def done(index):
    return md.SC_NOTIFY_QUEST, struct.pack("<BBI", md.COMPLETED, 1, index)


def ask(sub, index, daily=1):
    return struct.pack("<BBI", sub, daily, index)


def listed(body):
    """295 01 / 297 0E -> [(id, contador, hecha)]."""
    count = struct.unpack_from("<H", body, 1)[0]
    self_check = len(body) == 3 + 24 * count
    assert self_check, len(body)
    return [(index, counter, done_) for index, counter, _, _, _, _, done_, _ in
            (struct.unpack_from("<5IBBH", body, 3 + 24 * n) for n in range(count))]


def sylk(rows_):
    """Texto SYLK mínimo: una C por celda con Y/X, y un registro F que mueve la posición (como en las tablas reales)."""
    lines = ["ID;PWXL;N;E"]
    for y, row in enumerate(rows_, 1):
        for x, value in enumerate(row, 1):
            if x == 2:
                lines.append(f"F;P0;FG0G;Y{y};X{x}")
                lines.append(f'C;K"{value}"' if isinstance(value, str) else f"C;K{value}")
            else:
                lines.append(f'C;Y{y};X{x};K"{value}"' if isinstance(value, str) else f"C;Y{y};X{x};K{value}")
    return "\n".join(lines + ["E"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.clock = Clock()
        self.store = self.make()

    def make(self, **options):
        options = {"tables": DATA, "prices": lambda: CATALOG, "has_song": lambda song: song == 100, "clock": self.clock, **options}
        return md.DailyQuests(self.connection, **options)

    def ids(self, account=1, store=None):
        return [row[0] for row in (store or self.store).assigned(account)]

    def test_five_a_day_stable_per_character_and_day(self):
        today = self.ids()
        self.assertEqual(len(today), 5)
        self.assertTrue(set(today) <= set(POOL))
        self.assertEqual(self.ids(), today)
        # Otra conexión (reconectar, otro canal) o un servidor nuevo con la misma base: las mismas.
        self.assertEqual(self.ids(store=self.make()), today)
        # Aunque no estuviera guardado, el sorteo es el mismo para ese personaje y ese día.
        self.connection.execute("DELETE FROM misiones_diarias")
        self.assertEqual(self.ids(), today)
        self.assertEqual(self.store.draw(1, self.store.today()), today)
        others = {tuple(self.store.draw(account, self.store.today())) for account in range(2, 40)}
        self.assertGreater(len(others), 1)

    def test_change_at_five_and_unfinished_ones_go(self):
        self.store.count = len(POOL)
        self.assertEqual(sorted(self.ids()), POOL)
        self.store.rollover()                       # el arranque no cuenta como cambio
        self.clock.now = datetime(2026, 12, 8, 4, 59, tzinfo=PERU).timestamp()
        self.assertFalse(self.store.rollover())
        self.assertEqual(self.store.today(), "2026-12-07")
        self.clock.now = datetime(2026, 12, 8, 5, 0, tzinfo=PERU).timestamp()
        self.assertTrue(self.store.rollover())
        self.assertFalse(self.store.rollover())
        self.assertEqual(self.store.today(), "2026-12-08")
        self.store.assigned(1)
        days = {row[0] for row in self.connection.execute("SELECT DISTINCT dia FROM misiones_diarias WHERE cuenta = 1")}
        self.assertEqual(days, {"2026-12-08"})
        kind, body = self.store.new_day(1)
        count = struct.unpack_from("<H", body, 1)[0]
        self.assertEqual((kind, body[0], count, len(body)), (md.SC_NOTIFY_QUEST, md.NEW_DAILY, len(POOL), 3 + 4 * len(POOL)))
        self.assertEqual(sorted(struct.unpack_from(f"<{count}I", body, 3)), POOL)

    def test_exclusions(self):
        tables = self.store.tables
        self.assertEqual(tables.pool(CATALOG, lambda song: song == 100), POOL)
        self.assertEqual(tables.excluded(CATALOG, lambda song: song == 100),
                         {"figura_8_cuerpos": [20], "emocion_que_no_se_vende": [26], "pareja": [22],
                          "cancion_que_no_esta": [23], "sin_premio": [25]})
        # Sin la canción ni el catálogo (emociones sin comprobar) quedan fuera también.
        self.assertEqual(tables.excluded({}, lambda song: False)["cancion_que_no_esta"], [5, 23])
        self.assertEqual(tables.excluded({}, lambda song: False)["emocion_que_no_se_vende"], [21, 24, 26])

    def test_parse_tables(self):
        daily = sylk([["index", "NAME", "info", "precede0", "precede1", "precede2", "TYPE", "pattern",
                       *[f"target{n}" for n in range(10)], "number_count", "number0", "number1", "number2", "number3",
                       "reward", "ENABLE"],
                      [9, "Hora", "Juega", 0, 0, 0, 0, 3, 1, 4, 4, 4, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 5, 1],
                      [96, "WOW", "500 WOW", 0, 0, 0, 0, 5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 500, 0, 0, 0, 195, 1]])
        header = ["index", "man_count", "woman_count"] + [f"{who}_item{field}{n}" for who in ("man", "woman")
                                                         for n in range(4) for field in ("type", "seq", "owner")]
        reward = sylk([header,
                       [5, 2, 1, 8, 214, 1, 8, 216, 1, 0, 0, 0, 0, 0, 0, 8, 214, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                       [195, 1, 1, 15, 2, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 15, 2, 2, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                       [8, 1, 1, 101, 250, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 101, 250, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]])
        general = sylk([["iItemSN", "strItemName", "eRelavieType"], [74, "Gaseosa", "SoloEmotion"], [2, "Cuerpo", "None"],
                        [150, "Skin", "UserInfoSkin"]])
        data = md.parse(daily, reward, general)
        self.assertEqual(data["diarias"]["9"], quest(md.FIGURE, [1, 4, 4, 4], 1, 5))
        self.assertEqual(data["diarias"]["96"]["meta"], 500)
        self.assertEqual(data["premios"], {"5": {"Male": [[8, 214, 1], [8, 216, 1]], "Female": [[8, 214, 1]]},
                                           "195": same([[15, 2, 2]])})   # el 8 no lo usa ninguna diaria
        self.assertEqual(data["generales"], {"74": "SoloEmotion", "150": "UserInfoSkin"})
        self.assertEqual(md.parse("", ""), {"diarias": {}, "premios": {}, "generales": {}})

    def test_without_tables_nothing_is_stored(self):
        store = self.make(tables={})
        self.assertEqual(store.assigned(1), [])
        packets, detail = store.request(1, b"\x01")
        self.assertEqual(packets, [(md.SC_SEND_QUEST, b"\x01\x00\x00")])
        store.song_finished([1])
        packets, detail = store.request(1, progress(md.MUSIC, 1))
        self.assertEqual((packets, detail["motivo"]), ([answer(md.MUSIC, 1, md.FAILED, 0)], "no_asignada"))
        self.assertEqual(self.connection.execute("SELECT COUNT(*) FROM misiones_diarias").fetchone(), (0,))
        # Con las tablas (el mismo día) ya se sortean.
        self.assertEqual(len(self.ids()), 5)

    def test_existing_database_gets_the_new_columns(self):
        connection = sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE misiones_diarias (cuenta INTEGER NOT NULL, dia TEXT NOT NULL, mision INTEGER NOT NULL, "
                           "contador INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (cuenta, dia, mision))")
        connection.execute("INSERT INTO misiones_diarias VALUES (1, '2026-12-07', 6, 0)")
        md.DailyQuests(connection, tables=DATA, clock=self.clock)
        columns = [row[1] for row in connection.execute("PRAGMA table_info(misiones_diarias)")]
        self.assertTrue(set(md.COLUMNS) <= set(columns))
        self.assertEqual(connection.execute("SELECT mision, hecha, cobrada, renunciada FROM misiones_diarias").fetchall(),
                         [(6, 0, 0, 0)])

    def test_emotions_advance_with_emotions_and_marks_expire_with_the_day(self):
        store = self.make(count=len(POOL))
        store.rollover()
        self.assertIn(21, self.ids(store=store))          # «3 emociones», meta 3
        # Una canción no sirve para las de emoción (el cliente las comprueba al mandarlas, no al terminar la canción).
        store.song_finished([1])
        self.assertEqual(store.request(1, progress(md.EMOTION, 21))[1]["motivo"], "sin_emocion_nueva")
        # Cada emoción reenviada en la sala da un avance, y uno solo.
        for counter in (1, 2):
            self.clock.now += 1
            store.emotion_used({1})
            self.assertEqual(store.request(1, progress(md.EMOTION, 21))[0], [answer(md.EMOTION, 21, md.OK, counter)])
            self.assertEqual(store.request(1, progress(md.EMOTION, 21))[1]["motivo"], "sin_emocion_nueva")
        # Las marcas de ayer no cuentan en el día nuevo.
        self.clock.now += 86400
        self.assertTrue(store.rollover())
        self.assertEqual((store.songs, store.emotions), ({}, {}))

    def test_draw_reuses_the_pool_of_the_day(self):
        store = self.make()
        with mock.patch.object(store.tables, "pool", wraps=store.tables.pool) as pool:
            for account in (1, 2, 3):
                store.assigned(account)
        self.assertEqual(pool.call_count, 1)

    def test_unknown_subs_are_left_to_the_log(self):
        for body in (b"", b"\x02", b"\x01\x00", progress(md.MUSIC, 1)[:9], b"\x05\x01"):
            self.assertIsNone(self.store.request(1, body), body)


class ConfigTests(unittest.TestCase):
    def test_defaults_environment_and_limits(self):
        config = server_config.validate({})
        self.assertEqual([config[k] for k in ("daily_quests", "daily_quests_count", "daily_quests_exp", "daily_quests_beat")],
                         [1, 5, 1000, 500])
        store = md.DailyQuests.from_config(sqlite3.connect(":memory:"), {"mode": "local"}, tables=DATA)
        self.assertEqual((store.enabled, store.count, store.exp_box, store.beat_box), (True, 5, 1000, 500))
        config = server_config.validate(server_config.env_overrides({
            "LR_MISIONES": "0", "LR_MISIONES_CANTIDAD": "3", "LR_MISIONES_EXP": "2000", "LR_MISIONES_BEAT": "800"}))
        store = md.DailyQuests.from_config(sqlite3.connect(":memory:"), config, tables=DATA)
        self.assertEqual((store.enabled, store.count, store.exp_box, store.beat_box), (False, 3, 2000, 800))
        for raw in ({"daily_quests": 2}, {"daily_quests_count": 0}, {"daily_quests_count": 51}, {"daily_quests_exp": -1},
                    {"daily_quests_beat": "500"}):
            with self.assertRaises(ValueError):
                server_config.validate(raw)


class QuestServerMixin:
    """Alicia (chico) y Roberto (chica) en el game server, con las misiones de prueba."""
    enter = base.LobbyTests.enter

    async def asyncSetUp(self):
        await super().asyncSetUp()
        patch = mock.patch("servidor.juego.avatar_inventory.avatar_items", fake_avatar_items)
        patch.start()
        self.addCleanup(patch.stop)
        self.clock = Clock()
        self.server.quests = md.DailyQuests(
            self.server.characters.connection, characters=self.server.characters, prices=lambda: CATALOG,
            has_song=lambda song: song == 100, gender=self.server.gender_name, tables=DATA, clock=self.clock,
            rng=random.Random(7), count=len(POOL))

    def song(self, *accounts):
        """El servidor vio terminar una canción (con premio) a estas cuentas."""
        self.clock.now += 60
        self.server.quests.song_finished(accounts or (self.alice,))

    def emotion(self, *accounts):
        """El servidor reenvió una emoción de estas cuentas en la sala (Room.on_emotion)."""
        self.clock.now += 60
        self.server.quests.emotion_used(accounts or (self.alice,))

    async def ask(self, game, body):
        await game.send(md.CS_REQ_QUEST, body)
        return await base.drain(game)

    async def finish(self, game, pattern, index, account=None):
        self.song(account or self.alice)
        return await self.ask(game, progress(pattern, index))

    def profile(self, account):
        return self.server.characters.profile(account)

    def inventory(self, account):
        return self.server.characters.connection.execute(
            "SELECT item_type, item_sn, duration, expires, currency, quantity FROM character_shop_items WHERE account = ? "
            "ORDER BY uid", (account,)).fetchall()


class QuestServerTests(QuestServerMixin, base.ServerTestCase):
    async def test_list_progress_once_per_song_and_completion(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        [(kind, body)] = await self.ask(game, b"\x01")
        self.assertEqual((kind, body[0]), (md.SC_SEND_QUEST, md.DAILY_LIST))
        self.assertEqual(sorted(listed(body)), [(index, 0, 0) for index in POOL])
        # La normal sigue vacía, como antes.
        self.assertEqual(await self.ask(game, b"\x00"), [(md.SC_SEND_QUEST, b"\x00\x00\x00")])
        # Sin canción terminada no cuenta (pero se contesta: el componente no queda esperando).
        self.assertEqual(await self.ask(game, progress(md.MUSIC, 1)), [answer(md.MUSIC, 1, md.FAILED, 0)])
        self.assertEqual(await self.finish(game, md.MUSIC, 1), [answer(md.MUSIC, 1, md.OK, 1)])
        # Un avance por misión y por canción.
        self.assertEqual(await self.ask(game, progress(md.MUSIC, 1)), [answer(md.MUSIC, 1, md.FAILED, 1)])
        # Otra misión en la misma canción sí cuenta, y al llegar a la meta sale «¡Quest terminado!».
        self.assertEqual(await self.ask(game, progress(md.MUSIC, 6)), [answer(md.MUSIC, 6, md.OK, 1), done(6)])
        self.assertEqual(await self.finish(game, md.MUSIC, 6), [answer(md.MUSIC, 6, md.FAILED, 1)])   # ya hecha
        self.assertEqual(await self.ask(game, progress(md.MUSIC, 1)), [answer(md.MUSIC, 1, md.OK, 2)])
        self.assertEqual(await self.finish(game, md.MUSIC, 1), [answer(md.MUSIC, 1, md.OK, 3), done(1)])
        # Patrón que no coincide, misión no asignada, normal (diaria = 0): no cuentan.
        self.song()
        self.assertEqual(await self.ask(game, progress(md.FIGURE, 3)[:1] + struct.pack("<IBI", md.USER, 1, 3)),
                         [answer(md.USER, 3, md.FAILED, 0)])
        self.assertEqual(await self.ask(game, progress(md.FIGURE, 20)), [answer(md.FIGURE, 20, md.FAILED, 0)])
        self.assertEqual(await self.ask(game, progress(md.FIGURE, 3, daily=0)), [answer(md.FIGURE, 3, md.FAILED, 0, daily=0)])
        self.assertEqual(await self.ask(game, progress(md.FIGURE, 3)), [answer(md.FIGURE, 3, md.OK, 1), done(3)])
        [(_, body)] = await self.ask(game, b"\x01")
        self.assertIn((1, 3, 1), listed(body))
        self.assertIn((7, 0, 0), listed(body))
        game.close()

    async def test_collect_takes_the_amount_up_to_the_goal(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        self.song()
        self.assertEqual(await self.ask(game, collect(2, 150)), [answer(md.COLLECT, 2, md.OK, 150)])
        self.assertEqual(await self.ask(game, collect(2, 10)), [answer(md.COLLECT, 2, md.FAILED, 150)])   # misma canción
        self.song()
        self.assertEqual(await self.ask(game, collect(2, 0)), [answer(md.COLLECT, 2, md.FAILED, 150)])
        self.assertEqual(await self.ask(game, progress(md.COLLECT, 2)), [answer(md.COLLECT, 2, md.FAILED, 150)])   # sin cantidad
        self.assertEqual(await self.ask(game, collect(2, 0xFFFFFFFF)), [answer(md.COLLECT, 2, md.OK, 200), done(2)])
        # Un número absurdo no pasa de COLLECT_MAX por canción.
        self.song()
        self.assertEqual(await self.ask(game, collect(7, 99999)), [answer(md.COLLECT, 7, md.OK, 1000), done(7)])
        with mock.patch.object(md, "COLLECT_MAX", 300):
            self.server.quests.tables.quests[7]["meta"] = 5000
            self.server.characters.connection.execute("UPDATE misiones_diarias SET hecha = 0, contador = 0 WHERE mision = 7")
            self.song()
            self.assertEqual(await self.ask(game, collect(7, 99999)), [answer(md.COLLECT, 7, md.OK, 300)])
        game.close()

    async def test_claim_each_prize_once(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        for pattern, index in ((md.MUSIC, 6), (md.FIGURE, 3), (md.USER, 4), (md.MUSIC, 5), (md.EMOTION, 24)):
            self.song() if pattern != md.EMOTION else self.emotion()
            self.assertIn(done(index), await self.ask(game, progress(pattern, index)))
        self.song()
        self.assertIn(done(2), await self.ask(game, collect(2, 200)))
        self.song()
        self.assertIn(done(7), await self.ask(game, collect(7, 1000)))
        now = int(self.clock.now)
        ok = lambda index: (md.SC_SEND_QUEST, ask(md.REWARD, index)[:1] + bytes((md.OK, 1)) + struct.pack("<I", index))
        failed = lambda index: (md.SC_SEND_QUEST, ask(md.REWARD, index)[:1] + bytes((md.FAILED, 1)) + struct.pack("<I", index))
        # Sin terminar no se cobra.
        self.assertEqual(await self.ask(game, ask(md.REWARD, 1)), [failed(1)])
        # 214 + 215: 1000 EXP (sube de nivel como el resto del servidor) y 500 Beat (136 con el saldo nuevo).
        before = self.profile(self.alice)
        packets = await self.ask(game, ask(md.REWARD, 6))
        after = self.profile(self.alice)
        self.assertEqual(packets, [ok(6), (136, self.server.characters.economic(self.alice))])
        self.assertEqual((after["experience"] - before["experience"], after["beat"] - before["beat"]), (1000, 500))
        self.assertEqual(after["level"], level_for_experience(after["experience"]))
        self.assertGreater(after["level"], before["level"])
        # Una sola vez: el segundo cobro no da nada.
        self.assertEqual(await self.ask(game, ask(md.REWARD, 6)), [failed(6)])
        self.assertEqual(self.profile(self.alice)["beat"], after["beat"])
        # 216 + 1000 EXP: la emoción que se vende en Beat (no la de Cash, ni su paquete, ni la de pareja), 7 días.
        packets = await self.ask(game, ask(md.REWARD, 3))
        self.assertEqual(packets[0], ok(3))
        self.assertEqual(self.inventory(self.alice)[-1], (8, 74, 2, now + WEEK, md.CURRENCY, 1))
        [(kind, body)] = packets[1:]
        uid = self.server.characters.connection.execute("SELECT MAX(uid) FROM character_shop_items").fetchone()[0]
        self.assertEqual((kind, len(body)), (2006, 39))
        self.assertEqual(struct.unpack_from("<BBIIBBQ", body), (1, 8, uid, 74, 0, 2, uid))
        self.assertEqual(self.profile(self.alice)["experience"], after["experience"] + 1000)
        # 217: un general de ver que la tienda vende (no el agotado ni «Restaurar Nivel»).
        await self.ask(game, ask(md.REWARD, 4))
        self.assertEqual(self.inventory(self.alice)[-1][:4], (8, 150, 2, now + WEEK))
        # 218 + 2000 EXP: una prenda de su género y de un cuerpo que tiene, que se vende por semana, de 7 días.
        packets = await self.ask(game, ask(md.REWARD, 5))
        self.assertEqual(self.inventory(self.alice)[-1][:4], (1, 500, 2, now + WEEK))
        [(kind, body)] = packets[1:]
        self.assertEqual(struct.unpack_from("<BBIIBBQ", body)[1:], (1, 1, self.inventory_uid(500), 500, 0, 2, now + WEEK)[1:])
        # 214 + 216.
        await self.ask(game, ask(md.REWARD, 24))
        # El premio con cupón (tipo 15): los cupones están retirados y en su lugar va SP_Corazón x10 (8:336), 7 días.
        packets = await self.ask(game, ask(md.REWARD, 2))
        self.assertEqual(packets[0], ok(2))
        self.assertEqual(self.inventory(self.alice)[-1][:4], (8, md.EN_LUGAR_DEL_CUPON, 2, now + WEEK))
        self.assertNotIn(15, [kind for kind, *_ in self.inventory(self.alice)])
        # 215 + 500 EXP.
        beat = self.profile(self.alice)["beat"]
        await self.ask(game, ask(md.REWARD, 7))
        self.assertEqual(self.profile(self.alice)["beat"], beat + 500)
        # Las cobradas salen de la lista (el cliente la vuelve a pedir tras cobrar).
        [(_, body)] = await self.ask(game, b"\x01")
        self.assertEqual([row[0] for row in listed(body)], [1, 21])    # 1 y 21 no se cobraron
        self.assertEqual(sorted(sn for kind, sn, *_ in self.inventory(self.alice) if kind == 8), [74, 74, 150, 336])
        game.close()

    def inventory_uid(self, sn):
        return self.server.characters.connection.execute("SELECT uid FROM character_shop_items WHERE item_sn = ?", (sn,)).fetchone()[0]

    async def test_clothes_follow_the_gender_and_fallback_to_beat(self):
        game = await self.enter("bob_2", "secret2", "Roberta", appearance=FEMALE)
        await base.drain(game)
        self.song(self.bob)
        await self.ask(game, progress(md.MUSIC, 5))
        await self.ask(game, ask(md.REWARD, 5))
        self.assertEqual(self.inventory(self.bob)[-1][:2], (1, 501))
        # Sin nada que dar (catálogo sin prendas para ella): lo de la Sorpresa Beats.
        self.server.characters.connection.execute("DELETE FROM misiones_diarias")
        self.server.quests.prices = lambda: {k: v for k, v in CATALOG.items() if k != "1:501"}
        self.server.quests.count = 8
        self.song(self.bob)
        await self.ask(game, b"\x01")
        await self.ask(game, progress(md.MUSIC, 5))
        beat = self.profile(self.bob)["beat"]
        packets = await self.ask(game, ask(md.REWARD, 5))
        self.assertEqual(self.profile(self.bob)["beat"], beat + 500)
        self.assertEqual([kind for kind, _ in packets], [md.SC_SEND_QUEST, 136])
        game.close()

    async def test_full_inventory_keeps_the_quest_unclaimed(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        self.song()
        await self.ask(game, progress(md.FIGURE, 3))
        with mock.patch.object(md, "INVENTORY_MAX", 0):
            self.assertEqual(await self.ask(game, ask(md.REWARD, 3)),
                             [(md.SC_SEND_QUEST, bytes((md.REWARD, md.FAILED, 1)) + struct.pack("<I", 3))])
        self.assertEqual(self.inventory(self.alice), [])
        self.assertEqual(self.server.characters.connection.execute(
            "SELECT cobrada FROM misiones_diarias WHERE mision = 3").fetchone(), (0,))
        experience = self.profile(self.alice)["experience"]
        await self.ask(game, ask(md.REWARD, 3))
        self.assertEqual(self.profile(self.alice)["experience"], experience + 1000)
        game.close()

    async def test_renounce_removes_it_for_the_day(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        await self.ask(game, b"\x01")
        packets = await self.ask(game, ask(md.DELETE, 4))
        self.assertEqual(packets[0], (md.SC_SEND_QUEST, bytes((md.DELETE, md.OK, 1)) + struct.pack("<I", 4)))
        kind, body = packets[1]
        self.assertEqual((kind, body[0]), (md.SC_NOTIFY_QUEST, md.DAILY_PROGRESS))
        self.assertEqual(sorted(row[0] for row in listed(body)), [i for i in POOL if i != 4])
        [(_, body)] = await self.ask(game, b"\x01")
        self.assertEqual(sorted(row[0] for row in listed(body)), [i for i in POOL if i != 4])   # no se repone
        self.song()
        self.assertEqual(await self.ask(game, progress(md.USER, 4)), [answer(md.USER, 4, md.FAILED, 0)])
        self.assertEqual(await self.ask(game, ask(md.DELETE, 4)), [(md.SC_SEND_QUEST, bytes((md.DELETE, md.FAILED, 1)) + struct.pack("<I", 4))])
        self.assertEqual(await self.ask(game, ask(md.DELETE, 4, daily=0)), [(md.SC_SEND_QUEST, bytes((md.DELETE, md.FAILED, 0)) + struct.pack("<I", 4))])
        game.close()

    async def test_new_day_reaches_who_is_connected(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        await self.ask(game, b"\x01")
        await self.server.quest_rollover()          # primera vez: solo anota el día
        self.assertEqual(await base.drain(game), [])
        self.clock.now = datetime(2026, 12, 8, 5, 0, 30, tzinfo=PERU).timestamp()
        await self.server.quest_rollover()
        [(kind, body)] = await base.drain(game)
        self.assertEqual((kind, body[0], struct.unpack_from("<H", body, 1)[0]), (md.SC_NOTIFY_QUEST, md.NEW_DAILY, len(POOL)))
        await self.server.quest_rollover()
        self.assertEqual(await base.drain(game), [])
        game.close()

    async def test_switched_off_or_without_tables_answers_and_counts_nothing(self):
        game = await self.enter("alice", "secret1", "Alicia")
        await base.drain(game)
        for setup in (lambda: setattr(self.server.quests, "enabled", False), lambda: setattr(self.server.quests, "tables", md.Tables({}))):
            self.server.quests.enabled = True
            setup()
            self.song()
            self.assertEqual(await self.ask(game, b"\x01"), [(md.SC_SEND_QUEST, b"\x01\x00\x00")])
            self.assertEqual(await self.ask(game, b"\x00"), [(md.SC_SEND_QUEST, b"\x00\x00\x00")])
            self.assertEqual(await self.ask(game, progress(md.MUSIC, 6)), [answer(md.MUSIC, 6, md.FAILED, 0)])
            for sub in (md.DELETE, md.REWARD):
                self.assertEqual(await self.ask(game, ask(sub, 6)), [(md.SC_SEND_QUEST, bytes((sub, md.FAILED, 1)) + struct.pack("<I", 6))])
            self.assertIsNone(self.server.quests.new_day(self.alice))
        self.assertEqual(self.server.characters.connection.execute("SELECT COUNT(*) FROM misiones_diarias").fetchone(), (0,))
        game.close()

    async def test_default_wiring(self):
        quests = md.DailyQuests.from_config(self.server.characters.connection, self.server.config)
        self.assertEqual((quests.enabled, quests.count), (True, 5))
        server = base.LabServer(base.REGISTRY, database=":memory:", config=self.config, accounts=self.accounts,
                                base=self.directory.name)
        self.addCleanup(server.characters.close)
        self.addCleanup(server.tutorials.close)
        self.assertIsInstance(server.quests, md.DailyQuests)
        self.assertIs(server.rooms.on_song_end.__func__, base.LabServer.quest_song_end)
        server.music_catalog = base.FakeCatalog()
        self.assertTrue(server.has_song(100) and not server.has_song(635))


class QuestRoomTests(QuestServerMixin, base.ServerTestCase):
    """Extremo a extremo: la canción la termina la sala (el gancho va antes del 81) y se cobra en la sala de espera."""
    prepare_rooms = base.RoomTests.prepare_rooms
    started_room = base.RoomTests.started_room
    AUTO_READY = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        await self.prepare_rooms()
        self.server.quests.clock = __import__("time").time   # el momento de la canción es el de verdad

    async def test_song_end_counts_and_claim_in_the_waiting_room(self):
        alice, = await self.started_room(1)
        self.assertEqual(await self.ask(alice, progress(md.MUSIC, 6)), [answer(md.MUSIC, 6, md.FAILED, 0)])   # aún jugando
        # Una canción de verdad: más de MIN_REWARD_S y con puntos, para que el 81 traiga premio.
        session = self.server.rooms.rooms[1].session
        session.scores.update({0: 40180})
        session.started_at -= rewards.MIN_REWARD_S + 5.0
        await alice.send(80, b"")
        packets = await base.drain_until(alice, lambda found: any(identifier == 81 for identifier, _ in found))
        self.assertIn(81, [identifier for identifier, _ in packets])
        self.assertEqual(await self.ask(alice, progress(md.MUSIC, 6)), [answer(md.MUSIC, 6, md.OK, 1), done(6)])
        before = self.profile(self.alice)["experience"]
        packets = await self.ask(alice, ask(md.REWARD, 6))
        self.assertEqual([identifier for identifier, _ in packets], [md.SC_SEND_QUEST, 136, 254])
        self.assertEqual(packets[2][1], struct.pack("<HII", 5, self.alice, 1000))
        self.assertEqual(self.profile(self.alice)["experience"], before + 1000)
        alice.close()

    async def test_no_prize_no_progress(self):
        # Quien termina la canción sin puntos no tiene premio en el 81: no avanza misiones de canción.
        alice, = await self.started_room(1)
        self.server.rooms.rooms[1].session.started_at -= rewards.MIN_REWARD_S + 5.0   # canción entera, pero sin puntos
        await alice.send(80, b"")
        await base.drain_until(alice, lambda found: any(identifier == 81 for identifier, _ in found))
        self.assertEqual(await self.ask(alice, progress(md.MUSIC, 6)), [answer(md.MUSIC, 6, md.FAILED, 0)])
        alice.close()


if __name__ == "__main__":
    unittest.main()
