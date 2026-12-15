import array
import asyncio
import ctypes
import math
import socket
import struct
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# rooms -> progression lee data/levels.json, que no esta en un clon limpio (igual que test_private_server).
if "servidor.juego.progression" not in sys.modules:
    stub = types.ModuleType("servidor.juego.progression")
    stub.LEVEL_XP = {level: level * 100 for level in range(1, 100)}
    stub.experience_for_level = lambda level, experience: max(experience, 0)
    sys.modules["servidor.juego.progression"] = stub

from servidor.comun.voice_protocol import (
    FLAG_MIC_ON,
    FLAG_PTT_MODE,
    FLAG_SPEAKING,
    FLAG_SPK_ON,
    FRAME_SAMPLES,
    PEER_CONNECTED,
    PEER_SPEAKING,
    decode_ulaw,
    encode_ulaw,
    mix_pcm_frames,
    pack_audio,
    pack_bye,
    pack_hello,
    pack_state,
    pcm_rms,
    unpack_packet,
)
from servidor.juego.rooms import RoomRegistry, Seat
from servidor.juego.voice_chat import VoiceRelayProtocol, VoiceRelayServer, open_voice_endpoint
from cliente.voice_overlay import DOCK_LOGICAL_RECT, map_logical_rect


class _FakeSession:
    CAPACITY = 8

    def __init__(self):
        self.started = False
        self.bots = {}
        self.bot_count = 0
        self.room_name = b"Sala de Prueba"
        self.room_mode = 0
        self.password = b""
        self.theme_id = 0
        self.song_id = 1

    def occupied(self):
        return set()

    def add_human(self, *args, **kwargs):
        pass

    def remove_human(self, *args, **kwargs):
        pass

    def reset_ready(self):
        pass


class _FakeWriter:
    def __init__(self, ip):
        self._ip = ip

    def get_extra_info(self, key, default=None):
        if key == "peername":
            return (self._ip, 50000)
        return default


class _FakeGameServer:
    def __init__(self, public=False):
        self.public = public
        self.online = {}
        self.rooms = RoomRegistry()


class _FakeTransport:
    def __init__(self):
        self.sent = []
        self.closed = False

    def sendto(self, data, addr):
        self.sent.append((addr, data))

    def close(self):
        self.closed = True


class VoiceProtocolAndCodecTests(unittest.TestCase):
    def test_ulaw_roundtrip_and_rms(self):
        samples = array.array("h", (int(12000 * math.sin(2 * math.pi * i / 32)) for i in range(FRAME_SAMPLES)))
        pcm = samples.tobytes()
        encoded = encode_ulaw(pcm)
        self.assertEqual(len(encoded), FRAME_SAMPLES)
        decoded = decode_ulaw(encoded)
        self.assertEqual(len(decoded), FRAME_SAMPLES)
        rms_in = pcm_rms(pcm)
        rms_out = pcm_rms(decoded.tobytes())
        self.assertGreater(rms_in, 7000)
        self.assertAlmostEqual(rms_in, rms_out, delta=450)
        self.assertEqual(pcm_rms(b"\x00" * (FRAME_SAMPLES * 2)), 0.0)

    def test_mix_clamps_saturation(self):
        loud = array.array("h", [30000] * FRAME_SAMPLES)
        neg = array.array("h", [-30000] * FRAME_SAMPLES)
        mixed_pos = array.array("h")
        mixed_pos.frombytes(mix_pcm_frames([loud, loud]))
        self.assertTrue(all(v == 32767 for v in mixed_pos))
        mixed_neg = array.array("h")
        mixed_neg.frombytes(mix_pcm_frames([neg, neg]))
        self.assertTrue(all(v == -32768 for v in mixed_neg))

    def test_packet_pack_unpack_validation(self):
        pkt = pack_hello(42, FLAG_MIC_ON | FLAG_SPK_ON | FLAG_PTT_MODE, seq=7)
        self.assertEqual(unpack_packet(pkt), ("hello", 42, FLAG_MIC_ON | FLAG_SPK_ON | FLAG_PTT_MODE, 7))
        audio_pkt = pack_audio(42, 9, b"\x7f" * 320, flags=FLAG_SPEAKING)
        self.assertEqual(unpack_packet(audio_pkt), ("audio", 42, 9, FLAG_SPEAKING, b"\x7f" * 320))
        state_pkt = pack_state(True, 3, 12, [(1, PEER_CONNECTED | PEER_SPEAKING, "Yoshi"), (2, 0, "Bot")])
        parsed = unpack_packet(state_pkt)
        self.assertEqual(parsed, ("state", True, 3, 12, [(1, PEER_CONNECTED | PEER_SPEAKING, "Yoshi"), (2, 0, "Bot")]))
        self.assertEqual(unpack_packet(pack_bye(42)), ("bye", 42))
        self.assertIsNone(unpack_packet(b"BAD!"))
        self.assertIsNone(unpack_packet(pkt[:-1]))


