#include "proxy.h"
#include "bridge.h"
#include "console.h"
#include "logging.h"
#include <windows.h>
#include <atomic>

static const char* BRIDGE_VERSION = "0.5";

static volatile LONG g_init_started = 0;
static std::atomic<HWND> g_gameWindow{nullptr};
static WNDPROC g_originalWndProc = nullptr;
// The window can receive messages as soon as SetWindowLongPtr succeeds,
// before the installing thread has published the original procedure.
static SRWLOCK g_installLock = SRWLOCK_INIT;
static const UINT WM_AP_ARM = WM_APP + 0x341;
static const UINT_PTR AP_TIMER_ID = 0xAB01;
static const UINT ENGINE_TICK_MS = 200, INPUT_TICK_MS = 30;

// Custom window message used by bridge.cpp (running on the pipe server
// thread) to ask the game thread to drain the Phase 2 queue. SendMessage
// from another thread blocks the caller until WndProc returns, so we get
// a synchronous "do this on the right thread and tell me the count" call.
// Without this, FLUSH used to call console_process_queue() directly from
// the pipe server thread, which invoked Stellaris's internal
// ExecuteCommand from the wrong thread and crashed the game on the very
// first command.
static const UINT WM_AP_FLUSH = WM_USER + 0x100;

// Tracks whether the subclassed window is Unicode, so we use the
// matching CallWindowProcW/A variant when forwarding unhandled messages.
// Mismatched A/W can corrupt WM_CHAR and similar text messages.
static bool g_windowIsUnicode = false;

static LRESULT CALLBACK AP_WndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    AcquireSRWLockShared(&g_installLock);
    WNDPROC original = g_originalWndProc;
    ReleaseSRWLockShared(&g_installLock);
    if (msg == WM_AP_ARM && hwnd == g_gameWindow && wp == AP_TIMER_ID) {
        // SetTimer must run on the window owner. Do not accept pipe writes
        // until the timer exists and any engine self-test has finished.
        static bool armed = false;
        if (armed) return 0;
        armed = true;
        if (!SetTimer(hwnd, AP_TIMER_ID, INPUT_TICK_MS, nullptr)) {
            console_stop();
            ap_log("Bridge: cannot arm window timer (%lu). Queue disabled.", GetLastError());
        } else if (console_activate(hwnd)) {
            if (!SetTimer(hwnd, AP_TIMER_ID, ENGINE_TICK_MS, nullptr))
                ap_log("Bridge: failed to switch to engine timer (%lu)", GetLastError());
        }
        return 0;
    }
    if (msg == WM_TIMER && wp == AP_TIMER_ID) {
        console_process_queue(hwnd, true);
        return 0;
    }
    if (msg == WM_AP_FLUSH) {
        return (LRESULT)console_process_queue(hwnd, false);
    }
    if (msg == WM_DESTROY) {
        console_stop();
        KillTimer(hwnd, AP_TIMER_ID);
        g_gameWindow = nullptr;
    }
    console_observe_input(msg, wp, lp);
    return g_windowIsUnicode
        ? CallWindowProcW(original, hwnd, msg, wp, lp)
        : CallWindowProcA(original, hwnd, msg, wp, lp);
}

bool is_game_window(HWND window) {
    return window && window == g_gameWindow;
}

int dispatch_flush_on_game_thread(DWORD timeout_ms) {
    // Phase 1 returns immediately. Only its timer may advance input.
    if (!console_is_direct() || !console_is_ready()) return -1;
    HWND hwnd = g_gameWindow.load();
    if (!hwnd) {
        ap_log("Bridge: dispatch_flush requested but no game window yet — "
               "commands stay queued");
        return -1;
    }
    // Bounded dispatch: a plain SendMessage blocks this (pipe) thread
    // forever if the game thread isn't pumping messages (loading screen,
    // autosave stall, shutdown). Timing out cannot cancel an engine call
    // already in progress. Only work still in the queue is drained later.
    DWORD_PTR result = 0;
    LRESULT ok = g_windowIsUnicode
        ? SendMessageTimeoutW(hwnd, WM_AP_FLUSH, 0, 0, SMTO_ABORTIFHUNG | SMTO_NORMAL, timeout_ms, &result)
        : SendMessageTimeoutA(hwnd, WM_AP_FLUSH, 0, 0, SMTO_ABORTIFHUNG | SMTO_NORMAL, timeout_ms, &result);
    if (!ok) {
        ap_log("Bridge: no FLUSH result within %lu ms. Execution unknown, do not replay.", timeout_ms);
        return -1;
    }
    return (int)result;
}

// ---------------------------------------------------------------------
// Game window discovery
// ---------------------------------------------------------------------

static BOOL CALLBACK find_game_window(HWND hwnd, LPARAM lParam) {
    auto* result = reinterpret_cast<HWND*>(lParam);
    DWORD pid; GetWindowThreadProcessId(hwnd, &pid);
    if (pid != GetCurrentProcessId() || !IsWindowVisible(hwnd)) return TRUE;
    if (GetWindow(hwnd, GW_OWNER) != nullptr) return TRUE; // owned popups/tooltips
    char cls[256]; GetClassNameA(hwnd, cls, sizeof(cls));
    if (strcmp(cls, "ConsoleWindowClass") == 0) return TRUE;
    char title[256]; GetWindowTextA(hwnd, title, sizeof(title));
    if (strstr(title, "Stellaris")) { *result = hwnd; return FALSE; }
    return TRUE;
}

