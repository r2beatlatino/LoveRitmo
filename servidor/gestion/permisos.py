"""Quien puede usar los comandos de GM del chat (.bots): se ASIGNA en el panel del Coordinador.

Con Cuenta Eñeños el servidor le pregunta al servicio de cuentas (red de adentro):
    GET <R2_CUENTAS_URL o LR_PERMISOS_URL>/cuentas/interno/permisos/<Eñeños ID>?juego=<enenos_game>
    X-Ficha-Interna: <R2_CUENTAS_FICHA_INTERNA>
    -> {"uid", "admin": bool, "acciones": [...]}
Puede usar un comando si `admin` es verdadero o si su accion (`bots`) esta en `acciones`.

- Cache corta por persona (60 s) para no preguntar en cada mensaje.
- Si el Coordinador no responde (o responde algo que no se entiende) NO es GM, y quien lo pidio recibe
  «No se pudo comprobar el permiso, intente de nuevo». Ese fallo se recuerda solo unos segundos.
- El pedido corre en un hilo con un tiempo maximo corto: el bucle del juego no se frena.
- Sin R2_CUENTAS_URL / LR_PERMISOS_URL o sin la ficha no hay Coordinador: queda la lista fija gm_enenos (LR_GM_ENENOS),
  solo como respaldo para el laboratorio local.
"""
import asyncio
import json
import time
import urllib.error
import urllib.parse
import urllib.request

CACHE_S = 60.0
CACHE_FALLO_S = 5.0
TIMEOUT_S = 3.0
TOPE_RESPUESTA = 64 * 1024
SIN_COMPROBAR = "No se pudo comprobar el permiso, intente de nuevo."


class Permisos:
    def __init__(self, base, ficha, juego, clock=time.monotonic, cache_s=CACHE_S, timeout=TIMEOUT_S, abrir=None):
        self.base = str(base or "").strip().rstrip("/")
        self.ficha = str(ficha or "").strip()
        self.juego = str(juego or "").strip()
        self.clock = clock
        self.cache_s = cache_s
        self.timeout = timeout
        self.abrir = abrir or urllib.request.urlopen
        self.cache = {}

    @property
    def activo(self):
        """True si hay a quien preguntar (URL y ficha)."""
        return bool(self.base and self.ficha)

    def url(self, eid):
        return (f"{self.base}/cuentas/interno/permisos/{int(eid)}?"
                + urllib.parse.urlencode({"juego": self.juego}))

    def _pedir(self, eid):
        """Bloqueante (corre en un hilo): el dict de la respuesta, {} si el Coordinador no lo conoce (404)."""
        pedido = urllib.request.Request(self.url(eid), headers={"X-Ficha-Interna": self.ficha, "Accept": "application/json"})
        try:
            with self.abrir(pedido, timeout=self.timeout) as respuesta:
                datos = json.loads(respuesta.read(TOPE_RESPUESTA + 1)[:TOPE_RESPUESTA].decode("utf-8"))
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return {}
            raise
        if not isinstance(datos, dict):
            raise ValueError("respuesta que no es un objeto JSON")
        return datos

    async def permisos(self, eid):
        """{"admin", "acciones"} de un Eñeños ID, o None si no se pudo comprobar."""
        ahora = self.clock()
        guardado = self.cache.get(eid)
        if guardado is not None and guardado[0] > ahora:
            return guardado[1]
        try:
            datos = await asyncio.wait_for(asyncio.to_thread(self._pedir, eid), self.timeout + 1)
            acciones = datos.get("acciones") or []
            if not isinstance(acciones, list):
                raise ValueError("acciones no es una lista")
            valor = {"admin": datos.get("admin") is True, "acciones": [str(a) for a in acciones]}
        except (OSError, ValueError, asyncio.TimeoutError, urllib.error.URLError):
            self.cache[eid] = (ahora + CACHE_FALLO_S, None)
            return None
        self.cache[eid] = (ahora + self.cache_s, valor)
        return valor

    async def puede(self, eid, accion):
        """(True/False, aviso o None). Sin respuesta del Coordinador: (False, SIN_COMPROBAR)."""
        valor = await self.permisos(eid)
        if valor is None:
            return False, SIN_COMPROBAR
        return valor["admin"] or accion in valor["acciones"], None
