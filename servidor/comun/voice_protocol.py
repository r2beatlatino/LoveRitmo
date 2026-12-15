"""Protocolo binario y códec G.711 mu-law ligero para el chat de voz en salas."""
from array import array
import struct

MAGIC = b"LRV1"
DEFAULT_VOICE_PORT = 16105

SAMPLE_RATE = 16000
FRAME_SAMPLES = 320  # 20 ms a 16 kHz mono
MAX_AUDIO_BYTES = 640

PKT_HELLO = 1
PKT_AUDIO = 2
PKT_BYE = 3
PKT_STATE = 10
PKT_AUDIO_RELAY = 11

FLAG_MIC_ON = 0x01
FLAG_SPK_ON = 0x02
FLAG_SPEAKING = 0x04
FLAG_PTT_MODE = 0x08

PEER_MIC_ON = 0x01
PEER_SPK_ON = 0x02
PEER_SPEAKING = 0x04
PEER_CONNECTED = 0x08

_HELLO_FMT = struct.Struct("<4sBIHH")
_AUDIO_FMT = struct.Struct("<4sBIHH")
_BYE_FMT = struct.Struct("<4sBI")
_STATE_HDR_FMT = struct.Struct("<4sBBIIBB")
_PEER_HDR_FMT = struct.Struct("<IBB")

_MULAW_BIAS = 0x84
_MULAW_CLIP = 32635


def _build_mulaw_tables():
    encode = bytearray(65536)
    decode = array("h", [0]) * 256
    exponents = (0, 0, 1, 2, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 5, 5, 5, 5,
                 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6)
    for raw in range(65536):
        sample = raw - 65536 if raw >= 32768 else raw
        sign = 0x80 if sample < 0 else 0
        if sample < 0:
            sample = -sample
        if sample > _MULAW_CLIP:
            sample = _MULAW_CLIP
        sample += _MULAW_BIAS
        exp = 7
        mask = 0x4000
        while exp > 0 and not (sample & mask):
            exp -= 1
            mask >>= 1
        mantissa = (sample >> (exp + 3)) & 0x0F
        encode[raw] = (~(sign | (exp << 4) | mantissa)) & 0xFF
    for byte_val in range(256):
        inv = ~byte_val & 0xFF
        sign = inv & 0x80
        exp = (inv >> 4) & 0x07
        mantissa = inv & 0x0F
        magnitude = (((mantissa << 3) + _MULAW_BIAS) << exp) - _MULAW_BIAS
        decode[byte_val] = -magnitude if sign else magnitude
    del exponents
    return bytes(encode), decode


_ULAW_ENCODE, _ULAW_DECODE = _build_mulaw_tables()


def encode_ulaw(pcm_bytes):
    """Codifica muestras PCM16 little-endian a G.711 mu-law (1 byte por muestra)."""
    samples = array("H")
    samples.frombytes(pcm_bytes)
    table = _ULAW_ENCODE
    return bytes(table[s] for s in samples)


def decode_ulaw(ulaw_bytes):
    """Decodifica bytes G.711 mu-law a muestras PCM16 (array 'h')."""
    table = _ULAW_DECODE
    return array("h", (table[b] for b in ulaw_bytes))


def mix_pcm_frames(frames):
    """Mezcla varios frames PCM16 (array 'h' de longitud FRAME_SAMPLES) con saturación segura."""
    if not frames:
        return b"\x00" * (FRAME_SAMPLES * 2)
    if len(frames) == 1 and len(frames[0]) == FRAME_SAMPLES:
        return frames[0].tobytes()
    acc = [0] * FRAME_SAMPLES
    for frame in frames:
        limit = min(FRAME_SAMPLES, len(frame))
        for i in range(limit):
            acc[i] += frame[i]
    out = array("h", (32767 if v > 32767 else (-32768 if v < -32768 else v) for v in acc))
    return out.tobytes()


