"""Combinacion «Lala Jackpot» (2015 -> 2016): tabla de premios, catalizador y gasto del inventario."""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import random
import struct
import time
import unittest
from unittest import mock

from servidor.juego import lala_jackpot as jackpot
from servidor.juego import random_boxes, shop
from servidor.juego.characters import CharacterStore
from servidor.juego import mail as mail_module
from servidor.juego.mail import MailStore
from servidor.juego.messenger import MessengerStore
from servidor.juego.shop_catalog import catalog, key

BASE_CLOTHES = (11, 12, 13, 14, 15)
JACKPOT_UID, CATALYST_UID, MATERIAL_A, MATERIAL_B = 9001, 9002, 9003, 9004


def cuenta_de_prueba():
    store = CharacterStore(":memory:")
    store.create(b"Tester".ljust(20, b"\x00") + struct.pack("<5I", *BASE_CLOTHES), account=1)
    return store


def guardar(store, uid, kind, sn, quantity=1, expires=0):
    store.connection.execute("INSERT INTO character_shop_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                             (uid, 1, kind, sn, 4, expires, 1000, 0, "beats", quantity))
    store.connection.commit()


def cuerpo_2015(materiales, lalas, catalyst_uid=CATALYST_UID, jackpot_uid=JACKPOT_UID):
    cuerpo = bytes((len(materiales),))
    for kind, uid in materiales:
        cuerpo += struct.pack("<BI", kind, uid)
    return cuerpo + struct.pack("<BII", lalas, catalyst_uid, jackpot_uid)


class TablaTests(unittest.TestCase):
    def test_el_tope_no_cobra_catalizadores_de_mas(self):
        self.assertEqual(jackpot.usadas(15), jackpot.CATALIZADOR_MAX)
        self.assertEqual(jackpot.usadas(-3), 0)
        self.assertEqual(jackpot.multiplicador(15), jackpot.multiplicador(jackpot.CATALIZADOR_MAX))

    def test_cada_lala_suma_menos_que_la_anterior(self):
        saltos = [jackpot.multiplicador(n + 1) - jackpot.multiplicador(n) for n in range(jackpot.CATALIZADOR_MAX)]
        self.assertTrue(all(s > 0 for s in saltos), saltos)
        self.assertEqual(saltos, sorted(saltos, reverse=True), saltos)

    def test_sin_catalizador_la_criatura_sigue_saliendo(self):
        # La condicion acordada: dificil, pero nunca imposible.
        pesos = dict(jackpot.pool(0))
        self.assertGreater(pesos["criatura"], 0)
        por_casilla = pesos["criatura"] / sum(pesos.values())
        self.assertAlmostEqual(1 - (1 - por_casilla) ** jackpot.PREMIOS, 0.0149, places=3)

    def test_el_catalizador_sube_la_criatura(self):
        def por_tirada(n):
            pesos = dict(jackpot.pool(n))
            return 1 - (1 - pesos["criatura"] / sum(pesos.values())) ** jackpot.PREMIOS
        self.assertAlmostEqual(por_tirada(5), 0.083, places=2)
        self.assertLess(por_tirada(0), por_tirada(5))
        self.assertLess(por_tirada(5), por_tirada(10))

    def test_los_puntos_salen_del_precio_y_no_de_la_rareza(self):
        # A proposito: nadie deberia quemar una pieza Rare aqui para ganar dias.
        self.assertEqual(jackpot.puntos_material({"currency": "GMoney", "fixed": 99999}), 0)
        self.assertEqual(jackpot.puntos_material({"currency": "Cash", "fixed": 400}), 1)
        self.assertEqual(jackpot.puntos_material({"currency": "Cash", "fixed": 1200}), 2)
        self.assertEqual(jackpot.puntos_material({"currency": "Cash", "fixed": 1600}), 3)
        self.assertEqual(jackpot.puntos_material(None), 0)

    def test_mas_puntos_mas_dias(self):
        treinta = [dict(jackpot.pesos_duracion(p))[3] for p in (0, 4, 7, 12)]
        self.assertEqual(treinta, sorted(treinta))
        for puntos in (0, 4, 7, 12):
            self.assertNotIn(jackpot.PERMANENTE, dict(jackpot.pesos_duracion(puntos)))


@unittest.skipUnless(bool(catalog()), "sin catalogo del juego")
class SorteoTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalog()
        self.form = "Form_01_Female"

    def premios(self, catalizadores=10, puntos=12, excluidos=(), vueltas=400):
        rng = random.Random(1234)
        salida = []
        for _ in range(vueltas):
            salida += jackpot.roll(catalizadores, puntos, self.cat, self.form, excluidos, rng)
        return salida

    def test_el_anillo_y_la_criatura_salen_siempre_permanentes(self):
        raros = [p for p in self.premios() if p[0] == jackpot.TIPO_ACCESORIO]
        self.assertTrue(raros, "con 10 catalizadores y 2000 casillas tenia que salir alguno")
        self.assertEqual({duracion for _, _, duracion in raros}, {jackpot.PERMANENTE})

    def test_lo_que_caduca_nunca_sale_permanente(self):
        salas_vip = set(random_boxes._VIP_ROOMS)
        por_dias = [p for p in self.premios()
                    if p[0] == jackpot.TIPO_PAREJA or (p[0], p[1]) in salas_vip]
        self.assertTrue(por_dias, "tenian que salir joyas, fondos o salas VIP")
        self.assertEqual({duracion for _, _, duracion in por_dias} - {1, 2, 3}, set())

    def test_las_piezas_raras_son_del_cuerpo_del_jugador(self):
        for kind, sn, _ in self.premios():
            if kind == jackpot.TIPO_ACCESORIO:
                self.assertEqual(self.cat[key(kind, sn)]["avatar_class"], self.form)
                self.assertIn(self.cat[key(kind, sn)]["part"], (jackpot.PARTE_ANILLO, jackpot.PARTE_CRIATURA))

    def test_no_reparte_piezas_agotadas(self):
        # La tienda ya no las vende (SoldOut): regalarlas para siempre las volveria a poner en juego.
        self.assertEqual({self.cat[key(kind, sn)]["condition"] for kind, sn, _ in self.premios(vueltas=2000)
                          if kind == jackpot.TIPO_ACCESORIO}, {"Default"})

    def test_no_sortea_una_joya_que_ya_tiene_para_siempre(self):
        todas = {(jackpot.TIPO_PAREJA, sn) for sn, _ in jackpot.JOYAS}
        salida = self.premios(excluidos=todas)
        joyas = {sn for kind, sn, _ in salida if kind == jackpot.TIPO_PAREJA and (kind, sn) in todas}
        self.assertEqual(joyas, set())

    def test_una_misma_tirada_no_repite_lo_que_caduca(self):
        """Con max_quantity = 1, la segunda copia en la misma tirada seria un premio muerto.

        Las cinco casillas se fuerzan a la misma categoria: con las probabilidades de verdad un
        repetido es demasiado raro para que una prueba lo pille, y pasaria con el fallo puesto.
        """
        for categoria, tipos in (("joya", (jackpot.TIPO_PAREJA,)),
                                 ("fondo", (jackpot.TIPO_PAREJA,)),
                                 ("vip", (8,)),
                                 ("anillo", (jackpot.TIPO_ACCESORIO,))):
            with self.subTest(categoria=categoria), mock.patch.object(
                    jackpot, "pool", return_value=((categoria, 1),)):
                for semilla in range(25):
                    premios = jackpot.roll(10, 12, self.cat, self.form, (), random.Random(semilla))
                    repetidos = [(k, sn) for k, sn, _ in premios if k in tipos]
                    self.assertEqual(len(repetidos), len(set(repetidos)),
                                     f"{categoria}, semilla {semilla}: {repetidos}")

    def test_una_sala_vip_que_ya_tiene_no_se_vuelve_a_sortear(self):
        todas = set(random_boxes._VIP_ROOMS)
        salida = self.premios(excluidos=todas)
        self.assertEqual({(k, sn) for k, sn, _ in salida} & todas, set())

    def test_siempre_devuelve_cinco_premios(self):
        # Incluso sin catalogo ni cuerpo: las casillas que no tienen premio caen en Beat.
        self.assertEqual(len(jackpot.roll(0, 0, None, None, (), random.Random(5))), jackpot.PREMIOS)
        self.assertEqual(len(jackpot.roll(10, 12, self.cat, self.form, (), random.Random(5))), jackpot.PREMIOS)


class PaqueteTests(unittest.TestCase):
    def test_el_2015_se_descompone(self):
        cuerpo = cuerpo_2015([(1, 70), (7, 71)], 3)
        self.assertEqual(len(cuerpo), 5 * 2 + 10)
        materiales, lalas, cat_uid, box_uid = shop._combination_request(cuerpo)
        self.assertEqual(materiales, [(1, 70), (7, 71)])
        self.assertEqual((lalas, cat_uid, box_uid), (3, CATALYST_UID, JACKPOT_UID))

    def test_un_cuerpo_que_no_cuadra_se_rechaza(self):
        self.assertIsNone(shop._combination_request(b""))
        self.assertIsNone(shop._combination_request(b"\x05" + bytes(9)))
        self.assertIsNone(shop._combination_request(cuerpo_2015([(1, 70)], 0) + b"\x00"))


@unittest.skipUnless(bool(catalog()), "sin catalogo del juego")
class CombinarTests(unittest.TestCase):
    def setUp(self):
        self.store = cuenta_de_prueba()
        self.addCleanup(self.store.close)
        self.mail = MailStore(self.store, MessengerStore(self.store.connection), prices=catalog())
        guardar(self.store, JACKPOT_UID, 8, jackpot.JACKPOT_SN)
        guardar(self.store, CATALYST_UID, 8, jackpot.CATALYST_SN, quantity=12)
        guardar(self.store, MATERIAL_A, 1, 1)
        guardar(self.store, MATERIAL_B, 1, 2)

    def quedan(self, uid):
        fila = self.store.connection.execute(
            "SELECT quantity FROM character_shop_items WHERE uid=? AND account=1", (uid,)).fetchone()
        return fila[0] if fila else 0

    def combinar(self, materiales=((1, MATERIAL_A), (1, MATERIAL_B)), lalas=12):
        return shop.combine_items(self.store, cuerpo_2015(list(materiales), lalas), account=1,
                                  mail=self.mail, rng=random.Random(99))

    def test_una_combinacion_gasta_todo_y_contesta_cinco_premios(self):
        packets, detail = self.combinar()
        self.assertEqual(detail["result"], "combinado")
        self.assertEqual(len(detail["rewards"]), jackpot.PREMIOS)
        identifier, payload = packets[0]
        self.assertEqual(identifier, shop.SC_ANS_COMBINATION)
        self.assertEqual(payload[0], 1)
        self.assertEqual(len(payload), 1 + 5 * jackpot.PREMIOS)   # 26 B, como espera 0x4d6e9f
        self.assertEqual((self.quedan(JACKPOT_UID), self.quedan(MATERIAL_A), self.quedan(MATERIAL_B)), (0, 0, 0))

    def test_las_lala_de_mas_se_quedan_en_el_inventario(self):
        _, detail = self.combinar(lalas=12)
        self.assertEqual(detail["catalysts"], jackpot.CATALIZADOR_MAX)
        self.assertEqual(self.quedan(CATALYST_UID), 12 - jackpot.CATALIZADOR_MAX)

    def test_el_cliente_recibe_la_cantidad_que_queda(self):
        # 105 de un uid que ya tiene: le cambia la cantidad (0x00467b1f). Lo que se acaba va con su 128.
        packets, _ = self.combinar(lalas=12)
        compras = [body for identifier, body in packets if identifier == shop.SC_ITEM_BUY]
        self.assertEqual([(struct.unpack_from("<I", b, 2)[0], struct.unpack_from("<I", b, 39)[0]) for b in compras],
                         [(CATALYST_UID, 12 - jackpot.CATALIZADOR_MAX)])
        borrados = [struct.unpack_from("<I", body, 3)[0] for identifier, body in packets
                    if identifier == shop.SC_ITEM_DELETE and len(body) == 7]
        self.assertEqual(borrados, [MATERIAL_A, MATERIAL_B, JACKPOT_UID])

    def test_sin_lala_magica_tambien_se_puede_combinar(self):
        _, detail = self.combinar(lalas=0)
        self.assertEqual((detail["result"], detail["catalysts"]), ("combinado", 0))
        self.assertEqual(self.quedan(CATALYST_UID), 12)

    def test_con_un_solo_material_no_se_toca_nada(self):
        packets, detail = self.combinar(materiales=((1, MATERIAL_A),))
        self.assertEqual(detail["result"], "faltan_materiales")
        self.assertEqual(packets, [(shop.SC_ANS_COMBINATION, b"\x00")])
        self.assertEqual((self.quedan(JACKPOT_UID), self.quedan(MATERIAL_A)), (1, 1))

    def test_un_material_que_no_es_suyo_no_gasta_la_caja(self):
        packets, detail = self.combinar(materiales=((1, MATERIAL_A), (1, 777777)))
        self.assertEqual(detail["result"], "material_invalido")
        self.assertEqual(packets, [(shop.SC_ANS_COMBINATION, b"\x00")])
        self.assertEqual((self.quedan(JACKPOT_UID), self.quedan(CATALYST_UID)), (1, 12))

    def test_sin_el_416_no_hay_combinacion(self):
        self.store.connection.execute("DELETE FROM character_shop_items WHERE uid=?", (JACKPOT_UID,))
        self.store.connection.commit()
        _, detail = self.combinar()
        self.assertEqual(detail["result"], "sin_lala_jackpot")
        self.assertEqual(self.quedan(MATERIAL_A), 1)

    def test_una_joya_que_ya_tiene_por_dias_no_se_vuelve_a_sortear(self):
        # Las joyas solo se venden por dias (dates A|B|C), asi que mirar solo las permanentes no
        # habria filtrado ninguna: hay que mirar las que tiene vigentes.
        joya = jackpot.JOYAS[0][0]
        guardar(self.store, 9100, jackpot.TIPO_PAREJA, joya, expires=int(time.time()) + 86400)
        with mock.patch.object(jackpot, "roll", wraps=jackpot.roll) as sorteo:
            self.combinar()
        excluidos = sorteo.call_args.args[4]
        self.assertIn((jackpot.TIPO_PAREJA, joya), excluidos)

    def test_lo_del_jardin_no_sirve_de_material(self):
        # Una maceta colocada con su semilla: gastarlas dejaba el tiesto apuntando a objetos que ya no existen.
        guardar(self.store, 7001, 0x11, 6)
        guardar(self.store, 7002, 0x11, 35)
        antes = self.store.connection.execute("SELECT uid, quantity FROM character_shop_items ORDER BY uid").fetchall()
        packets, detail = shop.combine_items(self.store, cuerpo_2015([(0x11, 7001), (0x11, 7002)], 0), 1)
        self.assertEqual((packets, detail["result"]), ([(2016, b"\x00")], "material_de_otro_tipo"))
        self.assertEqual(self.store.connection.execute(
            "SELECT uid, quantity FROM character_shop_items ORDER BY uid").fetchall(), antes)

    def test_lo_que_lleva_puesto_no_se_puede_combinar(self):
        # Igual que borrar (127) y vender (198): si no, el jugador destruye el cuerpo que lleva puesto
        # o su anillo de pareja metiendolos como material.
        guardar(self.store, 9200, 8, 500)
        self.store.connection.execute(
            "INSERT OR REPLACE INTO character_equipment_extra VALUES (1, 9200, 0, ?)", (bytes(4),))
        self.store.connection.commit()
        packets, detail = self.combinar(materiales=((1, MATERIAL_A), (8, 9200)))
        self.assertEqual(detail["result"], "material_puesto")
        self.assertEqual(packets, [(shop.SC_ANS_COMBINATION, b"\x00")])
        self.assertEqual((self.quedan(9200), self.quedan(JACKPOT_UID), self.quedan(MATERIAL_A)), (1, 1, 1))

    def test_cada_tipo_de_premio_se_puede_cobrar_del_buzon(self):
        """Lo que el sorteo produce tiene que poder recogerse: si no, el premio se pierde en el buzon."""
        cat = catalog()
        anillo = jackpot._raros(cat, "Form_01_Female", jackpot.PARTE_ANILLO)[0]
        criatura = jackpot._raros(cat, "Form_01_Female", jackpot.PARTE_CRIATURA)[0]
        fondo = jackpot._fondos(cat, ())[0]
        casos = {
            "beat": (jackpot.TIPO_BEAT, 20000, jackpot.SIN_CADUCIDAD),
            "exp": (jackpot.TIPO_EXP, 12000, jackpot.SIN_CADUCIDAD),
            "corazones": (jackpot.TIPO_CORAZONES, 50, jackpot.SIN_CADUCIDAD),
            "joya": (jackpot.TIPO_PAREJA, jackpot.JOYAS[0][0], 2),
            "fondo": (fondo[0], fondo[1], 2),
            "vip": random_boxes._VIP_ROOMS[0] + (2,),
            "anillo": anillo + (jackpot.PERMANENTE,),
            "criatura": criatura + (jackpot.PERMANENTE,),
        }
        for nombre, (kind, sn, duracion) in casos.items():
            with self.subTest(premio=nombre):
                self.mail.system_mail(1, jackpot.MAIL_TITLE, jackpot.MAIL_TEXT, kind, sn, duracion)
                correo = self.store.connection.execute(
                    "SELECT id FROM mail ORDER BY id DESC LIMIT 1").fetchone()[0]
                # El Beat, la experiencia y los corazones contestan tambien con el 136 del saldo.
                respuesta = self.mail.take(1, struct.pack("<QI", correo, 0))
                payload = respuesta[0][1]
                self.assertNotEqual(payload[0], mail_module.TAKE_FAILED,
                                    f"el premio {nombre} ({kind}:{sn}, duracion {duracion}) no se puede cobrar")

    def test_los_premios_llegan_por_correo(self):
        packets, detail = self.combinar()
        correos = [p for p in packets if p[0] not in (shop.SC_ANS_COMBINATION, shop.SC_ITEM_DELETE,
                                                      shop.SC_ITEM_BUY)]
        self.assertEqual(len(correos), jackpot.PREMIOS)


if __name__ == "__main__":
    unittest.main()
