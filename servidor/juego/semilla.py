"""Semilla de la cancion (SC_SEND_SEED, 71) que no congela al cliente.

Al empezar cada baile el cliente (0x007a6eb5) saca Rand(10000) del generador sembrado con el 71 y con ese numero
siembra el de cada personaje. Con 0 ese generador da siempre 0, y al cambiar de paso el bucle de 0x007a6fb5, que
repite el sorteo hasta que salga una animacion distinta, no termina nunca: se congela toda la sala a la vez.

Rand(n) es genrand() % n, asi que basta con que ninguno de los primeros numeros sea multiplo de 10000. En una
cancion de tres minutos con seis personas se usaron 26; se miran 2496 (cuatro vueltas del generador).
"""
import secrets

from cliente.client_rng import N, ClientRandom

SORTEO_PERSONAJE = 10000
SORTEOS_REVISADOS = 4 * N


def segura(semilla):
    generador = ClientRandom(semilla)
    return all(generador.next_u32() % SORTEO_PERSONAJE for _ in range(SORTEOS_REVISADOS))


def nueva():
    """Semilla al azar, nunca 0, que no deja en 0 el generador de ningun personaje."""
    while True:
        semilla = secrets.randbelow(0x7ffffffe) + 1
        if segura(semilla):
            return semilla
