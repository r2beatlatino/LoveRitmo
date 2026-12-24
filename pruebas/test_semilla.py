"""La semilla de cada cancion no puede dejar en 0 el generador de un personaje: el cliente se congela."""
import unittest
from unittest import mock

from cliente.client_rng import ClientRandom
from servidor.juego import semilla


class SemillaTests(unittest.TestCase):
    # La que congelo a seis clientes el 24-dic: el sorteo numero 26 sale 0.
    MALA = 0x57A1CCB6

    def test_la_semilla_del_cuelgue_da_cero_en_el_sorteo_26(self):
        generador = ClientRandom(self.MALA)
        self.assertEqual([i for i in range(1, 101) if generador.rand(10000) == 0], [26])
        self.assertFalse(semilla.segura(self.MALA))

    def test_un_personaje_sembrado_con_cero_repite_siempre(self):
        generador = ClientRandom(0)
        self.assertEqual({generador.rand(3) for _ in range(2000)}, {0})

    def test_nueva_descarta_las_malas(self):
        buena = next(x for x in range(1, 1000) if semilla.segura(x))
        with mock.patch.object(semilla.secrets, "randbelow", side_effect=[self.MALA - 1, buena - 1]) as sorteo:
            self.assertEqual(semilla.nueva(), buena)
        self.assertEqual(sorteo.call_count, 2)

    def test_las_nuevas_nunca_siembran_un_cero(self):
        for _ in range(20):
            generador = ClientRandom(semilla.nueva())
            self.assertTrue(all(generador.rand(10000) for _ in range(semilla.SORTEOS_REVISADOS)))


if __name__ == "__main__":
    unittest.main()
