"""Frecuencia de muestreo mal declarada: herramientas/arreglar_frecuencia.py y la guarda de music_porter.

Sin el juego ni archivos reales: los Ogg son pulsos fabricados con FFmpeg (se saltan si no hay FFmpeg) y el "exe"
es falso, con las constantes de pi y una llave PARAM inventada.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import json
import random
import struct
import subprocess
import tempfile
import unittest
import wave
from array import array
from pathlib import Path

from herramientas import arreglar_frecuencia as af
from herramientas import music_porter as mp
from servidor.juego.musicdata import pi_tables

FFMPEG = mp.default_ffmpeg()
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BPM, SEGUNDOS, PARAM = 128, 40, b"LovebeatPRUEBA"


def fabricar_ogg(carpeta, frecuencia=48000):
    """Pulsos a BPM (acento cada 4 y corcheas flojas) codificados con libvorbis."""
    azar = random.Random(7)
    muestras = array("h", bytes(2 * frecuencia * SEGUNDOS))
    corchea = 60 / BPM / 2
    for i in range(int(SEGUNDOS / corchea)):
        fuerza = 26000 if i % 8 == 0 else 14000 if i % 2 == 0 else 4000
        inicio = int(i * corchea * frecuencia)
        for j in range(min(600, len(muestras) - inicio)):
            muestras[inicio + j] = int(azar.uniform(-fuerza, fuerza) * (1 - j / 600))
    origen, destino = Path(carpeta) / "pulsos.wav", Path(carpeta) / "pulsos.ogg"
    with wave.open(str(origen), "wb") as salida:
        salida.setnchannels(1)
        salida.setsampwidth(2)
        salida.setframerate(frecuencia)
        salida.writeframes(muestras.tobytes())
    hecho = subprocess.run([str(FFMPEG), "-v", "error", "-y", "-i", str(origen), "-ac", "2", "-c:a", "libvorbis",
                            "-q:a", "4", str(destino)], capture_output=True, creationflags=SIN_VENTANA)
    if hecho.returncode:
        raise unittest.SkipTest("este FFmpeg no puede codificar con libvorbis")
    return destino.read_bytes()


def duracion_decodificada(carpeta, ogg):
    """Segundos que dura al sonar, segun FFmpeg."""
    archivo = Path(carpeta) / "medir.ogg"
    archivo.write_bytes(ogg)
    hecho = subprocess.run([str(FFMPEG), "-v", "error", "-xerror", "-i", str(archivo), "-ac", "1", "-ar", "8000",
                            "-f", "s16le", "-"], capture_output=True, check=True, creationflags=SIN_VENTANA)
    assert not hecho.stderr, hecho.stderr
    return len(hecho.stdout) / 2 / 8000


def fila(second=SEGUNDOS, bpm=BPM, sid=1):
    return {"ID": sid, "Title": f"Prueba {sid}", "Second": second, "BPM": bpm}


class GuardaTests(unittest.TestCase):
    def test_detecta_la_frecuencia_coherente(self):
        mal = mp.comprobar_frecuencia(48000 * 234, 44100, 234)
        self.assertEqual((mal["coherente"], mal["discordancia"]), (48000, True))
        self.assertAlmostEqual(mal["razon"], 48000 / 44100)
        bien = mp.comprobar_frecuencia(44100 * 234, 44100, 234)
        self.assertEqual((bien["coherente"], bien["discordancia"]), (44100, False))
        for segundos in (0, 100):  # sin Second, o un Second que no explica ninguna frecuencia
            nada = mp.comprobar_frecuencia(44100 * 234, 44100, segundos)
            self.assertEqual((nada["coherente"], nada["discordancia"]), (None, False))

    def test_solo_avisa_por_el_registro(self):
        ident = b"\x01vorbis" + struct.pack("<IBIiii", 0, 2, 44100, 0, 0, 0) + b"\xb8\x01"
        audio = bytearray(mp.make_page([b"x"], 1, 1))
        struct.pack_into("<q", audio, 6, 48000 * 200)
        ogg = mp.make_page([ident], 1, 0, 2) + mp.update_page(audio)
        registro = []
        mp.avisar_frecuencia(ogg, "200", "a.snb", registro.append)
        self.assertEqual(len(registro), 1)
        self.assertIn("48000", registro[0])
        for caso in ((ogg, "218"), (ogg, ""), (ogg, "no es un numero"), (b"basura", "200")):
            mp.avisar_frecuencia(*caso, "a.snb", registro.append)
        self.assertEqual(len(registro), 1)


@unittest.skipIf(FFMPEG is None, "no hay FFmpeg")
class ConFFmpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        carpeta = tempfile.TemporaryDirectory()
        cls.addClassCleanup(carpeta.cleanup)
        cls.sano = fabricar_ogg(carpeta.name)
        cls.lento = af.corregir_frecuencia(cls.sano, 44100)  # el fallo: audio de 48000 que dice 44100

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.dir = Path(carpeta.name)

    def test_lee_la_identificacion(self):
        datos = af.leer_identificacion(self.sano)
        self.assertEqual((datos["canales"], datos["frecuencia"]), (2, 48000))
        posicion = datos["posicion_frecuencia"]
        self.assertEqual(struct.unpack_from("<I", self.sano, posicion)[0], 48000)
        with self.assertRaises(ValueError):
            af.leer_identificacion(b"OggS" + bytes(100))

    def test_corrige_con_crc_valido_y_cambia_la_duracion(self):
        arreglado = af.corregir_frecuencia(self.lento, 48000)
        self.assertEqual(arreglado, self.sano)  # el CRC queda igual al que puso libvorbis
        primera = mp.ogg_pages(arreglado)[0]
        self.assertEqual(mp.update_page(primera), bytes(primera))
        lenta, buena = duracion_decodificada(self.dir, self.lento), duracion_decodificada(self.dir, arreglado)
        self.assertAlmostEqual(lenta / buena, 48000 / 44100, delta=0.002)

    def test_el_audio_queda_identico(self):
        arreglado = af.corregir_frecuencia(self.lento, 48000)
        self.assertEqual(len(arreglado), len(self.lento))
        posicion = af.leer_identificacion(self.lento)["posicion_frecuencia"]
        permitidas = set(range(22, 26)) | set(range(posicion, posicion + 4))
        cambiadas = {i for i, (a, b) in enumerate(zip(self.lento, arreglado)) if a != b}
        self.assertTrue(cambiadas)
        self.assertLessEqual(cambiadas, permitidas)

    def test_diagnostico(self):
        self.assertEqual(af.diagnosticar(self.lento, [fila()], FFMPEG)["estado"], af.RALENTIZADA)
        self.assertEqual(af.diagnosticar(self.sano, [fila()], FFMPEG)["estado"], af.BIEN)
        sana_44 = fabricar_ogg(self.dir, 44100)
        self.assertEqual(af.diagnosticar(sana_44, [fila()], FFMPEG)["estado"], af.BIEN)

    def test_dudoso_con_una_sola_senal(self):
        # Solo la duracion: audio sano de 44100 con un Second equivocado.
        sana_44 = fabricar_ogg(self.dir, 44100)
        solo_duracion = af.diagnosticar(sana_44, [fila(second=round(SEGUNDOS / (48000 / 44100), 2))], FFMPEG)
        self.assertEqual(solo_duracion["estado"], af.DUDOSO)
        # Solo el tempo: lenta de verdad, pero el Second de la fila esta mal (coincide con la duracion lenta).
        solo_tempo = af.diagnosticar(self.lento, [fila(second=round(SEGUNDOS * 48000 / 44100, 2))], FFMPEG)
        self.assertEqual(solo_tempo["estado"], af.DUDOSO)
        # Dos dificultades del mismo audio que no se ponen de acuerdo.
        mezcla = af.diagnosticar(self.lento, [fila(), fila(second=0, sid=2)], FFMPEG)
        self.assertEqual(mezcla["estado"], af.DUDOSO)

    def servidor_falso(self, plano):
        raiz = self.dir / "servidor"
        media = self.dir / "media"
        for carpeta in (raiz / "data", media / "PARAM", media / "Sound" / "BKG"):
            carpeta.mkdir(parents=True)
        exe = self.dir / "LoveRitmo.exe"
        p, s = pi_tables()
        exe.write_bytes(bytes(64) + struct.pack("<18I", *p) + struct.pack("<1024I", *s) + b"\0" + PARAM + b"\0")
        texto = "ID;PSCALC3\r\n"
        filas = [("ID", "Title", "BPM", "Second"), (1, "Lenta", BPM, SEGUNDOS)]
        for y, valores in enumerate(filas, 1):
            texto += "".join(f'C;X{x};Y{y};K"{v}"\r\n' for x, v in enumerate(valores, 1))
        entrada_tabla = b"musictable.slk".ljust(512, b"\0") + struct.pack("<II", 0, 21 + 520)
        prefijo = bytearray(b"QPACK\0" + bytes(4) + struct.pack("<I", 1) + bytes(7) + entrada_tabla)
        (media / "PARAM" / "musictable.slk.spak").write_bytes(
            mp.encode_spak_table(prefijo, texto + "E\r\n", exe, "ascii"))
        if plano:
            snb = self.lento
            entrada = {"filename": "a.snb", "md5": mp.client_md5(snb)}
        else:
            snb, encabezado, llave = mp.encrypt_ogg_to_snb(self.lento, exe)
            entrada = {"filename": "a.snb", "header_hex": encabezado, "key_hex": llave}
        (media / "Sound" / "BKG" / "a.snb").write_bytes(snb)
        catalogo = raiz / "data" / "music-catalog.json"
        catalogo.write_text(json.dumps({"media_root": str(media), "entries": {"0:1": entrada}}), encoding="utf-8")
        return raiz, media / "Sound" / "BKG" / "a.snb", catalogo, exe

    def revisar(self, raiz, exe, aplicar):
        return af.revisar(raiz, FFMPEG, exe=exe, aplicar=aplicar, log=lambda _: None)

    def test_plano_en_seco_y_aplicado(self):
        raiz, snb, catalogo, exe = self.servidor_falso(plano=True)
        antes = (snb.read_bytes(), catalogo.read_bytes())
        informe = self.revisar(raiz, exe, False)
        self.assertEqual(informe["resumen"][af.RALENTIZADA], 1)
        self.assertEqual((snb.read_bytes(), catalogo.read_bytes()), antes)
        self.assertFalse((raiz / "backups").exists())

        informe = self.revisar(raiz, exe, True)
        self.assertEqual(informe["fallos"], [])
        self.assertEqual(snb.read_bytes(), self.sano)
        respaldo = Path(informe["respaldo"])
        self.assertEqual((respaldo / "overlay" / "Sound" / "BKG" / "a.snb").read_bytes(), antes[0])
        self.assertEqual(json.loads(catalogo.read_text())["entries"]["0:1"]["md5"], mp.client_md5(self.sano))
        self.assertIn("SoundHashTable", informe["avisos"][0])
        self.assertEqual(self.revisar(raiz, exe, False)["resumen"][af.BIEN], 1)

    def cliente_falso(self):
        """Carpeta de un juego instalado: exe, musictable y .snb planos, sin catalogo."""
        cliente = self.dir / "cliente"
        media = cliente / "MediaPath"
        for carpeta in (media / "PARAM", media / "Sound" / "BKG", self.dir / "servidor"):
            carpeta.mkdir(parents=True)
        exe = cliente / "LoveRitmo.exe"
        p, s = pi_tables()
        exe.write_bytes(bytes(64) + struct.pack("<18I", *p) + struct.pack("<1024I", *s) + b"\0" + PARAM + b"\0")
        filas = [("ID", "Title", "Singer", "Difficulty", "BPM", "Filename", "Second"),
                 (1, "Lenta", "x", 1, BPM, "lenta", SEGUNDOS), (2, "Sana", "x", 1, BPM, "sana", SEGUNDOS),
                 (3, "Cerrada", "x", 1, BPM, "cerrada", SEGUNDOS)]
        texto = "ID;PSCALC3\r\n"
        for y, valores in enumerate(filas, 1):
            texto += "".join(f'C;X{x};Y{y};K"{v}"\r\n' for x, v in enumerate(valores, 1))
        entrada_tabla = b"musictable.slk".ljust(512, b"\0") + struct.pack("<II", 0, 21 + 520)
        prefijo = bytearray(b"QPACK\0" + bytes(4) + struct.pack("<I", 1) + bytes(7) + entrada_tabla)
        (media / "PARAM" / "musictable.slk.spak").write_bytes(
            mp.encode_spak_table(prefijo, texto + "E\r\n", exe, "ascii"))
        bkg = media / "Sound" / "BKG"
        (bkg / "lenta.snb").write_bytes(self.lento)
        (bkg / "sana.snb").write_bytes(self.sano)
        (bkg / "cerrada.snb").write_bytes(bytes(range(256)) * 8)
        return cliente, bkg

    def test_cliente_suelto_sin_catalogo(self):
        cliente, bkg = self.cliente_falso()
        servidor = self.dir / "servidor"
        antes = {p.name: p.read_bytes() for p in bkg.iterdir()}

        def revisar(aplicar, **opciones):
            return af.revisar(servidor, FFMPEG, cliente=cliente, aplicar=aplicar, log=lambda _: None, **opciones)

        informe = revisar(False)
        estados = {c["archivo"]: c["estado"] for c in informe["canciones"]}
        self.assertEqual(estados, {"lenta.snb": af.RALENTIZADA, "sana.snb": af.BIEN, "cerrada.snb": af.DESCONOCIDO})
        cerrada = next(c for c in informe["canciones"] if c["archivo"] == "cerrada.snb")
        self.assertIn("parece cifrado", cerrada["error"])
        self.assertEqual({p.name: p.read_bytes() for p in bkg.iterdir()}, antes)
        self.assertFalse((servidor / "backups").exists())
        self.assertEqual([c["archivo"] for c in revisar(False, ids={2})["canciones"]], ["sana.snb"])

        informe = revisar(True)
        self.assertEqual(informe["fallos"], [])
        self.assertEqual((bkg / "lenta.snb").read_bytes(), self.sano)
        self.assertEqual((bkg / "cerrada.snb").read_bytes(), antes["cerrada.snb"])
        self.assertEqual((Path(informe["respaldo"]) / "overlay" / "Sound" / "BKG" / "lenta.snb").read_bytes(),
                         antes["lenta.snb"])
        self.assertIn("SoundHashTable", informe["avisos"][0])

    def test_cifrado_corrige_header_hex_y_no_el_snb(self):
        raiz, snb, catalogo, exe = self.servidor_falso(plano=False)
        antes_snb, antes_catalogo = snb.read_bytes(), catalogo.read_bytes()
        informe = self.revisar(raiz, exe, True)
        self.assertEqual(informe["fallos"], [])
        self.assertEqual(snb.read_bytes(), antes_snb)
        entrada = json.loads(catalogo.read_text())["entries"]["0:1"]
        cifrador = mp.Blowfish(exe, bytes.fromhex(entrada["key_hex"]))
        completo = (cifrador.decrypt(bytes.fromhex(entrada["header_hex"])) + cifrador.decrypt(antes_snb[:768])
                    + antes_snb[768:])
        self.assertEqual(completo, self.sano)
        self.assertEqual((Path(informe["respaldo"]) / "data" / "music-catalog.json").read_bytes(), antes_catalogo)


if __name__ == "__main__":
    unittest.main()
