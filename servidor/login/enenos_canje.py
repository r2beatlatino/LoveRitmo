"""Puerta de tickets del servidor publico (HTTP minimo, solo biblioteca estandar).

La copia de laboratorio entra con el login directo: solo envia el ID de NetSetup.ini, sin contraseña.
El lanzador consigue antes un ticket de un solo uso (atado a su IP, valido ticket_ttl_s segundos)
y lo escribe como ID. Nunca se registran contraseñas, pases ni tickets.

    GET  /info    {"auth": "local"|"enenos", "juego": "loveritmo", "portero": "https://.../cuentas"}
    POST /entrar  {"usuario": "...", "clave": "..."}       (auth "local": cuentas de accounts.py)
    POST /canje   {"pase": "<JWT del portero de Eñeños>", "ranura"?: 1|2, "genero"?: "m"|"f"}  (auth "enenos")
    200 {"usuario": "...", "ticket": "K7QX3MPA9D", "vence": <epoch>, "servidor": "<IP>", "puerto": 16101, "ranura": 1}
    GET  /salud   {"ok": true, "juego": "loveritmo", "entorno": "prod"|"prueba"|"local", "en_linea": <n>}

Las rutas se aceptan tambien con el prefijo de la audiencia del pase (/loveritmo/canje,
/loveritmo-prueba/canje...), como las pasa el proxy de la plataforma. /salud es interna: solo sin
prefijo. Detras de un proxy de confianza (trusted_proxies) la IP del jugador sale de sus cabeceras
(servidor/comun/red.py): con ella se ata el ticket, se cuenta el freno por minuto y se miran los bloqueos.

Ranuras (documentacion/SERVIDOR.md, «Ranuras y género»): cada Eñeños ID tiene RANURAS_MAX ranuras de
personaje, cada una con su cuenta local. Sin "ranura" se entra a la 1 (el launcher de antes). Si la ranura
todavia no tiene personaje, "genero" queda guardado en su cuenta: es el personaje que el juego deja crear.
"""
import asyncio
import json
import time
from collections import defaultdict, deque

from servidor.comun.red import client_ip, normal_ip
from servidor.login.accounts import RANURAS_MAX
from servidor.login.enenos_pass import PassRejected, check_pass, load_jwks, parse_public_key

MAX_HEADER = 8192
MAX_BODY = 4096
READ_TIMEOUT_S = 10
REQUESTS_PER_MINUTE = 10
GENEROS = {"m": 0, "f": 1}
REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
           405: "Method Not Allowed", 413: "Payload Too Large", 429: "Too Many Requests", 503: "Service Unavailable"}


def load_keys(path):
    return load_jwks(json.loads(path.read_text(encoding="utf-8-sig")))


def config_keys(config):
    """Claves del portero: la escrita en la configuracion (LR_CLAVE_PUBLICA) o el archivo JWKS."""
    if config.get("enenos_public_key", "").strip():
        return parse_public_key(config["enenos_public_key"])
    return load_keys(config["enenos_jwks"])


