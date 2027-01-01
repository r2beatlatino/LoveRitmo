"""Emociones y paquetes de la tienda (104/105 y regalo 527): pagos en Beat (2) y Corazones (4)."""
if __package__ in (None, ""):
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))

import struct
import unittest

from servidor.juego import mail as mail_module
from servidor.juego import shop
from servidor.juego.characters import CharacterStore
from servidor.juego.shop_catalog import catalog, key

BASE_CLOTHES = (11, 12, 13, 14, 15)


def _cuenta(store, account=1, nombre=b"Tester", beat=0, cash=0, hearts=0):
    store.create(nombre.ljust(20, b"\x00") + struct.pack("<5I", *BASE_CLOTHES), account=account)
    profile = store.profile(account)
    profile["beat"], profile["cash"], profile["hearts"] = beat, cash, hearts
    store.update_profile(profile, account)
    return store


def _catalogo_sintetico():
    def general(sn, name, *, currency="Cash", heart="Yes", dates="NoneDateType", prices=(100, 0, 0, 0),
                server_sn=None, single_quantity=1, max_quantity=100, condition="Default"):
        return dict(
            kind=8, sn=sn, name=name, gender="1", avatar_class="Common", part="", file="emotion_icon",
            sell=True, condition=condition, currency=currency, dates=dates, prices=list(prices),
            fixed=prices[0], server_sn=sn if server_sn is None else server_sn,
            max_quantity=max_quantity, single_quantity=single_quantity, minimum_level=1, heart=heart,
        )

    return {
        key(8, 26): general(26, "Abrazo calido", condition="SoldOut"),
        key(8, 29): general(29, "Abrazo calido(20+5)", prices=(1600, 3200, 6400, 19200), server_sn=26, single_quantity=25),
        key(8, 485): general(485, "Beso franc?", condition="SoldOut"),
        key(8, 486): general(486, "Beso franc?(5)", prices=(500, 0, 0, 0), server_sn=485, single_quantity=5),
        key(8, 487): general(487, "Beso franc?(10+2)", prices=(1000, 0, 0, 0), server_sn=485, single_quantity=12),
        key(8, 488): general(488, "Beso franc?(20+5)", prices=(2000, 0, 0, 0), server_sn=485, single_quantity=25),
        key(8, 477): general(477, "Gimnasia1", currency="GMoney", heart="No", dates="A|B|C",
                             prices=(2000, 6000, 18000, 72000), max_quantity=1),
        key(8, 113): general(113, "Tira la mesa", currency="GMoney", heart="No", dates="A|B|C",
                             prices=(4000, 12000, 36000, 144000), max_quantity=1),
        key(8, 9999): general(9999, "Paquete roto", prices=(500, 0, 0, 0), server_sn=9998, single_quantity=5),
    }


class _MessengerStub:
    def __init__(self, names):
        self._names = names
        self._by_name = {name: account for account, name in names.items()}

    def account_by_name(self, name):
        return self._by_name.get(name)

    def name_of(self, account):
        return self._names.get(account)

    @staticmethod
    def is_blocked(_target, _sender):
        return False


def _paquete_527(sender, receiver, kind, sn, duration, payment):
    return (
        struct.pack("<B20s20s40sH", mail_module.GIFT, sender.ljust(20, b"\x00"), receiver.ljust(20, b"\x00"),
                    b"Regalo".ljust(40, b"\x00"), 4)
        + b"Hola"
        + struct.pack("<BBIBB", 1, kind, sn, duration, payment)
        + struct.pack("<BI", 0, 0)
    )


