// lrescala.dll: el juego dibuja siempre en su resolucion de fabrica (1024x768) y la imagen terminada se
// escala a la ventana del tamano que sea. Asi ninguna pantalla (logos, carga, fundidos, partida) se
// entera de la resolucion real y todas quedan como fueron hechas.
//
//  - El lanzador (cliente/lanzar_firmado.py --escala) carga esta DLL en el arranque del proceso.
//  - GetProcAddress("Direct3DCreate9") del exe -> se engancha CreateDevice -> Present y Reset.
//  - Present: el cuadro de 1024x768 se copia escalado (proporcion 4:3) al centro de una cadena de
//    presentacion del tamano real de la ventana; los costados se rellenan con la misma imagen muy
//    desenfocada (o en negro).
//  - El juego sigue viendo una ventana de 1024x768: GetClientRect y WM_SIZE mienten el tamano, y el
//    mouse (mensajes WM_*MOUSE* y ScreenToClient) se traduce a coordenadas del 4:3.
//
// Configuracion por la variable LR_ESCALA, p. ej. "1600x900", "1920x1080;sinbordes", "1600x900;negro".
// Compilar (x86): cl /nologo /O2 /LD /EHsc lrescala.cpp user32.lib
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <d3d9.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static HWND g_hwnd, g_device_window;
static WNDPROC g_wndproc;
static int g_want_w, g_want_h, g_borderless, g_black;
static UINT g_bw = 1024, g_bh = 768, g_interval = D3DPRESENT_INTERVAL_ONE;
static D3DFORMAT g_fmt = D3DFMT_UNKNOWN;
static IDirect3DSwapChain9 *g_chain;
static IDirect3DSurface9 *g_small;
static UINT g_chain_w, g_chain_h;
static bool g_active;

typedef IDirect3D9 *(WINAPI *Create9Fn)(UINT);
typedef HRESULT(STDMETHODCALLTYPE *CreateDeviceFn)(IDirect3D9 *, UINT, D3DDEVTYPE, HWND, DWORD, D3DPRESENT_PARAMETERS *, IDirect3DDevice9 **);
typedef HRESULT(STDMETHODCALLTYPE *PresentFn)(IDirect3DDevice9 *, const RECT *, const RECT *, HWND, const RGNDATA *);
typedef HRESULT(STDMETHODCALLTYPE *ResetFn)(IDirect3DDevice9 *, D3DPRESENT_PARAMETERS *);
static Create9Fn real_create9;
static CreateDeviceFn real_create_device;
static PresentFn real_present;
static ResetFn real_reset;
static FARPROC(WINAPI *real_getprocaddress)(HMODULE, LPCSTR);
static BOOL(WINAPI *real_getclientrect)(HWND, LPRECT);
static BOOL(WINAPI *real_screentoclient)(HWND, LPPOINT);
static BOOL(WINAPI *real_clipcursor)(const RECT *);

static void log_line(const char *text) {
    char path[MAX_PATH];
    DWORD n = GetEnvironmentVariableA("LR_ESCALA_LOG", path, MAX_PATH);
    if (!n || n >= MAX_PATH) return;
    FILE *f = fopen(path, "a");
    if (f) { fprintf(f, "%s\n", text); fclose(f); }
}

static void patch_pointer(void **slot, void *value) {
    DWORD old;
    VirtualProtect(slot, sizeof(void *), PAGE_READWRITE, &old);
    *slot = value;
    VirtualProtect(slot, sizeof(void *), old, &old);
}

// Rectangulo del 4:3 dentro del area real de la ventana.
static RECT box(UINT cw, UINT ch) {
    double s = (double)cw / g_bw < (double)ch / g_bh ? (double)cw / g_bw : (double)ch / g_bh;
    LONG w = (LONG)(g_bw * s + 0.5), h = (LONG)(g_bh * s + 0.5);
    RECT r = {(LONG)(cw - w) / 2, (LONG)(ch - h) / 2, 0, 0};
    r.right = r.left + w; r.bottom = r.top + h;
    return r;
}

static void real_client(UINT *cw, UINT *ch) {
    RECT r = {0, 0, (LONG)g_bw, (LONG)g_bh};
    real_getclientrect(g_hwnd, &r);
    *cw = r.right > 0 ? r.right : g_bw;
    *ch = r.bottom > 0 ? r.bottom : g_bh;
}

