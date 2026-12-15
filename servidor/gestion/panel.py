"""Puerta HTTP interna del panel del Coordinador («contrato1», prefijo /interno/panel). Ver documentacion/PANEL.md.

Corre en el mismo proceso y el mismo bucle de asyncio que el game server (solo la biblioteca estandar) para
ver a los conectados y las salas y actuar sobre ellos. Se abre SOLO con las dos cosas:
    LR_PUERTO_PANEL           el puerto (panel_port de server.json; 0 = cerrada)
    R2_CUENTAS_FICHA_INTERNA  la ficha compartida con el Coordinador
Escucha en LR_PANEL_ESCUCHA (o la IP de LR_ESCUCHA). Es solo para la red de adentro: nunca se publica.

Seguridad (contrato1):
  - X-Ficha-Interna igual a la ficha (hmac.compare_digest); si falta, no coincide o el servidor no tiene
    ficha -> 404, como si no existiera. Se mira antes de leer el cuerpo.
  - Todo POST exige X-R2: 1 (si falta, 403). Cuerpo JSON de 64 KB como mucho.
  - X-Coordinador-Quien queda en la auditoria con cada accion que cambia algo.
  - Errores siempre {"error": "..."} en español neutro, de usted. Nada de contraseñas, hashes ni claves.
"""
import asyncio
import hmac
import json
import urllib.parse

from servidor.gestion.auditoria import limpio
from servidor.gestion.operaciones import MONEDAS, GestionError

PREFIJO = "/interno/panel"
TOPE_CUERPO = 64 * 1024
TOPE_LINEA = 8 * 1024
TOPE_CABECERAS = 64
TOPE_CABECERAS_BYTES = 16 * 1024
TIMEOUT_LECTURA = 10.0
# «personajes»: las ranuras del launcher (GET personajes y POST personajes/archivar, servidor/gestion/ranuras.py).
ACCIONES = ["ver", "aviso", "echar", "moneda", "nivel", "apodo", "borrar", "bots", "item/dar", "item/quitar", "personajes", "horario"]
RAZON = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 409: "Conflict",
         413: "Payload Too Large", 500: "Internal Server Error", 503: "Service Unavailable"}
NO_ENCONTRADO = 404, {"error": "No encontrado."}


