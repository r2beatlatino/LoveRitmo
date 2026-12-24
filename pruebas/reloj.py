"""Reloj de las pruebas: los silencios y las esperas del servidor no gastan tiempo real.

Muchas pruebas comprueban que "no llega nada mas en 0,3 s" o esperan un plazo del servidor. Con el reloj de verdad eso
era casi todo lo que tardaba la suite. Aqui, cuando el bucle de asyncio se queda sin nada que hacer (ni mensajes en la
red, ni tareas listas, ni hilos trabajando), la hora se adelanta hasta el proximo plazo en vez de esperarlo.

Se comprueba lo mismo: los plazos vencen en el mismo orden, y un mensaje que el servidor mande tarde (dentro del plazo)
igual aparece, porque su propia espera tambien vence. Y un plazo ya no vence porque la PC este cargada: solo se adelanta
con el bucle quieto.

Ademas, unittest pone asyncio en modo de depuracion, que guarda de donde sale cada tarea y para eso mira en el disco si
cada archivo de codigo cambio: miles de veces por prueba. Durante la prueba no cambia ninguno, asi que no se mira.

    async def asyncSetUp(self):
        reloj.adelantar(self)
"""
import asyncio
import linecache
import time

PASO = 0.1          # lo maximo que se adelanta de una vez: entre paso y paso se vuelve a mirar la red
REPOSO = 0.0005     # reposo real antes de dar la red por quieta (los clientes de prueba van por 127.0.0.1)
MIRADAS = 2


def adelantar(prueba):
    """Pone el reloj en el bucle de esta prueba y lo quita al terminar. Llamarlo desde asyncSetUp."""
    loop = asyncio.get_running_loop()
    selector, real, en_hilo, revisar = loop._selector, time.monotonic, loop.run_in_executor, linecache.checkcache
    mirar, estado = selector.select, {"adelanto": 0.0, "hilos": 0}

    def monotonic():
        return real() + estado["adelanto"]

    def select(timeout=None):
        listos = mirar(0)
        if listos or (timeout is not None and timeout <= 0):
            return listos
        if timeout is None or estado["hilos"]:
            return mirar(timeout)       # nada con plazo, o un hilo trabajando de verdad: se espera de verdad
        for _ in range(MIRADAS):
            time.sleep(REPOSO)
            listos = mirar(0)
            if listos:
                return listos
        estado["adelanto"] += min(timeout, PASO)
        return listos

    def run_in_executor(*args):
        futuro = en_hilo(*args)
        estado["hilos"] += 1

        def listo(_):
            estado["hilos"] -= 1
        futuro.add_done_callback(listo)
        return futuro

    def quitar():
        time.monotonic, linecache.checkcache = real, revisar
        del selector.select, loop.run_in_executor

    selector.select, loop.run_in_executor, time.monotonic = select, run_in_executor, monotonic
    linecache.checkcache = lambda filename=None: None
    prueba.addCleanup(quitar)
