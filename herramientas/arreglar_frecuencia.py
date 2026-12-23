"""Arregla las canciones cuya cabecera Vorbis declara una frecuencia de muestreo equivocada.

Al reconstruir un .snb se le pegan las cabeceras de un Ogg "donador", elegido por el final del setup. libvorbis
genera el mismo setup para 44100 y 48000 Hz, asi que hay canciones de 48000 Hz con una cabecera que dice 44100:
suenan al 91,875 % de velocidad y se despegan del chart. El arreglo cambia 4 bytes del paquete de identificacion
y el CRC de esa pagina; el audio no se toca.

Por defecto es EN SECO: no escribe nada salvo el informe.

    python herramientas/arreglar_frecuencia.py --informe informe.json
    python herramientas/arreglar_frecuencia.py --informe informe.json --aplicar
    python herramientas/arreglar_frecuencia.py --informe informe.json --cliente <carpeta del juego instalado>

Ver documentacion/MUSICA.md, "Canciones que suenan lentas".
"""
from __future__ import annotations

import argparse
import json
import math
import operator
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
from array import array
from pathlib import Path

if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso al paquete
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from herramientas.music_porter import (MARGEN_DURACION, Blowfish, backup_files, client_md5, comprobar_frecuencia,
                                       decode_spak_table, default_ffmpeg, find_source_executable,
                                       muestras_y_frecuencia, sylk_rows, update_page, validate_ogg_with_ffmpeg, write_atomic)

RAIZ = Path(__file__).resolve().parents[1]
MALA, BUENA = 44100, 48000
RAZON_LENTA = BUENA / MALA      # 1,0884: cuanto mas dura una cancion ralentizada
FACTOR_LENTO = MALA / BUENA     # 0,91875: a que tempo suena respecto de la columna BPM
# Duracion: MARGEN_DURACION (2,5 %) alrededor de 1,0 o de 1,0884. Los casos comprobados dan 1,088 a 1,091; Second
# es un entero (0,25 % en 200 s) y puede no contar el silencio final. Entre 1,025 y 1,061 no se decide nada.
# Tempo: 2 % alrededor de 1,0 o de 0,91875, que estan separados un 8 %.
MARGEN_TEMPO = 0.02

RALENTIZADA, BIEN, DUDOSO, DESCONOCIDO = "RALENTIZADA", "BIEN", "DUDOSO", "NO SE SABE"

FRECUENCIA_ENVOLVENTE = 11025
SALTO = 110


# ---------------------------------------------------------------------------
# Cabecera Vorbis
# ---------------------------------------------------------------------------

def leer_identificacion(ogg: bytes) -> dict:
    """Canales, frecuencia y posicion (en bytes) del campo de frecuencia. Basta con la primera pagina."""
    if len(ogg) < 28 or ogg[:4] != b"OggS" or not ogg[5] & 2:
        raise ValueError("No empieza con la primera pagina de un Ogg")
    inicio = 27 + ogg[26]
    fin = inicio + sum(ogg[27:inicio])
    if len(ogg) < fin or fin - inicio < 30 or ogg[inicio:inicio + 7] != b"\x01vorbis":
        raise ValueError("No esta el paquete de identificacion Vorbis completo")
    return {"canales": ogg[inicio + 11], "frecuencia": struct.unpack_from("<I", ogg, inicio + 12)[0],
            "posicion_frecuencia": inicio + 12}


def corregir_frecuencia(ogg: bytes, nueva_frecuencia: int) -> bytes:
    """Escribe la frecuencia nueva y recalcula el CRC32 de esa pagina. No toca nada mas."""
    if not 8000 <= nueva_frecuencia <= 192000:
        raise ValueError(f"Frecuencia no admitida: {nueva_frecuencia}")
    posicion = leer_identificacion(ogg)["posicion_frecuencia"]
    largo_pagina = 27 + ogg[26] + sum(ogg[27:27 + ogg[26]])
    pagina = bytearray(ogg[:largo_pagina])
    struct.pack_into("<I", pagina, posicion, nueva_frecuencia)
    return update_page(pagina) + ogg[largo_pagina:]