class Panel:
    def __init__(self, gestion, ficha, entorno=""):
        self.gestion = gestion
        self.ficha = (ficha or "").strip()
        # El Coordinador habla de live / test: prod es live; prueba (o una PC) es test.
        self.entorno = "live" if entorno == "prod" else "test"

    def autorizado(self, cabeceras):
        recibida = cabeceras.get("x-ficha-interna", "")
        return bool(self.ficha and recibida) and hmac.compare_digest(recibida.encode("utf-8"), self.ficha.encode("utf-8"))

    # --- las rutas --------------------------------------------------------------------------------
    def capacidades(self):
        return {"juego": "loveritmo", "version": 1, "acciones": list(ACCIONES),
                "monedas": [{"id": mid, "nombre": nombre} for mid, nombre, _ in MONEDAS], "entorno": self.entorno}

    async def despachar(self, metodo, objetivo, cabeceras, cuerpo=b""):
        """(codigo HTTP, dict JSON) de un pedido. `cabeceras` con los nombres en minusculas."""
        cabeceras = {str(k).strip().lower(): str(v).strip() for k, v in (cabeceras or {}).items()}
        if not self.autorizado(cabeceras):
            return NO_ENCONTRADO
        partes = urllib.parse.urlsplit(str(objetivo or ""))
        if not partes.path.startswith(PREFIJO + "/"):
            return NO_ENCONTRADO
        ruta = partes.path[len(PREFIJO) + 1:].rstrip("/")
        query = urllib.parse.parse_qs(partes.query, keep_blank_values=True)
        metodo = str(metodo or "").upper()
        g = self.gestion
        try:
            if metodo == "GET":
                if ruta == "capacidades":
                    return 200, self.capacidades()
                if ruta == "salud":
                    return 200, g.salud()
                if ruta == "conectados":
                    return 200, g.conectados()
                if ruta == "horario":
                    return 200, g.horario()
                if ruta == "salas":
                    return 200, g.salas()
                if ruta == "buscar":
                    return 200, g.buscar((query.get("q") or [""])[0])
                if ruta == "catalogo":
                    return 200, g.catalogo(*((query.get(k) or [None])[0] for k in ("q", "parte", "id")))
                if ruta.startswith("ficha/") and ruta.count("/") == 1:
                    return 200, g.ficha(ruta[len("ficha/"):])
                if ruta == "personajes":
                    return 200, g.personajes((query.get("enenos_id") or [None])[0])
                if ruta == "archivados":
                    return 200, g.archivados((query.get("enenos_id") or [None])[0])
                return NO_ENCONTRADO
            if metodo != "POST":
                return NO_ENCONTRADO
            if cabeceras.get("x-r2") != "1":
                return 403, {"error": "Falta la cabecera de confirmación."}
            if len(cuerpo) > TOPE_CUERPO:
                return 413, {"error": "El cuerpo excede el límite de 64 KB."}
            try:
                datos = json.loads(cuerpo.decode("utf-8")) if cuerpo else {}
            except (UnicodeDecodeError, ValueError):
                datos = None
            if not isinstance(datos, dict):
                return 400, {"error": "El cuerpo debe ser un objeto JSON válido."}
            quien = limpio(cabeceras.get("x-coordinador-quien")) or "desconocido"
            if ruta == "aviso":
                return 200, await g.aviso(datos.get("texto"), str(datos.get("a") or "").strip().lower(), datos.get("id"), quien)
            if ruta == "echar":
                return 200, await g.echar(datos.get("id"), datos.get("motivo"), quien)
            if ruta == "moneda":
                return 200, await g.moneda(datos.get("id"), datos.get("moneda"), datos.get("cantidad"), quien)
            if ruta == "nivel":
                return 200, await g.nivel(datos.get("id"), datos.get("nivel"), quien)
            if ruta == "apodo":
                return 200, await g.apodo(datos.get("id"), datos.get("apodo"), quien)
            if ruta == "borrar":
                return 200, await g.borrar(datos.get("id"), datos.get("confirmar"), quien)
            if ruta == "personajes/archivar":
                return 200, await g.archivar(datos.get("enenos_id"), datos.get("id"), quien)
            if ruta == "restaurar":
                return 200, await g.restaurar(datos.get("id"), datos.get("ranura"), quien)
            if ruta == "bots":
                return 200, await g.bots(datos.get("sala"), datos.get("cantidad"), datos.get("precision"), quien)
            if ruta == "horario":
                return 200, await g.horario_guardar(datos, quien)
            if ruta == "item/dar":
                return 200, await g.item_dar(datos.get("id"), datos.get("item_sn"), datos.get("dias"), quien)
            if ruta == "item/quitar":
                return 200, await g.item_quitar(datos.get("id"), datos.get("uid"), quien)
            if ruta == "ropa/poner":
                return 200, await g.ropa_poner(datos.get("id"), datos.get("uids"), quien)
            if ruta == "cuerpo":
                return 200, await g.cuerpo(datos.get("id"), datos.get("forma"), quien)
            return NO_ENCONTRADO
        except GestionError as error:
            return error.codigo, {"error": error.texto}

    # --- HTTP minimo sobre asyncio ------------------------------------------------------------------
    async def handle(self, reader, writer):
        codigo, datos = 400, {"error": "Solicitud HTTP inválida."}
        try:
            codigo, datos = await self._pedido(reader)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            codigo = None
        except ValueError:
            pass
        except Exception as error:  # noqa: BLE001 - un pedido roto no tumba el servidor
            self.gestion.server.event("panel_error", detail=type(error).__name__)
            codigo, datos = 500, {"error": "Error interno del servidor."}
        try:
            if codigo is not None:
                cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
                cabeza = (f"HTTP/1.1 {codigo} {RAZON.get(codigo, 'Error')}\r\nContent-Type: application/json; charset=utf-8\r\n"
                          f"Content-Length: {len(cuerpo)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
                writer.write(cabeza.encode("ascii") + cuerpo)
                await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _linea(self, reader):
        linea = await asyncio.wait_for(reader.readline(), TIMEOUT_LECTURA)
        if len(linea) > TOPE_LINEA:
            raise ValueError("linea demasiado larga")
        return linea

    async def _pedido(self, reader):
        primera = (await self._linea(reader)).decode("iso-8859-1").split()
        if len(primera) != 3:
            return 400, {"error": "Solicitud HTTP inválida."}
        metodo, objetivo, _version = primera
        cabeceras, total = {}, 0
        for _ in range(TOPE_CABECERAS + 1):
            linea = await self._linea(reader)
            if linea in (b"", b"\r\n", b"\n"):
                break
            total += len(linea)
            if total > TOPE_CABECERAS_BYTES or b":" not in linea:
                return 400, {"error": "Cabeceras HTTP inválidas."}
            nombre, valor = linea.decode("iso-8859-1").split(":", 1)
            cabeceras[nombre.strip().lower()] = valor.strip()
        else:
            return 400, {"error": "Demasiadas cabeceras HTTP."}
        # Sin ficha valida, 404 antes de leer el cuerpo: como si la puerta no existiera.
        if not self.autorizado(cabeceras):
            return NO_ENCONTRADO
        largo = cabeceras.get("content-length", "0") or "0"
        if not largo.isdigit():
            return 400, {"error": "Encabezado Content-Length inválido."}
        if int(largo) > TOPE_CUERPO:
            return 413, {"error": "El cuerpo excede el límite de 64 KB."}
        cuerpo = await asyncio.wait_for(reader.readexactly(int(largo)), TIMEOUT_LECTURA) if int(largo) else b""
        return await self.despachar(metodo, objetivo, cabeceras, cuerpo)
