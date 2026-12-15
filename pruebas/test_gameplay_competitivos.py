"""Modos competitivos: Revientate bomba (4), Pelea de baile en equipo (16) y Batalla en equipos (2), Sobrevivencia (8) y
Batalla Fam (22), Torneo de batalla (27) y Capturar WOW (23).

Los modelos de cliente de este archivo aplican lo que hace el receptor del ejecutable con cada paquete (direcciones
en cada uno) y comprueban los indices que el juego usa sin mirar. No necesitan las tablas ni el juego.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import json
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


if __name__ == "__main__":
    unittest.main()
