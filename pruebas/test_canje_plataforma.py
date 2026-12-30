"""Canje de la plataforma: rutas con el prefijo de la audiencia, GET /salud interno y la IP real
del jugador detras de un proxy de confianza (LR_PROXIES) para el ticket, el freno y los bloqueos.
"""
if __package__ in (None, ""):  # ejecutado como archivo: la raiz del repositorio da acceso a los paquetes
    import sys as _sys, pathlib as _pathlib; _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))
import asyncio
import ipaddress
import json
import unittest

from pruebas.comun_plataforma import make_pass, platform_env
from servidor.comun import red, server_config
from servidor.login.accounts import AccountStore, _digest
from servidor.login.enenos_canje import CanjeServer, config_keys


class RealIpTests(unittest.TestCase):
    proxies = (ipaddress.ip_network("172.16.0.0/12"), ipaddress.ip_network("127.0.0.1/32"))

    def test_normalizes_mapped_ipv4(self):
        self.assertEqual(red.normal_ip("::ffff:203.0.113.7"), "203.0.113.7")
        self.assertEqual(red.normal_ip("2001:db8::1"), "2001:db8::1")
        self.assertEqual(red.normal_ip("203.0.113.7"), "203.0.113.7")

    def test_headers_only_from_trusted_proxies(self):
        cf = {"cf-connecting-ip": "203.0.113.9", "x-forwarded-for": "198.51.100.1"}
        xff = {"x-forwarded-for": "198.51.100.1, 172.18.0.1"}
        self.assertEqual(red.client_ip("172.18.0.5", cf, self.proxies), "203.0.113.9")
        self.assertEqual(red.client_ip("::ffff:172.18.0.5", xff, self.proxies), "198.51.100.1")
        self.assertEqual(red.client_ip("172.18.0.5", {"cf-connecting-ip": "::ffff:203.0.113.4"}, self.proxies), "203.0.113.4")
        # Cabeceras ilegibles o ausentes: la IP de la conexion.
        self.assertEqual(red.client_ip("172.18.0.5", {"x-forwarded-for": "no-es-ip"}, self.proxies), "172.18.0.5")
        self.assertEqual(red.client_ip("172.18.0.5", {}, self.proxies), "172.18.0.5")
        # Quien no es un proxy de confianza no puede elegir su IP; sin LR_PROXIES nunca se miran.
        self.assertEqual(red.client_ip("198.51.100.77", cf, self.proxies), "198.51.100.77")
        self.assertEqual(red.client_ip("127.0.0.1", cf, ()), "127.0.0.1")


