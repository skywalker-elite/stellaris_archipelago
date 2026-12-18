#include "bridge.h"
#include "console.h"
#include "logging.h"
#include <windows.h>
#include <atomic>
#include <string>
#include <sstream>

static const char* PIPE_NAME = "\\\\.\\pipe\\stellaris_archipelago";
static const DWORD PIPE_BUFFER_SIZE = 4096;
static const DWORD FLUSH_DISPATCH_TIMEOUT_MS = 5000;
// A raw Win32 handle, deliberately not std::thread: a static std::thread
// that is still joinable when the CRT runs static destructors at process
// exit calls std::terminate — i.e. the game would abort on every normal
// exit while the pipe thread sits in ConnectNamedPipe. A HANDLE has no
// destructor; the OS reclaims it.
static HANDLE g_serverThread = nullptr;
static std::atomic<bool> g_running{false};
static HANDLE g_pipe = INVALID_HANDLE_VALUE;

static void send_response(HANDLE pipe, const std::string& response) {
    std::string msg = response + "\n";
    DWORD written;
    WriteFile(pipe, msg.c_str(), (DWORD)msg.size(), &written, nullptr);
}

static void handle_message(HANDLE pipe, const std::string& message) {
    if (message.empty()) return;
    if (message.rfind("EFFECT ", 0) == 0 || message.rfind("EVENT ", 0) == 0 ||
        message.rfind("RAW ", 0) == 0 || message.rfind("BATCH ", 0) == 0) {
        std::vector<std::string> commands;
        const bool batch = message.rfind("BATCH ", 0) == 0;
        if (batch) {
            std::istringstream stream(message.substr(6));
            std::string cmd;
            while (std::getline(stream, cmd, '|')) {
                if (!cmd.empty()) commands.push_back(cmd);
            }
        } else if (message.rfind("EFFECT ", 0) == 0) {
            commands.push_back("effect " + message.substr(7));
        } else if (message.rfind("EVENT ", 0) == 0) {
            commands.push_back("event " + message.substr(6));
        } else {
            commands.push_back(message.substr(4));
        }
        if (!console_queue_commands(commands)) {
            send_response(pipe, "ERROR console not ready");
        } else {
            send_response(pipe, batch ? "OK BATCH " + std::to_string(commands.size()) : "OK");
        }
    } else if (message == "FLUSH") {
        // Marshal direct engine calls to the game thread. Phase 1 is
        // asynchronous: only the window timer may advance its input.
        int flushed = dispatch_flush_on_game_thread(FLUSH_DISPATCH_TIMEOUT_MS);
        send_response(pipe, "OK FLUSHED " + std::to_string(flushed));
    } else if (message == "PING") {
        send_response(pipe, console_is_ready() ? "PONG READY" : "PONG NOT_READY");
    } else if (message == "PROFILE") {
        send_response(pipe, "PROFILE " + console_user_dir().u8string());
    } else if (message == "STATUS") {
        // e.g. "STATUS mode=phase2 ready=1 queued=0 executed=12 failed=0"
        send_response(pipe, "STATUS " + console_status());
    } else {
        ap_log("Bridge: unknown message: %s", message.c_str());
        send_response(pipe, "ERROR unknown command");
    }
}

