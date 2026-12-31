"""Pruebas de regalos y pedidos en toda la tienda (cliente sin_cash + servidor mail/garden)."""
if __package__ in (None, ""):
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import os
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

if "servidor.juego.progression" not in sys.modules:
    _stub = types.ModuleType("servidor.juego.progression")
    _stub.LEVEL_XP = {level: level * 100 for level in range(1, 100)}
    _stub.experience_for_level = lambda level, experience: max(experience, 0)
    sys.modules["servidor.juego.progression"] = _stub

from servidor.juego import avatar_inventory, garden, mail, shop
from servidor.juego.characters import CharacterStore
from servidor.juego.messenger import MessengerStore

ROOT = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or ROOT / "client-firmado" / "LoveRitmo.exe")


def _body_527(kind, receiver, item=None, text=b"Hola"):
    payload = struct.pack("<B20s20s40sH", kind, b"Alicia", receiver.ljust(20, b"\x00"), b"Regalo", len(text)) + text
    if item is None:
        return payload + b"\x00" + struct.pack("<BI", 0, 0)
    return payload + struct.pack("<BBIBB", 1, item[0], item[1], item[2], item[3]) + struct.pack("<BI", 0, 0)


def _setup_stores():
    store = CharacterStore(":memory:")
    for acc, name, beat in ((1, b"Alicia", 1_000_000), (2, b"Roberto", 10_000)):
        store.create(name.ljust(20, b"\x00") + struct.pack("<5I", 1, 2, 3, 4, 5), acc)
        store.connection.execute(
            "INSERT INTO character_settings(account, beat) VALUES (?, ?) ON CONFLICT(account) DO UPDATE SET beat=?",
            (acc, beat, beat),
        )
    store.connection.commit()
    return store, MessengerStore(store.connection)


