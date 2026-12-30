"""Modo 26 («Sin parar de locura 0 space»): mismo x3 que el 18, sin notas de Espacio."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

from cliente import apply_lab_patch, sin_parar_0_space as ns0
from herramientas import music_porter, parches_cliente
from pruebas import test_reparacion2_locura as locura
from servidor.juego import rewards, room_runtime


_SAMPLE_GAMEMODE_SYLK = "\r\n".join([
    "ID;PWXL;N;E",
    "B;Y3;X9;D0 0 2 8",
    'C;Y1;X1;N;K"Serial"',
    'C;X2;N;K"GameMode Name"',
    'C;X3;N;K"GameMode Index"',
    'C;X4;N;K"Show"',
    'C;X5;N;K"Icon FileName"',
    'C;X6;N;K"GameModeInfo Title"',
    'C;X7;N;K"GameModeInfo1"',
    'C;X8;N;K"GameModeInfo2"',
    "C;Y2;X1;N;K11",
    'C;X2;N;K"Sin parar de locura"',
    "C;X3;N;K18",
    'C;X4;N;K"Yes"',
    'C;X5;N;K"loby_nonstopcrazymode_icon.png"',
    'C;X6;N;K"Modo de teclas ilimitadas"',
    'C;X7;N;K"Encárgate de todas las notas que salen sin parar."',
    'C;X8;N;K"Un juego de notas sucesivas solo para Super Pros."',
    "C;Y3;X1;K27",
    'C;X2;K"Castillo de la Princesa"',
    "C;X3;K32",
    'C;X4;N;K"No"',
    'C;X5;K"loby_frozenmode_setup_icon.png"',
    'C;X6;K"Sobrevive"',
    'C;X7;K"1~8 jugadores"',
    'C;X8;K"Pelea"',
    "E",
    "",
])


_SAMPLE_LOADING_SYLK = "\r\n".join([
    "ID;PWXL;N;E",
    "B;Y3;X3;D0 0 2 2",
    'C;Y1;X1;K"SN"',
    'C;X2;K"FileName"',
    "C;Y2;X1;K18",
    'C;X2;N;K"nonstopcrazy_loading.png"',
    "C;Y3;X1;K26",
    'C;X2;N;K"Newmeetingmodeloading.png"',
    "E",
    "",
])


class SinParar0SpaceServerTests(locura.LocuraTests):
    async def test_x3_del_principio_al_final(self):
        # El modo 26 hereda exactamente la dinamica y el multiplicador x3 del modo 18 en partida real.
        await self.partida(ns0.NONSTOP_0SPACE_MODE, lambda points: points * 3)

    def test_room_session_mode_26_applies_x3_and_rewards_match_mode_18(self):
        self.assertEqual(room_runtime.NONSTOP_FACTOR[26], 3)
        session = room_runtime.RoomSession({}, mode=26, bot_count=0, songs_path=self.server.songs_path)
        session.songs = {1: {"BPM": 120.0, "StartDelayTime": 0.0, "Second": 60.0}}
        session.song_id = 1
        session.add_human(1, 101, b"P1", 1, 1)
        session.start()

        _, body = session.handle(186, struct.pack("<HBIHHfB", 26, 1, 1500, 0, 0, 1.0, 1), slot=0)[0]
        self.assertEqual(body[:4], struct.pack("<HBB", 26, 1, 0))
        self.assertEqual(struct.unpack_from("<I", body, 4)[0], 4500)

        _, combo_body = session.handle(186, struct.pack("<HBH", 26, 2, 42), slot=0)[0]
        self.assertEqual(combo_body, struct.pack("<HBBH", 26, 2, 0, 42))

        for score in (1000, 125_000, 1_400_000):
            for humans, rank in ((1, 1), (3, 1), (3, 2)):
                self.assertEqual(
                    rewards.song_rewards(score, rank=rank, humans=humans, mode=26),
                    rewards.song_rewards(score, rank=rank, humans=humans, mode=18),
                )

    def test_room_session_accepts_songs_sharing_sound_source_sn(self):
        class Catalog:
            entries = {"0:951": {}, "0:13021": {}}

        sample_songs = [
            {"ID": 951, "Title": "Base", "Difficulty": 4, "BPM": 180.0, "SoundSourceSN": 951, "Second": 172.0, "StartDelayTime": 1.0},
            {"ID": 952, "Title": "Alt 8*", "Difficulty": 8, "BPM": 180.0, "SoundSourceSN": 951, "Second": 172.0, "StartDelayTime": 1.0},
            {"ID": 13022, "Title": "Alt 5*", "Difficulty": 5, "BPM": 292.0, "SoundSourceSN": 13021, "Second": 171.0, "StartDelayTime": 1.0},
            {"ID": 9999, "Title": "Sin audio", "Difficulty": 6, "BPM": 120.0, "SoundSourceSN": 9999, "Second": 100.0, "StartDelayTime": 1.0},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            songs_path = Path(tmp) / "songs.json"
            songs_path.write_text(json.dumps(sample_songs), encoding="utf-8")
            session = room_runtime.RoomSession(Catalog(), mode=26, bot_count=0, songs_path=songs_path)
            self.assertEqual(sorted(session.songs), [951, 952, 13022])
            session.change(struct.pack("<BBIBBBBBBHHBB", 26, 1, 951, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0))
            for song_id in (952, 13022):
                info = session.change(struct.pack("<BBIBBBBBBHHBB", 26, 1, song_id, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0))
                self.assertEqual(struct.unpack_from("<I", info, 2)[0], song_id)
                self.assertEqual(session.song_id, song_id)
            with self.assertRaises(ValueError):
                session.change(struct.pack("<BBIBBBBBBHHBB", 26, 1, 9999, 1, 1, 1, 0, 0, 0, 70, 310, 0, 0))


class SinParar0SpaceClientTests(unittest.TestCase):
    def test_client_fixes_include_nonstop_0space_sites(self):
        entries = ns0.nonstop_0space_patch_entries()
        by_va = {va: (before, after) for va, before, after, _ in entries}
        self.assertIn(ns0.FACTORY_SLOT_26_VA, by_va)
        self.assertEqual(bytes.fromhex(by_va[ns0.FACTORY_SLOT_26_VA][1]), struct.pack("<I", ns0.FACTORY_NONSTOP_CRAZY))
        self.assertEqual(bytes.fromhex(by_va[ns0.RESULT_SLOT_26_VA][1]), struct.pack("<I", ns0.RESULT_NONSTOP))
        self.assertEqual(by_va[ns0.FLAG_TABLE_26_IMM_VA], ("01", "00"))

        for va in (ns0.HOOK_BEAT_VA, ns0.HOOK_PKT186_1_VA, ns0.HOOK_PKT186_2_VA):
            self.assertIn(va, by_va)
        self.assertNotIn(0x0085ECED, by_va)

        # Toda entrada llega tanto a CLIENT_FIXES como a arreglos() para el launcher.
        fix_vas = {va for va, *_ in apply_lab_patch.CLIENT_FIXES}
        launcher_vas = {va for va, *_ in parches_cliente.arreglos([])}
        for va in by_va:
            self.assertIn(va, fix_vas)
            self.assertIn(va, launcher_vas)

    def test_patch_gamemodetable_sylk_adds_and_replaces_icon_idempotently(self):
        patched = ns0.patch_gamemodetable_sylk(_SAMPLE_GAMEMODE_SYLK)
        self.assertEqual(ns0.patch_gamemodetable_sylk(patched), patched)
        self.assertIn("B;Y4;X9;D0 0 3 8", patched)
        rows = ns0.sylk_rows(patched)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1][5], "loby_nonstopcrazymode_icon.png")
        self.assertEqual(rows[-1][1], "28")
        self.assertEqual(rows[-1][2], ns0.NONSTOP_0SPACE_NAME)
        self.assertEqual(rows[-1][3], "26")
        self.assertEqual(rows[-1][4], "Yes")
        self.assertEqual(rows[-1][5], ns0.NONSTOP_0SPACE_ICON)
        self.assertTrue(patched.rstrip("\r\n").endswith("E"))

        legacy = patched.replace(ns0.NONSTOP_0SPACE_ICON, "loby_nonstopcrazymode_icon.png", 1)
        # Simular fila 26 existente con el icono del modo 18 -> solo cambia la fila 26.
        legacy_rows = legacy.splitlines()
        for i, line in enumerate(legacy_rows):
            if "C;Y4;" in line:
                legacy = "\r\n".join(legacy_rows[:i] + [
                    line,
                    *[l.replace(ns0.NONSTOP_0SPACE_ICON, "loby_nonstopcrazymode_icon.png") for l in legacy_rows[i + 1:]]
                ]) + "\r\n"
                break
        migrated = ns0.patch_gamemodetable_sylk(legacy)
        migrated_rows = ns0.sylk_rows(migrated)
        self.assertEqual(migrated_rows[1][5], "loby_nonstopcrazymode_icon.png")
        self.assertEqual(migrated_rows[-1][5], ns0.NONSTOP_0SPACE_ICON)
        self.assertEqual(ns0.patch_gamemodetable_sylk(migrated), migrated)

    def test_patch_loadingimageinfotable_and_qpack_spak(self):
        updated = ns0.patch_loadingimageinfotable_sylk(_SAMPLE_LOADING_SYLK)
        self.assertEqual(ns0.patch_loadingimageinfotable_sylk(updated), updated)
        rows = ns0.sylk_rows(updated)
        self.assertEqual(rows[1][2], "nonstopcrazy_loading.png")
        self.assertEqual(rows[2][2], ns0.NONSTOP_0SPACE_LOADING)

        without_26 = "\r\n".join(_SAMPLE_LOADING_SYLK.splitlines()[:6] + ["E", ""])
        added = ns0.patch_loadingimageinfotable_sylk(without_26)
        self.assertIn("B;Y3;X3;D0 0 2 2", added)
        self.assertEqual(ns0.sylk_rows(added)[-1], {1: "26", 2: ns0.NONSTOP_0SPACE_LOADING})

        payload = b"\x89PNG\r\n\x1a\nmode26"
        raw = ns0.build_qpack_spak(ns0.NONSTOP_0SPACE_ICON, payload)
        with tempfile.TemporaryDirectory() as tmp:
            spak = Path(tmp) / f"{ns0.NONSTOP_0SPACE_ICON}.spak"
            spak.write_bytes(raw)
            entries = list(music_porter.qpack_entries(spak))
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["name"], ns0.NONSTOP_0SPACE_ICON)
            self.assertEqual(music_porter.read_member(spak, entries[0]), payload)


if __name__ == "__main__":
    unittest.main()
