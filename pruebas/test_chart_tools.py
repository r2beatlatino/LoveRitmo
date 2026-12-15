"""Guardado del Creador de Charts y del importador de LoveSpace sobre un servidor sintetico.

Las tablas de prueba se guardan como texto plano (sin cifrar): decode_spak_table y encode_spak_table se
sustituyen por versiones que solo leen y escriben bytes, pero conservan la codificacion de la tabla igual que
las reales (decode_table_text / encode_table_text de music_porter).
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from herramientas import chart_creator as cc
from herramientas import music_porter as mp

COLS = (
    "ID", "Title", "Singer", "Difficulty", "BPM", "Filename", "SoundSourceSN",
    "Genre", "Popularity", "Newsong", "Second", "StartDelayTime",
    "Length", "KeyPatternID", "KeySoundID", "MissionID1", "MissionID2",
    "MissionDanceID", "MissionSuccessDanceID", "MissionFailDanceID",
    "MissionCameraID", "DanceCameraID", "CutOff",
)
OGG = b"OggS" + b"\x01" * 1500


def fake_decode(path, _exe):
    return (bytearray(), *mp.decode_table_text(Path(path).read_bytes()))


def fake_encode(_prefix, text, _exe, encoding="utf-8"):
    return mp.encode_table_text(text, encoding, "Tabla PARAM")


def fake_encrypt(ogg, _exe):
    return b"SNB" + ogg, "aa" * 128, mp.LAB_AUDIO_KEY.hex()


def song_row(sid: int, title: str, filename: str, *, singer="Artista", difficulty=5, sn=None, **extra) -> dict[str, str]:
    row = {
        "ID": str(sid), "Title": title, "Singer": singer, "Difficulty": str(difficulty), "BPM": "120",
        "Filename": filename, "SoundSourceSN": str(sn if sn is not None else sid), "Genre": "Ballad",
        "Popularity": "7", "Newsong": "0", "Second": "90", "StartDelayTime": "1.5",
        "Length": "16,16", "KeyPatternID": "4,4", "KeySoundID": "0,0", "MissionID1": "157,157", "MissionID2": "0,0",
        "MissionDanceID": "501,501", "MissionSuccessDanceID": "601,601", "MissionFailDanceID": "201,201",
        "MissionCameraID": "101,0", "DanceCameraID": "0,241", "CutOff": "123",
    }
    row.update(extra)
    return row


def musictable_text(rows: list[dict[str, str]]) -> str:
    lines = ["ID;PWXL;N;E", f"B;Y{len(rows) + 1};X{len(COLS)};D0 0 {len(rows)} {len(COLS) - 1}"]
    lines += [(f"C;Y1;X{i};" if i == 1 else f"C;X{i};") + f'K"{c}"' for i, c in enumerate(COLS, 1)]
    for y, row in enumerate(rows, 2):
        lines += mp.format_musictable_row(y, {i: row.get(c, "") for i, c in enumerate(COLS, 1)}, len(COLS))
    return "\r\n".join(lines) + "\r\nE\r\n"


def soundhash_text(entries: dict[str, str]) -> str:
    lines = ["ID;PWXL;N;E", 'C;Y1;X1;K"Filename"', 'C;X2;K"MD5"']
    for y, (name, digest) in enumerate(entries.items(), 2):
        lines += [f'C;Y{y};X1;K"{name}"', f'C;X2;K"{digest}"']
    return "\r\n".join(lines) + "\r\nE\r\n"


def make_server(root: Path, rows: list[dict[str, str]] = (), *, encoding="cp1252", plana=False) -> Path:
    """Servidor minimo: local_settings, catalogo, songs.json y overlay con musictable y soundhashtable."""
    overlay = root / "overlay"
    (overlay / "PARAM").mkdir(parents=True)
    (overlay / "Sound/BKG").mkdir(parents=True)
    (root / "data").mkdir()
    (root / "evidence/tables").mkdir(parents=True)
    (root / "client").mkdir()
    (root / "client/LoveRitmo.exe").write_bytes(b"exe")
    entries: dict[str, dict] = {}
    hashes: dict[str, str] = {}
    for row in rows:
        snb = f"{row['Filename']}.snb"
        data = b"SNB-" + snb.encode()
        (overlay / "Sound/BKG" / snb).write_bytes(data)
        hashes[snb] = mp.client_md5(data)
        entries[f"0:{row['ID']}"] = {"key_hex": "bb" * 8, "header_hex": "cc" * 128, "filename": snb, "reconstruction": "fixture"}
    catalog = {"schema": 1, "media_root": str(overlay), "entries": entries}
    if plana:
        catalog["mode"] = "plana"
    (root / "local_settings.json").write_text(json.dumps({"game_root": str(root / "client"), "playable_songs": len(entries)}), encoding="utf-8")
    (root / "data/music-catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    hdr = {i: c for i, c in enumerate(COLS, 1)}
    songs = [mp.parse_song_record(hdr, {i: r.get(c, "") for i, c in enumerate(COLS, 1)}) for r in rows]
    (root / "evidence/songs.json").write_text(json.dumps(songs), encoding="utf-8")
    (overlay / "PARAM/musictable.slk.spak").write_bytes(musictable_text(list(rows)).encode(encoding))
    (overlay / "PARAM/soundhashtable.slk.spak").write_bytes(soundhash_text(hashes).encode(encoding))
    return overlay


def read_rows(overlay: Path) -> dict[int, dict[str, str]]:
    _, text, _ = fake_decode(overlay / "PARAM/musictable.slk.spak", None)
    rows = mp.sylk_rows(text)
    hdr = rows[0]
    return {int(r[1]): {hdr[c]: v for c, v in r.items()} for r in rows[1:] if r.get(1, "").isdigit()}


def chart_meta(sid: int, title: str, filename: str, **extra) -> dict:
    meta = {"id": sid, "title": title, "singer": "Artista", "difficulty": 5, "bpm": 130, "start_delay": 2.0,
            "second": 95, "filename": filename, "sound_source_sn": sid}
    meta.update(extra)
    return meta


BARS = [cc.default_bar(bar_index=0, m1_beats=(1, 2, 1, 2)), cc.default_bar(bar_index=1, m1_beats=(2, 2, 2, 2), is_last=True)]


class SyntheticServerTest(unittest.TestCase):
    def setUp(self):
        for name, fake in (("decode_spak_table", fake_decode), ("encode_spak_table", fake_encode), ("encrypt_ogg_to_snb", fake_encrypt)):
            patcher = patch.object(mp, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class ChartTableCacheTests(SyntheticServerTest):
    """Hallazgo 1: la copia de la musictable en memoria no debe pisar cambios posteriores ni otro servidor."""

    def test_stale_cache_does_not_drop_songs_added_later(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Base", "base_song")])
        cache = cc.read_musictable_cache(root)
        # Mientras el creador tiene la tabla en memoria, el Gestor de Musicas agrega otra cancion.
        hdr = {i: c for i, c in enumerate(COLS, 1)}
        new_row = {i: v for i, v in enumerate(song_row(3002, "Nueva", "nueva_song").values(), 1)}
        mp._apply_ogg_songs_to_overlay(mp.load_server_context(root), [(hdr, new_row, OGG)])
        self.assertIn(3002, read_rows(overlay))

        cc.save_chart_to_overlay(root, chart_meta(3001, "Base", "base_song"), BARS, cached_table=cache[:2])
        rows = read_rows(overlay)
        self.assertIn(3002, rows, "la cancion importada despues de leer la cache desaparecio")
        self.assertEqual(rows[3001]["BPM"], "130")

    def test_cache_from_another_server_is_not_written_into_this_one(self):
        root_a, root_b = self.tmp / "a", self.tmp / "b"
        make_server(root_a, [song_row(3001, "Solo en A", "solo_a")])
        overlay_b = make_server(root_b, [song_row(3001, "Solo en B", "solo_b"), song_row(3005, "Otra de B", "otra_b")])
        cache_a = cc.read_musictable_cache(root_a)

        cc.save_chart_to_overlay(root_b, chart_meta(3001, "Solo en B", "solo_b"), BARS, cached_table=cache_a[:2])
        rows = read_rows(overlay_b)
        self.assertEqual(sorted(rows), [3001, 3005])
        self.assertEqual(rows[3001]["Filename"], "solo_b")


class ChartKeepsOriginalColumnsTests(SyntheticServerTest):
    """Hallazgo 2: volver a guardar una cancion del juego no debe cambiar Genre, Popularity, Newsong ni CutOff."""

    def test_resave_existing_song_keeps_columns_not_in_the_panel(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Original", "orig_song")])
        cc.save_chart_to_overlay(root, chart_meta(3001, "Titulo editado", "orig_song"), BARS)
        row = read_rows(overlay)[3001]
        self.assertEqual((row["Genre"], row["Popularity"], row["Newsong"], row["CutOff"]), ("Ballad", "7", "0", "123"))
        self.assertEqual((row["Title"], row["BPM"]), ("Titulo editado", "130"))
        self.assertEqual(row["MissionID1"], ",".join(str(b["m1"]) for b in BARS))
        songs = json.loads((root / "evidence/songs.json").read_text(encoding="utf-8"))
        self.assertEqual([(s["Newsong"], s["CutOff"]) for s in songs if s["ID"] == 3001], [(0, "123")])

    def test_explicit_meta_overrides_and_new_rows_get_defaults(self):
        hdr = {i: c for i, c in enumerate(COLS, 1)}
        base = {i: v for i, v in enumerate(song_row(3001, "Original", "orig_song").values(), 1)}
        row = cc.build_song_row_dict(hdr, chart_meta(3001, "X", "orig_song", newsong=1), BARS, base_row=base)
        self.assertEqual((row[10], row[23], row[8]), ("1", "123", "Ballad"))
        fresh = cc.build_song_row_dict(hdr, chart_meta(5001, "X", "nuevo"), BARS)
        self.assertEqual((fresh[8], fresh[9], fresh[10], fresh[23]), ("Dance", "0", "1", "50000"))


class ChartSemicolonTests(SyntheticServerTest):
    """Al reescribir la musictable, un ';' de otra cancion no debe duplicarse en cada guardado."""

    def test_semicolons_in_other_rows_survive_repeated_saves(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "A;B", "a_b"), song_row(3002, "Otra", "otra")])
        self.assertEqual(cc.sylk_rows_aware('C;Y1;X1;K"A;;B"'), [{1: "A;B"}])
        for _ in range(2):
            cc.save_chart_to_overlay(root, chart_meta(3002, "Otra", "otra"), BARS)
        self.assertEqual(read_rows(overlay)[3001]["Title"], "A;B")


class ChartAudioReplacementTests(SyntheticServerTest):
    """Hallazgo 3: cambiar el audio de una cancion existente sin pisar audios ajenos y con su fila de hash."""

    def hashes(self, overlay: Path) -> dict[str, str]:
        _, text, _ = fake_decode(overlay / "PARAM/soundhashtable.slk.spak", None)
        return {r[1]: r.get(2, "") for r in mp.sylk_rows(text)[1:]}

    def test_audio_shared_with_another_song_is_not_overwritten(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "compartido"), song_row(3002, "Tema B", "compartido", singer="Otro")])
        snb = overlay / "Sound/BKG/compartido.snb"
        before_snb, before_mt = snb.read_bytes(), (overlay / "PARAM/musictable.slk.spak").read_bytes()
        with self.assertRaisesRegex(ValueError, "otras canciones"):
            cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "compartido"), BARS, OGG)
        self.assertEqual(snb.read_bytes(), before_snb)
        self.assertEqual((overlay / "PARAM/musictable.slk.spak").read_bytes(), before_mt)

    def test_other_difficulties_of_the_same_song_follow_the_new_audio(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a"), song_row(3003, "Tema A", "tema_a", difficulty=8)])
        cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "tema_a"), BARS, OGG)
        snb = (overlay / "Sound/BKG/tema_a.snb").read_bytes()
        self.assertEqual(snb, b"SNB" + OGG)
        self.assertEqual(self.hashes(overlay)["tema_a.snb"], mp.client_md5(snb))
        entries = json.loads((root / "data/music-catalog.json").read_text(encoding="utf-8"))["entries"]
        self.assertEqual(entries["0:3001"]["header_hex"], "aa" * 128)
        self.assertEqual(entries["0:3003"]["header_hex"], "aa" * 128)

    def test_new_filename_gets_its_hash_row(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "compartido"), song_row(3002, "Tema B", "compartido", singer="Otro")])
        cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "tema_a_propio"), BARS, OGG)
        hashes = self.hashes(overlay)
        self.assertEqual(hashes["tema_a_propio.snb"], mp.client_md5(b"SNB" + OGG))
        self.assertIn("compartido.snb", hashes)
        self.assertEqual(read_rows(overlay)[3001]["Filename"], "tema_a_propio")
        self.assertEqual(read_rows(overlay)[3002]["Filename"], "compartido")
        entries = json.loads((root / "data/music-catalog.json").read_text(encoding="utf-8"))["entries"]
        self.assertEqual(entries["0:3001"]["filename"], "tema_a_propio.snb")
        self.assertEqual(entries["0:3002"]["filename"], "compartido.snb")

    def test_plana_catalog_keeps_the_ogg_unencrypted(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")], plana=True)
        cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "tema_a"), BARS, OGG)
        self.assertEqual((overlay / "Sound/BKG/tema_a.snb").read_bytes(), OGG)
        entry = json.loads((root / "data/music-catalog.json").read_text(encoding="utf-8"))["entries"]["0:3001"]
        self.assertNotIn("key_hex", entry)
        self.assertEqual(entry["md5"], mp.client_md5(OGG))
        self.assertTrue((overlay / "soundhashtable.plana.slk").is_file())
        self.assertFalse((root / "evidence/tables/soundhashtable.slk").exists())

    def test_renaming_the_file_without_new_audio_is_rejected(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")])
        with self.assertRaisesRegex(ValueError, "sin cargar audio"):
            cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "otro_nombre"), BARS)
        self.assertEqual(read_rows(overlay)[3001]["Filename"], "tema_a")


class ChartCreateStatusTests(SyntheticServerTest):
    """Hallazgo 4: si music_porter no agrega la cancion, el guardado no debe decir 'created'."""

    def test_same_title_singer_and_difficulty_is_reported_not_created(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")])
        res = cc.save_chart_to_overlay(root, chart_meta(5001, "Tema A", "tema_a_bis"), BARS, OGG)
        self.assertEqual(res["mode"], "already_installed")
        self.assertEqual(res["id"], 3001)
        self.assertNotIn(5001, read_rows(overlay))

    def test_new_song_reports_created_with_its_final_id_and_file(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")])
        res = cc.save_chart_to_overlay(root, chart_meta(5001, "Tema Nuevo", "tema_nuevo"), BARS, OGG)
        self.assertEqual((res["mode"], res["id"], res["filename"]), ("created", 5001, "tema_nuevo"))
        self.assertIn(5001, read_rows(overlay))


class ChartBackupTests(SyntheticServerTest):
    """Hallazgo 5: cada guardado deja una copia con fecha de todo lo que reescribe, no solo la primera musictable."""

    def test_every_save_backs_up_every_file_it_writes(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")])
        mt = overlay / "PARAM/musictable.slk.spak"
        first_mt = mt.read_bytes()
        first_snb = (overlay / "Sound/BKG/tema_a.snb").read_bytes()
        first_catalog = (root / "data/music-catalog.json").read_bytes()
        res1 = cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "tema_a"), BARS, OGG)
        second_mt = mt.read_bytes()
        res2 = cc.save_chart_to_overlay(root, chart_meta(3001, "Tema A", "tema_a", bpm=150), BARS)

        b1, b2 = Path(res1["backup"]), Path(res2["backup"])
        self.assertNotEqual(b1, b2)
        self.assertEqual(b1.parent, (root / "backups/charts").resolve())
        self.assertEqual((b1 / "overlay/PARAM/musictable.slk.spak").read_bytes(), first_mt)
        self.assertEqual((b1 / "overlay/Sound/BKG/tema_a.snb").read_bytes(), first_snb)
        self.assertEqual((b1 / "data/music-catalog.json").read_bytes(), first_catalog)
        for rel in ("overlay/PARAM/soundhashtable.slk.spak", "evidence/songs.json", "local_settings.json"):
            self.assertTrue((b1 / rel).is_file(), rel)
        self.assertEqual((b2 / "overlay/PARAM/musictable.slk.spak").read_bytes(), second_mt)

    def test_new_song_backup_and_no_leftover_when_nothing_is_written(self):
        root = self.tmp / "srv"
        overlay = make_server(root, [song_row(3001, "Tema A", "tema_a")])
        before = (overlay / "PARAM/musictable.slk.spak").read_bytes()
        created = cc.save_chart_to_overlay(root, chart_meta(5001, "Tema Nuevo", "tema_nuevo"), BARS, OGG)
        self.assertEqual((Path(created["backup"]) / "overlay/PARAM/musictable.slk.spak").read_bytes(), before)
        skipped = cc.save_chart_to_overlay(root, chart_meta(5002, "Tema A", "tema_a_bis"), BARS, OGG)
        self.assertIsNone(skipped["backup"])
        self.assertEqual(len(list((root / "backups/charts").iterdir())), 1)


class ImportLovespaceTests(SyntheticServerTest):
    """Hallazgo 6: el importador de LoveSpace usa el camino de music_porter (codificacion, escape, nombres, copias)."""

    def setUp(self):
        super().setUp()
        from herramientas import import_lovespace_song as ils
        self.ils = ils
        for name, fake in (
            ("collect_donors", lambda _root: [(Path("donador.ogg"), [b"", b"", b""])]),
            ("reconstruct_ogg_from_snb", lambda *_a, **_k: (OGG, "donador.ogg", "matching_setup_suffix")),
        ):
            patcher = patch.object(mp, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = self.tmp / "srv"
        # Tabla del cliente en cp1252 con caracteres fuera de latin-1 (U+2013, U+2019), como la real.
        self.overlay = make_server(self.root, [song_row(3001, "Canción – It’s", "cancion_its")])
        self.source = self.tmp / "LoveSpace"
        (self.source / "MediaPath/PARAM").mkdir(parents=True)
        (self.source / "MediaPath/Sound/BKG").mkdir(parents=True)
        (self.source / "LoveSpace.exe").write_bytes(b"exe")
        self.ffmpeg = self.tmp / "ffmpeg.exe"
        self.ffmpeg.write_bytes(b"")
        rows = [
            song_row(4001, "Nueva – canción; ya", "nueva_ls"),
            song_row(4002, "Ruta mala", "..\\..\\evil"),
            song_row(4003, "BPM malo", "bpm_malo", BPM="999"),
        ]
        text = musictable_text(rows).replace("C;X5;K999", "C;X5;Kabc")
        (self.source / "MediaPath/PARAM/musictable.slk.spak").write_bytes(text.encode("cp1252"))
        for name in ("nueva_ls", "bpm_malo"):
            (self.source / f"MediaPath/Sound/BKG/{name}.snb").write_bytes(b"SNB-origen")
        self.mt = self.overlay / "PARAM/musictable.slk.spak"
        self.mt_before = self.mt.read_bytes()

    def run_import(self, song_id):
        return self.ils.import_songs(self.source, ffmpeg_path=self.ffmpeg, song_id=song_id, server_root=self.root)

    def test_keeps_cp1252_and_escapes_semicolons(self):
        res = self.run_import(4001)
        self.assertEqual([(r["id"], r["status"]) for r in res], [(4001, "imported")])
        raw = self.mt.read_bytes()
        self.assertEqual(mp.decode_table_text(raw)[1], "cp1252")
        self.assertIn('K"Nueva – canción;; ya"'.encode("cp1252"), raw)
        rows = read_rows(self.overlay)
        self.assertEqual(rows[3001]["Title"], "Canción – It’s")
        self.assertEqual(rows[4001]["Title"], "Nueva – canción; ya")
        self.assertEqual((self.overlay / "Sound/BKG/nueva_ls.snb").read_bytes(), b"SNB" + OGG)
        backup = Path(res[0]["backup"])
        self.assertEqual(backup.parent, (self.root / "backups/lovespace").resolve())
        self.assertEqual((backup / "overlay/PARAM/musictable.slk.spak").read_bytes(), self.mt_before)

    def test_filename_with_path_is_rejected_without_writing(self):
        with self.assertRaisesRegex(ValueError, "Nombre de audio no permitido"):
            self.run_import(4002)
        self.assertEqual(self.mt.read_bytes(), self.mt_before)
        self.assertEqual(list(self.tmp.rglob("evil*")), [])

    def test_non_numeric_column_is_rejected_before_writing_audio(self):
        with self.assertRaisesRegex(ValueError, "numerica"):
            self.run_import(4003)
        self.assertEqual(self.mt.read_bytes(), self.mt_before)
        self.assertFalse((self.overlay / "Sound/BKG/bpm_malo.snb").exists())


class ProjectJsonTests(unittest.TestCase):
    """Hallazgo 7: un proyecto .json invalido se rechaza con un mensaje en vez de romper el redibujado."""

    def test_valid_project_roundtrip(self):
        bar = dict(BARS[0], arrows=[[1, 2], [3], [4, 1], [2, 3]])
        doc = json.loads(json.dumps({"meta": chart_meta(5001, "Tema", "tema"), "bars": [bar, BARS[1]]}))
        meta, bars = cc.parse_project_doc(doc)
        self.assertEqual(meta, chart_meta(5001, "Tema", "tema"))
        self.assertEqual(bars[0]["arrows"], [[1, 2], [3], [4, 1], [2, 3]])
        self.assertEqual([b["m1"] for b in bars], [b["m1"] for b in BARS])
        self.assertEqual(cc.compute_bar_times(bars, meta["bpm"], meta["start_delay"])[0][0], 2.0)

    def test_invalid_projects_raise_value_error(self):
        good = {"meta": chart_meta(5001, "Tema", "tema"), "bars": [dict(BARS[0])]}
        broken = [
            [],
            {"meta": good["meta"]},
            {"meta": {k: v for k, v in good["meta"].items() if k != "bpm"}, "bars": good["bars"]},
            {"meta": dict(good["meta"], bpm=0), "bars": good["bars"]},
            {"meta": dict(good["meta"], id="abc"), "bars": good["bars"]},
            {"meta": good["meta"], "bars": []},
            {"meta": good["meta"], "bars": [dict(BARS[0], m1=700)]},
            {"meta": good["meta"], "bars": [dict(BARS[0], key_pattern=9)]},
            {"meta": good["meta"], "bars": [{k: v for k, v in BARS[0].items() if k != "length"}]},
            {"meta": good["meta"], "bars": [dict(BARS[0], m2="x")]},
        ]
        for doc in broken:
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                cc.parse_project_doc(doc)

    def test_malformed_recorded_arrows_are_dropped(self):
        doc = {"meta": chart_meta(5001, "Tema", "tema"), "bars": [dict(BARS[0], arrows=[[1], "x"])]}
        _, bars = cc.parse_project_doc(doc)
        self.assertNotIn("arrows", bars[0])
        cc.sample_bar_arrows(bars[0])


if __name__ == "__main__":
    unittest.main()