class EmocionesTiendaTests(unittest.TestCase):
    def setUp(self):
        self.prices = _catalogo_sintetico()
        self.store = _cuenta(CharacterStore(":memory:"), account=1, beat=50000, hearts=100)

    def tearDown(self):
        self.store.connection.close()

    def test_paquetes_de_emociones_se_compran_en_beat_y_se_apilan(self):
        reply, detail = shop.buy(self.store, self.prices, shop.REQUEST.pack(2, 8, 487, 1, 0, 0), 1, now=1700000000)
        self.assertEqual((detail["result"], detail["granted_sn"], detail["quantity"]), ("comprado", 485, 12))
        self.assertEqual((detail["currency"], detail["price"], detail["balance"]), ("beat", 10000, 40000))
        code, kind, _, out_sn, table_sn = struct.unpack_from("<BBIII", reply)
        self.assertEqual((code, kind, out_sn, table_sn), (shop.OK, 8, 485, 487))
        self.assertEqual(struct.unpack_from("<I", reply, 39)[0], 12)

        # Un segundo paquete de distinto tamano sobre la misma emocion se apila en el mismo SN base (12 + 25 = 37).
        reply2, detail2 = shop.buy(self.store, self.prices, shop.REQUEST.pack(2, 8, 488, 1, 0, 0), 1, now=1700000001)
        self.assertEqual((detail2["result"], detail2["granted_sn"], detail2["quantity"]), ("comprado", 485, 37))
        self.assertEqual(detail2["balance"], 20000)
        self.assertEqual(struct.unpack_from("<I", reply2, 39)[0], 37)

    def test_paquetes_de_emociones_se_compran_en_corazones(self):
        # 1000 Cash -> 12 corazones; 2000 Cash -> 25 corazones.
        reply, detail = shop.buy(self.store, self.prices, shop.REQUEST.pack(4, 8, 487, 1, 0, 0), 1, now=1700000000)
        self.assertEqual((detail["currency"], detail["price"], detail["balance"]), ("hearts", 12, 88))
        self.assertEqual(self.store.profile(1)["beat"], 50000)
        # En 105 (63 bytes), los 5 saldos (beat, cash, bonus_cash, hearts, points) van al final (offset 43).
        self.assertEqual(struct.unpack_from("<5I", reply, 43)[3], 88)

        reply2, detail2 = shop.buy(self.store, self.prices, shop.REQUEST.pack(4, 8, 488, 1, 0, 0), 1, now=1700000001)
        self.assertEqual((detail2["currency"], detail2["price"], detail2["balance"]), ("hearts", 25, 63))
        self.assertEqual((struct.unpack_from("<I", reply2, 39)[0], struct.unpack_from("<5I", reply2, 43)[3]), (37, 63))

    def test_sin_corazones_devuelve_noheart_y_no_cobra(self):
        profile = self.store.profile(1)
        profile["hearts"] = 11
        self.store.update_profile(profile, 1)

        reply, detail = shop.buy(self.store, self.prices, shop.REQUEST.pack(4, 8, 487, 1, 0, 0), 1, now=1700000000)
        self.assertEqual((reply[0], detail["result"]), (shop.NOHEART, "saldo_insuficiente"))
        self.assertEqual(self.store.profile(1)["hearts"], 11)

    def test_rechaza_corazones_sin_bandera_cupon_en_corazones_y_paquete_sin_destino(self):
        # Tira la mesa y Gimnasia1 solo admiten Beat (heart='No').
        reply_no_heart, detail_no_heart = shop.buy(self.store, self.prices, shop.REQUEST.pack(4, 8, 477, 1, 0, 0), 1)
        self.assertEqual((reply_no_heart[0], detail_no_heart["result"]), (shop.NOBUY, "moneda_incompatible"))

        # Los cupones no se aplican a pagos con corazones.
        reply_coupon, detail_coupon = shop.buy(self.store, self.prices, shop.REQUEST.pack(4, 8, 487, 1, 1, 999), 1)
        self.assertEqual((reply_coupon[0], detail_coupon["result"]), (shop.NOBUY, "cupon_invalido"))

        # Un server_sn inexistente en el catalogo sigue rechazado.
        reply_broken, detail_broken = shop.buy(self.store, self.prices, shop.REQUEST.pack(2, 8, 9999, 1, 0, 0), 1)
        self.assertEqual((reply_broken[0], detail_broken["result"]), (shop.NOBUY, "efecto_de_paquete_pendiente"))

    def test_emocion_solo_beat_y_limite_posesion(self):
        reply, detail = shop.buy(self.store, self.prices, shop.REQUEST.pack(2, 8, 477, 1, 0, 0), 1, now=1700000000)
        self.assertEqual((reply[0], detail["currency"], detail["price"], detail["granted_sn"]), (shop.OK, "beat", 2000, 477))

        # max_quantity=1: ya en posesion impide volver a comprarla y devuelve el saldo intacto.
        reply2, detail2 = shop.buy(self.store, self.prices, shop.REQUEST.pack(2, 8, 477, 1, 0, 0), 1, now=1700000001)
        self.assertEqual((reply2[0], detail2["result"]), (shop.NOBUY, "limite_del_objeto"))
        self.assertEqual(self.store.profile(1)["beat"], 48000)

    def test_regalo_de_emocion_con_corazones(self):
        _cuenta(self.store, account=2, nombre=b"Receptor")
        messenger = _MessengerStub({1: b"Tester", 2: b"Receptor"})
        mailbox = mail_module.MailStore(self.store, messenger, prices=self.prices)

        packets, target, notice = mailbox.add(1, _paquete_527(b"Tester", b"Receptor", 8, 487, 1, 4))
        self.assertEqual((packets[0], target), ((mail_module.SC_MSN_ADDMAIL, bytes((mail_module.SENT,))), 2))
        self.assertEqual(self.store.profile(1)["hearts"], 88)

        mail_id, = struct.unpack_from("<Q", notice[1])
        taken = mailbox.take(2, struct.pack("<QI", mail_id, 0))
        self.assertEqual(taken[0][0], mail_module.SC_SEND_PRESENTITEM)
        self.assertEqual((taken[0][1][0], taken[0][1][1]), (mail_module.TAKEN, 8))
        out_sn, = struct.unpack_from("<I", taken[0][1], 6)
        qty, = struct.unpack_from("<I", taken[0][1], 35)
        self.assertEqual((out_sn, qty), (485, 12))