class PlatformCanjeTests(unittest.IsolatedAsyncioTestCase):
    environ = platform_env(LR_PROXIES="127.0.0.1")

    async def asyncSetUp(self):
        self.config = server_config.load_environment(self.environ)
        self.accounts = AccountStore()
        self.events = []
        self.online = 3
        canje = CanjeServer(self.config, self.accounts, config_keys(self.config),
                            lambda kind, **fields: self.events.append((kind, fields)), online=lambda: self.online)
        self.listener = await asyncio.start_server(canje.handle, "127.0.0.1", 0)
        self.port = self.listener.sockets[0].getsockname()[1]

    async def asyncTearDown(self):
        self.listener.close()
        await self.listener.wait_closed()
        self.accounts.close()

    async def http(self, method, path, payload=None, headers=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        body = json.dumps(payload).encode() if payload is not None else b""
        extra = "".join(f"{name}: {value}\r\n" for name, value in (headers or {}).items())
        writer.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\n{extra}Content-Length: {len(body)}\r\n\r\n".encode() + body)
        await writer.drain()
        response = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        head, _, data = response.partition(b"\r\n\r\n")
        return int(head.split()[1]), json.loads(data)

    def ticket_ip(self, ticket):
        """IP que el canje anoto para ese ticket; despues lo gasta, como haria el juego."""
        row = self.accounts.connection.execute("SELECT ip FROM tickets WHERE plain_digest = ?", (_digest(ticket),)).fetchone()
        self.assertIsNotNone(self.accounts.redeem_ticket("e10000231", ticket, "127.0.0.1", self.config)[0])
        return row[0]

    async def test_health(self):
        self.assertEqual(await self.http("GET", "/salud"), (200, {"ok": True, "juego": "loveritmo", "entorno": "prueba", "en_linea": 3}))
        self.online = 0
        self.assertEqual((await self.http("GET", "/salud"))[1]["en_linea"], 0)
        # Interna: lo que llega por el proxy (con prefijo) no la ve.
        self.assertEqual((await self.http("GET", "/loveritmo-prueba/salud"))[0], 404)

    async def test_routes_follow_the_audience(self):
        self.assertEqual((await self.http("GET", "/loveritmo-prueba/info"))[1]["juego"], "loveritmo-prueba")
        self.assertEqual((await self.http("GET", "/info"))[1]["juego"], "loveritmo-prueba")
        status, answer = await self.http("POST", "/loveritmo-prueba/canje", {"pase": make_pass("loveritmo-prueba")})
        self.assertEqual((status, answer["usuario"]), (200, "e10000231"))
        self.assertEqual((await self.http("POST", "/canje", {"pase": make_pass("loveritmo-prueba")}))[0], 200)
        # El prefijo de prod no existe en prueba, y un pase de prod no entra.
        self.assertEqual((await self.http("POST", "/loveritmo/canje", {"pase": make_pass("loveritmo-prueba")}))[0], 404)
        self.assertEqual(await self.http("POST", "/canje", {"pase": make_pass("loveritmo")}), (401, {"error": "pase_invalido"}))

    async def test_ticket_is_bound_to_the_real_ip(self):
        _, answer = await self.http("POST", "/canje", {"pase": make_pass("loveritmo-prueba")}, {"CF-Connecting-IP": "203.0.113.9"})
        self.assertEqual(self.ticket_ip(answer["ticket"]), "203.0.113.9")
        _, answer = await self.http("POST", "/canje", {"pase": make_pass("loveritmo-prueba")}, {"X-Forwarded-For": "198.51.100.1, 127.0.0.1"})
        self.assertEqual(self.ticket_ip(answer["ticket"]), "198.51.100.1")
        self.assertEqual([fields["ip"] for kind, fields in self.events if kind == "canje_accepted"], ["203.0.113.9", "198.51.100.1"])

    async def test_bans_and_rate_limit_use_the_real_ip(self):
        self.accounts.ban_ip("203.0.113.66", 3600, "prueba")
        self.assertEqual(await self.http("POST", "/canje", {"pase": "x.y.z"}, {"CF-Connecting-IP": "203.0.113.66"}), (403, {"error": "ip_bloqueada"}))
        self.assertEqual((await self.http("POST", "/canje", {"pase": "x.y.z"}))[0], 401)
        statuses = [(await self.http("POST", "/canje", {"pase": "x.y.z"}, {"CF-Connecting-IP": "203.0.113.70"}))[0] for _ in range(11)]
        self.assertEqual((statuses[:10], statuses[-1]), ([401] * 10, 429))
        self.assertEqual((await self.http("POST", "/canje", {"pase": "x.y.z"}, {"CF-Connecting-IP": "203.0.113.71"}))[0], 401)


class UntrustedProxyCanjeTests(PlatformCanjeTests):
    environ = platform_env()

    async def test_ticket_is_bound_to_the_real_ip(self):
        # Sin LR_PROXIES las cabeceras no cuentan: manda la IP de la conexion, como siempre.
        _, answer = await self.http("POST", "/canje", {"pase": make_pass("loveritmo-prueba")}, {"CF-Connecting-IP": "203.0.113.9"})
        self.assertEqual(self.ticket_ip(answer["ticket"]), "127.0.0.1")

    async def test_bans_and_rate_limit_use_the_real_ip(self):
        self.accounts.ban_ip("203.0.113.66", 3600, "prueba")
        self.assertEqual((await self.http("POST", "/canje", {"pase": "x.y.z"}, {"CF-Connecting-IP": "203.0.113.66"}))[0], 401)


if __name__ == "__main__":
    unittest.main()
