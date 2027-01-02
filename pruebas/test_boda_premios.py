# -*- coding: utf-8 -*-
"""Premios de la boda: corazones para los presentes y un ramo para un invitado (ceremonia.py)."""
import struct
import unittest
from unittest import mock

from servidor.juego import ceremonia
from servidor.juego.characters import CharacterStore
from servidor.juego.couple import CoupleStore


class SalaFalsa:
    def __init__(self, cuentas):
        self.cuentas = cuentas

    def members(self):
        return [mock.Mock(account=cuenta) for cuenta in self.cuentas]


class SalasFalsas:
    """room_of/members como los usa couple_notice para mandar la ceremonia."""

    def __init__(self, por_cuenta):
        self.por_cuenta = por_cuenta

    def room_of(self, cuenta):
        return self.por_cuenta.get(cuenta)


class PremiosDeBodaTests(unittest.TestCase):
    def setUp(self):
        self.store = CharacterStore(":memory:")
        for cuenta, nombre in ((1, b"Alicia"), (2, b"Roberto"), (3, b"Carla"), (4, b"Dani")):
            self.store.create(nombre.ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), cuenta)
        self.couples = CoupleStore(self.store.connection)
        self.couples.propose(1, 2)
        self.couples.answer(2, 1, True)
        self.couples.marry(1, 1)
        self.info = self.couples.couple_of(1)
        self.enviados = []
        self.mail = mock.Mock()
        self.mail.system_mail.side_effect = (
            lambda owner, title, text, kind, sn, duration:
            self.enviados.append((owner, kind, sn, duration)) or (526, b"correo"))
        # Los dos novios en la misma sala, con dos invitados mirando.
        sala = SalaFalsa([1, 2, 3, 4])
        self.rooms = SalasFalsas({1: sala, 2: sala})

    def corazones(self, cuenta):
        return self.store.profile(cuenta)["hearts"]

    def test_todos_los_presentes_reciben_corazones(self):
        antes = {c: self.corazones(c) for c in (1, 2, 3, 4)}
        detalle, avisos = ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        self.assertEqual(detalle["premiados"], 4, "tienen que cobrar los novios y los dos invitados")
        self.assertEqual(detalle["corazones"], ceremonia.CORAZONES_POR_BODA)
        for cuenta in (1, 2, 3, 4):
            self.assertEqual(self.corazones(cuenta), antes[cuenta] + ceremonia.CORAZONES_POR_BODA)
        # A cada uno le llega su saldo (136) para que los vea sin volver a entrar
        saldos = [cuenta for cuenta, paquetes in avisos if any(p[0] == 136 for p in paquetes)]
        self.assertEqual(sorted(saldos), [1, 2, 3, 4])

    def test_la_boda_solo_se_premia_una_vez(self):
        """Los dos novios avisan del fin de la ceremonia: el segundo aviso no debe pagar otra vez."""
        ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        antes = self.corazones(3)
        detalle, avisos = ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        self.assertTrue(detalle["repetida"])
        self.assertEqual(detalle["premiados"], 0)
        self.assertEqual(avisos, [])
        self.assertEqual(self.corazones(3), antes)

    def test_el_ramo_le_toca_a_un_invitado_y_nunca_a_los_novios(self):
        with mock.patch("servidor.juego.avatar_inventory.character_form", return_value="Form_00_Female"):
            detalle, _ = ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        self.assertIn(detalle["ramo"], (3, 4), "el ramo lo lanzan los novios, no se lo quedan")
        self.assertIn(detalle["ramo_sn"], ceremonia.RAMOS_POR_CUERPO["Form_00_Female"])
        self.assertEqual(len(self.enviados), 1)
        owner, kind, sn, duracion = self.enviados[0]
        self.assertEqual(owner, detalle["ramo"])
        self.assertEqual(kind, ceremonia.KIND_ACCESORIO)
        self.assertEqual(duracion, ceremonia.DURACION_DEL_RAMO)

    def test_el_ramo_dura_unos_dias_y_no_para_siempre(self):
        """4 seria ilimitado en el correo; el ramo tiene que caducar."""
        self.assertIn(ceremonia.DURACION_DEL_RAMO, (1, 2, 3))

    def test_sin_invitados_no_hay_ramo_pero_los_novios_cobran(self):
        self.rooms = SalasFalsas({1: SalaFalsa([1, 2]), 2: SalaFalsa([1, 2])})
        detalle, _ = ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        self.assertEqual(detalle["premiados"], 2)
        self.assertIsNone(detalle["ramo"])
        self.assertEqual(self.enviados, [])

    def test_una_pareja_sin_casar_no_reparte_nada(self):
        self.couples.propose(3, 4)
        self.couples.answer(4, 3, True)
        novia = self.couples.couple_of(3)
        detalle, avisos = ceremonia.premiar(self.store, self.mail, self.rooms, novia)
        self.assertEqual((detalle["premiados"], avisos), (0, []))

    def test_sin_pareja_no_revienta(self):
        self.assertEqual(ceremonia.premiar(self.store, self.mail, self.rooms, None)[1], [])

    def test_cada_cuerpo_tiene_sus_dos_ramos(self):
        """Un personaje solo puede ponerse el ramo de su forma: las ocho tienen que estar."""
        self.assertEqual(len(ceremonia.RAMOS_POR_CUERPO), 8)
        for forma, ramos in ceremonia.RAMOS_POR_CUERPO.items():
            self.assertTrue(forma.startswith("Form_0"))
            self.assertEqual(len(ramos), 2)
            with mock.patch("servidor.juego.avatar_inventory.character_form", return_value=forma):
                self.assertIn(ceremonia.ramo_para(self.store, 3), ramos)

    def test_si_no_se_sabe_el_cuerpo_no_se_regala_un_ramo_que_no_sirve(self):
        with mock.patch("servidor.juego.avatar_inventory.character_form", return_value=None):
            self.assertIsNone(ceremonia.ramo_para(self.store, 3))
            detalle, _ = ceremonia.premiar(self.store, self.mail, self.rooms, self.info)
        self.assertIsNone(detalle["ramo"])
        self.assertEqual(self.enviados, [])


if __name__ == "__main__":
    unittest.main()
