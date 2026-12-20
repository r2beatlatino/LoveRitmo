"""Cupones retirados (#19 y 20-dic): ninguna fuente de premios del servidor entrega un cupon (tipo 15) ni un paquete
SP_ de descuento (8:389, 8:390, 8:491, 8:492), y la tienda no los vende. Los cupones que ya tiene un jugador se siguen
pudiendo usar (shop.py, coupon_uid)."""
import pathlib
import sys
import types
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

# Sin la instalacion del juego: progression lee data/levels.json, que se genera en cada PC (como test_private_server).
if "servidor.juego.progression" not in sys.modules:
    try:
        import servidor.juego.progression  # noqa: F401
    except FileNotFoundError:
        stub = types.ModuleType("servidor.juego.progression")
        stub.LEVEL_XP = {level: level * 100 for level in range(1, 100)}
        stub.experience_for_level = lambda level, experience: max(experience, 0)
        sys.modules["servidor.juego.progression"] = stub

from servidor.juego import attendance, random_boxes, shop

PAQUETES_DE_CUPON = {389, 390, 491, 492}


def premios(valor, camino="", vistos=None):
    """(camino, (tipo, sn)) de cada tupla que empieza con dos enteros, en cualquier estructura anidada."""
    vistos = set() if vistos is None else vistos
    if id(valor) in vistos:
        return
    vistos.add(id(valor))
    if isinstance(valor, dict):
        for k, v in valor.items():
            yield from premios(v, f"{camino}[{k!r}]", vistos)
    elif isinstance(valor, (tuple, list)):
        if len(valor) >= 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in valor[:2]):
            yield camino, (valor[0], valor[1])
        for i, v in enumerate(valor):
            yield from premios(v, f"{camino}[{i}]", vistos)


class CuponesRetiradosTests(unittest.TestCase):
    def test_la_tienda_no_los_vende(self):
        self.assertTrue({435, 460} | PAQUETES_DE_CUPON <= shop.RETIRED_GENERAL_SNS)

    def test_ningun_premio_es_un_cupon(self):
        fuentes = {"attendance.EVENT_REWARDS": attendance.EVENT_REWARDS, "attendance.STAMP_TIERS": attendance.STAMP_TIERS}
        for nombre, valor in vars(random_boxes).items():
            # _STARBOX_FIXED dice en que se abre cada paquete (tambien uno que un jugador ya tenga): no es una fuente.
            if nombre != "_STARBOX_FIXED" and isinstance(valor, (dict, tuple, list)):
                fuentes[f"random_boxes.{nombre}"] = valor
        malos = []
        for fuente, valor in fuentes.items():
            for camino, (tipo, sn) in premios(valor):
                if (tipo == 8 and sn in PAQUETES_DE_CUPON) or tipo == shop.COUPON_ITEM:
                    malos.append(f"{fuente}{camino} = ({tipo}, {sn})")
        self.assertEqual(malos, [])

    def test_el_buscador_encuentra_un_cupon(self):
        # el control al reves: con un cupon escondido en una estructura anidada, lo encuentra
        hallados = list(premios({"dia": {"All": (8, 389, 1)}, "caja": ((0, 100, 1), (15, 12, 4))}))
        self.assertIn((8, 389), [p for _, p in hallados])
        self.assertIn((15, 12), [p for _, p in hallados])


if __name__ == "__main__":
    unittest.main()