class CanjeServer:
    def __init__(self, config, accounts, keys, event, clock=time.time, online=None, has_character=None):
        self.config = config
        self.accounts = accounts
        self.keys = keys
        self.event = event
        self.clock = clock
        self.online = online or (lambda: 0)
        # ¿La cuenta ya tiene personaje? (la base de personajes; se llama en el hilo del bucle)
        self.has_character = has_character or (lambda account: False)
        self.recent = defaultdict(deque)
        self.proxies = tuple(config.get("trusted_proxies") or ())
        # El proxy de la plataforma pasa /<aud>/canje: loveritmo en prod, loveritmo-prueba en prueba.
        self.prefixes = (f"/{config.get('enenos_game') or 'loveritmo'}",)

    def limited(self, ip):
        now = self.clock()
        times = self.recent[ip]
        while times and times[0] < now - 60:
            times.popleft()
        if len(self.recent) > 10000:
            # Limpieza de IPs sin peticiones recientes para que el diccionario no crezca sin fin.
            for key in [k for k, v in self.recent.items() if not v]:
                del self.recent[key]
        times.append(now)
        return len(times) > REQUESTS_PER_MINUTE

    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        ip = normal_ip(peer[0]) if peer else ""
        status, payload = 400, {"error": "peticion_invalida"}
        try:
            status, payload = await asyncio.wait_for(self._request(reader, ip), READ_TIMEOUT_S)
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError, UnicodeDecodeError, ValueError):
            pass
        body = json.dumps(payload).encode("utf-8")
        head = (f"HTTP/1.1 {status} {REASONS.get(status, 'Error')}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        try:
            writer.write(head.encode("ascii") + body)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    async def _request(self, reader, ip):
        head = await reader.readuntil(b"\r\n\r\n")
        if len(head) > MAX_HEADER:
            return 413, {"error": "cabecera_grande"}
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3:
            return 400, {"error": "peticion_invalida"}
        method, path, _version = parts
        route = path.split("?", 1)[0]
        if route == "/salud" and method == "GET":
            # Interna (healthcheck de Docker y panel de la plataforma): sin prefijo, sin freno.
            return 200, self.health()
        route = self.strip_prefix(route)
        enenos = self.config["auth"] == "enenos"
        if route == "/info" and method == "GET":
            return 200, {"auth": self.config["auth"], "juego": self.config["enenos_game"],
                         "portero": self.config["enenos_portero_url"] if enenos else ""}
        if route != ("/canje" if enenos else "/entrar"):
            return 404, {"error": "ruta"}
        if method != "POST":
            return 405, {"error": "metodo"}
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                name, value = line.split(":", 1)
                headers[name.strip().lower()] = value.strip()
        ip = client_ip(ip, headers, self.proxies)
        if self.accounts.ip_banned(ip):
            return 403, {"error": "ip_bloqueada"}
        if self.limited(ip):
            self.event("canje_rejected", ip=ip, reason="demasiadas_peticiones")
            return 429, {"error": "demasiadas_peticiones"}
        length = int(headers.get("content-length", "-1"))
        if not 0 < length <= MAX_BODY:
            return 413 if length > MAX_BODY else 400, {"error": "cuerpo"}
        data = json.loads(await reader.readexactly(length))
        if not isinstance(data, dict):
            return 400, {"error": "cuerpo"}
        if not enenos:
            return await self._password(data, ip)
        token = data.get("pase")
        # Ranura y genero se miran antes que el pase: un pedido mal armado no gasta el pase.
        ranura = data.get("ranura", 1)
        ranura = 1 if ranura is None else ranura
        if type(ranura) is not int or not 1 <= ranura <= RANURAS_MAX:
            self.event("canje_rejected", ip=ip, reason="ranura_invalida")
            return 400, {"error": "ranura_invalida"}
        genero = data.get("genero")
        if genero is not None and genero not in GENEROS:
            self.event("canje_rejected", ip=ip, reason="genero_invalido")
            return 400, {"error": "genero_invalido"}
        try:
            claims = check_pass(token, self.keys, self.config["enenos_issuer"], self.config["enenos_game"], now=self.clock())
        except PassRejected as error:
            self.event("canje_rejected", ip=ip, reason=f"pase_{error}")
            return 401, {"error": "pase_invalido"}
        gender = GENEROS.get(genero)
        if gender is not None:
            # Con personaje, el genero es el suyo: el pedido se ignora.
            account = self.accounts.slots(int(claims["sub"])).get(ranura)
            if account is not None and self.has_character(account):
                gender = None
        try:
            username, ticket, expires = await asyncio.to_thread(
                self.accounts.redeem_pass, claims, ip, self.config["ticket_ttl_s"], self.config["ticket_length"], ranura, gender)
        except ValueError as error:
            self.event("canje_rejected", ip=ip, reason=str(error), enenos_id=claims["sub"])
            return 403, {"error": str(error)}
        self.event("canje_accepted", ip=ip, enenos_id=claims["sub"], username=username, ranura=ranura,
                   genero=genero if gender is not None else None)
        return 200, {**self._answer(username, ticket, expires), "ranura": ranura}

    def strip_prefix(self, route):
        """/loveritmo/canje -> /canje (solo con el prefijo de la audiencia configurada)."""
        for prefix in self.prefixes:
            if route.startswith(prefix + "/"):
                return route[len(prefix):]
        return route

    def health(self):
        try:
            online = int(self.online())
        except Exception:
            online = 0
        return {"ok": True, "juego": "loveritmo", "entorno": self.config.get("environment") or "local", "en_linea": online}

    def _answer(self, username, ticket, expires):
        return {"usuario": username, "ticket": ticket, "vence": int(expires),
                "servidor": self.config["public_address"], "puerto": self.config["login_port"]}

    async def _password(self, data, ip):
        username, password = data.get("usuario"), data.get("clave")
        if not isinstance(username, str) or not isinstance(password, str):
            return 400, {"error": "cuerpo"}
        # scrypt tarda: en otro hilo para no frenar al resto del servidor.
        ticket, detail = await asyncio.to_thread(self.accounts.password_ticket, username, password, ip, self.config,
                                                 self.config["ticket_ttl_s"], self.config["ticket_length"])
        if ticket is None:
            # El mismo mensaje para usuario inexistente y clave incorrecta.
            self.event("ticket_rejected", ip=ip, reason=detail, username=username[:16])
            status = 403 if detail in ("cuenta_suspendida", "ip_bloqueada") else 429 if detail == "demasiados_intentos" else 401
            return status, {"error": detail if status != 401 else "credenciales_incorrectas"}
        self.event("ticket_issued", ip=ip, username=username)
        return 200, self._answer(username, ticket, detail)