static void to_game(LONG *x, LONG *y) {
    UINT cw, ch; real_client(&cw, &ch);
    RECT b = box(cw, ch);
    LONG bw = b.right - b.left, bh = b.bottom - b.top;
    if (bw <= 0 || bh <= 0) return;
    LONG gx = (LONG)((double)(*x - b.left) * g_bw / bw), gy = (LONG)((double)(*y - b.top) * g_bh / bh);
    *x = gx < 0 ? 0 : (gx >= (LONG)g_bw ? (LONG)g_bw - 1 : gx);
    *y = gy < 0 ? 0 : (gy >= (LONG)g_bh ? (LONG)g_bh - 1 : gy);
}

static LRESULT CALLBACK wndproc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    if (g_active) {
        if (msg == WM_SIZE && wp != SIZE_MINIMIZED) {
            lp = MAKELPARAM(g_bw, g_bh);  // el juego cree que sigue en su tamano de fabrica
            if (g_chain) { g_chain->Release(); g_chain = NULL; }  // la cadena real se rehace en Present
        } else if (msg == WM_EXITSIZEMOVE) {
            if (g_chain) { g_chain->Release(); g_chain = NULL; }
        } else if ((msg >= WM_MOUSEFIRST && msg <= WM_MOUSELAST && msg != WM_MOUSEWHEEL && msg != WM_MOUSEHWHEEL)) {
            LONG x = (short)LOWORD(lp), y = (short)HIWORD(lp);
            to_game(&x, &y);
            lp = MAKELPARAM(x, y);
        }
    }
    return CallWindowProcW(g_wndproc, hwnd, msg, wp, lp);
}

static BOOL WINAPI hook_getclientrect(HWND hwnd, LPRECT r) {
    if (g_active && hwnd == g_hwnd && r) {
        r->left = r->top = 0; r->right = g_bw; r->bottom = g_bh;
        return TRUE;
    }
    return real_getclientrect(hwnd, r);
}

static BOOL WINAPI hook_screentoclient(HWND hwnd, LPPOINT p) {
    BOOL ok = real_screentoclient(hwnd, p);
    if (ok && g_active && hwnd == g_hwnd && p) to_game(&p->x, &p->y);
    return ok;
}

static BOOL WINAPI hook_clipcursor(const RECT *r) {
    // Los recortes del juego estan en coordenadas del 4:3: se recorta a la ventana real.
    if (g_active && r && g_hwnd) {
        RECT c; POINT a = {0, 0};
        real_getclientrect(g_hwnd, &c);
        ClientToScreen(g_hwnd, &a);
        OffsetRect(&c, a.x, a.y);
        return real_clipcursor(&c);
    }
    return real_clipcursor(r);
}

static void release_targets() {
    if (g_chain) { g_chain->Release(); g_chain = NULL; }
    if (g_small) { g_small->Release(); g_small = NULL; }
}

static HRESULT STDMETHODCALLTYPE hook_present(IDirect3DDevice9 *dev, const RECT *src, const RECT *dst, HWND wnd, const RGNDATA *dirty) {
    if (!g_active) return real_present(dev, src, dst, wnd, dirty);
    UINT cw, ch; real_client(&cw, &ch);
    if (cw == g_bw && ch == g_bh) return real_present(dev, src, dst, wnd, dirty);  // mismo tamano: nada que hacer
    if (g_chain && (g_chain_w != cw || g_chain_h != ch)) { g_chain->Release(); g_chain = NULL; }
    if (!g_chain) {
        D3DPRESENT_PARAMETERS pp = {};
        pp.BackBufferWidth = cw; pp.BackBufferHeight = ch; pp.BackBufferFormat = g_fmt; pp.BackBufferCount = 1;
        pp.SwapEffect = D3DSWAPEFFECT_DISCARD; pp.hDeviceWindow = g_hwnd; pp.Windowed = TRUE;
        pp.PresentationInterval = g_interval;
        if (FAILED(dev->CreateAdditionalSwapChain(&pp, &g_chain))) { g_chain = NULL; return real_present(dev, src, dst, wnd, dirty); }
        g_chain_w = cw; g_chain_h = ch;
    }
    if (!g_small && !g_black)
        if (FAILED(dev->CreateRenderTarget(32, 24, D3DFMT_X8R8G8B8, D3DMULTISAMPLE_NONE, 0, FALSE, &g_small, NULL))) g_small = NULL;
    IDirect3DSurface9 *bb = NULL, *out = NULL;
    HRESULT hr = dev->GetBackBuffer(0, 0, D3DBACKBUFFER_TYPE_MONO, &bb);
    if (SUCCEEDED(hr)) hr = g_chain->GetBackBuffer(0, D3DBACKBUFFER_TYPE_MONO, &out);
    if (SUCCEEDED(hr)) {
        RECT b = box(cw, ch);
        if (g_small) {  // costados: la misma imagen achicada a 32x24 y vuelta a agrandar (desenfoque)
            dev->StretchRect(bb, NULL, g_small, NULL, D3DTEXF_LINEAR);
            dev->StretchRect(g_small, NULL, out, NULL, D3DTEXF_LINEAR);
        } else {
            dev->ColorFill(out, NULL, D3DCOLOR_XRGB(0, 0, 0));
        }
        dev->StretchRect(bb, NULL, out, &b, D3DTEXF_LINEAR);
    }
    if (bb) bb->Release();
    if (out) out->Release();
    if (FAILED(hr)) return real_present(dev, src, dst, wnd, dirty);
    return g_chain->Present(NULL, NULL, NULL, NULL, 0);
}