# ---------------------------------------------------------------------------
# Tempo
# ---------------------------------------------------------------------------

def envolvente_de_ataques(ogg: bytes, ffmpeg: Path) -> list[float]:
    """Subidas de energia del audio tal como suena (con la frecuencia declarada), unas 100 por segundo."""
    with tempfile.TemporaryDirectory() as carpeta:
        archivo = Path(carpeta) / "cancion.ogg"
        archivo.write_bytes(ogg)
        salida = subprocess.run(
            [str(ffmpeg), "-v", "error", "-i", str(archivo), "-ac", "1", "-ar", str(FRECUENCIA_ENVOLVENTE),
             "-f", "s16le", "-"],
            capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if salida.returncode:
        raise ValueError(f"FFmpeg no pudo decodificar: {salida.stderr.decode(errors='replace')[:200]}")
    muestras = array("h")
    muestras.frombytes(salida.stdout[: len(salida.stdout) // 2 * 2])
    energia = []
    for inicio in range(0, len(muestras) - SALTO, SALTO):
        bloque = muestras[inicio:inicio + SALTO + 1]
        energia.append(math.log1p(sum(map(abs, map(operator.sub, bloque[1:], bloque[:-1]))) / SALTO))
    ataques = [max(0.0, b - a) for a, b in zip(energia, energia[1:])]
    if not ataques:
        return []
    # Se ensancha cada ataque (+-20 ms): sin esto un golpe que cae entre dos casillas no coincide consigo mismo.
    suaves = [(a + 2 * b + 3 * c + 2 * d + e) / 9
              for a, b, c, d, e in zip([0.0, 0.0] + ataques, [0.0] + ataques + [0.0], ataques + [0.0, 0.0],
                                       ataques[1:] + [0.0] * 3, ataques[2:] + [0.0] * 4)]
    media = sum(suaves) / len(suaves)
    return [valor - media for valor in suaves]


def factor_de_tempo(ataques: list[float], bpm: float) -> float | None:
    """Tempo que suena / BPM de la tabla, buscado entre 0,85 y 1,15. None si no hay un pulso claro.

    Se mide cuanto se repite la envolvente a 1, 2, 4, 8 y 16 pulsos de distancia; solo el tempo verdadero encaja en
    todas. Con solo las largas, las corcheas enganan: 3,5 pulsos tambien se repiten y dan un tempo 8/7 del real."""
    total = len(ataques)
    potencia = sum(map(operator.mul, ataques, ataques)) / total if total else 0.0
    if bpm <= 0 or potencia <= 0:
        return None
    pulso = 60.0 / bpm * FRECUENCIA_ENVOLVENTE / SALTO
    distancias = [n for n in (1, 2, 4, 8, 16) if n * pulso / 0.85 < total / 2]
    if not distancias:
        return None
    calculadas: dict[int, float] = {}

    def repeticion(desfase: int) -> float:
        if desfase not in calculadas:
            suma = sum(map(operator.mul, ataques, ataques[desfase:]))
            calculadas[desfase] = suma / (total - desfase) / potencia
        return calculadas[desfase]

    def puntaje(factor: float) -> float:
        valores = []
        for n in distancias:
            exacto = n * pulso / factor
            entero = int(exacto)
            resto = exacto - entero
            valores.append(repeticion(entero) * (1 - resto) + repeticion(entero + 1) * resto)
        return sum(valores) / len(valores)

    puntajes = {0.85 + i * 0.001: 0.0 for i in range(301)}
    for factor in puntajes:
        puntajes[factor] = puntaje(factor)
    mejor = max(puntajes, key=puntajes.get)
    if puntajes[mejor] < 0.05 or puntajes[mejor] - statistics.median(puntajes.values()) < 0.04:
        return None
    return round(mejor, 4)


# ---------------------------------------------------------------------------
# Diagnostico
# ---------------------------------------------------------------------------

def _cerca(valor: float | None, objetivo: float, margen: float) -> bool:
    return valor is not None and abs(valor / objetivo - 1) <= margen


def diagnosticar(ogg: bytes, filas: list[dict], ffmpeg: Path) -> dict:
    """Estado de un audio segun las filas de la musictable que lo usan (cada una con "Second" y "BPM").

    RALENTIZADA exige que la duracion Y el tempo lo digan; con una sola de las dos es DUDOSO y no se toca."""
    identificacion = leer_identificacion(ogg)
    muestras, declarada = muestras_y_frecuencia(ogg)
    ataques, tempos, detalle = None, {}, []
    for fila in filas:
        segundos, bpm = float(fila.get("Second") or 0), float(fila.get("BPM") or 0)
        comprobacion = comprobar_frecuencia(muestras, declarada, segundos)
        razon, factor = comprobacion["razon"], None
        if declarada == BUENA:
            if _cerca(razon, 1.0, MARGEN_DURACION):
                estado, motivo = BIEN, "ya declara 48000 Hz y dura lo que dice la tabla"
            elif _cerca(razon, FACTOR_LENTO, MARGEN_DURACION):
                estado, motivo = DUDOSO, "declara 48000 Hz pero dura como si sobraran; no es el fallo conocido"
            else:
                estado, motivo = DESCONOCIDO, "la duracion no coincide con la columna Second"
        elif declarada != MALA:
            estado, motivo = DESCONOCIDO, f"declara {declarada} Hz: no es el fallo conocido"
        else:
            if bpm > 0:
                if ataques is None:
                    ataques = envolvente_de_ataques(ogg, ffmpeg)
                if bpm not in tempos:
                    tempos[bpm] = factor_de_tempo(ataques, bpm)
                factor = tempos[bpm]
            por_duracion = _cerca(razon, RAZON_LENTA, MARGEN_DURACION)
            por_tempo = _cerca(factor, FACTOR_LENTO, MARGEN_TEMPO)
            if por_duracion and por_tempo:
                estado, motivo = RALENTIZADA, "duracion y tempo coinciden"
            elif por_duracion:
                estado, motivo = DUDOSO, "solo la duracion lo indica; el tempo no lo confirma"
            elif por_tempo:
                estado, motivo = DUDOSO, "solo el tempo lo indica; la duracion no lo confirma (revisar Second)"
            elif _cerca(razon, 1.0, MARGEN_DURACION):
                estado, motivo = BIEN, "dura lo que dice la tabla"
            else:
                estado, motivo = DESCONOCIDO, "la duracion no coincide con la columna Second"
        detalle.append({"id": fila.get("ID"), "titulo": fila.get("Title", ""), "second": segundos, "bpm": bpm,
                        "razon_duracion": None if razon is None else round(razon, 4), "factor_tempo": factor,
                        "estado": estado, "motivo": motivo})
    estados = {d["estado"] for d in detalle}
    if len(estados) == 1:
        estado = estados.pop()
    elif estados & {RALENTIZADA, DUDOSO}:
        estado = DUDOSO
    else:
        estado = BIEN if BIEN in estados else DESCONOCIDO
    return {"estado": estado, "canales": identificacion["canales"], "frecuencia": declarada,
            "duracion": round(muestras / declarada, 2) if declarada else None, "filas": detalle}


# ---------------------------------------------------------------------------
# Servidor, catalogo y archivos
# ---------------------------------------------------------------------------

def _ogg_completo(snb: bytes, entrada: dict, exe: Path, cifradores: dict) -> bytes:
    if "key_hex" not in entrada:
        if snb[:4] != b"OggS":
            raise ValueError("El .snb no es un Ogg completo y el catalogo no tiene su llave")
        return snb
    cifrador = _cifrador(entrada["key_hex"], exe, cifradores)
    return cifrador.decrypt(bytes.fromhex(entrada["header_hex"])) + cifrador.decrypt(snb[:768]) + snb[768:]


def _cifrador(llave_hex: str, exe: Path, cifradores: dict) -> Blowfish:
    if llave_hex not in cifradores:
        cifradores[llave_hex] = Blowfish(exe, bytes.fromhex(llave_hex))
    return cifradores[llave_hex]


def _comprobar_arreglado(ogg: bytes, filas: list[dict], ffmpeg: Path, nombre: str) -> None:
    """Que decodifique y que la duracion pase a coincidir (razon ~1,0) en todas sus filas."""
    validate_ogg_with_ffmpeg(ogg, ffmpeg, nombre)
    muestras, declarada = muestras_y_frecuencia(ogg)
    for fila in filas:
        razon = comprobar_frecuencia(muestras, declarada, float(fila.get("Second") or 0))["razon"]
        if declarada != BUENA or not _cerca(razon, 1.0, MARGEN_DURACION):
            raise ValueError(f"{nombre}: despues del arreglo la razon de duracion es {razon}, no ~1,0")


def revisar(servidor: Path, ffmpeg: Path, catalogo: Path | None = None, media: Path | None = None,
            exe: Path | None = None, ids: set[int] | None = None, aplicar: bool = False, log=print,
            cliente: Path | None = None) -> dict:
    """Diagnostica las canciones y, con `aplicar`, corrige solo las RALENTIZADA.

    Las canciones salen del catalogo del servidor o, con `cliente` (la carpeta de un juego instalado, sin catalogo),
    de su propia musictable; ahi cada .snb tiene que ser un Ogg completo."""
    servidor = Path(servidor).resolve(strict=True)
    ajustes = servidor / "local_settings.json"
    juego = None
    if ajustes.is_file():
        juego = json.loads(ajustes.read_text(encoding="utf-8")).get("game_root")
    if cliente is not None:
        if catalogo is not None or media is not None:
            raise ValueError("Con la carpeta de un cliente no se usa catalogo ni otro MediaPath")
        cliente = Path(cliente).resolve(strict=True)
        media = (cliente / "MediaPath").resolve(strict=True)
        exe = find_source_executable(cliente, Path(exe) if exe else None)
        documento = {"entries": {}}  # se arma con la musictable
    else:
        catalogo = Path(catalogo or servidor / "data" / "music-catalog.json").resolve(strict=True)
        documento = json.loads(catalogo.read_text(encoding="utf-8-sig"))
        media = Path(media or documento["media_root"]).resolve(strict=True)
        if exe is None:
            exe = Path(juego) / "LoveRitmo.exe" if juego else media.parent / "LoveRitmo.exe"
    exe = Path(exe).resolve(strict=True)

    _, texto, _ = decode_spak_table(media / "PARAM" / "musictable.slk.spak", exe)
    tabla = sylk_rows(texto)
    columnas = tabla[0]
    filas_por_id = {}
    for fila in tabla[1:]:
        registro = {nombre: fila.get(col, "") for col, nombre in columnas.items()}
        if fila.get(1, "").isdigit():
            registro["ID"], registro["Title"] = int(fila[1]), fila.get(2, "")
            filas_por_id[int(fila[1])] = registro
            nombre = fila.get(6, "").strip()
            if cliente is not None and nombre:
                documento["entries"][f"0:{int(fila[1])}"] = {"filename": f"{nombre}.snb"}
    if not {"BPM", "Second"} <= set(columnas.values()):
        raise ValueError("La musictable no tiene las columnas BPM y Second")

    por_archivo: dict[str, list[tuple[str, dict]]] = {}
    for clave, entrada in documento["entries"].items():
        por_archivo.setdefault(entrada["filename"].casefold(), []).append((clave, entrada))

    cifradores: dict = {}
    canciones, arreglos = [], []
    pendientes = sorted(por_archivo.items())
    for numero, (_, entradas) in enumerate(pendientes, 1):
        nombre = entradas[0][1]["filename"]
        musicales = [(c, e) for c, e in entradas if c.startswith("0:") and int(c[2:]) in filas_por_id]
        filas = [filas_por_id[int(c[2:])] for c, _ in musicales]
        if not filas or (ids and not ids & {f["ID"] for f in filas}):
            continue
        ruta = media / "Sound" / "BKG" / nombre
        cancion = {"archivo": nombre, "modo": "cifrado" if "key_hex" in musicales[0][1] else "plano"}
        try:
            if Path(nombre).name != nombre:
                raise ValueError("Nombre de archivo con ruta en el catalogo")
            snb = ruta.read_bytes()
            if cliente is not None and snb[:4] != b"OggS":
                cancion["modo"] = "cifrado"
                raise ValueError("El .snb no empieza por OggS: parece cifrado, hace falta catalogo")
            ogg = _ogg_completo(snb, musicales[0][1], exe, cifradores)
            cancion.update(diagnosticar(ogg, filas, ffmpeg))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            cancion.update({"estado": DESCONOCIDO, "error": str(error),
                            "filas": [{"id": f["ID"], "titulo": f["Title"]} for f in filas]})
        canciones.append(cancion)
        log(f"[{numero}/{len(pendientes)}] {nombre}: {cancion['estado']}")
        if cancion["estado"] == RALENTIZADA:
            arreglos.append((cancion, ruta, entradas, filas))

    informe = {"modo": "aplicado" if aplicar else "en seco", "catalogo": str(catalogo) if catalogo else None,
               "media": str(media),
               "resumen": {e: sum(c["estado"] == e for c in canciones)
                           for e in (RALENTIZADA, DUDOSO, BIEN, DESCONOCIDO)},
               "respaldo": None, "corregidas": [], "fallos": [], "avisos": [], "canciones": canciones}
    if aplicar and arreglos:
        _aplicar(informe, arreglos, servidor, catalogo, documento, media, exe, juego, ffmpeg, cifradores, log)
    return informe


def _aplicar(informe, arreglos, servidor, catalogo, documento, media, exe, juego, ffmpeg, cifradores, log) -> None:
    originales = [documento.get("source_media_root"), juego]
    protegidas = [Path(p).resolve() for p in originales if p]
    admitidos = []
    for arreglo in arreglos:
        ruta = arreglo[1].resolve()
        if any(base in ruta.parents for base in protegidas):
            informe["fallos"].append({"archivo": ruta.name, "motivo": "esta dentro de la instalacion original"})
        else:
            admitidos.append(arreglo)

    # Copia de seguridad de todo lo que puede cambiar, antes de escribir nada.
    a_copiar = [ruta for _, ruta, entradas, _ in admitidos if any("key_hex" not in e for _, e in entradas)]
    if admitidos and catalogo:
        a_copiar.append(catalogo)
    respaldo = backup_files(servidor, a_copiar, "frecuencia", media)
    informe["respaldo"] = str(respaldo) if respaldo else None
    if respaldo:
        log(f"Copia de seguridad en {respaldo}")

    catalogo_cambiado, planos, cifrados = False, [], []
    for cancion, ruta, entradas, filas in admitidos:
        nombre = ruta.name
        try:
            snb = ruta.read_bytes()
            con_llave = [e for _, e in entradas if "key_hex" in e]
            if con_llave and len(con_llave) != len(entradas):
                raise ValueError("El catalogo mezcla entradas con y sin llave para este archivo")
            if con_llave:
                # Modo cifrado: la identificacion viaja en header_hex; el .snb no cambia.
                nuevos = []
                for entrada in con_llave:
                    cifrador = _cifrador(entrada["key_hex"], exe, cifradores)
                    viejo = bytes.fromhex(entrada["header_hex"])
                    claro = cifrador.decrypt(viejo)
                    if cifrador.encrypt(claro) != viejo:
                        raise ValueError("No se puede volver a cifrar el encabezado sin cambiarlo")
                    frecuencia = leer_identificacion(claro)["frecuencia"]
                    if frecuencia not in (MALA, BUENA):
                        raise ValueError(f"Una entrada declara {frecuencia} Hz")
                    nuevo = cifrador.encrypt(corregir_frecuencia(claro, BUENA)).hex()
                    _comprobar_arreglado(
                        _ogg_completo(snb, {**entrada, "header_hex": nuevo}, exe, cifradores), filas, ffmpeg, nombre)
                    nuevos.append((entrada, nuevo))
                for entrada, nuevo in nuevos:
                    entrada["header_hex"] = nuevo
                catalogo_cambiado = True
                cifrados.append(nombre)
                informe["corregidas"].append({"archivo": nombre, "modo": "cifrado"})
            else:
                corregido = corregir_frecuencia(snb, BUENA)
                _comprobar_arreglado(corregido, filas, ffmpeg, nombre)
                write_atomic(ruta, corregido)
                try:
                    _comprobar_arreglado(ruta.read_bytes(), filas, ffmpeg, nombre)
                except (ValueError, OSError, subprocess.TimeoutExpired):
                    write_atomic(ruta, snb)
                    raise
                md5 = client_md5(corregido)
                for _, entrada in entradas:
                    if "md5" in entrada:
                        entrada["md5"], catalogo_cambiado = md5, True
                planos.append(nombre)
                informe["corregidas"].append({"archivo": nombre, "modo": "plano", "md5": md5})
            log(f"Corregida {nombre}")
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            informe["fallos"].append({"archivo": nombre, "motivo": str(error)})
            log(f"SIN CORREGIR {nombre}: {error}")

    if catalogo_cambiado:
        copia = respaldo / (catalogo.relative_to(servidor) if servidor in catalogo.parents
                            else Path("otros") / catalogo.name)
        try:
            write_atomic(catalogo, json.dumps(documento, indent=2))
            if json.loads(catalogo.read_text(encoding="utf-8")) != documento:
                raise ValueError("El catalogo escrito no se relee igual")
        except (OSError, ValueError):
            if copia.is_file():
                shutil.copy2(copia, catalogo)
            raise
    if planos:
        informe["avisos"].append(
            f"Cambiaron {len(planos)} .snb planos: hay que regenerar SoundHashTable (si no, el juego los rechaza) "
            "y publicar una version nueva del cliente" + (", junto con el catalogo." if catalogo else "."))
    if cifrados:
        informe["avisos"].append(
            f"Cambio el header_hex de {len(cifrados)} canciones en {catalogo.name}: hay que llevar ese catalogo al "
            "servidor y reiniciarlo. Los .snb y SoundHashTable no cambian.")


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Arregla canciones con la frecuencia de muestreo mal declarada. "
                                                 "Sin --aplicar no modifica nada.")
    parser.add_argument("--informe", required=True, type=Path, help="donde escribir el informe JSON")
    parser.add_argument("--aplicar", action="store_true", help="corregir las RALENTIZADA (con copia de seguridad)")
    parser.add_argument("--servidor", type=Path, default=RAIZ, help="carpeta de LoveRitmo-Server")
    parser.add_argument("--cliente", type=Path,
                        help="carpeta de un juego instalado, sin catalogo: lee su musictable y sus .snb planos")
    parser.add_argument("--catalogo", type=Path, help="otro catalogo (por defecto data/music-catalog.json)")
    parser.add_argument("--media", type=Path, help="otro MediaPath (por defecto el media_root del catalogo)")
    parser.add_argument("--exe", type=Path, help="LoveRitmo.exe para leer las tablas")
    parser.add_argument("--ffmpeg", type=Path, help="ffmpeg.exe")
    parser.add_argument("--id", type=int, action="append", help="revisar solo este ID (se puede repetir)")
    args = parser.parse_args(argumentos)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ffmpeg = args.ffmpeg or default_ffmpeg()
    if ffmpeg is None:
        print("Error: no se encontro ffmpeg (usa --ffmpeg).", file=sys.stderr)
        return 2
    try:
        informe = revisar(args.servidor, Path(ffmpeg).resolve(strict=True), args.catalogo, args.media, args.exe,
                          set(args.id or ()), args.aplicar, cliente=args.cliente)
    except (OSError, ValueError, KeyError, StopIteration) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    write_atomic(args.informe.resolve(), json.dumps(informe, indent=2, ensure_ascii=False) + "\n")
    print("Resumen: " + ", ".join(f"{estado}: {total}" for estado, total in informe["resumen"].items()))
    if not args.aplicar:
        print("En seco: no se modifico ningun archivo del juego.")
    for aviso in informe["avisos"]:
        print("AVISO: " + aviso)
    print(f"Informe: {args.informe.resolve()}")
    return 1 if informe["fallos"] else 0


if __name__ == "__main__":
    sys.exit(main())