def pcm_rms(pcm_bytes):
    """Nivel RMS normalizado (0..32767) de un bloque PCM16 little-endian."""
    samples = array("h")
    samples.frombytes(pcm_bytes)
    if not samples:
        return 0.0
    total = sum(s * s for s in samples)
    return (total / len(samples)) ** 0.5


def pack_hello(account_id, flags=FLAG_MIC_ON | FLAG_SPK_ON, seq=0):
    return _HELLO_FMT.pack(MAGIC, PKT_HELLO, int(account_id) & 0xFFFFFFFF, int(flags) & 0xFFFF, int(seq) & 0xFFFF)


def pack_audio(account_id, seq, payload, flags=0):
    if not payload or len(payload) > MAX_AUDIO_BYTES:
        raise ValueError("Audio payload size out of range")
    return _AUDIO_FMT.pack(MAGIC, PKT_AUDIO, int(account_id) & 0xFFFFFFFF, int(seq) & 0xFFFF, int(flags) & 0xFFFF) + payload


def pack_audio_relay(sender_id, seq, payload, flags=0):
    if not payload or len(payload) > MAX_AUDIO_BYTES:
        raise ValueError("Audio payload size out of range")
    return _AUDIO_FMT.pack(MAGIC, PKT_AUDIO_RELAY, int(sender_id) & 0xFFFFFFFF, int(seq) & 0xFFFF, int(flags) & 0xFFFF) + payload


def pack_bye(account_id):
    return _BYE_FMT.pack(MAGIC, PKT_BYE, int(account_id) & 0xFFFFFFFF)


def pack_state(active, room_id, seq, peers=()):
    chunks = [_STATE_HDR_FMT.pack(MAGIC, PKT_STATE, 1 if active else 0, int(room_id) & 0xFFFFFFFF, int(seq) & 0xFFFFFFFF, 0, min(len(peers), 255))]
    for peer_id, flags, name in peers[:255]:
        raw_name = (name or "").encode("utf-8", errors="ignore")[:24]
        chunks.append(_PEER_HDR_FMT.pack(int(peer_id) & 0xFFFFFFFF, int(flags) & 0xFF, len(raw_name)))
        if raw_name:
            chunks.append(raw_name)
    return b"".join(chunks)


def unpack_packet(data):
    """Parsea un datagrama del protocolo LRV1. Devuelve tupla (kind, ...) o None si es inválido."""
    if not data or len(data) < 5 or data[:4] != MAGIC:
        return None
    kind = data[4]
    if kind == PKT_HELLO:
        if len(data) != _HELLO_FMT.size:
            return None
        _, _, account_id, flags, seq = _HELLO_FMT.unpack(data)
        return ("hello", account_id, flags, seq)
    if kind in (PKT_AUDIO, PKT_AUDIO_RELAY):
        if len(data) <= _AUDIO_FMT.size or len(data) - _AUDIO_FMT.size > MAX_AUDIO_BYTES:
            return None
        _, _, account_id, seq, flags = _AUDIO_FMT.unpack_from(data, 0)
        tag = "audio" if kind == PKT_AUDIO else "relay"
        return (tag, account_id, seq, flags, data[_AUDIO_FMT.size:])
    if kind == PKT_BYE:
        if len(data) != _BYE_FMT.size:
            return None
        _, _, account_id = _BYE_FMT.unpack(data)
        return ("bye", account_id)
    if kind == PKT_STATE:
        if len(data) < _STATE_HDR_FMT.size:
            return None
        _, _, active, room_id, seq, _reserved, count = _STATE_HDR_FMT.unpack_from(data, 0)
        offset = _STATE_HDR_FMT.size
        peers = []
        for _ in range(count):
            if offset + _PEER_HDR_FMT.size > len(data):
                return None
            peer_id, peer_flags, name_len = _PEER_HDR_FMT.unpack_from(data, offset)
            offset += _PEER_HDR_FMT.size
            if offset + name_len > len(data):
                return None
            name = data[offset:offset + name_len].decode("utf-8", errors="ignore")
            offset += name_len
            peers.append((peer_id, peer_flags, name))
        return ("state", bool(active), room_id, seq, peers)
    return None
