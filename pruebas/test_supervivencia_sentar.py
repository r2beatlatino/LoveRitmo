"""Sobrevivencia en equipo (8): el WOW grupal sienta a un rival y el marcador cuenta rondas.

Regla del propio cliente, en su version de mision (CMissionTeamSurvivalLogic, 0x00940310); en red la decide el servidor
y el cliente solo aplica el 180 (0x008b8133). Por secuencia:

- WOW grupal: todos los de pie de un equipo sacan WOW. Sienta al rival de pie con menos puntos (0x00929529) y, si
  empatan, al de puesto mas bajo (0x00940850).
- Si los dos equipos lo hacen se sienta uno de cada uno, salvo que a cada uno le quede uno de pie (0x00940824).
- Equipo entero sentado: fin de ronda (h0 = 2), +1 al ganador en el marcador y todos de pie (0x00940c7b).

No necesitan las tablas ni el juego.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import struct
import time
import unittest

from pruebas import test_gameplay_competitivos as comp
from pruebas import test_private_server as base
from servidor.juego import room_runtime

WOW, BIEN, NORMAL, MAL, UY = 4, 3, 2, 1, 0


def cabecera(body):
    """(h0, rondas rojo, rondas azul, puestos y estados de los registros)."""
    records = [(body[12 + 17 * i], body[12 + 17 * i + 16]) for i in range(body[11])]
    return body[0], body[9], body[10], records


class Sentar(comp.SalaSinRed):
    def setUp(self):
        self.sequence = 0

    def jugar(self, session, judges, values=None):
        """Una secuencia: cada puesto de `judges` manda su 179. Devuelve los paquetes que salen."""
        self.sequence += 1
        packets = []
        for slot, judge in judges.items():
            value = (values or {}).get(slot, 100)
            body = struct.pack("<IHhHBf", value, 0, 3, self.sequence, judge, 1.5)
            packets += session.handle(179, body, slot=slot)
        return packets

    def sentados(self, session):
        return sorted(session.mode_state["seated"])

    # --- 1 contra 1 -----------------------------------------------------------------------------------------------
    def test_1c1_wow_contra_bien_sienta_al_azul_y_gana_la_ronda_el_rojo(self):
        session = self.empezar(self.sala(8))          # puesto 0 rojo, puesto 1 azul
        client = comp.ClienteSobrevivencia(session.teams)
        packets = self.jugar(session, {0: WOW, 1: BIEN})
        self.assertEqual(len(packets), 1)
        self.assertEqual(cabecera(packets[0][1]), (2, 1, 0, [(0, 1), (1, 2)]))     # 1-0 y fin de ronda
        client.receive(packets)
        self.assertEqual((client.rounds, client.alive), ({1: 1, 2: 0}, {0, 1}))
        self.assertEqual(self.sentados(session), [])     # todos de pie para la ronda siguiente

    def test_1c1_los_dos_wow_o_ninguno_no_cambia_nada(self):
        session = self.empezar(self.sala(8))
        for judges in ({0: WOW, 1: WOW}, {0: BIEN, 1: MAL}, {0: UY, 1: UY}):
            (_, body), = self.jugar(session, judges)
            self.assertEqual(cabecera(body), (0, 0, 0, [(0, 1), (1, 1)]), judges)

    def test_el_marcador_cuenta_rondas_y_no_wow(self):
        session = self.empezar(self.sala(8))
        for _ in range(3):
            self.jugar(session, {0: WOW, 1: WOW})
        self.jugar(session, {0: BIEN, 1: WOW})
        (_, body), = self.jugar(session, {0: WOW, 1: NORMAL})
        self.assertEqual(body[9:11], b"\x01\x01")

    # --- equipos --------------------------------------------------------------------------------------------------
    def test_4c4_wow_grupal_sienta_al_rival_de_menos_puntos(self):
        session = self.empezar(self.sala(8, 8))       # pares rojos, impares azules
        values = {slot: 100 for slot in range(8)}
        values[4] = 10                                # el rojo con menos puntos
        judges = {slot: (WOW if slot % 2 else BIEN) for slot in range(8)}
        (_, body), = self.jugar(session, judges, values)
        h0, red, blue, records = cabecera(body)
        self.assertEqual((h0, red, blue), (0, 0, 0))  # sentar no suma al marcador: solo la ronda
        self.assertEqual([slot for slot, state in records if state == 2], [4])
        self.assertEqual(self.sentados(session), [4])

    def test_empate_de_puntos_sienta_al_puesto_mas_bajo(self):
        session = self.empezar(self.sala(8, 8))
        (_, body), = self.jugar(session, {slot: (WOW if slot % 2 else MAL) for slot in range(8)})
        self.assertEqual([slot for slot, state in cabecera(body)[3] if state == 2], [0])

    def test_sin_wow_de_todos_no_hay_wow_grupal(self):
        session = self.empezar(self.sala(8, 8))
        judges = {slot: (WOW if slot % 2 else BIEN) for slot in range(8)}
        judges[7] = BIEN
        (_, body), = self.jugar(session, judges)
        self.assertEqual([state for _, state in cabecera(body)[3]], [1] * 8)

    def test_los_dos_wow_grupal_sientan_a_uno_de_cada_equipo(self):
        session = self.empezar(self.sala(8, 8))
        client = comp.ClienteSobrevivencia(session.teams)
        packets = self.jugar(session, dict.fromkeys(range(8), WOW))
        self.assertEqual(self.sentados(session), [0, 1])
        # 0x008b84a3: con caidos de los dos equipos el cliente solo lanza el efecto, sin juicios.
        self.assertEqual(client.receive(packets), [])
        self.assertEqual(client.alive, set(range(2, 8)))

    def test_solo_cuentan_los_de_pie_y_el_sentado_no_hace_falta(self):
        session = self.empezar(self.sala(8, 4))       # rojos 0 y 2, azules 1 y 3
        self.jugar(session, {0: BIEN, 2: BIEN, 1: WOW, 3: WOW})
        self.assertEqual(self.sentados(session), [0])
        # El rojo sentado saca WOW y no cuenta; el otro rojo, solo, es WOW grupal y sienta a un azul. Se decide sin
        # esperar al sentado.
        self.sequence += 1
        note = lambda slot, judge: session.handle(179, struct.pack("<IHhHBf", 100, 0, 3, self.sequence, judge, 1.5), slot=slot)
        self.assertEqual(note(2, WOW) + note(1, MAL), [])
        (_, body), = note(3, BIEN)
        self.assertEqual([slot for slot, state in cabecera(body)[3] if state == 2], [1])
        self.assertEqual(self.sentados(session), [0, 1])
        # La nota del sentado llega despues: se ve, sin decidir nada.
        (_, body), = note(0, WOW)
        self.assertEqual(struct.unpack_from("<h", body, 12 + 7)[0], -1)    # baile -1: no le corta la animacion

    def test_uno_de_pie_en_cada_equipo_y_los_dos_wow_no_sienta_a_nadie(self):
        session = self.empezar(self.sala(8, 8))
        session.mode_state["seated"].update({0, 2, 4, 1, 3, 5})        # quedan el rojo 6 y el azul 7
        (_, body), = self.jugar(session, {6: WOW, 7: WOW})
        self.assertEqual(cabecera(body), (0, 0, 0, [(6, 1), (7, 1)]))

    def test_dos_contra_uno_y_los_dos_wow_grupal_gana_el_rojo(self):
        session = self.empezar(self.sala(8, 8))
        session.mode_state["seated"].update({0, 2, 1, 3, 5})           # rojos 4 y 6 de pie, azul 7 de pie
        (_, body), = self.jugar(session, {4: WOW, 6: WOW, 7: WOW})
        h0, red, blue, records = cabecera(body)
        self.assertEqual((h0, red, blue), (2, 1, 0))
        self.assertEqual(sorted(slot for slot, state in records if state == 2), [4, 7])
        self.assertEqual(self.sentados(session), [])

    def test_ronda_completa_en_4c4(self):
        session = self.empezar(self.sala(8, 8))
        client = comp.ClienteSobrevivencia(session.teams)
        for turn in range(4):
            standing = [s for s in range(8) if s not in session.mode_state["seated"]]
            packets = self.jugar(session, {s: (WOW if s % 2 else BIEN) for s in standing})
            client.receive(packets)
            if turn < 3:
                self.assertEqual(len(client.alive), 7 - turn)
        self.assertEqual(cabecera(packets[0][1])[:3], (2, 0, 1))
        self.assertEqual((client.rounds, client.alive), ({1: 0, 2: 1}, set(range(8))))

    # --- tiempos, bots y salidas ----------------------------------------------------------------------------------
    def test_un_sentado_adelantado_no_cierra_la_de_los_de_pie(self):
        session = self.empezar(self.sala(8, 4))       # rojos 0 y 2, azules 1 y 3
        self.jugar(session, {0: BIEN, 2: BIEN, 1: WOW, 3: WOW})
        self.assertEqual(self.sentados(session), [0])
        self.sequence += 1
        note = lambda slot, judge, seq: session.handle(179, struct.pack("<IHhHBf", 100, 0, 3, seq, judge, 1.5), slot=slot)
        self.assertEqual(note(2, WOW, self.sequence) + note(1, MAL, self.sequence), [])
        # El rojo 0, sentado, ya va por la siguiente: se ve solo, sin decidir la que esperan los de pie.
        (_, body), = note(0, WOW, self.sequence + 1)
        self.assertEqual(cabecera(body)[3], [(0, 1)])
        self.assertEqual(session.pending[0]["key"], self.sequence)
        # Llega el azul 3 y se decide con los juicios de los tres de pie: el rojo 2, solo, es WOW grupal.
        (_, body), = note(3, BIEN, self.sequence)
        self.assertEqual([slot for slot, state in cabecera(body)[3] if state == 2], [1])

    def test_quien_no_manda_la_secuencia_no_suma_al_wow_grupal(self):
        session = self.empezar(self.sala(8, 4))
        self.sequence += 1
        for slot in (1, 3, 0):
            self.assertEqual(session.handle(179, struct.pack("<IHhHBf", 100, 0, 3, self.sequence, WOW, 1.5), slot=slot), [])
        (_, body), = session.flush_stale(now=time.monotonic() + room_runtime.SURVIVAL_WAIT_S + 0.1)
        # Al rojo le falto el 2: no hay WOW grupal rojo y el azul sienta al rojo de menos puntos, que es el 2 (0).
        self.assertEqual([slot for slot, state in cabecera(body)[3] if state == 2], [2])

    def test_la_secuencia_siguiente_cierra_la_anterior(self):
        session = self.empezar(self.sala(8))
        self.assertEqual(self.jugar(session, {0: WOW}), [])
        packets = self.jugar(session, {1: BIEN})
        self.assertEqual(cabecera(packets[0][1])[:3], (2, 1, 0))      # la 1: al azul le falto, se sienta
        self.assertEqual(len(packets), 1)                             # la 2 sigue esperando al rojo

    def test_bots_cuentan_y_se_sientan(self):
        session = self.empezar(self.sala(8, 2, bots=2))               # 0 rojo, 1 azul, bots 2 rojo y 3 azul
        session.bot_scores[3] = 0
        session.scores[1] = 500
        # Bot rojo con precision 100: el rojo humano con WOW hace WOW grupal y sienta al azul de menos puntos (el bot).
        (_, body), = self.jugar(session, {0: WOW, 1: BIEN})
        self.assertEqual([slot for slot, state in cabecera(body)[3] if state == 2], [3])
        self.assertIn(3, session.mode_state["seated"])
        # Ya sentado, sus notas van con baile -1 para que el cliente no lo levante.
        session.bot_clock = 0.0
        bot = [body for _, body in session.tick_bots(now=2.1) if body[12] == 3]
        self.assertTrue(bot and all(struct.unpack_from("<h", b, 12 + 7)[0] == -1 for b in bot))

    def test_si_se_va_el_ultimo_de_pie_el_rival_gana_la_ronda(self):
        session = self.empezar(self.sala(8, 4))
        self.jugar(session, {0: BIEN, 2: BIEN, 1: WOW, 3: WOW})        # se sienta el rojo 0
        session.remove_human(2)
        (_, body), = self.jugar(session, {0: BIEN, 1: MAL, 3: MAL})
        self.assertEqual(cabecera(body)[:3], (2, 0, 1))

    def test_revancha_y_cambio_de_modo_empiezan_de_cero(self):
        session = self.empezar(self.sala(8))
        self.jugar(session, {0: WOW, 1: BIEN})
        session.finish()
        self.empezar(session)
        self.assertEqual(session.mode_state, {"seated": set(), "rounds": {1: 0, 2: 0}, "tails": {}, "closed": -1})
        session.finish()
        session.mode = 2
        session.start()
        self.assertEqual(session.mode_state, {})

    def test_las_rondas_son_un_u8(self):
        session = self.empezar(self.sala(8))
        session.mode_state["rounds"][1] = 300
        (_, body), = self.jugar(session, {0: BIEN, 1: BIEN})
        self.assertEqual(body[9], 255)

    def test_lo_que_queda_esperando_sale_antes_de_los_resultados(self):
        session = self.empezar(self.sala(8))
        self.jugar(session, {0: WOW})
        session.finish()
        self.assertEqual([i for i, _ in session.result_extras][:1], [180])


class SentarEnRed(comp.SalaEnRed):
    async def test_los_dos_ven_el_mismo_180_con_el_azul_sentado(self):
        alice, bob = await self.started_room(8, 2)
        teams = self.server.rooms.get(1).session.teams
        wow, bien = (alice, bob) if teams[0] == 1 else (bob, alice)
        await wow.send(179, struct.pack("<IHhHBf", 100, 0, 3, 1, WOW, 0.5))
        await bien.send(179, struct.pack("<IHhHBf", 100, 0, 3, 1, BIEN, 0.5))
        seen = [(await alice.receive()), (await bob.receive())]
        self.assertEqual(seen[0], seen[1])
        h0, red, blue, records = cabecera(seen[0][1])
        self.assertEqual((h0, red, blue), (2, 1, 0))
        self.assertEqual(sorted(state for _, state in records), [1, 2])
        alice.close()
        bob.close()


if __name__ == "__main__":
    unittest.main()
