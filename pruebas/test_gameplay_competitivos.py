"""Modos competitivos: Revientate bomba (4), Pelea de baile en equipo (16) y Batalla en equipos (2), Sobrevivencia (8) y
Batalla Fam (22), Torneo de batalla (27) y Capturar WOW (23).

Los modelos de cliente de este archivo aplican lo que hace el receptor del ejecutable con cada paquete (direcciones
en cada uno) y comprueban los indices que el juego usa sin mirar. No necesitan las tablas ni el juego.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import random
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pruebas import test_private_server as base
from servidor.juego import room_runtime, rooms

WOW, BIEN, NORMAL, MAL, UY, NADA = 4, 3, 2, 1, 0, 255
PERFIL = {"name": "Luna", "level": 10, "accuracy": 100, "appearance": [7, 6, 624, 199, 13]}


class SalaSinRed(unittest.TestCase):
    """RoomSession sola, con una cancion inventada."""

    def sala(self, mode, humans=2, bots=0, teams=None, accuracy=100):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        songs = Path(directory.name) / "songs.json"
        songs.write_text("[]", encoding="utf-8")
        # Las fichas de bots de fabrica salen de las tablas del juego, que en la CI no estan.
        with mock.patch("servidor.juego.bots.validate_settings", lambda value: {"count": 0, "profiles": []}):
            session = room_runtime.RoomSession({}, mode=mode, bot_count=0, songs_path=songs)
        session.songs = {1: {"BPM": 120.0, "StartDelayTime": 0.0, "Second": 60.0}}
        session.song_id = 1
        for slot in range(1, humans):
            session.add_human(slot, 100 + slot, b"P%d" % slot, 1, 1)
        for slot in range(humans, humans + bots):
            session.bots[slot] = {**PERFIL, "name": f"Bot{slot}", "accuracy": accuracy}
            session.bot_scores[slot] = session.bot_combos[slot] = session.bot_wows[slot] = 0
            session.teams[slot] = 0
        session.bot_count = bots
        for slot in range(humans + bots):
            if mode in room_runtime.TEAM_MODES:
                session.teams[slot] = teams[slot] if teams else 1 + slot % 2
        return session

    def empezar(self, session):
        self.assertEqual(session.start(), [(43, b"\x01"), (44, b"")])
        return session


# Servidor real y clientes simulados por la red, sin repetir las pruebas heredadas de RoomTests.
SalaEnRed = type("SalaEnRed", (base.RoomTests,), {name: None for name in dir(base.RoomTests) if name.startswith("test_")})


class ClienteSobrevivencia:
    """Receptor del 180 (8, 0x008b8133) y del 187 sub 3 (22, 0x008d2cdc): que se dibuja y quien queda eliminado."""

    def __init__(self, teams):
        self.teams, self.alive = dict(teams), set(teams)
        self.scores, self.danced = {}, []

    def receive(self, packets):
        """Juicios que salen en pantalla con esos paquetes: [(puesto, juicio)]."""
        drawn = []
        for identifier, body in packets:
            count_at = 11 if identifier == 180 else 14
            assert len(body) == count_at + 1 + 17 * body[count_at], (identifier, len(body))
            living, fallen = {1: [], 2: []}, []
            for index in range(body[count_at]):
                slot, total, _, dance, _, judge, _, state = struct.unpack_from("<BIhhHBfB", body, count_at + 1 + 17 * index)
                assert slot in self.teams, "un puesto vacio cierra el juego (0x008b83f1)"
                if dance == -1:          # 0x008b82f3: se salta el registro entero
                    continue
                assert judge <= 4, "indexa la tabla de juicios (0x008b838a)"
                self.scores[slot] = total
                self.danced.append(slot)
                if state == 1:           # 0x008b8406 "생존"
                    living[self.teams[slot]].append((slot, judge))
                elif state == 2:         # 0x008b83b5 "탈락"
                    if slot in self.alive:
                        self.alive.discard(slot)
                        fallen.append((slot, judge))
            teams_hit = {self.teams[slot] for slot, _ in fallen}
            if teams_hit == {1, 2}:      # 0x008b84a3: cayo gente de los dos, solo el efecto
                continue
            # 0x008b84bc: si cayo alguien, los vivos de su equipo y los caidos; si no, los vivos de los dos.
            drawn += (living[teams_hit.pop()] + fallen) if teams_hit else living[1] + living[2]
        return drawn


class SobrevivenciaTests(SalaSinRed):
    def nota(self, session, slot, judge, value=100, dance=3):
        return session.handle(179, struct.pack("<IHhHBf", value, 5, dance, 1, judge, 1.5), slot=slot)

    def test_cada_juicio_se_ve_al_momento_en_todas_las_pantallas(self):
        for humans in (2, 4, 6):
            session = self.empezar(self.sala(8, humans))
            client = ClienteSobrevivencia(session.teams)
            for step in range(5 * humans):
                slot, judge = step % humans, (WOW, BIEN, NORMAL, MAL, UY)[step // humans]
                self.assertEqual(client.receive(self.nota(session, slot, judge)), [(slot, judge)], (humans, step))
            self.assertEqual(client.scores, {slot: 500 for slot in range(humans)})

    def test_el_180_lleva_los_campos_de_la_nota_en_su_sitio(self):
        session = self.empezar(self.sala(8))
        (_, body), = session.handle(179, struct.pack("<IHhHBf", 700, 12, 34, 2, BIEN, 2.25), slot=1)
        self.assertEqual(body[:12], struct.pack("<BIIBBB", 0, 0, 700, 0, 0, 1))
        self.assertEqual(struct.unpack_from("<BIhhHBfB", body, 12), (1, 700, 12, 34, 2, BIEN, 2.25, 1))

    def test_eliminado_cae_una_vez_y_no_vuelve_a_bailar(self):
        session = self.empezar(self.sala(8, 4))
        client = ClienteSobrevivencia(session.teams)
        for _ in range(room_runtime.SURVIVAL_MISSES - 1):
            self.assertEqual(client.receive(self.nota(session, 2, UY, 0)), [(2, UY)])
        self.assertEqual(client.alive, {0, 1, 2, 3})
        # La nota que lo elimina ensena su UY y lo tumba.
        self.assertEqual(client.receive(self.nota(session, 2, UY, 0)), [(2, UY)])
        self.assertEqual(client.alive, {0, 1, 3})
        # Sigue mandando notas: ni baila ni sale su juicio; los puntos de su equipo siguen en la cabecera.
        danced = len(client.danced)
        packets = self.nota(session, 2, WOW, 250)
        self.assertEqual(client.receive(packets), [])
        self.assertEqual((len(client.danced), struct.unpack_from("<I", packets[0][1], 1)[0]), (danced, 250))
        # Los demas siguen igual, y en la revancha vuelve a estar vivo.
        self.assertEqual(client.receive(self.nota(session, 0, WOW)), [(0, WOW)])
        session.finish()
        self.empezar(session)
        client = ClienteSobrevivencia(session.teams)
        self.assertEqual(client.receive(self.nota(session, 2, MAL)), [(2, MAL)])

    def test_fallos_no_seguidos_no_eliminan(self):
        session = self.empezar(self.sala(8))
        client = ClienteSobrevivencia(session.teams)
        for _ in range(3):
            for _ in range(room_runtime.SURVIVAL_MISSES - 1):
                client.receive(self.nota(session, 0, UY, 0))
            client.receive(self.nota(session, 0, MAL))
        self.assertEqual(client.alive, {0, 1})

    def test_juicio_fuera_de_rango_no_llega_a_la_sala(self):
        session = self.empezar(self.sala(8))
        for judge in (5, 255):
            with self.assertRaises(ValueError):
                self.nota(session, 0, judge)
        self.assertEqual(session.scores[0], 0)
        # Sin nota (juicio 255 y baile -1) el cliente no dibuja nada: solo cuentan los puntos, y no corta los fallos.
        client = ClienteSobrevivencia(session.teams)
        for _ in range(room_runtime.SURVIVAL_MISSES - 1):
            client.receive(self.nota(session, 0, UY, 0))
        self.assertEqual(client.receive(self.nota(session, 0, NADA, 50, dance=-1)), [])
        self.assertEqual(session.scores[0], 50)
        self.assertEqual(client.receive(self.nota(session, 0, UY, 0)), [(0, UY)])
        self.assertEqual(client.alive, {1})

    def test_juicios_de_los_bots(self):
        session = self.empezar(self.sala(8, 1, bots=3))
        client = ClienteSobrevivencia(session.teams)
        session.bot_clock = 0.0
        drawn = client.receive(session.tick_bots(now=4.1))
        self.assertEqual(drawn, [(slot, WOW) for _ in range(2) for slot in (1, 2, 3)])

    def test_batalla_fam_tambien_ensena_los_juicios(self):
        session = self.empezar(self.sala(22, 4))
        client = ClienteSobrevivencia(session.teams)
        for slot, judge in enumerate((WOW, BIEN, MAL, UY)):
            note = struct.pack("<HBIHhHBf", 22, 3, 100, 1, 2, 0, judge, 0.5)
            self.assertEqual(client.receive(session.handle(186, note, slot=slot)), [(slot, judge)])
        with self.assertRaises(ValueError):
            session.handle(186, struct.pack("<HBIHhHBf", 22, 3, 100, 1, 2, 0, 9, 0.5), slot=0)


class ClienteCapturarWow:
    """Receptor del 187 del 23 (0x008d7c2c): estrellas del marcador, numeros que salen y bailes que se repiten."""

    def __init__(self):
        self.stars, self.minus, self.plus, self.danced = {}, [], [], []

    def receive(self, packets):
        self.minus, self.plus, self.danced = [], [], []
        for identifier, body in packets:
            mode, sub, count = struct.unpack_from("<HBB", body)
            assert (identifier, mode, sub, len(body)) == (187, 23, 1, 4 + 24 * count)
            for index in range(count):
                record = struct.unpack_from("<BIHBHHBfBHi", body, 4 + 24 * index)
                slot, dance, judge, fever, stars, delta = record[0], record[4], record[6], record[8], record[9], record[10]
                assert judge <= 4 or judge == NADA
                self.stars[slot] = stars
                if dance != 0xFFFF:
                    self.danced.append(slot)
                if delta > 0:     # BONE_RSTAR_2..14 (pares, en locura) o BONE_YSTAR_1..7: otro numero cierra el juego
                    assert delta in (range(2, 15, 2) if fever else range(1, 8)), (delta, fever)
                    self.plus.append((slot, delta))
                elif delta < 0:
                    self.minus.append((slot, delta))
        return self


class CapturarWowTests(SalaSinRed):
    def nota(self, session, client, slot, judge, moment, fever=0):
        note = struct.pack("<HBIHBHHBfB", 23, 1, 100, 0, 50, 7 if judge <= 4 else 0xFFFF, 1, judge, moment, fever)
        return client.receive(session.handle(186, note, slot=slot))

    def partida(self, humans=4):
        return self.empezar(self.sala(23, humans)), ClienteCapturarWow()

    def test_en_locura_el_wow_quita_2_a_cada_bien(self):
        # A WOW en locura; B, C y D BIEN -> B, C y D pierden 2 cada uno y A gana 6. En cualquier orden de llegada.
        for order in ((0, 1, 2, 3), (1, 2, 3, 0), (1, 0, 3, 2)):
            session, client = self.partida()
            minus, plus = [], 0
            for slot in order:
                self.nota(session, client, slot, WOW if slot == 0 else BIEN, 4.0 + slot * 0.05, fever=int(slot == 0))
                minus += client.minus
                plus += sum(delta for _, delta in client.plus)
            self.assertEqual(sorted(minus), [(1, -2), (2, -2), (3, -2)], order)
            self.assertEqual(plus, 6)
            self.assertEqual(session.mode_state["stars"], {0: 106, 1: 98, 2: 98, 3: 98}, order)
            self.assertEqual(client.stars, session.mode_state["stars"])

    def test_fuera_de_locura_sigue_quitando_1(self):
        for order in ((0, 1, 2, 3), (1, 2, 3, 0)):
            session, client = self.partida()
            for slot in order:
                self.nota(session, client, slot, WOW if slot == 0 else BIEN, 4.0)
            self.assertEqual(session.mode_state["stars"], {0: 103, 1: 99, 2: 99, 3: 99}, order)

    def test_cuenta_la_locura_de_quien_hizo_el_wow(self):
        session, client = self.partida(2)
        self.nota(session, client, 0, WOW, 4.0, fever=0)
        self.nota(session, client, 1, BIEN, 4.1, fever=1)          # la locura es del que falla: cobra 1
        self.assertEqual(session.mode_state["stars"], {0: 101, 1: 99})
        self.nota(session, client, 0, WOW, 8.0, fever=1)
        self.nota(session, client, 0, NADA, 8.1, fever=0)          # se le acaba justo despues: su WOW fue en locura
        self.nota(session, client, 1, BIEN, 8.2)
        self.assertEqual(session.mode_state["stars"], {0: 103, 1: 97})

    def test_cada_nota_paga_una_sola_vez(self):
        session, client = self.partida()
        # Dos WOW en locura en la misma nota: B y C pagan 2 cada uno, no 4, y los dos que hicieron WOW no se deben nada.
        self.nota(session, client, 0, WOW, 4.0, fever=1)
        self.nota(session, client, 3, WOW, 4.02, fever=1)
        self.nota(session, client, 1, BIEN, 4.05)
        self.nota(session, client, 2, NORMAL, 4.06)
        stars = dict(session.mode_state["stars"])
        self.assertEqual((stars[1], stars[2], sum(stars.values())), (98, 98, 400))
        # Nota siguiente sin ningun WOW: nadie paga los de la anterior.
        for slot in range(4):
            self.nota(session, client, slot, BIEN, 8.0 + slot * 0.05)
            self.assertEqual(client.minus, [], slot)
        self.assertEqual(session.mode_state["stars"], stars)

    def test_un_wow_no_cobra_la_nota_anterior(self):
        session, client = self.partida(2)
        self.nota(session, client, 0, BIEN, 4.0)
        self.nota(session, client, 1, BIEN, 4.0)
        self.nota(session, client, 0, WOW, 8.0, fever=1)           # 1 todavia no jugo esta nota
        self.assertEqual(client.minus, [])
        self.nota(session, client, 1, WOW, 8.1, fever=1)           # y tambien hace WOW: no pierde nada
        self.assertEqual(session.mode_state["stars"], {0: 100, 1: 100})

    def test_nadie_baja_de_cero_y_no_se_crean_estrellas(self):
        session, client = self.partida(2)
        session.mode_state["stars"].update({0: 100, 1: 3})
        for step, left in enumerate((1, 0, 0)):
            self.nota(session, client, 1, BIEN, 4.0 * step + 4)
            self.nota(session, client, 0, WOW, 4.0 * step + 4.1, fever=1)
            self.assertEqual((session.mode_state["stars"][1], sum(session.mode_state["stars"].values())), (left, 103))
            self.assertEqual(client.stars[1], left)

    def test_cobrar_despues_no_repite_el_baile_del_que_hizo_wow(self):
        session, client = self.partida(2)
        self.nota(session, client, 0, WOW, 4.0, fever=1)
        self.assertEqual(client.danced, [0])
        self.nota(session, client, 1, BIEN, 4.1)
        self.assertEqual((client.danced, client.plus, client.minus), ([1], [(0, 2)], [(1, -2)]))

    def test_los_bots_en_locura_tambien_quitan_2(self):
        session = self.empezar(self.sala(23, 1, bots=1))
        client = ClienteCapturarWow()
        session.mode_state["bot_fever"][1] = 2
        session.bot_clock = 0.0
        client.receive(session.tick_bots(now=2.1))
        self.nota(session, client, 0, BIEN, 2.1)
        self.assertEqual(session.mode_state["stars"], {0: 98, 1: 102})


class ClienteTorneo:
    """Etapa del 27: receptor del 187 (0x008e43fa) y del 73 (0x008e324f), con los generadores de baile del juego.

    El baile del rival se elige al recibir cada 187 con su propio generador (etapa+0x90, 0x008e3d9f) y el del jugador al
    juzgar su nota con el suyo (etapa+0x84, 0x008e3b69); los dos con la misma semilla (0x008e2362, 0x008e2386)."""

    TABLA = {judge: [judge * 10 + i for i in range(8)] for judge in range(5)}

    def __init__(self, slot, slots):
        self.slot, self.slots = slot, set(slots)
        self.mio, self.rival = random.Random(27), random.Random(27)
        self.scores, self.rival_dances, self.danced, self.juicios_rival = {}, [], [], []
        self.players = self.npc = 0
        self.balance = 50

    def nota(self, judge, value, mission, moment):
        """Baile elegido y 186 que manda el cliente."""
        dance = self.TABLA[judge][self.mio.randrange(8)]
        self.mission = mission
        return dance, struct.pack("<HBIhHBfH", 27, 1, value, dance, mission, judge, moment, 0)

    def receive(self, packets):
        for identifier, body in packets:
            if identifier == 73:
                assert len(body) == 19
                slot, total, _, _, dance, _, judge, _, _ = struct.unpack("<BIHBhhBfH", body)
                self.record(slot, total, dance, judge)
                continue
            assert identifier == 187
            mode, sub, self.players, self.balance, self.npc, judge, count = struct.unpack_from("<HBIBIBB", body)
            assert (mode, sub, len(body)) == (27, 1, 14 + 14 * count)
            assert count >= 1, "sin registros usa un tiempo sin iniciar"
            assert 1 <= self.balance <= 100 and judge <= 4
            for index in range(count):
                slot, total, dance, _, own, _ = struct.unpack_from("<BIhHBf", body, 14 + 14 * index)
                self.record(slot, total, dance, own)
            self.juicios_rival.append(judge)
            self.rival_dances.append(self.TABLA[judge][self.rival.randrange(8)])

    def record(self, slot, total, dance, judge):
        assert slot in self.slots
        self.scores[slot] = total
        if judge != NADA:
            assert judge <= 4 and dance >= 0
            self.danced.append((slot, dance, judge))


class TorneoTests(SalaSinRed):
    def torneo(self, humans, bots=0, accuracy=100):
        session = self.empezar(self.sala(27, humans, bots, accuracy=accuracy))
        slots = range(humans + bots)
        return session, {slot: ClienteTorneo(slot, slots) for slot in range(humans)}

    def a_todos(self, clients, packets):
        for client in clients.values():
            client.receive(packets)
        return packets

    def test_el_rival_baila_una_vez_por_nota_y_coincide_con_los_jugadores(self):
        for humans, bots in ((1, 0), (2, 0), (4, 0), (6, 0), (1, 3), (2, 2)):
            session, clients = self.torneo(humans, bots)
            mine = []
            with mock.patch.object(session.rng, "choices", return_value=[WOW]):
                for note in range(1, 13):
                    for slot, client in clients.items():
                        dance, body = client.nota(WOW, 1000, note, note * 2.0)
                        if slot == 0:
                            mine.append(dance)
                        self.a_todos(clients, session.handle(186, body, slot=slot))
            for client in clients.values():
                # Mismo juicio en todas las notas: la coreografia del rival es la misma que la de los jugadores.
                self.assertEqual(client.rival_dances, mine, (humans, bots))
                self.assertEqual({d for s, d, _ in client.danced if s < humans}, set(mine))
                self.assertEqual(client.scores, {s: 12000 for s in range(humans + bots)})
                # Puntos del equipo: la suma de todos; los del rival, los mismos juicios en las notas de todos.
                self.assertEqual((client.players, client.npc), (12000 * (humans + bots),) * 2)
                self.assertEqual(client.balance, 50)

    def test_todos_ven_el_mismo_juicio_del_rival(self):
        session, clients = self.torneo(4)
        for note in range(1, 30):
            for slot, client in clients.items():
                self.a_todos(clients, session.handle(186, client.nota((slot + note) % 5, 500, note, note * 2.0)[1], slot=slot))
        self.assertEqual(len(clients[0].juicios_rival), 29)
        self.assertEqual(len({tuple(client.juicios_rival) for client in clients.values()}), 1)

    def test_la_nota_de_cada_uno_sale_al_instante(self):
        session, clients = self.torneo(3)
        for slot, kind in ((0, 73), (1, 73), (2, 187)):
            (identifier, body), = session.handle(186, clients[slot].nota(BIEN, 750, 1, 2.0)[1], slot=slot)
            self.assertEqual(identifier, kind)
            clients[0].receive([(identifier, body)])
            self.assertEqual(clients[0].scores[slot], 750)

    def test_si_uno_no_contesta_el_rival_juega_igual(self):
        session, clients = self.torneo(3)
        self.a_todos(clients, session.handle(186, clients[0].nota(WOW, 1000, 1, 2.0)[1], slot=0))
        self.assertEqual(session.flush_stale(0.2), [])                     # aun espera a los otros dos
        since = session.pending[0]["since"]
        with mock.patch.object(room_runtime.time, "monotonic", return_value=since + room_runtime.TOURNAMENT_WAIT_S):
            self.a_todos(clients, session.flush_stale(0.2))
        self.assertEqual([len(c.rival_dances) for c in clients.values()], [1, 1, 1])
        self.assertEqual(clients[1].danced.count((0, clients[1].danced[0][1], WOW)), 1)   # su baile no se repite
        self.assertEqual(session.pending, {})
        # Sin esperar al reloj, la nota siguiente tambien cierra la anterior.
        for note in (2, 3):
            self.a_todos(clients, session.handle(186, clients[0].nota(WOW, 1000, note, note * 2.0)[1], slot=0))
        self.assertEqual(len(clients[0].rival_dances), 2)

    def test_puntos_del_equipo_deciden_y_los_individuales_se_conservan(self):
        session, clients = self.torneo(3)
        with mock.patch.object(session.rng, "choices", return_value=[NORMAL]):
            for note in range(1, 6):
                for slot, judge, value in ((0, WOW, 1000), (1, BIEN, 750), (2, MAL, 250)):
                    self.a_todos(clients, session.handle(186, clients[slot].nota(judge, value, note, note * 2.0)[1], slot=slot))
        client = clients[0]
        self.assertEqual(client.scores, {0: 5000, 1: 3750, 2: 1250})
        self.assertEqual(client.players, 10000)
        self.assertGreater(client.players, client.npc)                     # 0x008e4999: gana el equipo
        self.assertGreater(client.balance, 50)
        # Quien se va deja sus puntos en el equipo.
        session.remove_human(0)
        for slot in (1, 2):
            packets = session.handle(186, clients[slot].nota(BIEN, 100, 6, 12.0)[1], slot=slot)
        clients[1].slots = {1, 2}
        clients[1].receive(packets)
        self.assertEqual(clients[1].players, 10200)
        result = session.finish()
        self.assertEqual({result[27 + i * 78]: struct.unpack_from("<I", result, 28 + i * 78)[0] for i in range(result[26])},
                         {1: 3850, 2: 1350})
        # Revancha: todo desde cero.
        session.start()
        self.assertEqual((session.mode_state["left"], session.mode_state["npc"], session.pending), (0, 0, {}))

    def test_el_equipo_pierde_si_suma_menos_aunque_uno_destaque(self):
        session, clients = self.torneo(2)
        with mock.patch.object(session.rng, "choices", return_value=[WOW]):
            for note in range(1, 6):
                for slot, judge, value in ((0, WOW, 1000), (1, UY, 0)):
                    self.a_todos(clients, session.handle(186, clients[slot].nota(judge, value, note, note * 2.0)[1], slot=slot))
        self.assertEqual((clients[0].scores[0], clients[0].players), (5000, 5000))
        self.assertLess(clients[0].players, clients[0].npc)
        self.assertLess(clients[0].balance, 50)

    def test_los_bots_contestan_la_nota_y_no_van_por_su_reloj(self):
        session, clients = self.torneo(1, bots=2, accuracy=0)
        session.bot_clock = 0.0
        self.assertEqual(session.tick_bots(now=30.0), [])
        packets = session.handle(186, clients[0].nota(WOW, 1000, 1, 2.0)[1], slot=0)
        self.assertEqual([identifier for identifier, _ in packets], [73, 73, 187])
        clients[0].receive(packets)
        self.assertEqual([slot for slot, _, _ in clients[0].danced], [1, 2, 0])
        self.assertEqual(clients[0].players, sum(clients[0].scores.values()))

    def test_paquete_sin_juicio_solo_fija_el_total(self):
        session, clients = self.torneo(2)
        (identifier, body), = session.handle(186, struct.pack("<HBIhHBfH", 27, 1, 40, -1, 0, NADA, 1.0, 0), slot=0)
        self.assertEqual((identifier, session.pending), (73, {}))
        clients[1].receive([(identifier, body)])
        self.assertEqual((clients[1].scores, clients[1].danced, clients[1].rival_dances), ({0: 40}, [], []))
        with self.assertRaises(ValueError):
            session.handle(186, struct.pack("<HBIhHBfH", 27, 1, 40, 1, 1, 9, 1.0, 0), slot=0)
        self.assertEqual(session.scores[0], 40)


class TorneoEnRedTests(SalaEnRed):
    async def test_si_uno_no_contesta_todos_reciben_el_cierre(self):
        alice, bob = await self.started_room(27, 2)
        await alice.send(186, struct.pack("<HBIhHBfH", 27, 1, 1000, 3, 1, WOW, 2.0, 0))
        for client in (alice, bob):
            self.assertEqual((await client.receive())[0], 73)
            identifier, body = await client.receive()
            self.assertEqual((identifier, body[:7]), (187, struct.pack("<HBI", 27, 1, 1000)))
            client.close()


class ClientePelea:
    """Equipos (112) y marcadores del 16 (187 sub 1 0x008bc55d y sub 2 0x008c02d0) y del 2 (135, 0x008b4b63)."""

    def __init__(self):
        self.teams, self.in_game, self.scores, self.judges = {}, None, {}, []
        self.marker, self.victories, self.combos, self.order = (0, 0), {1: 0, 2: 0}, (0, 0), []

    def receive(self, packets):
        for identifier, body in packets:
            self.order.append(identifier)
            if identifier == 112:
                self.teams[body[0]] = body[1]
            elif identifier == 35:
                self.teams.pop(body[0], None)
            elif identifier == 44:
                # La etapa arma los equipos al crearse; quien esta en el 0 se queda fuera (0x008bfb61).
                self.in_game = {slot: team for slot, team in self.teams.items() if team}
            elif identifier == 135:
                slot, total, _, lane, _, judge, _, red, blue, combo_r, combo_b, mark = struct.unpack("<BIHhHBfIIHHB", body)
                self.judge(slot, total, judge)
                self.marker, self.combos = (red, blue), (combo_r, combo_b)
                assert lane < 4 and mark == 0
            elif identifier == 187 and body[2] == 1:
                _, _, slot, total, dance, _, judge, _ = struct.unpack("<HBBIhHBf", body)
                assert dance >= 0
                self.judge(slot, total, judge)
            elif identifier == 187 and body[2] == 2:
                _, _, winner, _, _, red, blue = struct.unpack("<HBBIIII", body)
                assert winner <= 2, "indexa sin comprobar (0x008c0340)"
                self.marker = (red, blue)
                if winner:
                    self.victories[winner] += 2
        return self

    def judge(self, slot, total, judge):
        assert judge <= 4
        self.scores[slot] = total
        if self.in_game.get(slot):
            self.judges.append((slot, judge))


class PeleaEnEquipoTests(SalaSinRed):
    def test_empezar_sin_elegir_equipo_avisa_los_equipos_antes_de_la_partida(self):
        for mode in (2, 8, 16):
            for humans in (2, 4, 6):
                session = self.sala(mode, humans, teams=[0] * humans)
                client = ClientePelea()
                client.teams = dict(session.teams)
                client.receive(session.start())
                self.assertEqual(client.order[-2:], [43, 44])
                self.assertEqual(client.in_game, session.teams, (mode, humans))
                self.assertEqual(sorted(client.in_game.values()), [1] * (humans // 2) + [2] * (humans // 2))

    def test_sin_rival_no_empieza_ni_cambia_los_equipos(self):
        session = self.sala(16, 1, teams=[0])
        self.assertEqual((session.start(), session.teams, session.started), ([(43, b"\x02")], {0: 0}, False))

    def test_pelea_completa_de_dos_a_seis(self):
        for humans in (2, 4, 6):
            session = self.empezar(self.sala(16, humans))
            client = ClientePelea()
            client.teams = client.in_game = dict(session.teams)
            fighters = humans // 2
            for fight in range(fighters):
                for note in range(room_runtime.FIGHT_NOTES):
                    slot = 2 * fight + note % 2
                    judge, value = ((WOW, 1000), (BIEN, 750))[note % 2]
                    client.receive(session.handle(186, struct.pack("<HBIhHBf", 16, 1, value, 3, 1, judge, 0.5), slot=slot))
            half = room_runtime.FIGHT_NOTES // 2
            self.assertEqual(client.scores, {s: half * (750 if s % 2 else 1000) for s in range(humans)})
            self.assertEqual(client.marker, (1000 * half * fighters, 750 * half * fighters))
            self.assertEqual(client.victories, {1: 2 * fighters, 2: 0})
            self.assertEqual(len(client.judges), room_runtime.FIGHT_NOTES * fighters)

    def test_el_marcador_se_mueve_hasta_en_la_cancion_mas_corta(self):
        # Cada luchador manda un juicio por secuencia; songs.json tiene 27 de mediana y 12 la mas corta.
        for sequences, fights in ((12, 3), (27, 6)):
            session = self.empezar(self.sala(16, 2))
            client = ClientePelea()
            client.teams = client.in_game = dict(session.teams)
            closed = 0
            for note in range(sequences):
                for slot, value in ((0, 1000), (1, 750)):
                    packets = session.handle(186, struct.pack("<HBIhHBf", 16, 1, value, 3, 1, WOW, note * 4.0), slot=slot)
                    closed += sum(body[2] == 2 for identifier, body in packets if identifier == 187)
                    client.receive(packets)
            self.assertEqual(closed, fights)
            self.assertEqual(client.marker, (4000 * fights, 3000 * fights))


class PeleaEnRedTests(SalaEnRed):
    async def pelea(self, mode):
        clients = [await self.enter(*name) for name in (("alice", "secret1", "Alicia"), ("bob_2", "secret2", "Roberto"))]
        views = [ClientePelea(), ClientePelea()]
        await clients[0].send(25, base.create_room_body(mode=mode))
        views[0].receive(await base.drain(clients[0]))
        await clients[1].send(base.TEST_JOIN, struct.pack("<I", 1) + bytes(8))
        views[1].receive(await base.drain(clients[1]))
        views[0].receive(await base.drain(clients[0]))
        return clients, views

    async def leer(self, clients, views, wait=0.3):
        for client, view in zip(clients, views):
            view.receive(await base.drain(client, wait))

    async def nota(self, clients, views, index, identifier, body):
        """Manda una nota y espera a que la vean los dos (con el PC cargado tarda mas que un drain)."""
        await clients[index].send(identifier, body)
        for client, view in zip(clients, views):
            view.receive(await base.drain_until(client, lambda seen: any(i in (135, 187) for i, _ in seen)))

    async def test_puntos_marcador_y_resultado_del_16(self):
        with mock.patch.object(room_runtime, "FIGHT_NOTES", 4):
            clients, views = await self.pelea(16)
            room = self.server.rooms.get(1)
            # Nadie pulsa equipo y el dueño pasa por otro modo: los dos quedan en equipos distintos para todos.
            self.assertEqual([view.teams for view in views], [room.session.teams] * 2)
            song = room.session.song_id
            for mode in (1, 16):
                await clients[0].send(68, struct.pack("<BBI6BHHBB", mode, 1, song, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0))
                await self.leer(clients, views)
            self.assertEqual(sorted(room.session.teams.values()), [1, 2])
            await clients[0].send(42, b"")
            await self.leer(clients, views, 1.5)
            self.assertEqual([view.in_game for view in views], [room.session.teams] * 2)
            for judge, value in ((WOW, 1000), (BIEN, 750)):
                for index in range(2):
                    note = (value, judge) if index == 0 else (100, MAL)
                    await self.nota(clients, views, index, 186, struct.pack("<HBIhHBf", 16, 1, note[0], 2, 1, note[1], 0.5))
            red = room.session.teams[0] == 1
            for view in views:
                self.assertEqual(view.scores, {0: 1750, 1: 200})
                self.assertEqual(view.judges, [(0, WOW), (1, MAL), (0, BIEN), (1, MAL)])
                self.assertEqual(view.marker, (1750, 200) if red else (200, 1750))
                self.assertEqual(view.victories[room.session.teams[0]], 2)
            for client in clients:
                await client.send(80, b"")
            for client in clients:
                packets = await base.drain_until(client, lambda seen: any(identifier == 81 for identifier, _ in seen))
                body = dict(packets)[81]
                self.assertEqual([struct.unpack_from("<BI", body, 27 + 78 * i) for i in range(2)], [(0, 1750), (1, 200)])
                client.close()

    async def test_puntos_combos_y_marcador_del_2(self):
        clients, views = await self.pelea(2)
        room = self.server.rooms.get(1)
        await clients[0].send(42, b"")
        await self.leer(clients, views, 1.5)
        for combo, judge in enumerate((WOW, BIEN, NORMAL), 1):
            for index in range(2):
                note = struct.pack("<IHBhHBfB", 100 * (index + 1), 0, combo, 1, 1, judge, 0.5, 0)
                await self.nota(clients, views, index, 134, note)
        red = room.session.teams[0] == 1
        for view in views:
            self.assertEqual(view.scores, {0: 300, 1: 600})
            self.assertEqual([j for s, j in view.judges if s == 1], [WOW, BIEN, NORMAL])
            self.assertEqual((view.marker, view.combos), ((300, 600) if red else (600, 300), (3, 3)))
        for client in clients:
            client.close()

    async def test_los_bots_salen_al_pasar_a_un_modo_donde_no_juegan(self):
        alice = await self.enter("alice", "secret1", "Alicia")
        await alice.send(25, base.create_room_body(mode=1))
        await base.drain(alice)
        room = self.server.rooms.get(1)
        song = room.session.song_id

        def change(mode):
            return struct.pack("<BBI6BHHBB", mode, 1, song, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0)

        for mode in (4, 16):
            await alice.send(68, change(2))
            await base.drain(alice)
            await room.deliver(room.members(), room.set_bots(2, [{**PERFIL, "name": n} for n in ("Luna", "Sol")]))
            await base.drain(alice)
            self.assertEqual(len(room.session.bots), 2)
            await alice.send(68, change(mode))
            packets = await base.drain(alice)
            self.assertEqual(([b[0] for i, b in packets if i == 35], room.session.bots), ([1, 2], {}), mode)
            self.assertEqual(set(room.session.teams), {0})
        alice.close()


class ClienteBomba:
    """Etapa del 4: receptores del 154 (0x0087dcaa) y del 151 (0x0087e1dc) con los indices que usan sin comprobar."""

    CARRILES, NOTAS = 4, 60

    def __init__(self, slots):
        self.slots, self.scores, self.carrier, self.explosions, self.passes = set(slots), {}, None, 0, []

    def receive(self, packets):
        for identifier, body in packets:
            if identifier == 154:
                assert len(body) == 16
                slot, total, _, lane, key, judge, _ = struct.unpack("<BIHhHBf", body)
                assert slot in self.slots                           # 0x00802609, 0x006da284
                self.scores[slot] = total
                if judge != NADA:
                    assert judge <= 4                               # 0x0087dd6a
                    if lane != -1:
                        assert 0 <= lane < self.CARRILES            # 0x0087dd9c
                        assert 1 <= key <= self.NOTAS               # 0x0087df82
                    if slot == self.carrier and judge != WOW:
                        self.explosions += 1
            else:
                assert (identifier, len(body), body[3:]) == (151, 7, bytes(4)), identifier
                assert body[0] in self.slots and (body[1] in self.slots or body[1] == 0xFF)
                self.carrier = body[0]
                self.passes.append(body[0])


class BombaTests(SalaSinRed):
    def nota(self, session, slot, value, key, judge, lane=1):
        return session.handle(153, struct.pack("<IHhHBf", value, 0, lane, key, judge, key * 2.0), slot=slot)

    def test_partidas_enteras_con_salidas_y_revancha(self):
        # 2, 4 y 6 jugadores, tres partidas seguidas en la misma sala, con notas sin tocar, repetidas, 149 repetidos y
        # salidas a mitad (a veces, la de quien lleva la bomba). Cada paquete respeta lo que el cliente indexa.
        rng = random.Random(4)
        for humans in (2, 4, 6):
            for seed in range(20):
                session = self.sala(4, humans)
                for _ in range(3):
                    now = 1000.0
                    with mock.patch.object(room_runtime.time, "monotonic", side_effect=lambda: now):
                        self.empezar(session)
                        client = ClienteBomba(session.humans)
                        for slot in list(session.humans):
                            client.receive(session.handle(149, b"", slot=slot))
                        for key in range(1, ClienteBomba.NOTAS + 1):
                            now += 2.0
                            if len(session.humans) > 1 and rng.random() < 0.03:
                                slot = client.carrier if rng.random() < 0.5 and client.carrier in session.humans else rng.choice(sorted(session.humans))
                                session.remove_human(slot)
                                client.slots.discard(slot)
                            for slot in rng.sample(sorted(session.humans), len(session.humans)):
                                judge = rng.choice((WOW, WOW, BIEN, NORMAL, MAL, UY, NADA))
                                lane = -1 if judge == NADA else rng.randrange(4)
                                for _ in range(2 if rng.random() < 0.05 else 1):
                                    client.receive(self.nota(session, slot, 100, 0 if lane == -1 else key, judge, lane))
                                if rng.random() < 0.05:
                                    client.receive(session.handle(149, b"", slot=slot))
                        result = session.finish()             # la cancion acaba con la bomba activa
                    self.assertEqual({result[27 + i * 78] for i in range(result[26])}, set(session.humans))
                    self.assertIn(client.carrier, range(humans))
                    self.assertGreater(len(client.passes), 1)
                    # Entran otros en los puestos libres antes de la siguiente partida.
                    for slot in set(range(humans)) - set(session.humans):
                        session.add_human(slot, 200 + slot, b"N%d" % slot, 1, 1)

    def test_notas_que_cerrarian_el_juego_de_los_demas_se_rechazan(self):
        session = self.empezar(self.sala(4))
        for key, judge in ((0, WOW), (1, 5), (1, 254)):
            with self.assertRaises(ValueError):
                self.nota(session, 0, 100, key, judge)
        self.assertEqual(session.scores[0], 0)
        self.assertEqual(self.nota(session, 0, 50, 0, NADA, lane=-1)[0][0], 154)


class BombaEnRedTests(SalaEnRed):
    async def test_partida_con_salida_del_que_lleva_la_bomba(self):
        clients = await self.started_room(4, 2)
        alice, bob = clients
        room = self.server.rooms.get(1)
        events = []
        self.server.event = lambda kind, **_: events.append(kind)
        seen = lambda packets: any(identifier == 154 for identifier, _ in packets)
        view = ClienteBomba({0, 1})
        for key in range(1, 9):
            for slot, client in enumerate(clients):
                judge = (WOW, BIEN, UY, WOW)[(key + slot) % 4]
                await client.send(153, struct.pack("<IHhHBf", 100, 0, 1, key, judge, key * 2.0))
                for other in clients:
                    packets = await base.drain_until(other, seen)
                    if other is bob:
                        view.receive(packets)
        # Se corta la conexion de quien la lleva: el otro sigue jugando, recibe la bomba y sus resultados.
        room.session.bomb_give(0, None)
        alice.close()
        left = await base.drain_until(bob, lambda packets: any(identifier == 35 for identifier, _ in packets))
        self.assertIn(35, [identifier for identifier, _ in left])
        view.slots = {1}
        await bob.send(153, struct.pack("<IHhHBf", 100, 0, 1, 9, WOW, 18.0))
        view.receive(await base.drain_until(bob, seen))
        self.assertEqual(view.carrier, 1)
        await bob.send(80, b"")
        packets = await base.drain_until(bob, lambda packets: any(identifier == 81 for identifier, _ in packets))
        self.assertIn(81, [identifier for identifier, _ in packets])
        self.assertFalse({"server_error", "protocol_error", "room_request_rejected", "room_delivery_failed"} & set(events), events)
        bob.close()


if __name__ == "__main__":
    unittest.main()
