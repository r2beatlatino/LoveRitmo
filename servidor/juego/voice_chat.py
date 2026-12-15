"""Servidor UDP de chat de voz exclusivo para salas de espera (nunca activo en partida)."""
import asyncio
from dataclasses import dataclass
import socket
import sys
import time

from servidor.comun.voice_protocol import (
    FLAG_MIC_ON,
    FLAG_SPEAKING,
    FLAG_SPK_ON,
    PEER_CONNECTED,
    PEER_MIC_ON,
    PEER_SPEAKING,
    PEER_SPK_ON,
    pack_audio_relay,
    pack_state,
    unpack_packet,
)

PEER_TTL_S = 6.0
SPEAKING_HOLD_S = 0.45
# Limite por cuenta (cubeta de fichas): un frame de audio son 20 ms, asi que el cliente manda 50 por segundo;
# el HELLO va cada pocos segundos. Lo que pase de aqui se descarta: cada AUDIO se copia a toda la sala y cada
# HELLO contesta un STATE mas grande que el, asi que sin limite un jugador podia inundar a los demas.
AUDIO_RATE, AUDIO_BURST = 60.0, 30.0
HELLO_RATE, HELLO_BURST = 2.0, 5.0


@dataclass
class _PeerState:
    account_id: int
    addr: tuple
    flags: int
    last_seen: float
    last_audio: float = 0.0
    seq_out: int = 0


class VoiceRelayServer:
    """Gestiona pares UDP y reenvía audio únicamente dentro de la misma sala en espera."""

    def __init__(self, game_server, clock=time.monotonic):
        self.game_server = game_server
        self.clock = clock
        self.transport = None
        self.peers = {}  # account_id -> _PeerState
        self._buckets = {}  # (tipo, account_id) -> [fichas, ultima recarga]

    def attach(self, transport):
        self.transport = transport

    def close(self):
        if self.transport is not None:
            self.transport.close()
            self.transport = None
        self.peers.clear()
        self._buckets.clear()

    def _prune(self, now):
        expired = [acc for acc, peer in self.peers.items() if now - peer.last_seen > PEER_TTL_S]
        for acc in expired:
            self.peers.pop(acc, None)
        for key in [k for k, (_, last) in self._buckets.items() if now - last > PEER_TTL_S]:
            self._buckets.pop(key, None)

    def _allow(self, kind, account_id, now):
        """Cubeta de fichas por cuenta y tipo de paquete."""
        rate, burst = (AUDIO_RATE, AUDIO_BURST) if kind == "audio" else (HELLO_RATE, HELLO_BURST)
        tokens, last = self._buckets.get((kind, account_id), (burst, now))
        tokens = min(burst, tokens + (now - last) * rate)
        if tokens < 1.0:
            self._buckets[(kind, account_id)] = (tokens, now)
            return False
        self._buckets[(kind, account_id)] = (tokens - 1.0, now)
        return True

    def _verify_endpoint(self, account_id, addr):
        if not account_id:
            return False
        online = getattr(self.game_server, "online", None)
        if not online or account_id not in online:
            return True if not getattr(self.game_server, "public", False) else False
        if not getattr(self.game_server, "public", False):
            return True
        writer = online.get(account_id)
        if writer is None:
            return False
        peername = writer.get_extra_info("peername")
        if not peername:
            return True
        return addr[0] == peername[0]

    def room_for_voice(self, account_id):
        """Devuelve (room, seat) solo si el jugador está en una sala y la partida NO ha iniciado."""
        if not account_id:
            return None, None
        room = self.game_server.rooms.room_of(account_id)
        if room is None or room.session.started:
            return None, None
        seat = room.seat_of(account_id)
        if seat is None:
            return None, None
        return room, seat

    @staticmethod
    def _seat_name(seat):
        raw = getattr(seat, "name", b"")
        if isinstance(raw, (bytes, bytearray)):
            return bytes(raw).split(b"\0", 1)[0].decode("cp1252", errors="ignore")
        return str(raw)

    def _room_peers_summary(self, room, now):
        summary = []
        for seat in room.members():
            peer = self.peers.get(seat.account)
            flags = 0
            if peer is not None and (now - peer.last_seen) <= PEER_TTL_S:
                flags |= PEER_CONNECTED
                if peer.flags & FLAG_MIC_ON:
                    flags |= PEER_MIC_ON
                if peer.flags & FLAG_SPK_ON:
                    flags |= PEER_SPK_ON
                speaking_recent = (peer.flags & FLAG_SPEAKING) or (now - peer.last_audio <= SPEAKING_HOLD_S)
                if speaking_recent and (peer.flags & FLAG_MIC_ON):
                    flags |= PEER_SPEAKING
            summary.append((seat.account, flags, self._seat_name(seat)))
        return summary

    def _send_state_to(self, peer, room, now):
        if self.transport is None:
            return
        peer.seq_out = (peer.seq_out + 1) & 0xFFFFFFFF
        if room is None:
            pkt = pack_state(False, 0, peer.seq_out, ())
        else:
            pkt = pack_state(True, room.id, peer.seq_out, self._room_peers_summary(room, now))
        self.transport.sendto(pkt, peer.addr)

    def notify_room(self, room_id=None):
        """Notifica de inmediato a los clientes conectados cuando cambia una sala o empieza la partida."""
        if self.transport is None:
            return
        now = self.clock()
        self._prune(now)
        for account_id, peer in list(self.peers.items()):
            room, _ = self.room_for_voice(account_id)
            if room_id is not None and room is not None and room.id != room_id:
                continue
            self._send_state_to(peer, room, now)

    def handle_datagram(self, data, addr):
        parsed = unpack_packet(data)
        if parsed is None:
            return
        kind = parsed[0]
        now = self.clock()
        self._prune(now)

        if kind == "bye":
            account_id = parsed[1]
            peer = self.peers.get(account_id)
            if peer is not None and peer.addr == addr:
                self.peers.pop(account_id, None)
            return

        if kind == "hello":
            _, account_id, flags, _seq = parsed
            if not self._verify_endpoint(account_id, addr) or not self._allow("hello", account_id, now):
                return
            peer = self.peers.get(account_id)
            if peer is None:
                peer = _PeerState(account_id=account_id, addr=addr, flags=flags, last_seen=now)
                self.peers[account_id] = peer
            else:
                peer.addr = addr
                peer.flags = flags
                peer.last_seen = now
            room, _ = self.room_for_voice(account_id)
            self._send_state_to(peer, room, now)
            return

        if kind == "audio":
            _, account_id, seq, flags, payload = parsed
            if not self._verify_endpoint(account_id, addr) or not self._allow("audio", account_id, now):
                return
            peer = self.peers.get(account_id)
            if peer is None:
                peer = _PeerState(account_id=account_id, addr=addr, flags=FLAG_MIC_ON | FLAG_SPK_ON, last_seen=now)
                self.peers[account_id] = peer
            else:
                peer.addr = addr
                peer.last_seen = now

            room, _ = self.room_for_voice(account_id)
            if room is None:
                # Bloqueo estricto fuera de sala o con canción iniciada: avisa al cliente al instante.
                self._send_state_to(peer, None, now)
                return
            if not (peer.flags & FLAG_MIC_ON):
                return
            peer.last_audio = now
            if self.transport is None:
                return
            relay = pack_audio_relay(account_id, seq, payload, flags)
            for member in room.members():
                if member.account == account_id:
                    continue
                target = self.peers.get(member.account)
                if target is None or (now - target.last_seen) > PEER_TTL_S:
                    continue
                if not (target.flags & FLAG_SPK_ON):
                    continue
                self.transport.sendto(relay, target.addr)


