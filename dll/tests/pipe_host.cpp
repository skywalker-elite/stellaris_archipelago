// pipe_host.exe — loads a built version.dll the way stellaris.exe does and
// calls one proxied export, which triggers the DLL's deferred init and
// starts its named-pipe server. scripts/check_dll_pipe.py then drives the
// server with the real Python pipe client. No game needed.
//
//   pipe_host.exe <path\to\version.dll> <seconds-to-stay-alive>
#include <windows.h>
#include <cstdio>
#include <cstdlib>

int main(int argc, char** argv) {
    if (argc < 3) { printf("usage: pipe_host <version.dll> <seconds>\n"); return 2; }
    HMODULE dll = LoadLibraryA(argv[1]);
    if (!dll) { printf("LoadLibrary failed: %lu\n", GetLastError()); return 1; }
    auto fn = (DWORD (__stdcall*)(LPCSTR, LPDWORD))GetProcAddress(dll, "GetFileVersionInfoSizeA");
    if (!fn) { printf("export missing\n"); return 1; }
    DWORD handle = 0;
    DWORD size = fn("C:\\Windows\\System32\\kernel32.dll", &handle);
    printf("GetFileVersionInfoSizeA via proxy -> %lu (nonzero means the real DLL was loaded)\n", size);
    fflush(stdout);
    // Exercise actual deferred window discovery and timer setup. Keep
    // the window disabled and minimized so it can never receive input.
    HWND window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        L"STATIC", L"Stellaris pipe test", WS_POPUP | WS_DISABLED | WS_MINIMIZE | WS_VISIBLE,
        0, 0, 1, 1, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window || !IsIconic(window) || IsWindowEnabled(window)) return 1;
    const auto deadline = GetTickCount64() + (DWORD)atoi(argv[2]) * 1000;
    while (GetTickCount64() < deadline) {
        MsgWaitForMultipleObjects(0, nullptr, FALSE, 100, QS_ALLINPUT);
        MSG msg;
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
    }
    DestroyWindow(window);
    printf("host exiting\n");
    return size ? 0 : 1;
}
