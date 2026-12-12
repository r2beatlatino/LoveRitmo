"""Música publicable sin llaves: donadores fabricados con libvorbis (herramientas/vorbis_cabeceras), la búsqueda del
setup de una canción sin donador (herramientas/fabricar_setup.py) y el árbol de la versión del cliente
(herramientas/armar_version_cliente.py). Ver documentacion/MUSICA.md.

Sin el juego: todo se arma acá con Oggs y tablas sintéticos (un «exe» falso con las constantes de pi y una llave PARAM
inventada). Con el juego (LOVERITMO_EXE o client-firmado/): el tutorial original se reconstruye con el donador versionado.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import hashlib
import json
import os
import random
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from herramientas import fabricar_setup
from herramientas.armar_version_cliente import build
from herramientas.music_porter import (FABRICATED_HEADERS_DIR, FABRICATED_METHOD, client_md5, encode_spak_table,
                                       fabricated_donors, find_compatible_packets, reconstruct_ogg_from_snb)
from herramientas.musica_plana import LAB_KEY, check_ogg
from servidor.juego.musicdata import Blowfish, make_page, pi_tables, snb_from_ogg, update_page

BASE = Path(__file__).resolve().parents[1]
EXE = Path(os.environ.get("LOVERITMO_EXE") or BASE / "client-firmado" / "LoveRitmo.exe")
TUTORIAL = EXE.parent / "MediaPath" / "Sound" / "BKG" / "tutorial_mission.snb"


# --- Oggs sintéticos (no son audio de nadie) --------------------------------------------------------

def vorbis_headers(seed, setup_size=2600, tail=b""):
    """Tres paquetes con forma de encabezado Vorbis; `tail` fija el final del setup (para señuelos parecidos)."""
    rnd = random.Random(seed)
    identification = b"\x01vorbis" + struct.pack("<IBIiii", 0, 1, 44100, 0, 80000 + seed, 0) + bytes((0xB8, 1))
    comment = b"\x03vorbis" + struct.pack("<I", 9) + b"sintetico" + struct.pack("<I", 0) + b"\x01"
    body = bytes(rnd.randrange(256) for _ in range(setup_size - 7 - len(tail)))
    setup = b"\x05vorbis" + body + tail
    return [identification, comment, setup]


def synthetic_ogg(packets, seed=0, audio_pages=3):
    """Ogg armado igual que music_porter.rebuild_ogg (identificación en la página 0, comentario y setup en la 1)."""
    rnd = random.Random(1000 + seed)
    serial = 0x4C520000 + seed
    ogg = make_page([packets[0]], serial, 0, 2) + make_page([packets[1], packets[2]], serial, 1)
    for number in range(audio_pages):
        audio = bytes(rnd.randrange(256) for _ in range(900))
        lacing = [255] * (len(audio) // 255) + [len(audio) % 255]
        flags = 4 if number == audio_pages - 1 else 0
        page = (b"OggS" + bytes((0, flags)) + struct.pack("<q", 1024 * (number + 1)) + struct.pack("<II", serial, number + 2)
                + bytes(4) + bytes((len(lacing),)) + bytes(lacing) + audio)
        ogg += update_page(page)
    return ogg


def packed_bits(bits):
    """Bytes a partir de bits en el orden de Vorbis (el primero es el menos significativo del primer byte)."""
    bits += "0" * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8][::-1], 2) for i in range(0, len(bits), 8))


def write_triple(folder, config, packets, legacy=False):
    folder.mkdir(parents=True, exist_ok=True)
    names = (("id", "cm", "bin") if legacy else ("id.bin", "cm.bin", "setup.bin"))
    for suffix, data in zip(names, packets):
        (folder / f"{config}.{suffix}").write_bytes(data)


class DonadoresVersionadosTests(unittest.TestCase):
    def test_se_cargan_y_coinciden_con_su_sha256(self):
        index = json.loads((FABRICATED_HEADERS_DIR / "indice.json").read_text(encoding="utf-8"))
        donors = fabricated_donors()
        self.assertGreaterEqual(len(donors), 1)
        self.assertEqual(len(donors), len(index["cabeceras"]))
        readme = (FABRICATED_HEADERS_DIR / "LEEME.md").read_text(encoding="utf-8")
        for item, (path, packets) in zip(index["cabeceras"], donors):
            for part, packet, magic in zip(("identificacion", "comentario", "setup"), packets, (1, 3, 5)):
                info = item[part]
                data = (FABRICATED_HEADERS_DIR / info["archivo"]).read_bytes()
                self.assertEqual(data, packet)
                self.assertEqual((hashlib.sha256(data).hexdigest(), len(data)), (info["sha256"], info["bytes"]))
                self.assertTrue(data.startswith(bytes((magic,)) + b"vorbis"), info["archivo"])
                self.assertIn(info["sha256"], readme, "LEEME.md tiene que listar el sha256 de " + info["archivo"])
                self.assertTrue(info["archivo"].endswith(".bin"))
        tutorial = next(item for item in index["cabeceras"] if "tutorial_mission.snb" in item.get("usada_por", []))
        self.assertEqual((tutorial["libvorbis"], tutorial["canales"], tutorial["frecuencia"], tutorial["calidad"]),
                         ("1.0.1", 1, 44100, 0.4))
        self.assertEqual(tutorial["setup"]["sha256"], "19dd62861dc39bd0a9f47b10f3fdd849056030fc033c997d3d571c312eeb933c")

    def test_un_donador_alterado_se_rechaza(self):
        with tempfile.TemporaryDirectory() as carpeta:
            copia = Path(carpeta) / "cabeceras"
            shutil.copytree(FABRICATED_HEADERS_DIR, copia)
            self.assertEqual(len(fabricated_donors(copia)), len(fabricated_donors()))
            setup = next(copia.rglob("*.setup.bin"))
            data = bytearray(setup.read_bytes())
            data[100] ^= 1
            setup.write_bytes(bytes(data))
            with self.assertRaises(ValueError):
                fabricated_donors(copia)
        self.assertEqual(fabricated_donors(Path(tempfile.gettempdir()) / "no-existe-lr"), [])

    def test_orden_ogg_exacto_luego_fabricado_luego_empalme(self):
        real = vorbis_headers(1)
        made = vorbis_headers(2, tail=real[2][-200:])
        suffix = real[2][-150:]
        donors, fabricated = [(Path("a.ogg"), real)], [(Path("f.setup.bin"), made)]
        self.assertEqual([m for _, _, m in find_compatible_packets(donors, suffix, fabricated)], ["matching_setup_suffix"])
        self.assertEqual([m for _, _, m in find_compatible_packets([], suffix, fabricated)], [FABRICATED_METHOD])
        other = vorbis_headers(3)
        self.assertEqual(find_compatible_packets([(Path("b.ogg"), other)], suffix, ()), [])

    def test_la_preparacion_inicial_tambien_los_prueba(self):
        from cliente.prepare_audio_overlay import setup_choices
        real, made = vorbis_headers(4), vorbis_headers(5)
        suffix = made[2][-120:]
        self.assertEqual([m for _, _, m in setup_choices([(Path("a.ogg"), real)], suffix, [(Path("f"), made)])],
                         [FABRICATED_METHOD])
        self.assertEqual(setup_choices([(Path("a.ogg"), real)], suffix), [])

    def test_generar_sin_llave_no_inventa_nada(self):
        from herramientas.musica_plana import recover_without_key
        ogg = synthetic_ogg(vorbis_headers(6), 6)
        snb, _ = snb_from_ogg(Blowfish(None, LAB_KEY), ogg)
        with tempfile.TemporaryDirectory() as carpeta:
            path = Path(carpeta) / "x.snb"
            path.write_bytes(snb)
            self.assertEqual(recover_without_key(path, snb)[:2], (None, None))     # ningún donador versionado le sirve
            self.assertEqual(recover_without_key(path, ogg)[:2], (ogg, "plain_ogg"))

    def test_versionados_sin_archivos_del_juego(self):
        for path in FABRICATED_HEADERS_DIR.rglob("*"):
            if path.is_file():
                self.assertNotIn(path.suffix.lower(), {".ogg", ".snb", ".slk", ".spak", ".exe", ".dll"}, path.name)


class BuscarSetupTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.dir = Path(carpeta.name)
        self.packets = vorbis_headers(7, setup_size=3200)
        self.ogg = synthetic_ogg(self.packets, 7)
        snb, _ = snb_from_ogg(Blowfish(None, LAB_KEY), self.ogg)     # el principio queda cifrado, como en Softnyx
        self.snb = self.dir / "cancion.snb"
        self.snb.write_bytes(snb)
        self.setups = self.dir / "generado"
        write_triple(self.setups / "1.0.1", "c1_44100_q40", self.packets)
        write_triple(self.setups / "1.0.1", "c2_44100_q40", vorbis_headers(8, setup_size=3200))
        # Señuelo: comparte los últimos 300 bytes (mapeos y modos) pero no el resto.
        write_triple(self.setups / "1.1.0", "c1_44100_q40", vorbis_headers(9, setup_size=3300, tail=self.packets[2][-300:]))
        write_triple(self.setups / "1.0", "c1_48000_q45", vorbis_headers(10), legacy=True)

    def test_encuentra_el_setup_exacto(self):
        setups = fabricar_setup.generated_setups(self.setups)
        self.assertEqual(sorted(s.nombre for s in setups), ["libvorbis-1.0.1/c1_44100_q40", "libvorbis-1.0.1/c2_44100_q40",
                                                           "libvorbis-1.0/c1_48000_q45", "libvorbis-1.1.0/c1_44100_q40"])
        suffix = fabricar_setup.clear_setup_suffix(self.snb.read_bytes())
        self.assertGreater(len(suffix), 1000)
        found = fabricar_setup.find_exact(suffix, setups)
        self.assertEqual([s.nombre for s in found], ["libvorbis-1.0.1/c1_44100_q40"])

    def test_diagnostico_bit_a_bit(self):
        suffix = fabricar_setup.clear_setup_suffix(self.snb.read_bytes())
        ranking = fabricar_setup.diagnose(suffix, fabricar_setup.generated_setups(self.setups))
        self.assertEqual((ranking[0]["setup"], ranking[0]["exacto"]), ("libvorbis-1.0.1/c1_44100_q40", True))
        self.assertEqual(ranking[0]["bits_finales_iguales"], ranking[0]["bits_en_claro"])
        decoy = next(r for r in ranking if r["setup"] == "libvorbis-1.1.0/c1_44100_q40")
        self.assertFalse(decoy["exacto"])
        self.assertGreaterEqual(decoy["bits_finales_iguales"], 300 * 8 - 8)
        self.assertLess(decoy["bits_finales_iguales"], ranking[0]["bits_finales_iguales"])
        # Corrido dentro del byte (otro largo en bits antes del final común): se alinea en el bit de framing.
        rnd = random.Random(5)
        tail = "".join(rnd.choice("01") for _ in range(203))
        a, b = packed_bits("111" + tail + "1"), packed_bits("0000000" + tail + "1")
        self.assertFalse(a.endswith(b[-3:]) and b.endswith(a[-3:]) and a[-25:] == b[-25:])
        self.assertEqual(fabricar_setup.common_tail_bits(a, b), len(tail) + 1)

    def test_guardar_y_reconstruir_el_ogg_original(self):
        suffix = fabricar_setup.clear_setup_suffix(self.snb.read_bytes())
        [item] = fabricar_setup.find_exact(suffix, fabricar_setup.generated_setups(self.setups))
        destino = self.dir / "versionados"
        entry = fabricar_setup.save_donor(item, "cancion.snb", destino)
        self.assertEqual(entry["setup"]["sha256"], hashlib.sha256(self.packets[2]).hexdigest())
        again = fabricar_setup.save_donor(item, "otra.snb", destino)
        self.assertEqual(again["usada_por"], ["cancion.snb", "otra.snb"])
        donors = fabricated_donors(destino)
        self.assertEqual(len(donors), 1)
        ogg, _, method = reconstruct_ogg_from_snb(self.snb, [], None, donors)
        self.assertEqual(method, FABRICATED_METHOD)
        self.assertEqual(ogg, self.ogg)
        check_ogg(ogg)
        with self.assertRaises(ValueError):
            reconstruct_ogg_from_snb(self.snb, [], None, [])

    def test_sin_identificacion_no_se_guarda(self):
        legacy = next(s for s in fabricar_setup.generated_setups(self.setups) if s.version == "1.0")
        legacy.identification = None
        with self.assertRaises(ValueError):
            fabricar_setup.save_donor(legacy, "x.snb", self.dir / "versionados")


# --- Versión del cliente --------------------------------------------------------------------------

PARAM_KEY = b"LovebeatPRUEBA"      # inventada: el exe falso no es el del juego


def fake_exe(path):
    p, s = pi_tables()
    path.write_bytes(b"\0" * 64 + struct.pack("<18I", *p) + struct.pack("<1024I", *s) + b"\0" + PARAM_KEY + b"\0")


def fake_spak(path, exe, rows):
    text = 'ID;PSCALC3\r\nC;X1;Y1;K"Filename"\r\nC;X2;Y1;K"MD5"\r\n'
    for number, (name, digest) in enumerate(rows, 2):
        text += f'C;X1;Y{number};K"{name}"\r\nC;X2;Y{number};K"{digest}"\r\n'
    text += "E\r\n"
    entry = b"soundhashtable.slk".ljust(512, b"\0") + struct.pack("<II", 0, 21 + 520)
    prefix = bytearray(b"QPACK\0" + bytes(4) + struct.pack("<I", 1) + bytes(7) + entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_spak_table(prefix, text, exe, "ascii"))


class VersionClienteTests(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.dir = Path(carpeta.name)
        self.cliente = self.dir / "cliente"
        self.plana = self.dir / "plana"
        exe = self.cliente / "LoveRitmo.exe"
        exe.parent.mkdir()
        fake_exe(exe)
        self.exe = exe
        self.oggs = {name: synthetic_ogg(vorbis_headers(seed), seed) for seed, name in enumerate(("a.snb", "b.snb", "mixta.snb"), 20)}
        bkg = self.cliente / "MediaPath" / "Sound" / "BKG"
        bkg.mkdir(parents=True)
        (bkg / "a.snb").write_bytes(b"cifrado" + bytes(2000))            # la versión anterior, cifrada
        (bkg / "b.snb").write_bytes(self.oggs["b.snb"])                    # ya igual a la plana
        (bkg / "Mixta.snb").write_bytes(b"otra cosa" + bytes(500))        # mayúsculas como en el cliente
        fake_spak(self.cliente / "MediaPath" / "PARAM" / "soundhashtable.slk.spak", exe, [("a.snb", "0")])
        plana_bkg = self.plana / "Sound" / "BKG"
        plana_bkg.mkdir(parents=True)
        for name, data in self.oggs.items():
            (plana_bkg / name).write_bytes(data)
        fake_spak(self.plana / "PARAM" / "soundhashtable.slk.spak", exe,
                  [(name, client_md5(data)) for name, data in self.oggs.items()])

    def test_arma_solo_lo_que_cambia(self):
        salida = self.dir / "version"
        document = build(self.cliente, self.plana, salida, version="2026.12.20", log=lambda _: None)
        paths = [item["path"] for item in document["files"]]
        self.assertEqual(paths, ["MediaPath/Sound/BKG/a.snb", "MediaPath/Sound/BKG/Mixta.snb",
                                 "MediaPath/PARAM/soundhashtable.slk.spak"])
        self.assertEqual((document["sin_cambios"], document["musica"], document["version"]), (1, "plana", "2026.12.20"))
        arbol = salida / "cliente"
        found = sorted(p.relative_to(arbol).as_posix() for p in arbol.rglob("*") if p.is_file())
        self.assertEqual(found, sorted(paths))
        for item in document["files"]:
            data = (arbol / item["path"]).read_bytes()
            self.assertEqual((hashlib.md5(data).hexdigest(), len(data)), (item["md5"], item["size"]))
        self.assertEqual((arbol / "MediaPath/Sound/BKG/a.snb").read_bytes(), self.oggs["a.snb"])
        self.assertEqual(json.loads((salida / "cambios.json").read_text(encoding="utf-8")), document)
        self.assertEqual(document["avisos"], [])
        self.assertFalse((self.dir / "version.armando").exists())
        with self.assertRaises(ValueError):                         # siempre en una carpeta nueva
            build(self.cliente, self.plana, salida, log=lambda _: None)

    def test_compara_con_la_lista_publicada(self):
        lista = self.dir / "manifest.json"
        lista.write_text(json.dumps({"files": [
            {"path": "MediaPath/Sound/BKG/a.snb", "md5": hashlib.md5(self.oggs["a.snb"]).hexdigest(), "size": len(self.oggs["a.snb"])},
            {"path": "MediaPath/Sound/BKG/b.snb", "md5": "0" * 32, "size": 1}]}), encoding="utf-8")
        document = build(self.cliente, self.plana, self.dir / "v2", base_list=lista, log=lambda _: None)
        # a.snb ya está publicada igual; b.snb publicada distinta; Mixta.snb y la tabla no están en la lista.
        self.assertEqual([item["path"] for item in document["files"]],
                         ["MediaPath/Sound/BKG/b.snb", "MediaPath/Sound/BKG/Mixta.snb", "MediaPath/PARAM/soundhashtable.slk.spak"])
        self.assertEqual(document["sin_cambios"], 1)

    def test_se_niega_si_queda_un_archivo_cifrado(self):
        (self.plana / "Sound" / "BKG" / "tutorial_mission.snb").write_bytes(b"\x9a" * 3000)
        with self.assertRaisesRegex(ValueError, "tutorial_mission.snb"):
            build(self.cliente, self.plana, self.dir / "v3", log=lambda _: None)
        self.assertFalse((self.dir / "v3").exists())

    def test_se_niega_si_la_tabla_no_coincide(self):
        fake_spak(self.plana / "PARAM" / "soundhashtable.slk.spak", self.exe,
                  [(name, "f" * 30) for name in self.oggs])
        with self.assertRaisesRegex(ValueError, "SoundHashTable"):
            build(self.cliente, self.plana, self.dir / "v4", log=lambda _: None)

    def test_avisos_y_salida_protegida(self):
        fake_spak(self.plana / "PARAM" / "soundhashtable.slk.spak", self.exe,
                  [(name, client_md5(data)) for name, data in self.oggs.items() if name != "b.snb"] + [("falta.snb", "1")])
        document = build(self.cliente, self.plana, self.dir / "v5", log=lambda _: None)
        self.assertTrue(any("falta.snb" in aviso for aviso in document["avisos"]))
        self.assertTrue(any(aviso.startswith("b.snb no está en SoundHashTable") for aviso in document["avisos"]))
        with self.assertRaises(ValueError):
            build(self.cliente, self.plana, self.plana / "adentro", log=lambda _: None)


@unittest.skipUnless(TUTORIAL.is_file(), "sin el tutorial original del juego")
class TutorialDelJuegoTests(unittest.TestCase):
    def test_el_tutorial_se_reconstruye_con_el_donador_versionado(self):
        data = TUTORIAL.read_bytes()
        if data.startswith(b"OggS"):
            self.skipTest("ese tutorial ya es un Ogg plano")
        ogg, _, method = reconstruct_ogg_from_snb(TUTORIAL, [], None, fabricated_donors())
        self.assertEqual(method, FABRICATED_METHOD)
        check_ogg(ogg)
        self.assertEqual(ogg[-1000:], data[-1000:])          # el audio original queda tal cual
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            with tempfile.TemporaryDirectory() as carpeta:
                path = Path(carpeta) / "tutorial.ogg"
                path.write_bytes(ogg)
                result = subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
                                        capture_output=True, timeout=120)
                self.assertEqual((result.returncode, result.stderr), (0, b""))


if __name__ == "__main__":
    unittest.main()
