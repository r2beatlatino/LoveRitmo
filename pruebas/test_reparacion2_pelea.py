"""Pelea de baile en equipo (16) con un cliente que hace lo mismo que el ejecutable.

Las pruebas anteriores mandaban juicios de 16 bytes, los campos que escribe el cliente; el juego declara y manda 20
(0x008bbd1b). Aqui todos los jugadores mandan su juicio en cada secuencia, peleen o no, y callan en la secuencia del
cambio de sitio. No hacen falta las tablas ni el juego.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import struct
import unittest
from unittest import mock

from pruebas import test_private_server as base
from pruebas.test_gameplay_competitivos import SalaEnRed, SalaSinRed
from servidor.juego import room_runtime

WOW, BIEN, NORMAL, MAL, UY = 4, 3, 2, 1, 0
RELLENO = bytes.fromhex("7c35f719")      # lo que habia en la pila del cliente: no significa nada


def juicio(secuencia, puntos, juicio=WOW, baile=3):
    """186 sub 1 tal como sale del juego (0x008bbc4c): 16 bytes de campos y 4 sin escribir."""
    return struct.pack("<HBIHHBf", 16, 1, puntos, baile, secuencia, juicio, 1.5) + RELLENO


class Pantalla:
    """Lo que hace un cliente con los paquetes del 16: puntos, marcador, victorias, rachas, luchadores y notas."""

    def __init__(self, equipos):
        # 0x008bfad9: rojo y azul por orden de puesto; pelea el primero de cada uno.
        self.lista = {t: [s for s in sorted(equipos) if equipos[s] == t] for t in (1, 2)}
        self.lucha = {t: self.lista[t][0] for t in (1, 2)}
        self.hueco, self.lugar = {1: False, 2: False}, {1: 0, 2: 0}
        self.puntos, self.marcador, self.victorias = dict.fromkeys(equipos, 0), (0, 0), {1: 0, 2: 0}
        self.racha, self.bailes, self.cierres = [0] * 8, [], []
        self.notas = True                # +0x163 y +0x23e: con notas a la vista manda juicio
        self.intro = True

    def recibe(self, paquetes):
        for identificador, cuerpo in paquetes:
            if identificador == 35:
                self.se_va(cuerpo[0])
            if identificador != 187:
                continue
            modo, sub = struct.unpack_from("<HB", cuerpo)
            assert modo == 16
            if sub == 1:
                _, _, puesto, total, baile, _, nota, _ = struct.unpack("<HBBIhHBf", cuerpo)
                assert nota <= 4 and baile >= 0, "indexan sus tablas sin comprobar"
                self.puntos[puesto] = total                      # 0x00802606 asigna
                if puesto in self.lucha.values():
                    self.bailes.append((puesto, nota))           # 0x008bc5a8: solo bailan los luchadores
            elif sub == 2:
                _, _, gana, _, _, rojo, azul = struct.unpack("<HBBIIII", cuerpo)
                self.cierra(gana, rojo, azul)
            elif sub == 4:
                self.intro = False
        return self

    def cierra(self, gana, rojo, azul):
        assert gana <= 2, "elige funcion sin comprobar (0x008c0340)"
        self.cierres.append(gana)
        self.marcador = rojo, azul                               # 0x0077508d asigna
        if gana:
            self.notas = False                                   # 0x008c02eb
            pierde = 3 - gana
            lista, lucha = self.lista[pierde], self.lucha[pierde]
            if self.hueco[pierde] and lista:                     # 0x008b8ce7
                lugar = self.lugar[pierde]
                self.lucha[pierde] = lista[lugar] if lugar < len(lista) else lista[0]
            elif lucha in lista:
                self.lucha[pierde] = (lista + lista[:1])[lista.index(lucha) + 1]
            self.victorias[gana] += 2                            # 0x0077559a suma
            ganador = self.lucha[gana]
            self.racha = [n + 1 if s == ganador else 0 for s, n in enumerate(self.racha)]
        else:
            self.racha = [0] * 8
        self.hueco = {1: False, 2: False}

    def se_va(self, puesto):
        for equipo, lista in self.lista.items():                 # 0x008bc736
            if puesto in lista:
                self.lugar[equipo] = lista.index(puesto)
                lista.remove(puesto)
                if self.lucha[equipo] == puesto:
                    self.hueco[equipo], self.lucha[equipo] = True, 0xFF

    def ganador(self):
        """0x008c1d8c: mas victorias; si empatan, mas puntaje del marcador; si no, empate."""
        for rojo, azul in ((self.victorias[1], self.victorias[2]), self.marcador):
            if rojo != azul:
                return 1 if rojo > azul else 2
        return 0


@mock.patch.object(room_runtime, "FIGHT_SEQUENCES", 1)      # una pelea por secuencia: se ve cada cierre
class PeleaTests(SalaSinRed):
    def empezada(self, jugadores, equipos=None):
        sala = self.empezar(self.sala(16, jugadores, teams=equipos))
        return sala, Pantalla(sala.teams)

    def secuencia(self, sala, pantalla, numero, puntos):
        """Una secuencia entera: si hay notas, TODOS los jugadores mandan su juicio. Dice si hubo notas."""
        habia = pantalla.notas
        if habia:
            for puesto in sorted(sala.humans):
                valor = puntos.get(puesto, 0)
                pantalla.recibe(sala.handle(186, juicio(numero, valor, WOW if valor else UY), slot=puesto))
        else:
            pantalla.notas = True                                # 0x008c065a: al acabar la del cambio de sitio
        servidor = [sala.mode_state["fighters"][t] for t in (1, 2)]
        self.assertEqual(servidor, [None if s == 0xFF else s for s in pantalla.lucha.values()], numero)
        return habia

    def test_el_juicio_de_20_bytes_del_juego_suma_y_se_reenvia(self):
        sala, _ = self.empezada(2)
        self.assertEqual(sala.handle(186, juicio(0, 850, BIEN, baile=7), slot=0),
                         [(187, struct.pack("<HBBIHHBf", 16, 1, 0, 850, 7, 0, BIEN, 1.5))])
        self.assertEqual(sala.scores[0], 850)
        self.assertEqual(len(sala.handle(186, juicio(0, 500), slot=1)), 2)       # juicio y fin de la pelea

    def test_gana_la_calificacion_de_la_pelea_no_los_puntos(self):
        """Manda la calificacion, no el puntaje: 0 UY < 1 MAL < 2 NORMAL < 3 BIEN < 4 WOW. Un BIEN con combo
        suma mas que un WOW suelto, y asi le ganaba la pelea a un WOW."""
        for mejor, peor in ((WOW, BIEN), (BIEN, NORMAL), (NORMAL, MAL), (MAL, UY)):
            sala, pantalla = self.empezada(4)
            # El rojo saca la calificacion mas baja con nueve veces mas puntos; aun asi pierde la pelea.
            pantalla.recibe(sala.handle(186, juicio(0, 900, peor), slot=0))
            pantalla.recibe(sala.handle(186, juicio(0, 100, mejor), slot=1))
            for puesto in (2, 3):
                pantalla.recibe(sala.handle(186, juicio(0, 5000, WOW), slot=puesto))
            self.assertEqual((pantalla.cierres, pantalla.victorias), ([2], {1: 0, 2: 2}), (mejor, peor))
            self.assertEqual(pantalla.lucha, {1: 2, 2: 1}, (mejor, peor))   # cambia el luchador del que pierde

    def test_con_la_misma_calificacion_desempatan_los_puntos(self):
        """Como hace el cliente al acabar la partida (0x008c1d8c): primero las victorias, luego el puntaje."""
        sala, pantalla = self.empezada(2)
        pantalla.recibe(sala.handle(186, juicio(0, 100, BIEN), slot=0))
        pantalla.recibe(sala.handle(186, juicio(0, 900, BIEN), slot=1))
        self.assertEqual(pantalla.cierres, [2])

    def test_el_relleno_no_cambia_nada(self):
        salidas = []
        for relleno in (bytes(4), b"\xff" * 4, RELLENO):
            sala, _ = self.empezada(2)
            salidas.append([sala.handle(186, juicio(0, 900 - s)[:16] + relleno, slot=s) for s in (0, 1)])
        self.assertEqual(salidas[0], salidas[1])
        self.assertEqual(salidas[0], salidas[2])

    def test_cancion_entera_de_1c1_a_4c4(self):
        for por_equipo in (1, 2, 3, 4):
            sala, pantalla = self.empezada(por_equipo * 2)
            jugadas = 0
            for numero in range(33):
                # El rojo gana siempre; en el azul puntua mas quien apoya, que no decide la pelea.
                puntos = {s: 1000 if s % 2 == 0 else 500 for s in sala.humans}
                for s in sala.humans:
                    if s % 2 and s != pantalla.lucha[2]:
                        puntos[s] = 5000
                jugadas += self.secuencia(sala, pantalla, numero, puntos)
            self.assertEqual((jugadas, len(pantalla.cierres)), (17, 17), por_equipo)
            self.assertEqual(pantalla.puntos, sala.scores)
            self.assertTrue(all(pantalla.puntos.values()))
            totales = tuple(sum(v for s, v in sala.scores.items() if sala.teams[s] == t) for t in (1, 2))
            self.assertEqual(pantalla.marcador, totales)
            self.assertEqual(pantalla.victorias, {1: 34, 2: 0})
            self.assertEqual((pantalla.racha[0], pantalla.lucha[1]), (17, 0))    # quien gana se queda
            self.assertEqual(pantalla.ganador(), 1)
            self.assertEqual({s for s, _ in pantalla.bailes}, {0, *range(1, por_equipo * 2, 2)})
            resultado = sala.finish()
            self.assertEqual({resultado[27 + 78 * i]: struct.unpack_from("<I", resultado, 28 + 78 * i)[0]
                              for i in range(resultado[26])}, sala.scores)

    def test_empate_sigue_sin_pausa_con_los_mismos(self):
        sala, pantalla = self.empezada(4)
        for numero in range(4):
            self.assertTrue(self.secuencia(sala, pantalla, numero, {0: 700, 1: 700, 2: 100, 3: 900}))
        self.assertEqual((pantalla.cierres, pantalla.lucha), ([0] * 4, {1: 0, 2: 1}))
        self.assertEqual((pantalla.marcador, pantalla.ganador()), ((3200, 6400), 2))     # desempata el puntaje

    def test_gana_el_otro_equipo_y_cambia_el_luchador_rojo(self):
        sala, pantalla = self.empezada(4)
        self.secuencia(sala, pantalla, 0, {0: 100, 1: 900})
        self.assertEqual((pantalla.cierres, pantalla.lucha, pantalla.victorias), ([2], {1: 2, 2: 1}, {1: 0, 2: 2}))
        self.assertFalse(self.secuencia(sala, pantalla, 1, {}))
        self.assertTrue(self.secuencia(sala, pantalla, 2, {1: 100, 2: 900}))
        self.assertEqual((pantalla.lucha, pantalla.racha[2]), ({1: 2, 2: 3}, 1))

    def test_se_va_un_luchador(self):
        sala, pantalla = self.empezada(6)
        sala.handle(186, juicio(0, 300), slot=0)
        for puesto in (1, 1 + 2):                    # el luchador azul y, despues, el siguiente de su lista
            sala.remove_human(puesto)
            pantalla.recibe([(35, bytes((puesto, 0)))])
        self.assertEqual(sala.mode_state["fighters"], {1: 0, 2: None})
        for puesto in (2, 4, 5):
            pantalla.recibe(sala.handle(186, juicio(0, 900), slot=puesto))
        self.assertEqual((pantalla.cierres, pantalla.lucha), ([1], {1: 0, 2: 5}))
        self.assertEqual(sala.mode_state["fighters"], {1: 0, 2: 5})

    def test_si_uno_no_contesta_la_pelea_se_cierra(self):
        sala, pantalla = self.empezada(2)
        pantalla.recibe(sala.handle(186, juicio(0, 800), slot=0))
        self.assertEqual(sala.flush_stale(now=sala.pending[0]["since"] + 0.5), [])
        pantalla.recibe(sala.flush_stale(now=sala.pending[0]["since"] + 1.0))
        self.assertEqual((pantalla.cierres, pantalla.marcador), ([1], (800, 0)))
        # Su juicio llega tarde: suma, pero no abre otra pelea. Tampoco nada de la secuencia del cambio de sitio.
        for numero in (0, 1):
            self.assertEqual([c[2] for _, c in sala.handle(186, juicio(numero, 200), slot=1)], [1])
        self.assertEqual((sala.scores[1], sala.pending), (400, {}))

    def test_una_secuencia_a_medias_se_cierra_antes_del_resultado(self):
        sala, pantalla = self.empezada(2)
        sala.handle(186, juicio(0, 800), slot=0)
        sala.finish()
        pantalla.recibe(sala.result_extras)
        self.assertEqual((pantalla.marcador, pantalla.victorias), ((800, 0), {1: 2, 2: 0}))

    def test_revancha_empieza_de_cero(self):
        sala, pantalla = self.empezada(4)
        self.secuencia(sala, pantalla, 5, {0: 100, 1: 900})
        sala.finish()
        self.empezar(sala)
        pantalla = Pantalla(sala.teams)
        self.secuencia(sala, pantalla, 0, {0: 500, 1: 100})
        self.assertEqual((pantalla.marcador, pantalla.cierres), ((500, 100), [1]))
        sala.finish()
        sala.mode = 2                                # al cambiar de modo no queda nada del 16
        self.empezar(sala)
        self.assertEqual(sala.mode_state, {})


class DuracionTests(SalaSinRed):
    """Con la duracion de verdad: se conservan casi todas las notas de la cancion."""
    empezada, secuencia = PeleaTests.empezada, PeleaTests.secuencia

    def test_notas_y_marcador_de_una_cancion_entera(self):
        for secuencias in (12, 33, 34, 35):
            sala, pantalla = self.empezada(4)
            con_notas = sum(self.secuencia(sala, pantalla, numero, {0: 900, 1: 400, 2: 100, 3: 100}) for numero in range(secuencias))
            self.assertGreaterEqual(con_notas, secuencias * 0.8)
            antes = len(pantalla.cierres)
            self.assertEqual(antes, secuencias // 5 + (secuencias % 5 == 4))
            totales = tuple(sum(v for s, v in sala.scores.items() if sala.teams[s] == t) for t in (1, 2))
            sala.finish()
            pantalla.recibe(sala.result_extras)
            self.assertEqual(pantalla.marcador, totales, secuencias)      # tambien lo de la pelea a medias
            self.assertEqual(len(pantalla.cierres) - antes, int(secuencias % 5 in (1, 2, 3)))
            self.assertEqual(pantalla.ganador(), 1)


class PeleaConServidorTests(SalaEnRed):
    @mock.patch.object(room_runtime, "FIGHT_SEQUENCES", 1)
    async def test_partida_como_la_del_registro(self):
        # Lo que mandaron los dos clientes en la partida fallida: sub 3 los dos, sub 4 el dueño, juicios de 20 y 80.
        alice, bob = await self.started_room(16, 2)
        sala = self.server.rooms.get(1).session
        pantallas = {alice: Pantalla(sala.teams), bob: Pantalla(sala.teams)}
        for cliente in pantallas:
            await cliente.send(186, struct.pack("<HB", 16, 3))
        await alice.send(186, struct.pack("<HB", 16, 4))
        for cliente, pantalla in pantallas.items():
            pantalla.recibe(await base.drain_until(cliente, lambda seen: any(i == 187 for i, _ in seen)))
            self.assertFalse(pantalla.intro)
        for numero, puntos in ((0, (1000, 850)), (2, (600, 900)), (4, (700, 700))):
            for cliente, valor in zip(pantallas, puntos):
                await cliente.send(186, juicio(numero, valor))
            for cliente, pantalla in pantallas.items():
                pantalla.recibe(await base.drain_until(
                    cliente, lambda seen: any(i == 187 and c[2] == 2 for i, c in seen)))
        equipo = sala.teams[0]
        for pantalla in pantallas.values():
            self.assertEqual(pantalla.puntos, {0: 2300, 1: 2450})
            self.assertEqual(pantalla.marcador, (2300, 2450) if equipo == 1 else (2450, 2300))
            self.assertEqual(pantalla.cierres, [equipo, 3 - equipo, 0])
        sala.started_at -= 60            # una cancion de verdad: las de menos de 30 s no dan premio
        for cliente in pantallas:
            await cliente.send(80, b"")
        for cliente in pantallas:
            cuerpo = dict(await base.drain_until(cliente, lambda seen: any(i == 81 for i, _ in seen)))[81]
            self.assertEqual([struct.unpack_from("<BI", cuerpo, 27 + 78 * i) for i in (0, 1)], [(0, 2300), (1, 2450)])
            for indice in (0, 1):
                exp, beat = struct.unpack_from("<hh", cuerpo, 27 + 78 * indice + 5)
                self.assertTrue(exp > 0 and beat > 0)
            cliente.close()

    @mock.patch.object(room_runtime, "FIGHT_SEQUENCES", 1)
    async def test_si_uno_calla_el_servidor_cierra_solo(self):
        alice, bob = await self.started_room(16, 2)
        await alice.send(186, juicio(0, 1000))
        for cliente in (alice, bob):
            paquetes = await base.drain_until(cliente, lambda seen: any(i == 187 and c[2] == 2 for i, c in seen))
            self.assertEqual([c[2] for i, c in paquetes if i == 187], [1, 2])
            cliente.close()


if __name__ == "__main__":
    unittest.main()