class VoiceRelayRoomGatingTests(unittest.TestCase):
    def _seat(self, account, name, slot=0, group=0):
        async def _noop(*_args):
            pass

        return Seat(
            slot=slot,
            group=group,
            account=account,
            name=name.encode("cp1252").ljust(20, b"\x00"),
            appearance=b"\x00" * 48,
            level=10,
            experience=100,
            send=_noop,
        )

    def test_room_only_and_gameplay_mute_enforcement(self):
        server = _FakeGameServer()
        relay = VoiceRelayServer(server)
        transport = _FakeTransport()
        relay.attach(transport)
        server.rooms.on_voice_change = relay.notify_room

        addr1 = ("192.0.2.10", 50001)
        addr2 = ("192.0.2.11", 50002)
        addr3 = ("192.0.2.12", 50003)

        # 1. En el lobby (fuera de sala): voz apagada y audio bloqueado.
        relay.handle_datagram(pack_hello(101, FLAG_MIC_ON | FLAG_SPK_ON, 1), addr1)
        state1 = unpack_packet(transport.sent[-1][1])
        self.assertEqual(state1[:3], ("state", False, 0))
        transport.sent.clear()
        relay.handle_datagram(pack_audio(101, 1, b"\x55" * 320), addr1)
        self.assertEqual(len(transport.sent), 1)
        self.assertEqual(unpack_packet(transport.sent[0][1])[:3], ("state", False, 0))

        # 2. En la misma sala de espera (started=False): ambos activos, audio solo va al compañero.
        room1 = server.rooms.create(_FakeSession(), self._seat(101, "Alice", slot=0))
        room1.seats[1] = self._seat(102, "Bob", slot=1)
        room2 = server.rooms.create(_FakeSession(), self._seat(201, "Carol", slot=0))

        relay.handle_datagram(pack_hello(101, FLAG_MIC_ON | FLAG_SPK_ON, 2), addr1)
        relay.handle_datagram(pack_hello(102, FLAG_MIC_ON | FLAG_SPK_ON, 1), addr2)
        relay.handle_datagram(pack_hello(201, FLAG_MIC_ON | FLAG_SPK_ON, 1), addr3)
        st2 = unpack_packet([data for target, data in transport.sent if target == addr2][-1])
        self.assertEqual(st2[0], "state")
        self.assertTrue(st2[1])
        self.assertEqual(st2[2], room1.id)
        self.assertEqual({p[0] for p in st2[4]}, {101, 102})

        transport.sent.clear()
        relay.handle_datagram(pack_audio(101, 55, b"\x33" * 320, FLAG_SPEAKING), addr1)
        self.assertEqual(len(transport.sent), 1)
        dst, payload = transport.sent[0]
        self.assertEqual(dst, addr2)
        self.assertEqual(unpack_packet(payload), ("relay", 101, 55, FLAG_SPEAKING, b"\x33" * 320))

        # 3. Al empezar la canción (started=True): notificación inmediata + bloqueo total del audio.
        room1.session.started = True
        transport.sent.clear()
        server.rooms.on_voice_change(room1.id)
        notified = {addr: unpack_packet(pkt) for addr, pkt in transport.sent}
        self.assertEqual(notified[addr1][:3], ("state", False, 0))
        self.assertEqual(notified[addr2][:3], ("state", False, 0))
        self.assertNotIn(addr3, notified)  # otra sala sigue aparte

        transport.sent.clear()
        relay.handle_datagram(pack_audio(101, 56, b"\x44" * 320), addr1)
        # No se reenvía a Bob (addr2); solo rechaza a Alice con state(False).
        self.assertTrue(all(target == addr1 for target, _ in transport.sent))
        self.assertEqual(unpack_packet(transport.sent[0][1])[:3], ("state", False, 0))

        # 4. Al terminar la canción (started=False): se reactiva la voz automáticamente.
        room1.session.started = False
        transport.sent.clear()
        server.rooms.on_voice_change(room1.id)
        notified = {addr: unpack_packet(pkt) for addr, pkt in transport.sent}
        self.assertTrue(notified[addr1][1])
        self.assertTrue(notified[addr2][1])

        transport.sent.clear()
        relay.handle_datagram(pack_audio(102, 10, b"\x22" * 320), addr2)
        self.assertEqual(len(transport.sent), 1)
        self.assertEqual(transport.sent[0][0], addr1)

    def test_deafened_peer_and_public_antispoof(self):
        server = _FakeGameServer(public=True)
        relay = VoiceRelayServer(server)
        transport = _FakeTransport()
        relay.attach(transport)
        server.online[101] = _FakeWriter("198.51.100.5")
        server.online[102] = _FakeWriter("198.51.100.6")
        room = server.rooms.create(_FakeSession(), self._seat(101, "Alice", slot=0))
        room.seats[1] = self._seat(102, "Bob", slot=1)

        # IP suplantada rechazada en modo público.
        relay.handle_datagram(pack_hello(101, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("203.0.113.99", 5555))
        self.assertEqual(len(transport.sent), 0)

        # Peer con altavoz silenciado (sin FLAG_SPK_ON) no recibe audio.
        relay.handle_datagram(pack_hello(101, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("198.51.100.5", 40001))
        relay.handle_datagram(pack_hello(102, FLAG_MIC_ON, 1), ("198.51.100.6", 40002))
        transport.sent.clear()
        relay.handle_datagram(pack_audio(101, 1, b"\x11" * 320), ("198.51.100.5", 40001))
        self.assertEqual(len(transport.sent), 0)

    def test_live_udp_asyncio_roundtrip(self):
        async def run_loop():
            server = _FakeGameServer()
            relay = VoiceRelayServer(server)
            room = server.rooms.create(_FakeSession(), self._seat(1, "Uno", slot=0))
            room.seats[1] = self._seat(2, "Dos", slot=1)

            loop = asyncio.get_running_loop()
            transport, _proto = await loop.create_datagram_endpoint(
                lambda: VoiceRelayProtocol(relay),
                local_addr=("127.0.0.1", 0),
            )
            port = transport.get_extra_info("sockname")[1]
            c1 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            c2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            c1.settimeout(1.0)
            c2.settimeout(1.0)
            try:
                c1.sendto(pack_hello(1, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("127.0.0.1", port))
                c2.sendto(pack_hello(2, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("127.0.0.1", port))
                await asyncio.sleep(0.05)
                self.assertEqual(unpack_packet(c1.recv(1024))[:3], ("state", True, room.id))
                self.assertEqual(unpack_packet(c2.recv(1024))[:3], ("state", True, room.id))
                c1.sendto(pack_audio(1, 3, b"\x66" * 320), ("127.0.0.1", port))
                await asyncio.sleep(0.05)
                relayed = unpack_packet(c2.recv(1024))
                self.assertEqual(relayed, ("relay", 1, 3, 0, b"\x66" * 320))
            finally:
                c1.close()
                c2.close()
                relay.close()

        asyncio.run(run_loop())

    def test_flood_is_limited_per_account(self):
        # Un jugador que inunda con AUDIO o HELLO no se copia sin fin a la sala: el sobrante se descarta.
        server = _FakeGameServer()
        clock = [100.0]
        relay = VoiceRelayServer(server, clock=lambda: clock[0])
        transport = _FakeTransport()
        relay.attach(transport)
        room = server.rooms.create(_FakeSession(), self._seat(1, "Uno", slot=0))
        room.seats[1] = self._seat(2, "Dos", slot=1)
        relay.handle_datagram(pack_hello(1, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("127.0.0.1", 40001))
        relay.handle_datagram(pack_hello(2, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("127.0.0.1", 40002))
        transport.sent.clear()
        for seq in range(500):
            relay.handle_datagram(pack_audio(1, seq, b"\x11" * 320), ("127.0.0.1", 40001))
        self.assertEqual(len(transport.sent), 30)
        clock[0] += 1.0   # se recarga a 60 por segundo (mas que los 50 frames del cliente), con tope de 30
        transport.sent.clear()
        for seq in range(50):
            relay.handle_datagram(pack_audio(1, 600 + seq, b"\x11" * 320), ("127.0.0.1", 40001))
        self.assertEqual(len(transport.sent), 30)
        transport.sent.clear()
        for seq in range(50):
            relay.handle_datagram(pack_hello(2, FLAG_MIC_ON | FLAG_SPK_ON, seq), ("127.0.0.1", 40002))
        self.assertLessEqual(len(transport.sent), 5)

    def test_relay_keeps_receiving_after_a_client_closes_its_port(self):
        # Un cliente que cierra sin BYE devuelve ICMP de puerto inalcanzable al siguiente STATE. En Windows
        # eso paraba la lectura del socket para siempre y nadie mas podia hablar hasta reiniciar el servidor.
        async def run_loop():
            server = _FakeGameServer()
            relay = VoiceRelayServer(server)
            loop = asyncio.get_running_loop()
            transport = await open_voice_endpoint(loop, relay, "127.0.0.1", 0)
            port = transport.get_extra_info("sockname")[1]
            seen = []
            handle = relay.handle_datagram
            relay.handle_datagram = lambda data, addr: (seen.append(addr), handle(data, addr))
            gone = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            later = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                gone.sendto(pack_hello(7, FLAG_MIC_ON | FLAG_SPK_ON, 1), ("127.0.0.1", port))
                await asyncio.sleep(0.1)
                gone.close()
                relay.notify_room()
                await asyncio.sleep(0.2)
                for seq in range(3):
                    later.sendto(pack_hello(8, FLAG_MIC_ON | FLAG_SPK_ON, seq), ("127.0.0.1", port))
                    await asyncio.sleep(0.1)
                self.assertEqual(len(seen), 4)
            finally:
                later.close()
                relay.close()

        asyncio.run(run_loop())


class VoiceOverlayUiTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "el motor de audio usa winmm y kernel32")
    def test_microphone_starts_closed(self):
        # El jugador abre el microfono con el boton: no se manda su voz a la sala sin pedirlo.
        from cliente.voice_overlay import VoiceAudioEngine
        engine = VoiceAudioEngine(lambda *_args: None, lambda: False)
        self.assertFalse(engine.mic_on)
        self.assertFalse(engine.is_speaking)

    def test_logical_rect_mapping(self):
        # 4:3 exacto en 1024x768 -> coincide exacto con el recuadro verde
        self.assertEqual(map_logical_rect(1024, 768, "original"), DOCK_LOGICAL_RECT)
        # 16:9 centrado 1920x1080 -> shift_x = (1920 - 1440)/2 = 240, scale = 1.40625
        rx, ry, rw, rh = map_logical_rect(1920, 1080, "centered")
        self.assertGreater(rx, 240)
        self.assertGreater(rw, 162)
        self.assertAlmostEqual(ry, round(575 * (1080 / 768.0)), delta=1)
        # 16:9 wide -> anclado respecto al borde derecho
        wx, wy, ww, wh = map_logical_rect(1920, 1080, "wide")
        self.assertGreater(wx, rx)
        self.assertEqual((wy, ww, wh), (ry, rw, rh))

    @unittest.skipUnless(sys.platform == "win32", "Requiere Windows GDI+")
    def test_gdip_render_smoke(self):
        from ctypes import wintypes
        from cliente.voice_overlay import _BITMAPINFO, _BITMAPINFOHEADER, _GdipCanvas

        gdi = ctypes.WinDLL("gdi32")
        gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi.CreateCompatibleDC.restype = wintypes.HDC
        gdi.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        gdi.CreateDIBSection.restype = wintypes.HBITMAP
        gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi.SelectObject.restype = wintypes.HGDIOBJ
        gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi.DeleteDC.argtypes = [wintypes.HDC]

        canvas = _GdipCanvas()
        mem_dc = gdi.CreateCompatibleDC(None)
        w, h = DOCK_LOGICAL_RECT[2], DOCK_LOGICAL_RECT[3]
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        hbmp = gdi.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = gdi.SelectObject(mem_dc, hbmp)
        try:
            for state in (
                {"mic_on": True, "mic_available": True, "spk_on": True, "local_speaking": True, "ptt_mode": False, "ptt_held": False, "voice_peers": 2, "speaking_peers": 1, "hover": 0},
                {"mic_on": False, "mic_available": False, "spk_on": False, "local_speaking": False, "ptt_mode": True, "ptt_held": True, "voice_peers": 0, "speaking_peers": 0, "hover": -1},
            ):
                rects = canvas.render(mem_dc, w, h, state)
                self.assertEqual(len(rects), 3)
                # Verifica que los 3 botones estén en orden horizontal y no se solapen.
                self.assertLess(rects[0][0] + rects[0][2], rects[1][0])
                self.assertLess(rects[1][0] + rects[1][2], rects[2][0])
            # Verifica que se hayan dibujado píxeles visibles (canal alfa > 0) en el DIB.
            raw = (ctypes.c_uint32 * (w * h)).from_address(bits.value)
            non_transparent = sum(1 for px in raw if (px >> 24) > 0)
            self.assertGreater(non_transparent, (w * h) // 2)
        finally:
            gdi.SelectObject(mem_dc, old)
            gdi.DeleteObject(hbmp)
            gdi.DeleteDC(mem_dc)
            canvas.shutdown()


if __name__ == "__main__":
    unittest.main()