// Tamano en que dibuja el juego. El primer dispositivo puede ser de prueba (1x1): se ignora lo chico.
static void take_size(const D3DPRESENT_PARAMETERS *pp) {
    if (pp && pp->BackBufferWidth >= 640 && pp->BackBufferHeight >= 480) { g_bw = pp->BackBufferWidth; g_bh = pp->BackBufferHeight; }
}

static void activate(const D3DPRESENT_PARAMETERS *pp);

static HRESULT STDMETHODCALLTYPE hook_reset(IDirect3DDevice9 *dev, D3DPRESENT_PARAMETERS *pp) {
    release_targets();  // recursos D3DPOOL_DEFAULT: hay que soltarlos antes de Reset
    if (pp) { g_interval = pp->PresentationInterval; g_fmt = pp->BackBufferFormat; take_size(pp); }
    HRESULT hr = real_reset(dev, pp);
    if (pp) {
        char line[120];
        sprintf_s(line, "Reset %ux%u ventana=%d hr=%08lx", pp->BackBufferWidth, pp->BackBufferHeight, pp->Windowed, (unsigned long)hr);
        log_line(line);
        if (SUCCEEDED(hr)) activate(pp);
    }
    return hr;
}

static void resize_window() {
    if (!g_want_w || !g_want_h) return;
    LONG style = GetWindowLongW(g_hwnd, GWL_STYLE);
    if (g_borderless) { style = WS_POPUP | WS_VISIBLE; SetWindowLongW(g_hwnd, GWL_STYLE, style); }
    RECT r = {0, 0, g_want_w, g_want_h};
    AdjustWindowRectEx(&r, style, FALSE, GetWindowLongW(g_hwnd, GWL_EXSTYLE));
    int w = r.right - r.left, h = r.bottom - r.top;
    int sw = GetSystemMetrics(SM_CXSCREEN), sh = GetSystemMetrics(SM_CYSCREEN);
    int x = (sw - w) / 2, y = (sh - h) / 2;
    if (!g_borderless && y < 0) y = 0;
    SetWindowPos(g_hwnd, NULL, x < 0 ? 0 : x, y < 0 ? 0 : y, w, h, SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW);
}

static void resize_window();

// Activa el escalado para el dispositivo de verdad (en ventana y del tamano del juego).
static void activate(const D3DPRESENT_PARAMETERS *pp) {
    if (g_active || !pp || !g_device_window) return;
    if (pp->BackBufferWidth < 640 || pp->BackBufferHeight < 480) return;   // dispositivo de prueba
    if (!pp->Windowed) { log_line("pantalla completa exclusiva: sin escalado"); return; }
    g_hwnd = g_device_window;
    take_size(pp);
    g_interval = pp->PresentationInterval; g_fmt = pp->BackBufferFormat;
    g_wndproc = (WNDPROC)SetWindowLongPtrW(g_hwnd, GWLP_WNDPROC, (LONG_PTR)wndproc);
    g_active = true;
    resize_window();
    char line[160];
    sprintf_s(line, "activa: juego %ux%u -> ventana %dx%d%s%s", g_bw, g_bh, g_want_w, g_want_h,
              g_borderless ? " sin bordes" : "", g_black ? " negro" : " desenfoque");
    log_line(line);
}

