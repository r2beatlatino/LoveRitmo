"""Banco de sincronizacion de las partidas: cuanto tarda el servidor en repartir un juicio y cuanto se separan
los inicios de la cancion entre los jugadores de una sala. No necesita el juego: tablas inventadas y clientes
simulados con el cifrado real. Uso:

    python herramientas/banco_sincronizacion.py                        todos los escenarios
    python herramientas/banco_sincronizacion.py --jugadores 2 8 --salas 4 --notas 60
    python herramientas/banco_sincronizacion.py --repo <otra copia>    mide otra version del servidor

El servidor corre en otro proceso (servidor/main.py, el mismo arranque que en produccion) en puertos libres de
127.0.0.1 y con las bases y el registro en una carpeta temporal. La latencia de cada jugador es simulada: se
retrasa lo que envia y se suma a lo que recibe; asi el tiempo del servidor se mide aparte del de la red.
"""
import argparse
import asyncio
import json
import os
import random
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SONG = 900001
# Latencias de ida (ms) que se reparten entre los puestos de cada sala: red local, fibra, cable, wifi lejano...
LATENCIES_MS = (2, 15, 35, 60, 90, 25, 120, 45)
# Lo que tarda de mas en cargar el escenario cada puesto (s); en las capturas reales hay alrededor de 1 s.
LOAD_S = (0.0, 0.9, 0.35, 1.2, 0.1, 0.7, 0.5, 1.0)
NOTE_EVERY_S = 0.25
# Con un cliente parado las notas van mas separadas, como en una cancion de verdad (una por compas o mas).
STALLED_NOTE_S, STALLED_NOTES = 2.0, 12


def percentile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else 0.0


def summary(values):
    return {"n": len(values), "p50": round(percentile(values, .50), 2), "p95": round(percentile(values, .95), 2),
            "p99": round(percentile(values, .99), 2), "max": round(max(values, default=0.0), 2)}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Client(asyncio.Protocol):
    """Jugador simulado. Apunta la hora de llegada de cada paquete en cuanto el socket lo entrega."""

    def __init__(self, codec, latency_ms=0.0):
        self.codec, self.latency = codec, latency_ms / 1000
        self.buffer, self.waiters, self.packets = bytearray(), [], []
        self.lost = None
        self.song_start = None
        self.on_packet = None

    def connection_made(self, transport):
        self.transport = transport

    def connection_lost(self, error):
        self.lost = time.perf_counter()
        for _, future in self.waiters:
            if not future.done():
                future.set_exception(ConnectionError("conexion cerrada por el servidor"))

    def data_received(self, data):
        now = time.perf_counter()
        self.buffer += data
        while len(self.buffer) >= 4:
            length, identifier = struct.unpack_from("<HH", self.buffer)
            if len(self.buffer) < 4 + length:
                return
            body = self.codec.decode(identifier, bytes(self.buffer[4:4 + length]))
            del self.buffer[:4 + length]
            if self.on_packet is not None:
                self.on_packet(now, identifier, body)
            for waiter in [w for w in self.waiters if w[0] == identifier]:
                self.waiters.remove(waiter)
                if not waiter[1].done():
                    waiter[1].set_result((now, body))

    def send(self, identifier, body=b""):
        self.transport.write(self.codec.encode(identifier, body))
        return time.perf_counter()

    def expect(self, identifier):
        future = asyncio.get_running_loop().create_future()
        self.waiters.append((identifier, future))
        return future

    async def ask(self, identifier, body, answer, timeout=20):
        future = self.expect(answer)
        self.send(identifier, body)
        return (await asyncio.wait_for(future, timeout))[1]

    async def key_exchange(self):
        generator, prime, public = struct.unpack("<QQQ", await self.ask(910, b"", 911))
        private = random.randrange(2, prime - 1)
        seeded = self.expect(913)
        self.send(912, struct.pack("<QQQ", pow(generator, private, prime), 0, 0))
        self.codec.seed(pow(public, private, prime).to_bytes(8, "little"))
        await asyncio.wait_for(seeded, 20)