static HWND wait_for_game_window() {
    // A helper or splash window can belong to a different thread. Never
    // run the engine self-test or send input on an arbitrary window.
    const int TOTAL_WAIT_MS = 120000, STEP_MS = 500;
    for (int waited = 0; waited < TOTAL_WAIT_MS; waited += STEP_MS) {
        HWND result = nullptr;
        EnumWindows(find_game_window, reinterpret_cast<LPARAM>(&result));
        if (result) return result;
        Sleep(STEP_MS);
    }
    return nullptr;
}

// ---------------------------------------------------------------------
// Deferred initialisation (runs on its own thread, outside the loader lock)
// ---------------------------------------------------------------------

static DWORD deferred_init_body() {
    Sleep(3000);
    ap_log("Deferred init: starting...");
    if (!console_init(locate_engine(GetModuleHandleW(nullptr)))) {
        ap_log("Deferred init: console_init failed");
        bridge_start(); // Keep status available for diagnostics.
        return 1;
    }
    bridge_start();
    ap_log("Deferred init: waiting for game window...");
    HWND hwnd = wait_for_game_window();
    if (!hwnd) { console_stop(); ap_log("Deferred init: game window not found after 120s"); return 1; }

    return attach_game_window(hwnd) ? 0 : 2;
}

bool attach_game_window(HWND hwnd) {
    char cls[256] = {}; GetClassNameA(hwnd, cls, sizeof(cls));
    char title[256] = {}; GetWindowTextA(hwnd, title, sizeof(title));
    BOOL isUnicode = IsWindowUnicode(hwnd);
    g_windowIsUnicode = (isUnicode != FALSE);
    ap_log("Deferred init: found game window %p '%s' class '%s' (%s)",
           (void*)hwnd, title, cls, isUnicode ? "Unicode" : "ANSI");

    // Subclass the WndProc. Use SetLastError(0) before so we can
    // distinguish "previous WndProc was 0" (impossible for a normal
    // window — would mean failure) from "previous WndProc was non-zero"
    // (success). Use the variant matching the window's character set.
    AcquireSRWLockExclusive(&g_installLock);
    SetLastError(0);
    LONG_PTR prev = isUnicode
        ? SetWindowLongPtrW(hwnd, GWLP_WNDPROC, (LONG_PTR)AP_WndProc)
        : SetWindowLongPtrA(hwnd, GWLP_WNDPROC, (LONG_PTR)AP_WndProc);
    DWORD err = GetLastError();
    g_originalWndProc = (WNDPROC)prev;
    if (prev) g_gameWindow = hwnd;
    ReleaseSRWLockExclusive(&g_installLock);

    if (!prev) {
        console_stop();
        ap_log("Deferred init: FAILED to subclass WndProc, error=%lu. Queue disabled.", err);
        return false;
    }
    if (!PostMessageW(hwnd, WM_AP_ARM, AP_TIMER_ID, 0)) {
        console_stop();
        ap_log("Deferred init: cannot post timer setup (%lu). Queue disabled.", GetLastError());
        return false;
    }
    return true;
}

// SEH wrapper (no C++ objects here): an unexpected fault during init must
// show up in the log, not as an unexplained game crash a few seconds in.
static DWORD WINAPI deferred_init_thread(LPVOID) {
    __try {
        return deferred_init_body();
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        ap_log("Deferred init: CRASHED with exception 0x%08lX — bridge disabled", GetExceptionCode());
        return 3;
    }
}

void trigger_deferred_init() {
    if (InterlockedCompareExchange(&g_init_started, 1, 0) == 0) {
        ap_log("Triggering deferred init (first proxy call)...");
        HANDLE h = CreateThread(nullptr, 0, deferred_init_thread, nullptr, 0, nullptr);
        if (h) CloseHandle(h);
        else ap_log("ERROR: CreateThread for deferred init failed (%lu)", GetLastError());
    }
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID reserved) {
    switch (reason) {
    case DLL_PROCESS_ATTACH:
        DisableThreadLibraryCalls(hModule);
        ap_log_init(hModule);
        ap_log("=== Stellaris Archipelago Bridge DLL v%s ===", BRIDGE_VERSION);
        ap_log("DllMain complete (real version.dll loads lazily; init triggers on first proxy call)");
        // NOTE: nothing else happens here on purpose. LoadLibrary and
        // CreateThread are both unsafe under the loader lock. The real
        // version.dll is loaded on the first proxied call (proxy.cpp), and
        // that same call starts the deferred init thread. Every proxied
        // export does both, so we don't depend on Stellaris calling any
        // one specific function first.
        break;
    case DLL_PROCESS_DETACH:
        // reserved != nullptr means the process is terminating: every
        // other thread has already been killed at an arbitrary point and
        // may hold locks (the pipe thread logs constantly, so g_logMutex
        // is a real risk). Touching mutexes, handles, or windows here can
        // deadlock or crash the exiting process — do nothing; the OS
        // reclaims everything.
        if (reserved != nullptr)
            break;
        // FreeLibrary path (never happens for a load-time version.dll
        // proxy, but be correct anyway): best-effort teardown.
        ap_log("Shutting down...");
        console_stop();
        bridge_stop();
        if (g_gameWindow) {
            KillTimer(g_gameWindow, AP_TIMER_ID);
            if (g_originalWndProc) {
                if (g_windowIsUnicode)
                    SetWindowLongPtrW(g_gameWindow, GWLP_WNDPROC, (LONG_PTR)g_originalWndProc);
                else
                    SetWindowLongPtrA(g_gameWindow, GWLP_WNDPROC, (LONG_PTR)g_originalWndProc);
            }
        }
        proxy_shutdown();
        ap_log_shutdown();
        break;
    }
    return TRUE;
}