static HRESULT STDMETHODCALLTYPE hook_create_device(IDirect3D9 *d3d, UINT adapter, D3DDEVTYPE type, HWND focus, DWORD flags,
                                                     D3DPRESENT_PARAMETERS *pp, IDirect3DDevice9 **out) {
    HRESULT hr = real_create_device(d3d, adapter, type, focus, flags, pp, out);
    if (FAILED(hr) || !out || !*out || g_active) return hr;
    // Reset del dispositivo de verdad: puede ser una clase distinta de la de los dispositivos de prueba,
    // asi que se engancha la tabla de cada dispositivo (una vez por tabla).
    {
        void **vt = *(void ***)*out;
        if (vt[16] != (void *)hook_reset && pp->BackBufferWidth >= 640) {
            real_reset = (ResetFn)vt[16]; real_present = (PresentFn)vt[17];
            patch_pointer(&vt[16], (void *)hook_reset);
            patch_pointer(&vt[17], (void *)hook_present);
            log_line("tabla del dispositivo enganchada");
        }
    }
    char line[200];
    sprintf_s(line, "CreateDevice %ux%u ventana=%d hwnd=%p", pp->BackBufferWidth, pp->BackBufferHeight, pp->Windowed, pp->hDeviceWindow ? pp->hDeviceWindow : focus);
    log_line(line);
    g_device_window = pp->hDeviceWindow ? pp->hDeviceWindow : focus;
    activate(pp);
    return hr;
}

static IDirect3D9 *WINAPI hook_create9(UINT sdk) {
    IDirect3D9 *d3d = real_create9(sdk);
    if (d3d && !real_create_device) {
        void **vt = *(void ***)d3d;
        real_create_device = (CreateDeviceFn)vt[16];
        patch_pointer(&vt[16], (void *)hook_create_device);
    }
    return d3d;
}

static FARPROC WINAPI hook_getprocaddress(HMODULE mod, LPCSTR name) {
    FARPROC p = real_getprocaddress(mod, name);
    if (p && HIWORD((ULONG_PTR)name) && strcmp(name, "Direct3DCreate9") == 0) {
        real_create9 = (Create9Fn)p;
        return (FARPROC)hook_create9;
    }
    return p;
}

// Reemplaza una entrada de la tabla de importaciones del exe.
static bool hook_import(HMODULE exe, const char *dll, const char *name, void *hook, void **real) {
    BYTE *base = (BYTE *)exe;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS *)(base + ((IMAGE_DOS_HEADER *)base)->e_lfanew);
    IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    for (IMAGE_IMPORT_DESCRIPTOR *d = (IMAGE_IMPORT_DESCRIPTOR *)(base + dir.VirtualAddress); d->Name; d++) {
        if (_stricmp((char *)(base + d->Name), dll)) continue;
        IMAGE_THUNK_DATA *names = (IMAGE_THUNK_DATA *)(base + d->OriginalFirstThunk);
        IMAGE_THUNK_DATA *slots = (IMAGE_THUNK_DATA *)(base + d->FirstThunk);
        for (; names->u1.AddressOfData; names++, slots++) {
            if (IMAGE_SNAP_BY_ORDINAL(names->u1.Ordinal)) continue;
            IMAGE_IMPORT_BY_NAME *ibn = (IMAGE_IMPORT_BY_NAME *)(base + names->u1.AddressOfData);
            if (strcmp((char *)ibn->Name, name)) continue;
            *real = (void *)slots->u1.Function;
            patch_pointer((void **)&slots->u1.Function, hook);
            return true;
        }
    }
    return false;
}

static void configure() {
    char v[128] = "";
    if (!GetEnvironmentVariableA("LR_ESCALA", v, sizeof v)) return;
    sscanf_s(v, "%dx%d", &g_want_w, &g_want_h);
    g_borderless = strstr(v, "sinbordes") != NULL;
    g_black = strstr(v, "negro") != NULL;
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID) {
    if (reason != DLL_PROCESS_ATTACH) return TRUE;
    DisableThreadLibraryCalls(inst);
    configure();
    real_getprocaddress = GetProcAddress; real_getclientrect = GetClientRect;
    real_screentoclient = ScreenToClient; real_clipcursor = ClipCursor;
    HMODULE exe = GetModuleHandleW(NULL);
    bool ok = hook_import(exe, "KERNEL32.dll", "GetProcAddress", (void *)hook_getprocaddress, (void **)&real_getprocaddress);
    ok &= hook_import(exe, "USER32.dll", "GetClientRect", (void *)hook_getclientrect, (void **)&real_getclientrect);
    ok &= hook_import(exe, "USER32.dll", "ScreenToClient", (void *)hook_screentoclient, (void **)&real_screentoclient);
    ok &= hook_import(exe, "USER32.dll", "ClipCursor", (void *)hook_clipcursor, (void **)&real_clipcursor);
    log_line(ok ? "cargada: importaciones enganchadas" : "cargada: FALTA alguna importacion");
    return TRUE;
}