class Bench:
    def __init__(self, options):
        self.options = options
        sys.path.insert(0, str(options.repo))
        from servidor.comun.transport import Codec
        registry = json.loads((options.repo / "servidor" / "packet_contracts.json").read_text(encoding="utf-8"))
        modes = {p["id"]: p["transform_selector"] & 0xffffffff for p in registry["packets"] if p["transform_selector"] is not None}
        self.codec = lambda: Codec(modes)

    # --- servidor ---------------------------------------------------------------------------------
    def prepare(self, folder, players):
        tables = folder / "tablas"
        tables.mkdir()
        (tables / "levels.json").write_text(json.dumps({str(n): n * 100 for n in range(1, 100)}))
        (tables / "songs.json").write_text(json.dumps([{"ID": SONG, "BPM": 120, "Second": 600, "StartDelayTime": 2}]))
        (tables / "music-catalog.json").write_text(json.dumps({"mode": "plana", "entries": {f"0:{SONG}": {"filename": "banco"}}}))
        # Ropa inventada: cinco prendas basicas por cuerpo, las que piden las fichas de los bots al crear una sala.
        from servidor.juego.avatar_inventory import BODY_ITEMS, SLOT_PARTS
        shop, wear = {}, {}
        for body, form in enumerate(BODY_ITEMS):
            for part, name in enumerate(SLOT_PARTS):
                sn, gender = 1 + body * 10 + part, form.rsplit("_", 1)[1]
                shop[f"1:{sn}"] = {"sn": sn, "kind": 1, "avatar_class": form, "condition": "Basic", "part": name, "gender": gender}
                wear[str(sn)] = {"class": form, "gender": gender, "part": name}
        (tables / "shop-items.json").write_text(json.dumps(shop))
        (tables / "avatar-items.json").write_text(json.dumps(wear))
        os.environ.update(LR_TABLAS=str(tables), LR_ESTADO=str(folder / "estado"))
        from servidor.login.accounts import AccountStore
        from servidor.juego.characters import CharacterStore
        (folder / "estado").mkdir()
        accounts = AccountStore(folder / "estado" / "accounts.sqlite")
        characters = CharacterStore(folder / "estado" / "characters.sqlite")
        for number in range(players):
            account = accounts.create(f"banco{number}", "banco-123")
            characters.create(f"Banco{number}".encode().ljust(20, b"\0") + struct.pack("<5I", 1, 2, 3, 4, 5), account)
        accounts.close()
        characters.close()
        self.login_port, self.game_port = free_port(), free_port()
        config = {"mode": "public", "bind_address": "127.0.0.1", "public_address": "127.0.0.1", "login_port": self.login_port,
                  "game_port": self.game_port, "voice_port": 0, "canje_port": free_port(), "max_connections": 500,
                  "max_connections_per_ip": 100, "max_packets_per_second": 10000}
        (folder / "server.json").write_text(json.dumps(config))

    async def start_server(self, folder):
        self.output = (folder / "salida.txt").open("wb")
        command = [sys.executable, str(self.options.repo / "servidor" / "main.py"), "--config", str(folder / "server.json")]
        if not self.options.sin_registro:
            command += ["--log", str(folder / "registro.ndjson")]
        self.process = subprocess.Popen(command, cwd=self.options.repo, stdout=self.output, stderr=subprocess.STDOUT)
        for _ in range(200):
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", self.game_port)
                writer.close()
                return
            except OSError:
                if self.process.poll() is not None:
                    raise SystemExit((folder / "salida.txt").read_text(errors="replace"))
                await asyncio.sleep(0.05)
        raise SystemExit("El servidor no abrio su puerto")

    def stop_server(self):
        self.process.terminate()
        self.process.wait(10)
        self.output.close()

    # --- jugadores --------------------------------------------------------------------------------
    async def connect(self, port, latency=0.0, small_buffer=False):
        loop = asyncio.get_running_loop()
        sock = socket.socket()
        if small_buffer:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        sock.setblocking(False)
        await loop.sock_connect(sock, ("127.0.0.1", port))
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        _, client = await loop.create_connection(lambda: Client(self.codec(), latency), sock=sock)
        await client.key_exchange()
        return client

    async def enter(self, number, latency=0.0, small_buffer=False):
        name = f"banco{number}".encode() + b"\0"
        login = await self.connect(self.login_port)
        assert (await login.ask(1, name + b"banco-123\0", 2))[0] == 1, "login rechazado"
        login.transport.close()
        game = await self.connect(self.game_port, latency, small_buffer)
        assert (await game.ask(5, name, 6))[0] == 1, "game server rechazo la sesion"
        return game

    async def fill_room(self, first, count, stalled=None):
        """Sala nueva con `count` jugadores: los que mandan y reciben juicios. `stalled` (numero de cuenta): uno mas
        en el segundo puesto, el que despues deja de leer."""
        players = [await self.enter(first + i, LATENCIES_MS[i % 8]) for i in range(count)]
        zombie = None if stalled is None else await self.enter(stalled, small_buffer=True)
        title = b"Banco"
        body = bytes((len(title),)) + title + bytes((1, 0)) + bytes(8) + bytes(4)
        joined = players[0].expect(39)
        created = await players[0].ask(25, body, 26)
        info = (await asyncio.wait_for(joined, 20))[1]
        assert created, "sala no creada"
        room = self.room_number(info)
        everyone = [*players[:1], *([zombie] if zombie else []), *players[1:]]
        for slot, player in enumerate(everyone):
            player.slot = slot
            if slot:
                assert (await player.ask(27, struct.pack("<I", room) + bytes(8), 29))[0] == 1, "no pudo entrar"
        return players, zombie

    @staticmethod
    def room_number(info):
        # SC_SEND_ROOMINFO (39): un byte y el uint32 de la sala.
        return struct.unpack_from("<I", info, 1)[0]

    async def start_song(self, players):
        """42 -> 44, carga, 45 y 46: devuelve la hora a la que empezaria a sonar la cancion en cada cliente,
        calculada como el cliente (0x0087f5e7): al llegar el 46 espera (valor - su latencia), si es positivo."""
        loading = [player.expect(44) for player in players]
        players[0].send(42)
        await asyncio.wait_for(asyncio.gather(*loading), 20)

        async def load(index, player):
            for question, answer in ((201, 202), (70, 71), (89, 90)):
                await player.ask(question, b"", answer)
            await asyncio.sleep(LOAD_S[index % 8] + player.latency)
            milliseconds = max(1, round(player.latency * 1000))
            released = player.expect(46)
            player.send(45, struct.pack("<I", milliseconds))
            when, body = await asyncio.wait_for(released, 40)
            player.song_start = when + player.latency + max(0, struct.unpack("<I", body)[0] - milliseconds) / 1000
        await asyncio.gather(*(load(i, p) for i, p in enumerate(players)))
        starts = [player.song_start for player in players]
        return (max(starts) - min(starts)) * 1000

    async def judgements(self, rooms, notes, during=None, every=NOTE_EVERY_S):
        """Todos los jugadores de todas las salas tocan la misma nota a la vez. ms entre que el juicio sale del cliente y
        llega al socket de cada jugador de su sala (sin la latencia simulada: solo servidor y loopback)."""
        sent, delays, spread, order = {}, [], [], []
        arrivals = {}
        for number, players in enumerate(rooms):
            for receiver, player in enumerate(players):
                last = {}

                def arrived(now, identifier, body, number=number, receiver=receiver, last=last):
                    if identifier != 73 or len(body) != 19:
                        return
                    slot, note = body[0], struct.unpack_from("<H", body, 5)[0]
                    if last.get(slot, -1) >= note:
                        order.append((number, receiver, slot, last[slot], note))
                    last[slot] = note
                    arrivals.setdefault((number, slot, note), {})[receiver] = now
                player.on_packet = arrived
        beat = time.perf_counter() + 0.2
        for note in range(notes):
            await asyncio.sleep(max(0, beat + note * every - time.perf_counter()))
            if during is not None and note == notes // 2:
                during()
            for number, players in enumerate(rooms):
                for player in players:
                    if player.lost is None:
                        sent[number, player.slot, note] = player.send(72, struct.pack("<IHBhhBfBB", 1000, note, 1, 1, note, 4, note * .5, 0, 2))
        await asyncio.sleep(1.0)
        limit = time.perf_counter() + 30
        expected = sum(len(players) ** 2 for players in rooms) * notes
        while sum(map(len, arrivals.values())) < expected and time.perf_counter() < limit:
            await asyncio.sleep(0.1)
        for key, moment in sent.items():
            got = arrivals.get(key, {})
            delays += [(when - moment) * 1000 for when in got.values()]
            if len(got) > 1:
                spread.append((max(got.values()) - min(got.values())) * 1000)
        received = sum(map(len, arrivals.values()))
        return delays, spread, {"esperados": expected, "perdidos": expected - received, "desordenados": len(order)}

    @staticmethod
    async def stall(zombie, mover):
        """`zombie` deja de leer y la sala le manda movimientos hasta llenar su bufer, como cuando a alguien se le va la
        red sin cerrar la conexion. Termina al notar que el servidor espera por el (o al llegar al tope)."""
        zombie.transport.pause_reading()
        reached = asyncio.Event()
        wanted = -1

        def echoed(_, identifier, body):
            if identifier == 50 and struct.unpack_from("<I", body, 2)[0] == wanted:
                reached.set()
        mover.on_packet = echoed
        for step in range(9000):
            batch = 100 if step < 23 else 1
            for index in range(batch):
                wanted += 1
                mover.send(49, struct.pack("<I16x", wanted))
            before = time.perf_counter()
            await asyncio.wait_for(reached.wait(), 60)
            reached.clear()
            if batch == 1 and time.perf_counter() - before > 1:
                break
        await asyncio.sleep(2.5)

    # --- escenarios -------------------------------------------------------------------------------
    async def scenario(self, name, players, rooms, stalled=False, finishing=False):
        total = (players + 1) * rooms + 1
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            folder = Path(temporary)
            self.prepare(folder, total)
            await self.start_server(folder)
            try:
                tables = [await self.fill_room(index * (players + 1), players, total - 1 if stalled else None) for index in range(rooms)]
                groups, zombie = [group for group, _ in tables], tables[0][1]
                if zombie is not None:
                    await self.stall(zombie, groups[0][0])
                gaps = await asyncio.gather(*(self.start_song(group) for group in groups))
                measured, during = groups, None
                if finishing:
                    # La ultima sala termina su cancion (resultados y guardado) mientras las demas siguen tocando.
                    measured, ending = groups[:-1], groups[-1]
                    during = lambda: [player.send(80) for player in ending]
                delays, spread, counts = await self.judgements(
                    measured, STALLED_NOTES if stalled else self.options.notas, during, STALLED_NOTE_S if stalled else NOTE_EVERY_S)
                result = {"escenario": name, "jugadores": players, "salas": rooms, "inicio_ms": summary(gaps),
                          "juicio_ms": summary(delays), "entre_jugadores_ms": summary(spread), **counts}
                if zombie is not None:
                    zombie.transport.resume_reading()
                    await asyncio.sleep(1)
                    result["parado_expulsado"] = zombie.lost is not None
                for group in groups:
                    for player in group:
                        player.transport.abort()
                return result
            except Exception:
                self.stop_server()
                print("".join((folder / "salida.txt").read_text(encoding="utf-8", errors="replace").splitlines(True)[-8:]), file=sys.stderr)
                raise
            finally:
                self.stop_server()

    async def run(self):
        results = []
        for players in [] if self.options.solo_parado else self.options.jugadores:
            results.append(await self.scenario("normal", players, self.options.salas))
            self.show(results[-1])
        if not self.options.solo_parado:
            results.append(await self.scenario("otra sala termina", 4, max(2, self.options.salas), finishing=True))
            self.show(results[-1])
        if not self.options.sin_parado:
            results.append(await self.scenario("uno no lee", 4, 1, stalled=True))
            self.show(results[-1])
        if self.options.json:
            self.options.json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def show(result):
        line = f"{result['escenario']:<18} {result['jugadores']} jug x {result['salas']} salas"
        for key, label in (("inicio_ms", "inicio"), ("juicio_ms", "juicio"), ("entre_jugadores_ms", "entre jugadores")):
            values = result[key]
            line += f" | {label} p50 {values['p50']} p95 {values['p95']} p99 {values['p99']} max {values['max']}"
        line += f" | perdidos {result['perdidos']} desordenados {result['desordenados']}"
        print(line + (f" | parado expulsado: {result['parado_expulsado']}" if "parado_expulsado" in result else ""), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1], help="copia del servidor que se mide")
    parser.add_argument("--jugadores", type=int, nargs="+", default=[2, 4, 6, 8])
    parser.add_argument("--salas", type=int, default=4)
    parser.add_argument("--notas", type=int, default=40)
    parser.add_argument("--sin-registro", action="store_true", help="sin --log, como en el contenedor (solo salida estandar)")
    parser.add_argument("--sin-parado", action="store_true", help="sin el escenario del cliente que deja de leer (tarda mas)")
    parser.add_argument("--solo-parado", action="store_true", help="solo el escenario del cliente que deja de leer")
    parser.add_argument("--json", type=Path, help="guarda los resultados completos")
    options = parser.parse_args()
    options.repo = options.repo.resolve()
    asyncio.run(Bench(options).run())


if __name__ == "__main__":
    main()