class RegalosTiendaServerTests(unittest.TestCase):
    def _item(self, kind, sn, currency="Cash", prices=(100, 200, 300, 400), dates="ALL",
              condition="Default", avatar_class="Common", gender="1", sell=True):
        return {
            "kind": kind, "sn": sn, "server_sn": sn, "name": f"Item_{kind}_{sn}",
            "currency": currency, "prices": list(prices), "dates": dates,
            "condition": condition, "avatar_class": avatar_class, "gender": gender,
            "sell": sell, "minimum_level": 0, "max_quantity": 0, "bonus": False,
        }

    def test_regalar_y_pedir_moda_acc_set_y_general(self):
        store, messenger = _setup_stores()
        self.addCleanup(store.close)
        prices = {
            shop.key(1, 100): self._item(1, 100, "Cash", (100, 200, 300, 400)),
            shop.key(7, 200): self._item(7, 200, "Cash", (50, 100, 150, 200)),
            shop.key(8, 193): self._item(8, 193, "GMoney", (500, 500, 500, 500), dates="NoneDateType"),
            shop.key(9, 300): self._item(9, 300, "Cash", (200, 400, 600, 800)),
            shop.key(11, 5): self._item(11, 5, "Cash"),
            shop.key(12, 5): self._item(12, 5, "Cash"),
        }
        mails = mail.MailStore(store, messenger, prices=prices)
        with mock.patch.object(avatar_inventory, "owned_body_forms", lambda *_args: {"Form_00_Male"}):
            # Ropa (1), Acc (7), Set (9) de Cash -> Beat x10 y General (8) en GMoney: Pedir + Regalar funcionan.
            for kind, sn, dur, expected_cost in ((1, 100, 4, 4000), (7, 200, 4, 2000), (8, 193, 1, 500), (9, 300, 4, 8000)):
                before = store.profile(1)["beat"]
                wish_pkts, t_wish, _ = mails.add(1, _body_527(mail.WISH, b"Roberto", (kind, sn, dur, 2)))
                self.assertEqual((t_wish, wish_pkts[0]), (2, (mail.SC_MSN_ADDMAIL, bytes((mail.SENT,)))))
                gift_pkts, t_gift, notice = mails.add(1, _body_527(mail.GIFT, b"Roberto", (kind, sn, dur, 2)))
                self.assertEqual((t_gift, gift_pkts[0]), (2, (mail.SC_MSN_ADDMAIL, bytes((mail.SENT,)))))
                self.assertIsNotNone(notice)
                self.assertEqual(store.profile(1)["beat"], before - expected_cost)
            # Pareja (11) y Fam (12) NO se pueden pedir ni regalar desde la tienda.
            for kind in (11, 12):
                res_wish, _, _ = mails.add(1, _body_527(mail.WISH, b"Roberto", (kind, 5, 4, 2)))
                res_gift, _, _ = mails.add(1, _body_527(mail.GIFT, b"Roberto", (kind, 5, 4, 2)))
                self.assertEqual(res_wish, [(mail.SC_MSN_ADDMAIL, bytes((mail.ITEM_FAIL,)))])
                self.assertEqual(res_gift, [(mail.SC_MSN_ADDMAIL, bytes((mail.ITEM_FAIL,)))])

    def test_regalar_pedir_y_reclamar_jardin(self):
        store, messenger = _setup_stores()
        self.addCleanup(store.close)
        jardin = garden.GardenStore(store)
        mails = mail.MailStore(store, messenger, prices={})
        # Skin de Cash (presente en tienda de jardin): SN 4 (600/1200/2400/7200 Cash -> x10 Beat).
        cash_skin = next(sn for sn, it in garden.ITEMS.items() if it["type"] == garden.SKIN and it["currency"] == "Cash")
        cash_seed = next(sn for sn, it in garden.ITEMS.items() if it["type"] == garden.SEED and it["currency"] == "Cash" and it["level"] == 1)
        gmoney_pot = next(sn for sn, it in garden.ITEMS.items() if it["currency"] == "GMoney" and it["sell"])
        high_level = next((sn for sn, it in garden.ITEMS.items() if it["currency"] == "Cash" and it["level"] > 1), None)

        # Pedir y regalar Skin (duracion 1 = 1 dia) y Semilla (duracion 1).
        wish_pkts, target, _ = mails.add(1, _body_527(mail.WISH, b"Roberto", (mail.GARDEN, cash_skin, 1, 2)))
        self.assertEqual((target, wish_pkts[0]), (2, (mail.SC_MSN_ADDMAIL, bytes((mail.SENT,)))))
        cost_skin = shop.beat_price(garden.ITEMS[cash_skin]["prices"][0])
        before = store.profile(1)["beat"]
        gift_pkts, target, _ = mails.add(1, _body_527(mail.GIFT, b"Roberto", (mail.GARDEN, cash_skin, 1, 2)))
        self.assertEqual((target, gift_pkts[0], store.profile(1)["beat"]), (2, (mail.SC_MSN_ADDMAIL, bytes((mail.SENT,))), before - cost_skin))

        gift_seed, _, _ = mails.add(1, _body_527(mail.GIFT, b"Roberto", (mail.GARDEN, cash_seed, 1, 2)))
        self.assertEqual(gift_seed[0], (mail.SC_MSN_ADDMAIL, bytes((mail.SENT,))))

        # Objeto GMoney (bPresentEnable=No en tabla) o Basic rechazados tanto en WISH como en GIFT.
        self.assertEqual(mails.add(1, _body_527(mail.WISH, b"Roberto", (mail.GARDEN, gmoney_pot, 1, 2)))[0],
                         [(mail.SC_MSN_ADDMAIL, bytes((mail.ITEM_FAIL,)))])
        self.assertEqual(mails.add(1, _body_527(mail.GIFT, b"Roberto", (mail.GARDEN, gmoney_pot, 1, 2)))[0],
                         [(mail.SC_MSN_ADDMAIL, bytes((mail.ITEM_FAIL,)))])
        # Nivel de jardin insuficiente del destinatario rechazado en GIFT.
        if high_level is not None:
            self.assertEqual(mails.add(1, _body_527(mail.GIFT, b"Roberto", (mail.GARDEN, high_level, 1, 2)))[0],
                             [(mail.SC_MSN_ADDMAIL, bytes((mail.ITEM_FAIL,)))])
        # Reclamar (138 -> 139): Skin de 1 dia caduca, semilla queda permanente (expires == 0) y con state=2 (FREE).
        rows = store.connection.execute("SELECT id, item_sn FROM mail WHERE owner=2 AND type=?", (mail.GIFT,)).fetchall()
        for mail_id, sn in rows:
            [(_, payload)] = mails.take(2, struct.pack("<QI", mail_id, 0))
            self.assertEqual(payload[:2], bytes((mail.TAKEN, mail.GARDEN)))
            _uid, rec_sn, state, shown, _k64, _c_uid = struct.unpack_from("<IIBBQQ", payload, 2)
            self.assertEqual((rec_sn, state), (sn, garden.FREE))
            self.assertEqual(shown, shop.PERIOD_TIME if sn == cash_skin else shop.PERIOD_INFINITE)
        self.assertEqual(len(jardin.items(2)), 3)  # basic skin + skin regalada + semilla regalada


@unittest.skipUnless(EXE.is_file(), "sin el LoveRitmo.exe original")
class RegalosTiendaClienteTests(unittest.TestCase):
    def test_los_7_slots_llaman_a_puede_regalar_y_el_extra_arma_limpio(self):
        from cliente import sin_cash
        from herramientas import parches_cliente
        original = EXE.read_bytes()
        parcheado, cambios = sin_cash.install(original)
        inicio, fin = sin_cash.HUECO
        sitios_regalar = {int(c["address"], 16): c for c in cambios if int(c["address"], 16) in dict(sin_cash.REGALAR_SITIOS)}
        self.assertEqual(set(sitios_regalar), {va for va, _ in sin_cash.REGALAR_SITIOS})
        for va, cambio in sitios_regalar.items():
            despues = bytes.fromhex(cambio["after"])
            self.assertEqual(len(despues), 25)
            self.assertEqual(despues[:4], b"\x8b\x4e\x08\xe8")
            destino = va + 8 + struct.unpack_from("<i", despues, 4)[0]
            self.assertTrue(inicio <= destino < fin)
            self.assertEqual(despues[8:], b"\x85\xc0" + b"\x90" * 13 + b"\x75\x1e")
        # Comprueba que herramientas/parches_cliente.py incluye sin_cash sin solapes contra el exe real.
        img = parches_cliente.Imagen(original)
        for extra in parches_cliente.extras(original):
            if extra["nombre"] == "sin_cash":
                for va, antes, despues in extra["sitios"]:
                    self.assertEqual(img.leer(va, len(bytes.fromhex(antes))).hex(), antes)
                    self.assertEqual(len(antes), len(despues))


if __name__ == "__main__":
    unittest.main()
