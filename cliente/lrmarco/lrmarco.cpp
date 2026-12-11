// lrmarco.dll: el "marco de adentro" de la ventana sin bordes (como R2Beat 2013).
//  - Una franja finita arriba, dentro del area de juego: al pasar el mouse aparece "Love Ritmo" arriba a la
//    izquierda, y arrastrandola se mueve la ventana (WM_NCHITTEST -> HTCAPTION).
//  - Solo actua si la ventana no tiene barra de titulo propia (sin bordes); en ventana normal no hace nada.
//  - La carga el lanzador (cliente/lanzar_firmado.py --sin-bordes) al arrancar el proceso.
// Compilar (x86): cl /nologo /O2 /LD /EHsc /utf-8 lrmarco.cpp user32.lib gdi32.lib
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

static HWND g_game, g_label;
static WNDPROC g_proc;
static bool g_tracking;
static const wchar_t *TITLE = L"Love Ritmo";

static bool borderless() { return g_game && !(GetWindowLongW(g_game, GWL_STYLE) & WS_CAPTION); }

static int strip_height() {
    RECT r; GetClientRect(g_game, &r);
    int h = (r.bottom - r.top) / 75;  // ~14 px a 1080, ~10 a 768
    return h < 10 ? 10 : h;
}

static LRESULT CALLBACK label_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == WM_PAINT) {
        PAINTSTRUCT ps; HDC dc = BeginPaint(h, &ps);
        RECT r; GetClientRect(h, &r);
        HBRUSH key = CreateSolidBrush(RGB(255, 0, 255)); FillRect(dc, &r, key); DeleteObject(key);
        HFONT font = CreateFontW(-13, 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, NONANTIALIASED_QUALITY, 0, L"Segoe UI");
        HGDIOBJ old = SelectObject(dc, font);
        SetBkMode(dc, TRANSPARENT);
        SetTextColor(dc, RGB(20, 20, 20)); TextOutW(dc, 6, 2, TITLE, lstrlenW(TITLE));   // sombra
        SetTextColor(dc, RGB(255, 255, 255)); TextOutW(dc, 5, 1, TITLE, lstrlenW(TITLE));
        SelectObject(dc, old); DeleteObject(font);
        EndPaint(h, &ps);
        return 0;
    }
    if (msg == WM_NCHITTEST) return HTTRANSPARENT;
    return DefWindowProcW(h, msg, wp, lp);
}

static void place_label(bool show) {
    if (!g_label) return;
    if (!show || !borderless() || IsIconic(g_game)) { ShowWindow(g_label, SW_HIDE); return; }
    POINT p = {0, 0}; ClientToScreen(g_game, &p);
    SetWindowPos(g_label, NULL, p.x, p.y, 110, 20, SWP_NOACTIVATE | SWP_NOZORDER | SWP_SHOWWINDOW);
}

static LRESULT CALLBACK game_proc(HWND h, UINT msg, WPARAM wp, LPARAM lp) {
    switch (msg) {
    case WM_NCHITTEST:
        if (borderless()) {
            POINT p = {(short)LOWORD(lp), (short)HIWORD(lp)}; ScreenToClient(h, &p);
            if (p.y >= 0 && p.y < strip_height()) return HTCAPTION;
        }
        break;
    case WM_NCMOUSEMOVE:
        if (wp == HTCAPTION && borderless()) {
            place_label(true);
            if (!g_tracking) {
                TRACKMOUSEEVENT t = {sizeof t, TME_LEAVE | TME_NONCLIENT, h, 0};
                g_tracking = TrackMouseEvent(&t) != 0;
            }
        }
        break;
    case WM_NCMOUSELEAVE:
        g_tracking = false;
        place_label(false);
        break;
    case WM_NCLBUTTONDBLCLK:
        if (wp == HTCAPTION && borderless()) return 0;   // sin maximizar con doble clic
        break;
    case WM_MOVE:
        if (g_label && IsWindowVisible(g_label)) place_label(true);
        break;
    }
    return CallWindowProcW(g_proc, h, msg, wp, lp);
}

static BOOL CALLBACK find_window(HWND h, LPARAM) {
    DWORD pid; GetWindowThreadProcessId(h, &pid);
    wchar_t cls[64];
    if (pid == GetCurrentProcessId() && GetClassNameW(h, cls, 64) && !lstrcmpW(cls, L"Direct3DWindowClass")) {
        g_game = h; return FALSE;
    }
    return TRUE;
}

static DWORD WINAPI waiter(LPVOID) {
    for (int i = 0; i < 1200 && !g_game; i++) { EnumWindows(find_window, 0); if (!g_game) Sleep(100); }
    if (!g_game) return 0;
    // La etiqueta y el subclaseo se hacen en el hilo de la ventana del juego (mensajes del mismo hilo).
    WNDCLASSW wc = {}; wc.lpfnWndProc = label_proc; wc.hInstance = GetModuleHandleW(NULL); wc.lpszClassName = L"LoveRitmoMarco";
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    RegisterClassW(&wc);
    DWORD tid = GetWindowThreadProcessId(g_game, NULL);
    // Se pide al hilo del juego que se subclasee solo (SetWindowLongPtr desde otro hilo funciona, pero la
    // ventana de la etiqueta tiene que ser del mismo hilo para que sea "propiedad" de la del juego).
    struct Ctx { static LRESULT CALLBACK hook(int code, WPARAM wp, LPARAM lp) {
        if (code == HC_ACTION && !g_proc && g_game) {
            g_label = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT,
                                      L"LoveRitmoMarco", L"", WS_POPUP, 0, 0, 110, 20, g_game, NULL, GetModuleHandleW(NULL), NULL);
            if (g_label) SetLayeredWindowAttributes(g_label, RGB(255, 0, 255), 0, LWA_COLORKEY);
            g_proc = (WNDPROC)SetWindowLongPtrW(g_game, GWLP_WNDPROC, (LONG_PTR)game_proc);
        }
        return CallNextHookEx(NULL, code, wp, lp);
    } };
    HHOOK hk = SetWindowsHookExW(WH_GETMESSAGE, Ctx::hook, NULL, tid);
    PostMessageW(g_game, WM_NULL, 0, 0);
    for (int i = 0; i < 100 && !g_proc; i++) Sleep(50);
    if (hk) UnhookWindowsHookEx(hk);
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        CloseHandle(CreateThread(NULL, 0, waiter, NULL, 0, NULL));
    }
    return TRUE;
}