static void server_loop() {
    ap_log("Bridge: starting pipe server on %s", PIPE_NAME);
    while (g_running) {
        g_pipe = CreateNamedPipeA(PIPE_NAME, PIPE_ACCESS_DUPLEX,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
            1, PIPE_BUFFER_SIZE, PIPE_BUFFER_SIZE, 1000, nullptr);
        if (g_pipe == INVALID_HANDLE_VALUE) { ap_log("Bridge: CreateNamedPipe failed (%d)", GetLastError()); Sleep(1000); continue; }
        ap_log("Bridge: waiting for client connection...");
        BOOL connected = ConnectNamedPipe(g_pipe, nullptr);
        if (!connected && GetLastError() != ERROR_PIPE_CONNECTED) {
            if (!g_running) break;
            ap_log("Bridge: ConnectNamedPipe failed (%d)", GetLastError());
            CloseHandle(g_pipe); g_pipe = INVALID_HANDLE_VALUE; continue;
        }
        ap_log("Bridge: client connected!");
        char buffer[PIPE_BUFFER_SIZE]; std::string partial;
        while (g_running) {
            DWORD bytesRead;
            BOOL success = ReadFile(g_pipe, buffer, sizeof(buffer)-1, &bytesRead, nullptr);
            if (!success) {
                DWORD err = GetLastError();
                if (err == ERROR_BROKEN_PIPE || err == ERROR_PIPE_NOT_CONNECTED) ap_log("Bridge: client disconnected");
                else if (err == ERROR_OPERATION_ABORTED) ap_log("Bridge: read cancelled (shutdown)");
                else if (g_running) ap_log("Bridge: read error %d", err);
                break;
            }
            if (bytesRead == 0) {
                // Zero-byte read with success: client wrote nothing —
                // GetLastError() is stale here, don't report it.
                ap_log("Bridge: client disconnected");
                break;
            }
            // Length-bounded append: a stray NUL byte from the client
            // must not truncate the rest of the read.
            partial.append(buffer, bytesRead);
            size_t pos;
            while ((pos = partial.find('\n')) != std::string::npos) {
                std::string line = partial.substr(0, pos);
                partial = partial.substr(pos + 1);
                if (!line.empty() && line.back() == '\r') line.pop_back();
                if (!line.empty()) handle_message(g_pipe, line);
            }
        }
        DisconnectNamedPipe(g_pipe); CloseHandle(g_pipe); g_pipe = INVALID_HANDLE_VALUE;
        // Same dispatch rules on disconnect. Do not drain during shutdown.
        if (!g_running) break;
        int flushed = dispatch_flush_on_game_thread(FLUSH_DISPATCH_TIMEOUT_MS);
        if (flushed > 0) ap_log("Bridge: flushed %d command(s) after client session", flushed);
        if (g_running) { ap_log("Bridge: ready for next client"); }
    }
    ap_log("Bridge: server thread exiting");
}

static DWORD WINAPI server_thread_proc(LPVOID) { server_loop(); return 0; }

bool bridge_start() {
    if (g_running) return true;
    g_running = true;
    g_serverThread = CreateThread(nullptr, 0, server_thread_proc, nullptr, 0, nullptr);
    if (!g_serverThread) {
        g_running = false;
        ap_log("Bridge: CreateThread failed (%lu)", GetLastError());
        return false;
    }
    return true;
}
void bridge_stop() {
    g_running = false;
    // Wake a thread blocked in ConnectNamedPipe (waiting for a client).
    HANDLE dummy = CreateFileA(PIPE_NAME, GENERIC_READ|GENERIC_WRITE, 0, nullptr, OPEN_EXISTING, 0, nullptr);
    if (dummy != INVALID_HANDLE_VALUE) CloseHandle(dummy);
    if (g_serverThread) {
        // Wake a thread blocked in ReadFile (client connected but idle) —
        // the dummy-connect above can't reach it (single-instance pipe
        // reports ERROR_PIPE_BUSY while a client is attached).
        CancelSynchronousIo(g_serverThread);
        // Bounded wait: waiting without a timeout can deadlock if the
        // thread cannot exit (e.g. loader lock held by our caller).
        if (WaitForSingleObject(g_serverThread, 3000) != WAIT_OBJECT_0)
            ap_log("Bridge: server thread did not exit in 3s — abandoning it");
        CloseHandle(g_serverThread);
        g_serverThread = nullptr;
    }
    if (g_pipe != INVALID_HANDLE_VALUE) { CloseHandle(g_pipe); g_pipe = INVALID_HANDLE_VALUE; }
    ap_log("Bridge: stopped");
}
