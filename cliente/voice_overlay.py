"""Overlay y chat de voz independiente (Win32 + winmm + UDP) exclusivo para salas de espera."""
if __package__ in (None, ""):
    import sys as _sys, pathlib as _pathlib
    _sys.path.insert(0, str(_pathlib.Path(__file__).resolve().parents[1]))

import argparse
from collections import deque
import ctypes
from ctypes import wintypes
import json
import math
from pathlib import Path
import socket
import threading
import time

from servidor.comun.voice_protocol import (
    DEFAULT_VOICE_PORT,
    FLAG_MIC_ON,
    FLAG_PTT_MODE,
    FLAG_SPEAKING,
    FLAG_SPK_ON,
    FRAME_SAMPLES,
    PEER_CONNECTED,
    PEER_SPEAKING,
    SAMPLE_RATE,
    decode_ulaw,
    encode_ulaw,
    mix_pcm_frames,
    pack_audio,
    pack_bye,
    pack_hello,
    pcm_rms,
    unpack_packet,
)

# Zona del recuadro verde en la sala de espera (resolución lógica 1024x768),
# justo encima de "Escoger equipo" y a la izquierda del botón "Jugar F5".
DOCK_LOGICAL_RECT = (698, 575, 162, 46)

# Direcciones estáticas verificadas de LoveRitmo.exe para leer la cuenta conectada (solo lectura).
ACCOUNT_STRUCT_PTR = 0x00D5C640
ACCOUNT_ID_OFFSET = 0xA5

VK_V = 0x56
HEARTBEAT_S = 0.25
VAD_THRESHOLD = 380.0
VAD_HANGOVER_S = 0.32
MAX_JITTER_FRAMES = 8

# Mensajes / banderas Win32
WM_DESTROY = 0x0002
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_MOUSELEAVE = 0x02A3
WM_MOUSEACTIVATE = 0x0021
WM_TIMER = 0x0113
MA_NOACTIVATE = 3

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008

HWND_TOPMOST = wintypes.HWND(-1)
HWND_NOTOPMOST = wintypes.HWND(-2)
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1

PROCESS_VM_READ = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
WAIT_TIMEOUT = 0x00000102

CALLBACK_EVENT = 0x00050000
WHDR_DONE = 0x00000001
WAVE_MAPPER = 0xFFFFFFFF


def map_logical_rect(client_w, client_h, layout="original", rect=DOCK_LOGICAL_RECT):
    """Mapea un rectángulo lógico (base 1024x768) al área cliente real de LoveRitmo.exe."""
    x_log, y_log, w_log, h_log = rect
    if client_w <= 0 or client_h <= 0:
        return (x_log, y_log, w_log, h_log)
    scale = client_h / 768.0
    is_widescreen = (client_w * 3) > (client_h * 4) + 12
    if is_widescreen and layout in ("centered", "libre", "runtime-generic"):
        shift_px = (client_w - 1024.0 * scale) / 2.0
        x = shift_px + x_log * scale
    elif is_widescreen and layout == "wide":
        x = client_w - (1024.0 - x_log) * scale
    else:
        x = x_log * scale
    y = y_log * scale
    return (
        int(round(x)),
        int(round(y)),
        max(120, int(round(w_log * scale))),
        max(34, int(round(h_log * scale))),
    )


def load_patch_metadata(client_root):
    """Lee server_ip y display.layout del manifiesto generado por apply_lab_patch.py."""
    default = {"server_ip": "127.0.0.1", "layout": "original"}
    if not client_root:
        return default
    manifest_path = Path(client_root) / "LoveRitmo.lab-patch.json"
    if not manifest_path.is_file():
        return default
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return {
            "server_ip": str(data.get("server_ip") or "127.0.0.1"),
            "layout": str(data.get("display", {}).get("layout") or "original"),
        }
    except (OSError, ValueError, AttributeError):
        return default


def read_account_from_process(kernel32, proc_handle):
    """Lee el account_id actual desde [0xd5c640]+0xa5 sin modificar la memoria del juego."""
    buf = ctypes.c_uint32(0)
    read = ctypes.c_size_t(0)
    if not kernel32.ReadProcessMemory(proc_handle, ctypes.c_void_p(ACCOUNT_STRUCT_PTR), ctypes.byref(buf), 4, ctypes.byref(read)):
        return 0
    struct_ptr = buf.value
    if struct_ptr < 0x10000:
        return 0
    acc = ctypes.c_uint32(0)
    if not kernel32.ReadProcessMemory(proc_handle, ctypes.c_void_p(struct_ptr + ACCOUNT_ID_OFFSET), ctypes.byref(acc), 4, ctypes.byref(read)):
        return 0
    return acc.value


# --- Estructuras Win32 / WinMM / GDI+ -------------------------------------------------------------

class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_void_p),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_void_p),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _POINTF(ctypes.Structure):
    _fields_ = [("X", ctypes.c_float), ("Y", ctypes.c_float)]


class _RectF(ctypes.Structure):
    _fields_ = [
        ("X", ctypes.c_float),
        ("Y", ctypes.c_float),
        ("Width", ctypes.c_float),
        ("Height", ctypes.c_float),
    ]


class _GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", wintypes.UINT),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", wintypes.BOOL),
        ("SuppressExternalCodecs", wintypes.BOOL),
    ]