class VoiceRelayProtocol(asyncio.DatagramProtocol):
    def __init__(self, relay):
        self.relay = relay

    def connection_made(self, transport):
        self.relay.attach(transport)

    def datagram_received(self, data, addr):
        self.relay.handle_datagram(data, addr)

    def error_received(self, exc):
        # Un ICMP de puerto inalcanzable (cliente que cerro sin BYE) no afecta a los demas.
        pass

    def connection_lost(self, exc):
        self.relay.attach(None)


SIO_UDP_CONNRESET = 0x9800000C   # _WSAIOW(IOC_VENDOR, 12); socket.ioctl de Python no lo admite


def _disable_udp_connreset(sock):
    import ctypes
    from ctypes import wintypes
    ws2 = ctypes.WinDLL("ws2_32", use_last_error=True)
    ws2.WSAIoctl.argtypes = [ctypes.c_size_t, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                             wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p, ctypes.c_void_p]
    ws2.WSAIoctl.restype = ctypes.c_int
    off, returned = wintypes.BOOL(False), wintypes.DWORD(0)
    if ws2.WSAIoctl(sock.fileno(), SIO_UDP_CONNRESET, ctypes.byref(off), ctypes.sizeof(off), None, 0,
                    ctypes.byref(returned), None, None) != 0:
        raise OSError(ctypes.get_last_error(), "No se pudo desactivar SIO_UDP_CONNRESET en el socket de voz")


def voice_socket(host, port):
    """Socket UDP del relay. En Windows, enviar a un puerto cerrado hace que el siguiente recvfrom falle con
    WSAECONNRESET y el bucle proactor de asyncio deja de leer para siempre: el chat de voz moria para todos en
    cuanto un cliente cerraba sin BYE. Con SIO_UDP_CONNRESET apagado el socket ignora esos avisos."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if sys.platform == "win32":
            _disable_udp_connreset(sock)
        sock.bind((host, port))
        sock.setblocking(False)
    except OSError:
        sock.close()
        raise
    return sock


async def open_voice_endpoint(loop, relay, host, port):
    """Abre el relay de voz en (host, port) y devuelve su transporte."""
    transport, _ = await loop.create_datagram_endpoint(lambda: VoiceRelayProtocol(relay), sock=voice_socket(host, port))
    return transport