@unittest.skipUnless(bool(catalog()), "sin catalogo del juego")
class EmocionesCatalogoRealTests(unittest.TestCase):
    EMOCIONES_DE_CAPTURA = (
        486, 487, 488,   # Beso franc?
        481, 482, 483,   # Baile del columpio
        437, 438, 439,   # Abrazo fuerte
        430, 431, 432,   # Caballito
        197, 198, 199,   # Vuela amor
        121, 122, 123,   # Lanzar cohete
        117, 118, 119,   # Abrazo atras
        96, 97, 98,      # Fuerzas
    )
    SOLO_EMOTIONS = (477, 478, 113, 165)

    def test_todas_las_emociones_de_tienda_funcionan_en_beat_y_corazones(self):
        real_prices = catalog()
        for sn in self.EMOCIONES_DE_CAPTURA:
            entry = real_prices[key(8, sn)]
            for payment in (2, 4):
                with self.subTest(sn=sn, payment=payment):
                    store = _cuenta(CharacterStore(":memory:"), account=1, beat=500000, hearts=500)
                    try:
                        reply, detail = shop.buy(store, real_prices, shop.REQUEST.pack(payment, 8, sn, 1, 0, 0), 1)
                    finally:
                        store.connection.close()
                    self.assertEqual((reply[0], detail["result"]), (shop.OK, "comprado"))
                    self.assertEqual(detail["granted_sn"], entry["server_sn"])
                    self.assertEqual(detail["quantity"], entry["single_quantity"])

        for sn in self.SOLO_EMOTIONS:
            with self.subTest(solo_sn=sn):
                store = _cuenta(CharacterStore(":memory:"), account=1, beat=500000)
                try:
                    reply, detail = shop.buy(store, real_prices, shop.REQUEST.pack(2, 8, sn, 1, 0, 0), 1)
                finally:
                    store.connection.close()
                self.assertEqual((reply[0], detail["result"], detail["currency"]), (shop.OK, "comprado", "beat"))

    def test_todos_los_paquetes_en_venta_y_precios_en_corazones_son_validos(self):
        real_prices = catalog()
        for entry in real_prices.values():
            if entry.get("kind") != 8 or not entry.get("sell") or entry.get("condition") == "SoldOut":
                continue
            if entry.get("heart") == "Yes" and entry.get("currency") == "Cash":
                for d in shop.buy_durations(entry["dates"]):
                    self.assertGreater(shop.heart_price(entry, d), 0, entry)
            if entry.get("server_sn") != entry.get("sn") and entry["sn"] not in shop.HEART_PACKS:
                self.assertIn(key(8, entry["server_sn"]), real_prices, entry)