# El overlay solo corre en Windows; en Linux (la CI) el modulo se importa igual para probar su geometria.
_WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class _TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("hwndTrack", wintypes.HWND),
        ("dwHoverTime", wintypes.DWORD),
    ]


def _winmm_setup():
    winmm = ctypes.WinDLL("winmm", use_last_error=False)
    winmm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(_WAVEFORMATEX), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    winmm.waveInPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveInUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveInAddBuffer.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveInStart.argtypes = [ctypes.c_void_p]
    winmm.waveInReset.argtypes = [ctypes.c_void_p]
    winmm.waveInClose.argtypes = [ctypes.c_void_p]

    winmm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(_WAVEFORMATEX), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
    winmm.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveOutWrite.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WAVEHDR), wintypes.UINT]
    winmm.waveOutReset.argtypes = [ctypes.c_void_p]
    winmm.waveOutClose.argtypes = [ctypes.c_void_p]
    return winmm


class VoiceAudioEngine:
    """Captura y mezcla de audio PCM16 16kHz vía winmm (independiente de fmodex.dll)."""

    def __init__(self, on_encoded_frame, is_ptt_held):
        self.on_encoded_frame = on_encoded_frame
        self.is_ptt_held = is_ptt_held
        self.winmm = _winmm_setup()
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=False)
        self.kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel32.CreateEventW.restype = wintypes.HANDLE
        self.kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        self._lock = threading.Lock()
        self._running = False
        self._stop_evt = threading.Event()
        self._capture_thread = None
        self._playback_thread = None
        self._queues = {}  # sender_id -> deque[array('h')]
        self._primed = set()

        # Microfono cerrado al empezar: el jugador lo abre con el boton (antes hablaba a desconocidos sin pedirlo).
        self.mic_on = False
        self.spk_on = True
        self.ptt_mode = False
        self.mic_available = True
        self.speaking_until = 0.0
        self._last_voice_activity = 0.0

    @property
    def is_speaking(self):
        return self._running and self.mic_on and (time.monotonic() < self.speaking_until)

    def push_remote_audio(self, sender_id, ulaw_bytes):
        if not self._running or not self.spk_on:
            return
        pcm_arr = decode_ulaw(ulaw_bytes)
        with self._lock:
            q = self._queues.get(sender_id)
            if q is None:
                q = deque(maxlen=MAX_JITTER_FRAMES)
                self._queues[sender_id] = q
            q.append(pcm_arr)

    def _clear_queues(self):
        with self._lock:
            self._queues.clear()
            self._primed.clear()

    def start(self):
        if self._running:
            return
        self._running = True
        self._stop_evt.clear()
        self._clear_queues()
        self._capture_thread = threading.Thread(target=self._run_capture, daemon=True)
        self._playback_thread = threading.Thread(target=self._run_playback, daemon=True)
        self._capture_thread.start()
        self._playback_thread.start()

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._stop_evt.set()
        self.speaking_until = 0.0
        for t in (self._capture_thread, self._playback_thread):
            if t is not None and t.is_alive():
                t.join(timeout=0.5)
        self._capture_thread = None
        self._playback_thread = None
        self._clear_queues()

    def _pcm_format(self):
        return _WAVEFORMATEX(
            wFormatTag=1,
            nChannels=1,
            nSamplesPerSec=SAMPLE_RATE,
            nAvgBytesPerSec=SAMPLE_RATE * 2,
            nBlockAlign=2,
            wBitsPerSample=16,
            cbSize=0,
        )

    def _run_capture(self):
        fmt = self._pcm_format()
        event = self.kernel32.CreateEventW(None, False, False, None)
        h_in = ctypes.c_void_p()
        rc = self.winmm.waveInOpen(ctypes.byref(h_in), WAVE_MAPPER, ctypes.byref(fmt), ctypes.c_void_p(event), 0, CALLBACK_EVENT)
        if rc != 0:
            self.mic_available = False
            self.kernel32.CloseHandle(event)
            return
        self.mic_available = True
        buf_size = FRAME_SAMPLES * 2
        headers = []
        buffers = []
        try:
            for _ in range(4):
                buf = ctypes.create_string_buffer(buf_size)
                hdr = _WAVEHDR(lpData=ctypes.cast(buf, ctypes.c_void_p), dwBufferLength=buf_size)
                self.winmm.waveInPrepareHeader(h_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
                self.winmm.waveInAddBuffer(h_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
                headers.append(hdr)
                buffers.append(buf)
            self.winmm.waveInStart(h_in)
            while self._running and not self._stop_evt.is_set():
                self.kernel32.WaitForSingleObject(event, 40)
                if not self._running or self._stop_evt.is_set():
                    break
                for hdr, buf in zip(headers, buffers):
                    if not (hdr.dwFlags & WHDR_DONE):
                        continue
                    now = time.monotonic()
                    if self.mic_on and hdr.dwBytesRecorded >= buf_size:
                        pcm = buf.raw[:buf_size]
                        if self.ptt_mode:
                            active = bool(self.is_ptt_held())
                        else:
                            if pcm_rms(pcm) >= VAD_THRESHOLD:
                                self._last_voice_activity = now
                            active = (now - self._last_voice_activity) <= VAD_HANGOVER_S
                        if active:
                            self.speaking_until = now + 0.12
                            self.on_encoded_frame(encode_ulaw(pcm))
                    hdr.dwFlags &= ~WHDR_DONE
                    hdr.dwBytesRecorded = 0
                    self.winmm.waveInAddBuffer(h_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
        finally:
            self.winmm.waveInReset(h_in)
            for hdr in headers:
                self.winmm.waveInUnprepareHeader(h_in, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.winmm.waveInClose(h_in)
            self.kernel32.CloseHandle(event)

    def _pop_mix_bytes(self):
        frames = []
        with self._lock:
            dead = []
            for sender_id, q in self._queues.items():
                if not q:
                    self._primed.discard(sender_id)
                    dead.append(sender_id)
                    continue
                if sender_id not in self._primed:
                    if len(q) < 1:
                        continue
                    self._primed.add(sender_id)
                frames.append(q.popleft())
            for sender_id in dead:
                self._queues.pop(sender_id, None)
        if not frames or not self.spk_on:
            return None
        return mix_pcm_frames(frames)

    def _run_playback(self):
        fmt = self._pcm_format()
        event = self.kernel32.CreateEventW(None, False, False, None)
        h_out = ctypes.c_void_p()
        rc = self.winmm.waveOutOpen(ctypes.byref(h_out), WAVE_MAPPER, ctypes.byref(fmt), ctypes.c_void_p(event), 0, CALLBACK_EVENT)
        if rc != 0:
            self.kernel32.CloseHandle(event)
            return
        buf_size = FRAME_SAMPLES * 2
        silence = b"\x00" * buf_size
        headers = []
        buffers = []
        try:
            for _ in range(4):
                buf = ctypes.create_string_buffer(buf_size)
                hdr = _WAVEHDR(lpData=ctypes.cast(buf, ctypes.c_void_p), dwBufferLength=buf_size, dwFlags=WHDR_DONE)
                self.winmm.waveOutPrepareHeader(h_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
                headers.append(hdr)
                buffers.append(buf)
            while self._running and not self._stop_evt.is_set():
                any_written = False
                for hdr, buf in zip(headers, buffers):
                    if not (hdr.dwFlags & WHDR_DONE):
                        continue
                    mixed = self._pop_mix_bytes()
                    if mixed is None:
                        continue
                    ctypes.memmove(buf, mixed if mixed else silence, buf_size)
                    hdr.dwFlags &= ~WHDR_DONE
                    self.winmm.waveOutWrite(h_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
                    any_written = True
                self.kernel32.WaitForSingleObject(event, 15 if any_written else 15)
        finally:
            self.winmm.waveOutReset(h_out)
            for hdr in headers:
                self.winmm.waveOutUnprepareHeader(h_out, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.winmm.waveOutClose(h_out)
            self.kernel32.CloseHandle(event)


# --- Renderizado GDI+ estilo LoveRitmo ------------------------------------------------------------

class _GdipCanvas:
    """Dibuja iconos y cápsulas brillantes con anti-aliasing en un DIB ARGB de 32 bits."""

    def __init__(self):
        self.gdip = ctypes.WinDLL("gdiplus", use_last_error=False)
        self.token = ctypes.c_void_p()
        startup = _GdiplusStartupInput(1, None, False, False)
        self.gdip.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(_GdiplusStartupInput), ctypes.c_void_p]
        self.gdip.GdiplusShutdown.argtypes = [ctypes.c_void_p]

        self.gdip.GdipCreateFromHDC.argtypes = [wintypes.HDC, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
        self.gdip.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.gdip.GdipSetTextRenderingHint.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.gdip.GdipGraphicsClear.argtypes = [ctypes.c_void_p, wintypes.DWORD]

        self.gdip.GdipCreatePath.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeletePath.argtypes = [ctypes.c_void_p]
        self.gdip.GdipAddPathArc.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        self.gdip.GdipClosePathFigure.argtypes = [ctypes.c_void_p]

        self.gdip.GdipCreateSolidFill.argtypes = [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeleteBrush.argtypes = [ctypes.c_void_p]
        self.gdip.GdipCreateLineBrushFromRect.argtypes = [ctypes.POINTER(_RectF), wintypes.DWORD, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipCreatePen1.argtypes = [wintypes.DWORD, ctypes.c_float, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipSetPenLineCap197819.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        self.gdip.GdipDeletePen.argtypes = [ctypes.c_void_p]

        self.gdip.GdipFillPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        self.gdip.GdipDrawPath.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        self.gdip.GdipFillEllipse.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        self.gdip.GdipDrawEllipse.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        self.gdip.GdipDrawLine.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        self.gdip.GdipDrawArc.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float, ctypes.c_float]
        self.gdip.GdipFillPolygon.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int]

        self.gdip.GdipCreateFontFamilyFromName.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeleteFontFamily.argtypes = [ctypes.c_void_p]
        self.gdip.GdipCreateFont.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeleteFont.argtypes = [ctypes.c_void_p]
        self.gdip.GdipCreateStringFormat.argtypes = [ctypes.c_int, wintypes.WORD, ctypes.POINTER(ctypes.c_void_p)]
        self.gdip.GdipDeleteStringFormat.argtypes = [ctypes.c_void_p]
        self.gdip.GdipSetStringFormatAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.gdip.GdipSetStringFormatLineAlign.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.gdip.GdipDrawString.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_RectF), ctypes.c_void_p, ctypes.c_void_p]

        self.gdip.GdiplusStartup(ctypes.byref(self.token), ctypes.byref(startup), None)

    def shutdown(self):
        if self.token:
            self.gdip.GdiplusShutdown(self.token)
            self.token = None

    def _round_path(self, x, y, w, h, r):
        r = max(1.0, min(r, w / 2.0, h / 2.0))
        d = r * 2.0
        path = ctypes.c_void_p()
        self.gdip.GdipCreatePath(0, ctypes.byref(path))
        self.gdip.GdipAddPathArc(path, x, y, d, d, 180.0, 90.0)
        self.gdip.GdipAddPathArc(path, x + w - d, y, d, d, 270.0, 90.0)
        self.gdip.GdipAddPathArc(path, x + w - d, y + h - d, d, d, 0.0, 90.0)
        self.gdip.GdipAddPathArc(path, x, y + h - d, d, d, 90.0, 90.0)
        self.gdip.GdipClosePathFigure(path)
        return path

    def _solid(self, argb):
        b = ctypes.c_void_p()
        self.gdip.GdipCreateSolidFill(argb, ctypes.byref(b))
        return b

    def _grad(self, x, y, w, h, top_argb, bot_argb):
        b = ctypes.c_void_p()
        rect = _RectF(x, y, max(1.0, w), max(1.0, h))
        self.gdip.GdipCreateLineBrushFromRect(ctypes.byref(rect), top_argb, bot_argb, 1, 0, ctypes.byref(b))
        return b

    def _pen(self, argb, width=1.5):
        p = ctypes.c_void_p()
        self.gdip.GdipCreatePen1(argb, ctypes.c_float(width), 2, ctypes.byref(p))
        self.gdip.GdipSetPenLineCap197819(p, 2, 2, 2)
        return p

    def _fill_round_grad(self, g, x, y, w, h, r, top_c, bot_c, border_c=None, border_w=1.4, gloss=True):
        path = self._round_path(x, y, w, h, r)
        brush = self._grad(x, y, w, h, top_c, bot_c)
        self.gdip.GdipFillPath(g, brush, path)
        self.gdip.GdipDeleteBrush(brush)
        if gloss:
            gp = self._round_path(x + 1.5, y + 1.2, w - 3.0, h * 0.48, max(2.0, r - 1.5))
            gb = self._grad(x, y + 1.0, w, h * 0.5, 0x7AFFFFFF, 0x0AFFFFFF)
            self.gdip.GdipFillPath(g, gb, gp)
            self.gdip.GdipDeleteBrush(gb)
            self.gdip.GdipDeletePath(gp)
        if border_c:
            pen = self._pen(border_c, border_w)
            self.gdip.GdipDrawPath(g, pen, path)
            self.gdip.GdipDeletePen(pen)
        self.gdip.GdipDeletePath(path)

    def _draw_text(self, g, text, x, y, w, h, size, argb, bold=True, align=1):
        fam = ctypes.c_void_p()
        self.gdip.GdipCreateFontFamilyFromName("Tahoma", None, ctypes.byref(fam))
        font = ctypes.c_void_p()
        self.gdip.GdipCreateFont(fam, ctypes.c_float(size), 1 if bold else 0, 2, ctypes.byref(font))
        fmt = ctypes.c_void_p()
        self.gdip.GdipCreateStringFormat(0, 0, ctypes.byref(fmt))
        self.gdip.GdipSetStringFormatAlign(fmt, align)
        self.gdip.GdipSetStringFormatLineAlign(fmt, 1)
        brush = self._solid(argb)
        rect = _RectF(x, y, w, h)
        self.gdip.GdipDrawString(g, text, len(text), font, ctypes.byref(rect), fmt, brush)
        self.gdip.GdipDeleteBrush(brush)
        self.gdip.GdipDeleteStringFormat(fmt)
        self.gdip.GdipDeleteFont(font)
        self.gdip.GdipDeleteFontFamily(fam)

    def _draw_mic_icon(self, g, cx, cy, s, muted, speaking):
        white = self._solid(0xFFFFFFFF)
        pen = self._pen(0xFFFFFFFF, max(1.6, 2.2 * s))
        # Cápsula del micrófono
        mw, mh = 8.4 * s, 12.0 * s
        path = self._round_path(cx - mw / 2, cy - mh * 0.68, mw, mh, mw / 2)
        self.gdip.GdipFillPath(g, white, path)
        self.gdip.GdipDeletePath(path)
        # Base / soporte en U
        aw, ah = 13.5 * s, 11.5 * s
        self.gdip.GdipDrawArc(g, pen, cx - aw / 2, cy - ah * 0.35, aw, ah, 10.0, 160.0)
        self.gdip.GdipDrawLine(g, pen, cx, cy + ah * 0.65, cx, cy + 10.5 * s)
        self.gdip.GdipDrawLine(g, pen, cx - 4.2 * s, cy + 10.5 * s, cx + 4.2 * s, cy + 10.5 * s)
        if speaking and not muted:
            wave_pen = self._pen(0xFFBFFFC9, max(1.3, 1.7 * s))
            self.gdip.GdipDrawArc(g, wave_pen, cx + 4.5 * s, cy - 6.0 * s, 5.5 * s, 9.0 * s, -55.0, 110.0)
            self.gdip.GdipDeletePen(wave_pen)
        if muted:
            slash = self._pen(0xFFFF3855, max(2.2, 2.8 * s))
            self.gdip.GdipDrawLine(g, slash, cx - 10.0 * s, cy - 9.0 * s, cx + 10.0 * s, cy + 9.0 * s)
            self.gdip.GdipDeletePen(slash)
        self.gdip.GdipDeletePen(pen)
        self.gdip.GdipDeleteBrush(white)

    def _draw_speaker_icon(self, g, cx, cy, s, muted, peer_speaking):
        white = self._solid(0xFFFFFFFF)
        poly = (_POINTF * 6)(
            _POINTF(cx - 8.5 * s, cy - 3.6 * s),
            _POINTF(cx - 4.0 * s, cy - 3.6 * s),
            _POINTF(cx + 1.8 * s, cy - 8.2 * s),
            _POINTF(cx + 1.8 * s, cy + 8.2 * s),
            _POINTF(cx - 4.0 * s, cy + 3.6 * s),
            _POINTF(cx - 8.5 * s, cy + 3.6 * s),
        )
        self.gdip.GdipFillPolygon(g, white, ctypes.byref(poly), 6, 0)
        if not muted:
            arc_color = 0xFFFFF59D if peer_speaking else 0xFFFFFFFF
            arc_pen = self._pen(arc_color, max(1.5, 2.0 * s))
            self.gdip.GdipDrawArc(g, arc_pen, cx - 0.5 * s, cy - 4.8 * s, 7.0 * s, 9.6 * s, -55.0, 110.0)
            self.gdip.GdipDrawArc(g, arc_pen, cx + 0.5 * s, cy - 7.8 * s, 10.5 * s, 15.6 * s, -55.0, 110.0)
            self.gdip.GdipDeletePen(arc_pen)
        else:
            slash = self._pen(0xFFFF3855, max(2.2, 2.8 * s))
            self.gdip.GdipDrawLine(g, slash, cx - 9.5 * s, cy - 9.0 * s, cx + 9.5 * s, cy + 9.0 * s)
            self.gdip.GdipDeletePen(slash)
        self.gdip.GdipDeleteBrush(white)

    def render(self, hdc, width, height, state):
        g = ctypes.c_void_p()
        self.gdip.GdipCreateFromHDC(hdc, ctypes.byref(g))
        self.gdip.GdipSetSmoothingMode(g, 4)  # AntiAlias
        self.gdip.GdipSetTextRenderingHint(g, 4)  # AntiAliasGridFit
        self.gdip.GdipGraphicsClear(g, 0x00000000)

        s = height / 46.0
        # Cápsula base estilo LoveRitmo
        self._fill_round_grad(
            g, 1.5, 1.5, width - 3.0, height - 3.0, 13.0 * s,
            0xD62A3C6B, 0xE6141D38, border_c=0xCC99CCFF, border_w=max(1.2, 1.5 * s), gloss=True,
        )

        # Geometría de los 3 botones dentro de 162x46
        mic_rect = (6.0 * s, 5.0 * s, 36.0 * s, 36.0 * s)
        spk_rect = (46.0 * s, 5.0 * s, 36.0 * s, 36.0 * s)
        mode_rect = (87.0 * s, 6.0 * s, 68.0 * s, 34.0 * s)

        hover = state["hover"]
        # 1. Botón Micrófono
        mic_ok = state["mic_on"] and state["mic_available"]
        if mic_ok and state["local_speaking"]:
            top, bot, rim = 0xFF56F28D, 0xFF14A850, 0xFFFFFFFF
        elif mic_ok:
            top, bot, rim = (0xFF7AE5FF, 0xFF1888EA, 0xFFFFFFFF) if hover == 0 else (0xFF4CD2FF, 0xFF0E6BC4, 0xCCFFFFFF)
        else:
            top, bot, rim = (0xFF8892A6, 0xFF4D5566, 0xFFFF8899) if hover == 0 else (0xFF6B7488, 0xFF3A4150, 0xCCFF6677)
        self._fill_round_grad(g, *mic_rect, 11.0 * s, top, bot, border_c=rim, border_w=max(1.2, 1.5 * s))
        self._draw_mic_icon(g, mic_rect[0] + mic_rect[2] / 2, mic_rect[1] + mic_rect[3] / 2, s, not mic_ok, state["local_speaking"])

        # 2. Botón Escuchar Sala + indicador de compañeros hablando / conectados
        spk_on = state["spk_on"]
        peer_spk = state["speaking_peers"] > 0
        if spk_on and peer_spk:
            top, bot, rim = 0xFFFF96D5, 0xFFE0348F, 0xFFFFFF99
        elif spk_on:
            top, bot, rim = (0xFF72EFE0, 0xFF14A599, 0xFFFFFFFF) if hover == 1 else (0xFF48DFCB, 0xFF0E887E, 0xCCFFFFFF)
        else:
            top, bot, rim = (0xFF8892A6, 0xFF4D5566, 0xFFFF8899) if hover == 1 else (0xFF6B7488, 0xFF3A4150, 0xCCFF6677)
        self._fill_round_grad(g, *spk_rect, 11.0 * s, top, bot, border_c=rim, border_w=max(1.2, 1.5 * s))
        self._draw_speaker_icon(g, spk_rect[0] + spk_rect[2] / 2 - 1.0 * s, spk_rect[1] + spk_rect[3] / 2, s, not spk_on, peer_spk)

        if state["voice_peers"] > 0:
            bx, by, bw, bh = spk_rect[0] + 22.5 * s, spk_rect[1] - 1.5 * s, 14.5 * s, 13.5 * s
            b_brush = self._solid(0xFFFFB830 if peer_spk else 0xFF238BFF)
            b_pen = self._pen(0xFFFFFFFF, max(1.0, 1.2 * s))
            self.gdip.GdipFillEllipse(g, b_brush, bx, by, bw, bh)
            self.gdip.GdipDrawEllipse(g, b_pen, bx, by, bw, bh)
            self.gdip.GdipDeletePen(b_pen)
            self.gdip.GdipDeleteBrush(b_brush)
            self._draw_text(g, str(min(9, state["voice_peers"])), bx, by - 0.5 * s, bw, bh, 8.5 * s, 0xFFFFFFFF)

        # 3. Botón Modo: Libre (VOZ) vs Pulsar [V]
        if state["ptt_mode"]:
            if state["ptt_held"]:
                top, bot, rim = 0xFF56F28D, 0xFF13A851, 0xFFFFFFFF
            else:
                top, bot, rim = (0xFFFFCC66, 0xFFE68317, 0xFFFFFFFF) if hover == 2 else (0xFFFFBA42, 0xFFD96F0E, 0xCCFFFFFF)
            label = "Tecla V"
        else:
            top, bot, rim = (0xFFFF9BD2, 0xFFE44A9B, 0xFFFFFFFF) if hover == 2 else (0xFFFF7DC2, 0xFFD23484, 0xCCFFFFFF)
            label = "Libre"
        self._fill_round_grad(g, *mode_rect, 10.0 * s, top, bot, border_c=rim, border_w=max(1.2, 1.5 * s))
        self._draw_text(g, label, mode_rect[0] + 1.0 * s, mode_rect[1] + 1.0 * s, mode_rect[2], mode_rect[3], 10.5 * s, 0x77000000)
        self._draw_text(g, label, mode_rect[0], mode_rect[1], mode_rect[2], mode_rect[3], 10.5 * s, 0xFFFFFFFF)

        self.gdip.GdipDeleteGraphics(g)
        return (mic_rect, spk_rect, mode_rect)


class VoiceOverlayApp:
    """Bucle principal del overlay de chat de voz asociado al PID de LoveRitmo.exe."""

    def __init__(self, pid, client_root=None, server_ip=None, voice_port=DEFAULT_VOICE_PORT, account_id=0):
        self.pid = int(pid)
        self.client_root = Path(client_root) if client_root else None
        meta = load_patch_metadata(self.client_root)
        self.server_ip = server_ip or meta["server_ip"]
        self.layout = meta["layout"]
        self.voice_port = int(voice_port)
        self.fixed_account = int(account_id)

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._setup_win32_types()

        self.proc_handle = self.kernel32.OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, self.pid)
        if not self.proc_handle:
            raise RuntimeError(f"No se pudo abrir el proceso {self.pid}")

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.bind(("0.0.0.0", 0))
        self.server_addr = (self.server_ip, self.voice_port)
        # Solo se aceptan datagramas del relay: el socket escucha en todas las interfaces y cualquiera que llegue
        # a su puerto podria abrir el microfono con un STATE falso o meter audio con otro remitente.
        try:
            self.server_peer = (socket.gethostbyname(self.server_ip), self.voice_port)
        except OSError:
            self.server_peer = self.server_addr

        self.audio = VoiceAudioEngine(self._send_audio_frame, self._is_ptt_held)
        self.gdip = _GdipCanvas()

        self.account_id = self.fixed_account
        self.in_waiting_room = False
        self.room_id = 0
        self.voice_peers = 0
        self.speaking_peers = 0
        self.hover = -1
        self.button_rects = ()
        self._visible = False
        self._last_rect = None
        self._last_heartbeat = 0.0
        self._audio_seq = 0
        self._hello_seq = 0
        self._last_render_key = None

        self.game_hwnd = None
        self.overlay_hwnd = None
        self._wndproc_ref = _WNDPROC(self._wnd_proc)
        self._enum_cb = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _setup_win32_types(self):
        u, g, k = self.user32, self.gdi32, self.kernel32
        try:
            u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            try:
                u.SetProcessDPIAware()
            except AttributeError:
                pass
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k.ReadProcessMemory.restype = wintypes.BOOL
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k.GetModuleHandleW.restype = wintypes.HINSTANCE

        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.DefWindowProcW.restype = ctypes.c_ssize_t
        u.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
        u.CreateWindowExW.restype = wintypes.HWND
        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(_POINT), ctypes.POINTER(_SIZE), wintypes.HDC, ctypes.POINTER(_POINT), wintypes.DWORD, ctypes.POINTER(_BLENDFUNCTION), wintypes.DWORD]
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(_POINT)]
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsIconic.argtypes = [wintypes.HWND]
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        u.PostQuitMessage.argtypes = [ctypes.c_int]
        u.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        u.LoadCursorW.restype = wintypes.HANDLE
        u.TrackMouseEvent.argtypes = [ctypes.POINTER(_TRACKMOUSEEVENT)]

        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.DeleteDC.argtypes = [wintypes.HDC]
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(_BITMAPINFO), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]

    def _process_alive(self):
        return self.kernel32.WaitForSingleObject(self.proc_handle, 0) == WAIT_TIMEOUT

    def _find_game_window(self):
        if self.game_hwnd and self.user32.IsWindow(self.game_hwnd):
            return self.game_hwnd
        found = []

        @self._enum_cb
        def visit(hwnd, _unused):
            owner = wintypes.DWORD()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == self.pid and self.user32.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                self.user32.GetClientRect(hwnd, ctypes.byref(rect))
                if rect.right >= 640 and rect.bottom >= 480:
                    buf = ctypes.create_unicode_buffer(128)
                    self.user32.GetWindowTextW(hwnd, buf, 128)
                    found.append((buf.value, hwnd))
            return True

        self.user32.EnumWindows(visit, 0)
        for title, hwnd in found:
            if title in ("Love Bit", "Love Ritmo"):
                self.game_hwnd = hwnd
                return hwnd
        if found:
            self.game_hwnd = found[0][1]
            return self.game_hwnd
        return None

    def _is_ptt_held(self):
        return bool(self.user32.GetAsyncKeyState(VK_V) & 0x8000)

    def _current_flags(self):
        flags = 0
        if self.audio.mic_on and self.audio.mic_available:
            flags |= FLAG_MIC_ON
        if self.audio.spk_on:
            flags |= FLAG_SPK_ON
        if self.audio.is_speaking:
            flags |= FLAG_SPEAKING
        if self.audio.ptt_mode:
            flags |= FLAG_PTT_MODE
        return flags

    def _send_audio_frame(self, ulaw_bytes):
        if not self.in_waiting_room or not self.account_id:
            return
        self._audio_seq = (self._audio_seq + 1) & 0xFFFF
        try:
            self.sock.sendto(pack_audio(self.account_id, self._audio_seq, ulaw_bytes, self._current_flags()), self.server_addr)
        except OSError:
            pass

    def _poll_network(self):
        while True:
            try:
                data, addr = self.sock.recvfrom(2048)
            except BlockingIOError:
                break
            except OSError:
                break
            if addr[:2] != self.server_peer:
                continue
            parsed = unpack_packet(data)
            if not parsed:
                continue
            if parsed[0] == "relay":
                _, sender_id, _seq, _flags, payload = parsed
                if self.in_waiting_room:
                    self.audio.push_remote_audio(sender_id, payload)
            elif parsed[0] == "state":
                _, active, room_id, _seq, peers = parsed
                was_active = self.in_waiting_room
                self.in_waiting_room = bool(active)
                self.room_id = room_id if active else 0
                others = [p for p in peers if p[0] != self.account_id and (p[1] & PEER_CONNECTED)]
                self.voice_peers = len(others)
                self.speaking_peers = sum(1 for p in others if p[1] & PEER_SPEAKING)
                if self.in_waiting_room and not was_active:
                    self.audio.start()
                elif not self.in_waiting_room and was_active:
                    self.audio.stop()

        now = time.monotonic()
        if self.account_id and (now - self._last_heartbeat >= HEARTBEAT_S):
            self._last_heartbeat = now
            self._hello_seq = (self._hello_seq + 1) & 0xFFFF
            try:
                self.sock.sendto(pack_hello(self.account_id, self._current_flags(), self._hello_seq), self.server_addr)
            except OSError:
                pass

    def _create_overlay_window(self):
        hinst = self.kernel32.GetModuleHandleW(None)
        cls_name = "LoveRitmoVoiceDockClass"
        wndclass = _WNDCLASSEXW(
            cbSize=ctypes.sizeof(_WNDCLASSEXW),
            style=0,
            lpfnWndProc=self._wndproc_ref,
            cbClsExtra=0,
            cbWndExtra=0,
            hInstance=hinst,
            hIcon=None,
            hCursor=self.user32.LoadCursorW(None, ctypes.c_void_p(32649)),  # IDC_HAND
            hbrBackground=None,
            lpszMenuName=None,
            lpszClassName=cls_name,
            hIconSm=None,
        )
        self.user32.RegisterClassExW(ctypes.byref(wndclass))
        self.overlay_hwnd = self.user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
            cls_name,
            "LoveRitmo Voice",
            WS_POPUP,
            0, 0, DOCK_LOGICAL_RECT[2], DOCK_LOGICAL_RECT[3],
            None, None, hinst, None,
        )

    def _render_to_window(self, x, y, w, h):
        state = {
            "mic_on": self.audio.mic_on,
            "mic_available": self.audio.mic_available,
            "spk_on": self.audio.spk_on,
            "local_speaking": self.audio.is_speaking,
            "ptt_mode": self.audio.ptt_mode,
            "ptt_held": self._is_ptt_held() if self.audio.ptt_mode else False,
            "voice_peers": self.voice_peers,
            "speaking_peers": self.speaking_peers,
            "hover": self.hover,
        }
        key = (w, h, tuple(sorted(state.items())))
        if key == self._last_render_key and (x, y, w, h) == self._last_rect:
            return
        self._last_render_key = key
        self._last_rect = (x, y, w, h)

        mem_dc = self.gdi32.CreateCompatibleDC(None)
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bits = ctypes.c_void_p()
        hbmp = self.gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        old = self.gdi32.SelectObject(mem_dc, hbmp)
        try:
            self.button_rects = self.gdip.render(mem_dc, w, h, state)
            pt_dst = _POINT(x, y)
            sz = _SIZE(w, h)
            pt_src = _POINT(0, 0)
            blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            self.user32.UpdateLayeredWindow(self.overlay_hwnd, None, ctypes.byref(pt_dst), ctypes.byref(sz), mem_dc, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA)
        finally:
            self.gdi32.SelectObject(mem_dc, old)
            self.gdi32.DeleteObject(hbmp)
            self.gdi32.DeleteDC(mem_dc)

    def _hit_test(self, px, py):
        for idx, (bx, by, bw, bh) in enumerate(self.button_rects):
            if bx <= px <= bx + bw and by <= py <= by + bh:
                return idx
        return -1

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if msg == WM_TIMER:
            self._tick()
            return 0
        if msg == WM_MOUSEMOVE:
            px = ctypes.c_short(lparam & 0xFFFF).value
            py = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            new_hover = self._hit_test(px, py)
            if new_hover != self.hover:
                self.hover = new_hover
                self._last_render_key = None
            tme = _TRACKMOUSEEVENT(ctypes.sizeof(_TRACKMOUSEEVENT), 0x00000002, hwnd, 0)
            self.user32.TrackMouseEvent(ctypes.byref(tme))
            return 0
        if msg == WM_MOUSELEAVE:
            if self.hover != -1:
                self.hover = -1
                self._last_render_key = None
            return 0
        if msg == WM_LBUTTONDOWN:
            px = ctypes.c_short(lparam & 0xFFFF).value
            py = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            btn = self._hit_test(px, py)
            if btn == 0:
                self.audio.mic_on = not self.audio.mic_on
            elif btn == 1:
                self.audio.spk_on = not self.audio.spk_on
            elif btn == 2:
                self.audio.ptt_mode = not self.audio.ptt_mode
            if btn in (0, 1, 2):
                self._last_render_key = None
                self._last_heartbeat = 0.0  # fuerza envío inmediato de banderas nuevas
            return 0
        if msg == WM_DESTROY:
            self.user32.PostQuitMessage(0)
            return 0
        return self.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _tick(self):
        if not self._process_alive():
            self.user32.DestroyWindow(self.overlay_hwnd)
            return
        if not self.fixed_account:
            self.account_id = read_account_from_process(self.kernel32, self.proc_handle)
        self._poll_network()

        hwnd = self._find_game_window()
        fg = self.user32.GetForegroundWindow()
        show = (
            self.in_waiting_room
            and hwnd is not None
            and bool(self.user32.IsWindowVisible(hwnd))
            and not bool(self.user32.IsIconic(hwnd))
            and fg in (hwnd, self.overlay_hwnd)
        )
        if not show:
            if self._visible:
                self.user32.ShowWindow(self.overlay_hwnd, SW_HIDE)
                self._visible = False
            return

        rect = wintypes.RECT()
        self.user32.GetClientRect(hwnd, ctypes.byref(rect))
        pt = _POINT(0, 0)
        self.user32.ClientToScreen(hwnd, ctypes.byref(pt))
        rx, ry, rw, rh = map_logical_rect(rect.right, rect.bottom, self.layout)
        sx, sy = pt.x + rx, pt.y + ry
        self._render_to_window(sx, sy, rw, rh)
        flags = SWP_NOACTIVATE | (SWP_SHOWWINDOW if not self._visible else 0)
        self.user32.SetWindowPos(self.overlay_hwnd, HWND_TOPMOST, sx, sy, rw, rh, flags)
        self._visible = True

    def run(self):
        self._create_overlay_window()
        self.user32.SetTimer(self.overlay_hwnd, 1, 35, None)
        msg = wintypes.MSG()
        self.user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        self.user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        self.user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        try:
            while self.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                self.user32.TranslateMessage(ctypes.byref(msg))
                self.user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self.audio.stop()
            if self.account_id:
                try:
                    self.sock.sendto(pack_bye(self.account_id), self.server_addr)
                except OSError:
                    pass
            self.sock.close()
            self.gdip.shutdown()
            self.kernel32.CloseHandle(self.proc_handle)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Overlay de chat de voz en sala de espera de LoveRitmo.")
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--client-root", type=Path)
    parser.add_argument("--server-ip")
    parser.add_argument("--voice-port", type=int, default=DEFAULT_VOICE_PORT)
    parser.add_argument("--account-id", type=int, default=0)
    args = parser.parse_args(argv)
    VoiceOverlayApp(
        pid=args.pid,
        client_root=args.client_root,
        server_ip=args.server_ip,
        voice_port=args.voice_port,
        account_id=args.account_id,
    ).run()


if __name__ == "__main__":
    main()
