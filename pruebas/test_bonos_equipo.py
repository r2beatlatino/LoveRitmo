"""Bonos de sala VIP, accesorios, nivel de Fam y joya de pareja (servidor/juego/bonuses.py, documentacion/BONOS.md)."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import sqlite3
import struct
import unittest
from unittest import mock

from pruebas import test_bonos
from pruebas import test_private_server as base
from servidor import main
from servidor.juego import bonuses, couple, fam, rewards, shop_catalog
from servidor.juego.characters import CharacterStore

SCORE = test_bonos.SCORE
# Accesorios de prueba: una mascota, un anillo raro y un acompañante raro (columnas de shop_catalog.BONUS_COLUMNS).
CATALOG = {"7:5001": {"part": "Pet", "bonuses": [15, 15, 0, 0, 0, 0]},
           "7:5002": {"part": "Rare_1", "bonuses": [20, 0, 20, 0, 20, 0]},
           "7:5003": {"part": "Rare_2", "bonuses": [0, 0, 0, 0, 0, 25]},
           "7:5004": {"part": "Back_Back", "bonuses": [0, 0, 0, 15, 0, 0]},
           "7:5005": {"part": "Riding"},
           "7:5006": {"part": "Pet", "bonuses": [0, 0, 0, 100, 0, 0]},
           "7:5007": {"part": "Head_Head", "bonuses": [0, 0, 0, 2, 0, 0]}}   # el Bonus_Fam mas pequeno que existe


class TableTests(unittest.TestCase):
    def test_every_vip_room_of_the_table_is_a_theme(self):
        # Antes faltaban Azotea (813), Disfruta la VIDA (1133) y Escuela Zombie (1134).
        self.assertEqual(main.VIP_ROOM_ITEMS, frozenset(bonuses.VIP_ROOMS))
        self.assertEqual(len(bonuses.VIP_ROOMS), 33)
        self.assertTrue({813, 1133, 1134} <= main.VIP_ROOM_ITEMS)
        self.assertEqual((len(bonuses.FAM_EXP), len(bonuses.FAM_BEAT), len(bonuses.COUPLE_JEWELS)), (20, 20, 16))

    def test_fam_battle_points_are_the_ones_the_client_shows(self):
        self.assertEqual(fam.WAR_POINTS, {fam.WAR_WIN: 50, fam.WAR_DRAW: 20, fam.WAR_LOSS: 15})

    def test_worn_accessories_add_up_and_rares_apart(self):
        store = bonuses.BonusStore(CharacterStore(":memory:"))
        store.worn = lambda account: (5001, 5002, 5003, 5004, 5005, 999)
        store.items = lambda: CATALOG
        self.assertEqual(store.accessory_bonus(1), ([35, 15, 20, 15, 20, 25], [20, 0, 20, 0, 20, 25]))
        # Dos mascotas a la vez (lista fabricada): cuenta una por ranura, la ultima, como la dibuja el cliente.
        store.worn = lambda account: (5001, 5006, 5001, 5006)
        self.assertEqual(store.accessory_bonus(1), ([0, 0, 0, 100, 0, 0], [0] * 6))
        # Con un catalogo anterior a la version 8 no hay columnas de bono: nada.
        store.items = None
        with mock.patch.object(shop_catalog, "catalog", lambda: {}):
            self.assertEqual(store.accessory_bonus(1), ([0] * 6, [0] * 6))

    def test_jewel_is_the_fourth_decoration_while_they_have_it(self):
        connection = sqlite3.connect(":memory:")
        store = couple.CoupleStore(connection, clock=lambda: 1000)
        self.assertEqual(store.jewel(1), 0)                                       # sin pareja
        with connection:
            connection.execute("INSERT INTO couples (a, b, created) VALUES (1, 2, 0)")
        self.assertEqual(store.jewel(2), couple.DEFAULT_DECO[3])                  # la basica
        with connection:
            connection.execute("UPDATE couples SET deco = ?", (struct.pack("<4I", 2, 3, 4, 80),))
        self.assertEqual(store.jewel(1), couple.DEFAULT_DECO[3])                  # elegida pero no comprada: la basica
        with connection:
            connection.execute("INSERT INTO couple_items (couple, sn, duration, expires, purchased) VALUES (1, 80, 1, 500, 0)")
        self.assertEqual(store.jewel(1), couple.DEFAULT_DECO[3])                  # caducada: la basica, como el diario
        with connection:
            connection.execute("INSERT INTO couple_items (couple, sn, duration, expires, purchased) VALUES (1, 80, 4, 0, 0)")
        self.assertEqual((store.jewel(1), store.jewel(2)), (80, 80))


class TeamBonusTests(test_bonos.BonusRoomTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        # Solo los bonos ven el catalogo de prueba: la ropa y la tienda siguen con el suyo.
        self.server.bonuses.items = lambda: CATALOG

    async def songs(self, clients, scores, theme=None):
        """Una cancion entera. Devuelve, por cliente, (cabecera, registros) de su 81."""
        if theme is not None:
            self.server.rooms.rooms[1].session.theme_id = theme
        await clients[0].send(42, b"")
        for client in clients:
            await base.drain(client)
        self.server.rooms.rooms[1].session.scores.update(scores)
        for client in clients:
            await client.send(80, b"")
        bodies = [dict(await base.drain_until(client, lambda p: any(i == 81 for i, _ in p)))[81] for client in clients]
        return [(body[:27], [body[27 + 78 * i:27 + 78 * (i + 1)] for i in range(body[26])]) for body in bodies]

    def plain(self):
        return rewards.song_rewards(SCORE, 1, 2), rewards.song_rewards(SCORE // 2, 2, 2)

    @staticmethod
    def raised(prize, exp, beat):
        return prize[0] * (100 + exp) // 100, prize[1] * (100 + beat) // 100

    async def test_vip_room_is_for_the_whole_room(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        [(header, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2}, theme=182)   # +110 / +80
        self.assertEqual([self.prize(r) for r in records], [self.raised(p, 110, 80) for p in self.plain()])
        # El cliente enseña la sala por su cuenta: en el 81 no va nada de ella.
        self.assertEqual((header[16:24], [r[11:21] for r in records]), (bytes(8), [bytes(10)] * 2))
        alice.close()
        bob.close()

    async def test_worn_accessories_only_help_who_wears_them(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5001, 5002) if account == self.alice else ()
        [(header, records), (other, _)] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(first, 35, 15), second])
        # Los raros van en 53, 57 y 61; el Amor solo con la pareja en la sala.
        self.assertEqual([struct.unpack_from("<III", r, 53) for r in records], [(20, 0, 0), (0, 0, 0)])
        # «Sala VIP +20 %» fuera de una sala VIP no cuenta ni sale.
        self.assertEqual((header, other[16:24]), (other, bytes(8)))
        alice.close()
        bob.close()

    async def test_vip_and_power_accessories_go_in_the_header_of_who_wears_them(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5002, 5003) if account == self.alice else ()
        self.give(self.alice, 245)                                                  # superpoder de EXP
        await alice.send(1504, struct.pack("<I", 245))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        [(header, records), (other, _)] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2}, theme=176)  # +50 / +50
        first, second = self.plain()
        # Alicia: 50 de la sala + 20 de su anillo, mas el superpoder (100 + 25 de su acompañante).
        self.assertEqual(self.prize(records[0]), self.raised(first, 20 + 70 + 125, 70))
        self.assertEqual(struct.unpack_from("<I", records[0], 29)[0], self.raised(first, 215, 0)[0] - self.raised(first, 90, 0)[0])
        self.assertEqual(self.prize(records[1]), self.raised(second, 150, 50))
        self.assertEqual((struct.unpack_from("<II", header, 16), struct.unpack_from("<II", other, 16)), ((20, 25), (0, 0)))
        self.assertEqual(header[:16] + header[24:], other[:16] + other[24:])
        alice.close()
        bob.close()

    async def test_fam_level_needs_two_of_the_fam_in_the_room(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5004,)
        self.server.bonuses.fam = lambda account: (7, 6) if account == self.alice else None
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        self.assertEqual([self.prize(r) for r in records], list(self.plain()))
        self.assertEqual([struct.unpack_from("<I", r, 17)[0] for r in records], [0, 0])
        alice.close()
        bob.close()

    async def test_fam_level_with_two_of_the_fam(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5004,) if account == self.alice else (5006,)
        self.server.bonuses.fam = lambda account: (7, 6)                           # nivel 6: +10 % EXP y +20 % Beat
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        self.assertEqual([self.prize(r) for r in records], [self.raised(p, 10, 20) for p in self.plain()])
        # Con el 17 sale el panel de Fam: el Bonus_Fam es un % sobre SONG_POINTS. Con la base en 1 la division
        # entera lo borraba y alice daba 1, igual que sin accesorio; con la base en 100 suma los puntos que dice.
        self.assertEqual([struct.unpack_from("<I", r, 17)[0] for r in records],
                         [fam.SONG_POINTS * 115 // 100, fam.SONG_POINTS * 200 // 100])
        alice.close()
        bob.close()

    async def test_the_smallest_fam_accessory_still_counts(self):
        """El +2 es el caso que la base chica borraba: 1 * (100 + 2) // 100 seguia siendo 1. Es el que obliga a que
        SONG_POINTS sea 50 o mas; con 100 da 102."""
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5007,) if account == self.alice else ()
        self.server.bonuses.fam = lambda account: (7, 6)
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        puntos = [struct.unpack_from("<I", r, 17)[0] for r in records]
        self.assertEqual(puntos, [fam.SONG_POINTS * 102 // 100, fam.SONG_POINTS])
        self.assertNotEqual(puntos[0], puntos[1], "llevar el accesorio tiene que notarse")
        alice.close()
        bob.close()

    async def test_the_fam_bonus_is_a_percentage_of_the_base(self):
        """Con SONG_POINTS = 100 un % y unos puntos dan el mismo numero, asi que la semantica solo se ve con otra
        base: con 200 el +15 tiene que dar 230 (porcentaje) y no 215 (puntos)."""
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.worn = lambda account: (5004,) if account == self.alice else ()   # Bonus_Fam +15
        self.server.bonuses.fam = lambda account: (7, 6)
        with mock.patch.object(fam, "SONG_POINTS", 200):
            [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        puntos = [struct.unpack_from("<I", r, 17)[0] for r in records]
        self.assertEqual(puntos, [230, 200])
        alice.close()
        bob.close()

    async def test_couple_jewel_only_with_both_in_the_room(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        connection = self.server.characters.connection
        with connection:
            connection.execute("INSERT INTO couples (a, b, created, deco) VALUES (?, ?, 0, ?)",
                               (self.alice, self.bob, struct.pack("<4I", 2, 3, 4, 80)))
            connection.execute("INSERT INTO couple_items (couple, sn, duration, expires, purchased) VALUES (1, 80, 4, 0, 0)")
        self.server.bonuses.worn = lambda account: (5002,) if account == self.alice else ()
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(first, 140 + 20, 0), self.raised(second, 140, 0)])
        # Exp de pareja con el Amor del anillo de Alicia (+20 %), la misma que se guarda.
        gain = couple.CoupleStore.song_amor(1, 2, 2) * 120 // 100
        self.assertEqual([struct.unpack_from("<hI", r, 11) for r in records], [(gain, 80)] * 2)
        self.assertEqual(struct.unpack_from("<III", records[0], 53), (20, 0, 20))
        for _ in range(100):
            if connection.execute("SELECT exp FROM couples").fetchone()[0]:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(connection.execute("SELECT exp FROM couples").fetchone()[0], gain)
        alice.close()
        bob.close()

    async def test_no_jewel_nor_love_without_the_partner_in_the_room(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        connection = self.server.characters.connection
        with connection:
            connection.execute("INSERT INTO couples (a, b, created, deco) VALUES (?, 999, 0, ?)",
                               (self.alice, struct.pack("<4I", 2, 3, 4, 80)))
            connection.execute("INSERT INTO couple_items (couple, sn, duration, expires, purchased) VALUES (1, 80, 4, 0, 0)")
        self.server.bonuses.worn = lambda account: (5002,) if account == self.alice else ()
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(first, 20, 0), second])
        self.assertEqual([r[11:21] for r in records], [bytes(10)] * 2)
        self.assertEqual(struct.unpack_from("<III", records[0], 53), (20, 0, 0))
        alice.close()
        bob.close()

    async def test_couple_power_stays_under_the_cap_and_shows_no_power_accessory(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        connection = self.server.characters.connection
        with connection:
            connection.execute("INSERT INTO couples (a, b, created) VALUES (?, ?, 0)", (self.alice, self.bob))
        self.server.bonuses.worn = lambda account: (5002, 5003) if account == self.alice else ()
        self.give(self.alice, 351)
        await alice.send(1504, struct.pack("<I", 351))
        await self.until(alice, 1505)
        await self.until(bob, 1505)
        [(header, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2})
        first, second = self.plain()
        # «Superpoder +25 %» no sube la EXP de pareja: no se paga ni se enseña.
        self.assertEqual(struct.unpack_from("<II", header, 16), (0, 0))
        # Exp de pareja: +20 % del Amor del anillo y +1300 % del Super Love Power, sumados.
        gain = couple.CoupleStore.song_amor(1, 2, 2) * (100 + 20 + bonuses.POWER_PERCENT * bonuses.POWER_COUPLE_MULTIPLIER) // 100
        self.assertEqual([struct.unpack_from("<hI", r, 11) for r in records], [(gain, couple.DEFAULT_DECO[3])] * 2)
        for _ in range(100):
            if connection.execute("SELECT exp FROM couples").fetchone()[0]:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(connection.execute("SELECT exp FROM couples").fetchone()[0], gain)
        alice.close()
        bob.close()

    async def test_everything_together_stops_at_the_cap(self):
        alice, bob, _, _ = await self.two_players_in_a_room()
        self.server.bonuses.fam = lambda account: (7, 20)                          # +150 / +150
        self.server.bonuses.jewel = lambda account: 80                             # +140 de EXP
        self.server.bonuses.partner = lambda account: self.bob if account == self.alice else self.alice
        [(_, records), _] = await self.songs((alice, bob), {0: SCORE, 1: SCORE // 2}, theme=168)   # +100 / +100
        first, second = self.plain()
        self.assertEqual([self.prize(r) for r in records], [self.raised(p, 300, 150) for p in (first, second)])
        alice.close()
        bob.close()


# Las pruebas heredadas ya corren en RoomTests y en BonusRoomTests.
for _name in [*dir(base.RoomTests), *vars(test_bonos.BonusRoomTests)]:
    if _name.startswith("test_"):
        setattr(TeamBonusTests, _name, None)


class AmorPorCancionTests(unittest.TestCase):
    """La tabla de puntos de amor por cancion (couple.AMOR_BASE, documentacion/BONOS.md)."""

    def amor(self, *args):
        return couple.CoupleStore.song_amor(*args)

    def test_a_better_placement_pays_more(self):
        # Que el puesto cuente es el motivo de la tabla: antes salia de la Exp y el que mas puntuaba
        # inflaba el Amor sin querer.
        pagos = [self.amor(p, p, 8) for p in range(1, 9)]
        self.assertEqual(pagos, sorted(pagos, reverse=True))
        self.assertEqual((pagos[0], pagos[-1]), (couple.AMOR_BASE[0], couple.AMOR_BASE[-1]))

    def test_a_fuller_room_pays_more_but_a_couple_alone_still_earns(self):
        pagos = [self.amor(1, 1, j) for j in range(2, 9)]
        self.assertEqual(pagos, sorted(pagos))
        # La sala de dos cobra el 62,5 %: se premia la sala llena sin dejar en cero a la pareja sola.
        self.assertEqual(pagos[0], int(couple.AMOR_BASE[0] * 0.625))
        self.assertEqual(pagos[-1], couple.AMOR_BASE[0])

    def test_the_two_placements_are_averaged(self):
        # Se promedia para que la mala cancion de uno no le cueste al otro mas de la mitad.
        self.assertEqual(self.amor(1, 8, 8), (couple.AMOR_BASE[0] + couple.AMOR_BASE[7]) // 2)
        self.assertEqual(self.amor(1, 8, 8), self.amor(8, 1, 8))

    def test_nothing_reaches_the_cap_even_with_every_love_bonus(self):
        # Los objetos reales dan +300 % como mucho, +1300 % aparte con el superpoder 351 (hasta +1600 %). El tope es una red:
        # el calculo no debe llegar a el ni en el mejor de los casos.
        techo = self.amor(1, 1, 8) * (100 + 300 + bonuses.POWER_PERCENT * bonuses.POWER_COUPLE_MULTIPLIER) // 100
        self.assertLess(techo, couple.AMOR_TOPE)

    def test_out_of_range_placements_and_room_sizes_are_clamped(self):
        # Con bots en la sala el puesto puede pasar de 8, y la sala nunca baja de 2 para la escala.
        self.assertEqual(self.amor(0, 0, 8), self.amor(1, 1, 8))
        self.assertEqual(self.amor(99, 99, 8), self.amor(8, 8, 8))
        self.assertEqual(self.amor(1, 1, 0), self.amor(1, 1, 2))
        self.assertEqual(self.amor(1, 1, 99), self.amor(1, 1, 8))


if __name__ == "__main__":
    unittest.main()
