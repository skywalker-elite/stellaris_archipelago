// console.cpp — Phase 2: Direct engine call with Phase 1 (SendInput) fallback
//
// Phase 2 finds three internal Stellaris functions via AOB pattern scanning:
//   1. StringConstruct — builds the engine's internal string object from a C string
//   2. ExecuteCommand  — parses and executes a console command string
//   3. StringDestruct  — frees the internal string object
//
// The call sequence mirrors what the game's own TweakerGUI debug panel does:
//   StringConstruct(buf, "effect ap_grant_something = yes");
//   ExecuteCommand(buf);
//   StringDestruct(buf);
//
// Phase 2 is only enabled when every pattern matches exactly once inside an
// executable section AND the two string functions pass a round-trip
// self-test on a short (inline) and a long (heap) string. Anything less and
// the DLL falls back to Phase 1 rather than risk calling the wrong function.

#include "console.h"
#include "bridge.h"
#include "logging.h"
#include "scanner.h"
#include <windows.h>
#include "phase1.h"
#include "user_dir.h"
#include <mutex>
#include <atomic>
#include <filesystem>

namespace fs = std::filesystem;

// =========================================================================
// Phase 2: Direct engine call types and state
// =========================================================================

// The engine's internal string object. Offsets 0x10..0x30 are an MSVC
// std::string (inline buffer or heap pointer at 0x10, size at 0x20,
// capacity at 0x28 — 0xF while the inline buffer is in use), preceded by
// a 16-byte header. Total 0x30 bytes; we allocate 0x38 for safety.
struct alignas(uint64_t) EngineString {
    uint8_t data[0x38];
};
static const size_t ES_DATA = 0x10, ES_SIZE = 0x20, ES_CAPACITY = 0x28;
static const uint64_t ES_SSO_CAPACITY = 0xF;

// Function signatures (x64 __fastcall, RCX = first param, RDX = second param):
//   StringConstruct: RCX = EngineString*, RDX = const char*
//   ExecuteCommand:  RCX = EngineString*
//   StringDestruct:  RCX = EngineString*
static EngineFunctions g_engine;  // immutable after initialization
enum class Mode { Off, Pending, Testing, Input, Direct };
static std::atomic<Mode> g_mode{Mode::Off};

// Counters for STATUS.
static std::atomic<long> g_executed{0};
static std::atomic<long> g_failed{0};

// AOB Patterns — derived from Stellaris binary analysis via Ghidra.
// Wildcards (??) cover bytes that may change between game versions:
// RIP-relative offsets, stack frame sizes, and local variable offsets.

// FUN_1415d2860 — ExecuteCommand (debug panel command executor)
// Loads the console singleton internally, logs the command, then dispatches it.
static const char* PAT_EXECUTE_COMMAND =
    "48 89 5C 24 08 "   // MOV [RSP+8], RBX
    "48 89 7C 24 18 "   // MOV [RSP+0x18], RDI
    "55 "               // PUSH RBP
    "48 8D 6C 24 ?? "   // LEA RBP, [RSP-??]
    "48 81 EC ?? ?? ?? ?? " // SUB RSP, ??
    "48 8B F9 "         // MOV RDI, RCX
    "33 C0 "            // XOR EAX, EAX
    "89 45 ?? "         // MOV [RBP+??], EAX
    "48 8B 1D ?? ?? ?? ??"; // MOV RBX, [console_singleton]

// FUN_141b07c30 — StringConstruct (builds engine string from C string)
// Initializes the string struct and calls into the string assign function.
static const char* PAT_STRING_CONSTRUCT =
    "40 53 "            // PUSH RBX
    "48 83 EC 20 "      // SUB RSP, 0x20
    "33 C0 "            // XOR EAX, EAX
    "48 C7 41 28 0F 00 00 00 " // MOV [RCX+0x28], 0xF  (SSO capacity)
    "48 89 41 10 "      // MOV [RCX+0x10], RAX
    "48 8B D9 "         // MOV RBX, RCX
    "88 41 10 "         // MOV [RCX+0x10], AL
    "49 C7 C0 FF FF FF FF"; // MOV R8, -1  (strlen sentinel)

// FUN_14014c6e0 — StringDestruct (frees engine string)
// Checks if heap-allocated (capacity >= 0x10), frees if needed, resets to SSO state.
static const char* PAT_STRING_DESTRUCT =
    "40 53 "            // PUSH RBX
    "48 83 EC 20 "      // SUB RSP, 0x20
    "48 83 79 28 10 "   // CMP [RCX+0x28], 0x10  (capacity vs SSO threshold)
    "48 8B D9 "         // MOV RBX, RCX
    "72 ?? "            // JC short (skip free if SSO)
    "83 39 01 "         // CMP [RCX], 1  (ref count check)
    "74 ??";            // JZ short (skip free if shared)

// =========================================================================
// Phase 1: nonblocking keyboard fallback
// =========================================================================

static fs::path g_userDir; // immutable once console_init returns, before bridge_start
static phase1::Delivery g_delivery;
static constexpr WORD SC_GRAVE = 0x29, SC_ENTER = 0x1C, SC_BACKSPACE = 0x0E;
static constexpr ULONG_PTR INPUT_TAG = 0x41504252;
static constexpr char CMD_FILENAME[] = "ap_bridge_commands.txt";

static bool write_command_file(const std::vector<std::string>& commands) {
    const fs::path path = g_userDir / CMD_FILENAME;
    if (!phase1::write_commands(path, commands)) {
        ap_log("Console: could not write %s", path.u8string().c_str());
        return false;
    }
    return true;
}

static bool focused(HWND window) {
    if (!IsWindowVisible(window) || IsIconic(window) || !IsWindowEnabled(window)) return false;
    for (int key : {VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN}) {
        if (GetAsyncKeyState(key) & 0x8000) return false;
    }
    return GetFocus() == window && GetForegroundWindow() == window;
}

static bool send_step(HWND window, phase1::Step step) {
    std::vector<INPUT> events;
    auto key = [&](WORD code, DWORD flags) {
        INPUT event{};
        event.type = INPUT_KEYBOARD;
        event.ki.wScan = code;
        event.ki.dwExtraInfo = INPUT_TAG;
        event.ki.dwFlags = flags;
        events.push_back(event);
        event.ki.dwFlags |= KEYEVENTF_KEYUP;
        events.push_back(event);
    };
    if (step == phase1::Step::Type) {
        for (char ch : std::string("run ") + CMD_FILENAME) key(ch, KEYEVENTF_UNICODE);
    } else {
        key(step == phase1::Step::Enter ? SC_ENTER :
            step == phase1::Step::Clear ? SC_BACKSPACE : SC_GRAVE, KEYEVENTF_SCANCODE);
    }
    if (!focused(window)) return false;
    const UINT sent = SendInput(static_cast<UINT>(events.size()), events.data(), sizeof(INPUT));
    if (sent != events.size()) {
        ap_log("Console: SendInput inserted %u/%zu events, error=%lu", sent, events.size(), GetLastError());
        return false;
    }
    return true;
}

void console_observe_input(UINT msg, WPARAM wp, LPARAM lp) {
    if (g_mode != Mode::Input) return;
    if (msg == WM_KILLFOCUS || (msg == WM_ACTIVATEAPP && !wp) ||
        (msg == WM_SIZE && wp == SIZE_MINIMIZED)) {
        g_delivery.interrupt();
    }
    if (msg == WM_KEYDOWN || msg == WM_SYSKEYDOWN) {
        if (GetMessageExtraInfo() != INPUT_TAG) g_delivery.interrupt();
        if (((lp >> 16) & 0xff) == SC_GRAVE && !(lp & (1L << 30))) g_delivery.toggle();
    }
}

// =========================================================================
// Phase 2: locating and verifying the engine functions
// =========================================================================

static uintptr_t locate(HMODULE exe, const char* name, const char* pattern) {
    std::string where;
    ScanResult r = scan_module_unique(exe, pattern, &where);
    if (r.matches == 0) {
        ap_log("Console: %s pattern NOT FOUND", name);
        return 0;
    }
    if (r.matches > 1) {
        // Guessing here is how a game update turns into a crash on the
        // first delivered item. Refuse and fall back.
        ap_log("Console: %s pattern is AMBIGUOUS (%zu+ matches) — refusing to guess", name, r.matches);
        return 0;
    }
    ap_log("Console: %s @ %p (section %s)", name, (void*)r.address, where.c_str());
    return r.address;
}

// SEH-only helpers (no C++ objects with destructors: C2712).

// Round-trip a C string through StringConstruct/StringDestruct and check
// the object looks like the layout we assume. Returns false on mismatch
// or if either function throws.
static bool selftest_string_fns_seh(const char* text, size_t len) {
    EngineString buf = {};
    __try {
        // A mismatched constructor may leave an invalid pointer in the
        // object. Never hand it to the destructor, even if that leaks a probe.
        if (g_engine.construct(&buf, text) != &buf) return false;
        uint64_t size, capacity;
        memcpy(&size, buf.data + ES_SIZE, sizeof(size));
        memcpy(&capacity, buf.data + ES_CAPACITY, sizeof(capacity));
        if (size != len || capacity < len) return false;
        const char* data = reinterpret_cast<const char*>(buf.data + ES_DATA);
        if (len <= ES_SSO_CAPACITY) {
            if (capacity != ES_SSO_CAPACITY) return false;
        } else {
            memcpy(&data, buf.data + ES_DATA, sizeof(data));
            // A long string must have storage distinct from the input and
            // outside the inline buffer. Either alias would be unsafe to free.
            if (!data || data == text ||
                reinterpret_cast<uintptr_t>(data) - reinterpret_cast<uintptr_t>(&buf) < sizeof(buf))
                return false;
        }
        if (memcmp(data, text, len) != 0 || data[len] != 0) return false;
        g_engine.destruct(&buf);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        return false;
    }
}

static bool execute_one_seh(const char* cmd, DWORD* code) {
    EngineString buf = {};
    __try {
        g_engine.construct(&buf, cmd);
        g_engine.execute(&buf);
        g_engine.destruct(&buf);
        return true;
    } __except (EXCEPTION_EXECUTE_HANDLER) {
        *code = GetExceptionCode();
        // Do not call StringDestruct on a possibly-uninitialized buf.
        // Small leak per crashed command, but safer than a secondary
        // fault inside the destructor.
        return false;
    }
}

static bool phase2_selftest() {
    // Short string: inline (SSO) path. Long string: heap path, which is
    // the one every real console command takes.
    static const char* SHORT_TEXT = "ap";
    static const char* LONG_TEXT = "archipelago bridge self-test string, longer than sso";
    if (!selftest_string_fns_seh(SHORT_TEXT, strlen(SHORT_TEXT))) {
        ap_log("Console: string self-test FAILED on the inline (short) path");
        return false;
    }
    if (!selftest_string_fns_seh(LONG_TEXT, strlen(LONG_TEXT))) {
        ap_log("Console: string self-test FAILED on the heap (long) path");
        return false;
    }
    ap_log("Console: string construct/destruct self-test passed");
    return true;
}

static int phase2_execute_batch(const std::vector<std::string>& commands) {
    int succeeded = 0;
    int crashed = 0;
    for (const auto& cmd : commands) {
        // ExecuteCommand can pump WM_DESTROY while this batch is active.
        if (!console_is_direct()) break;
        DWORD code = 0;
        // SEH around the engine call. ExecuteCommand can crash if the
        // command requires game state that doesn't exist (e.g.
        // set_country_flag at the main menu has no country scope and
        // dereferences null). SEH here means we get a log line naming
        // the offending command instead of a silent process death.
        // CAVEAT: catching engine exceptions can leave game state
        // inconsistent; the next command might fail too, and a delayed
        // crash later is possible. This is strictly better than dying
        // immediately with no diagnostic, but it is not a substitute
        // for not sending bad commands in the first place — which is
        // why the bridge only delivers once the mod has reported in.
        if (execute_one_seh(cmd.c_str(), &code)) {
            succeeded++;
        } else {
            ap_log("Console: Phase 2 EXCEPTION 0x%08lX during command: %s", code, cmd.c_str());
            ap_log("  (likely cause: command requires save game state that "
                   "is not currently loaded, e.g. effect commands at the "
                   "main menu with no country scope)");
            crashed++;
        }
    }
    g_executed += succeeded;
    g_failed += static_cast<long>(commands.size()) - succeeded;
    ap_log("Console: Phase 2 — executed %d/%zu command(s) directly%s",
           succeeded, commands.size(),
           crashed ? " (some commands triggered exceptions, see above)" : "");
    // As upstream, FLUSH reports commands consumed, including faults.
    // Never requeue a fault or count commands skipped during shutdown.
    return succeeded + crashed;
}

// =========================================================================
// Shared command queue. The pipe thread only appends. One window thread owns
// all drains, including every step of a Phase 1 batch.
// =========================================================================

static std::vector<std::string> g_commandQueue;
static std::mutex g_queueMutex;
static std::atomic<long> g_submitted{0};
static std::atomic<size_t> g_inFlight{0};

// =========================================================================
// Public interface
// =========================================================================

EngineFunctions locate_engine() {
    HMODULE exe = GetModuleHandleW(nullptr);
    if (!exe) return {};
    EngineFunctions engine;
    engine.execute = reinterpret_cast<decltype(engine.execute)>(
        locate(exe, "ExecuteCommand", PAT_EXECUTE_COMMAND));
    engine.construct = reinterpret_cast<decltype(engine.construct)>(
        locate(exe, "StringConstruct", PAT_STRING_CONSTRUCT));
    engine.destruct = reinterpret_cast<decltype(engine.destruct)>(
        locate(exe, "StringDestruct", PAT_STRING_DESTRUCT));
    if (engine.complete()) return engine;
    ap_log("Console: Phase 2 pattern scan failed. Falling back to Phase 1 (SendInput)");
    return {};
}

bool console_init(EngineFunctions engine) {
    std::string error;
    if (!resolve_user_dir(g_userDir, error)) {
        ap_log("Console: user directory unavailable: %s", error.c_str());
        return false;
    }
    ap_log("Console: game user directory: %s", g_userDir.u8string().c_str());
    g_engine = engine;
    // Scanning is read-only. Even the string self-test calls game code,
    // so leave it to the owner of the hooked window during timer setup.
    g_mode = Mode::Pending;
    return true;
}

bool console_activate(HWND window) {
    if (!is_game_window(window) ||
            GetWindowThreadProcessId(window, nullptr) != GetCurrentThreadId()) return false;
    Mode expected = Mode::Pending;
    if (!g_mode.compare_exchange_strong(expected, Mode::Testing)) return false;
    const bool direct = g_engine.complete() && phase2_selftest();
    // A nested message can destroy the window while the self-test is running.
    expected = Mode::Testing;
    if (!g_mode.compare_exchange_strong(expected, direct ? Mode::Direct : Mode::Input))
        return false;
    if (direct) ap_log("Console: Phase 2 READY on game thread %lu", GetCurrentThreadId());
    else if (g_engine.complete()) ap_log("Console: string self-test failed. Falling back to Phase 1 (SendInput)");
    return direct;
}

static bool ready(Mode mode) { return mode == Mode::Input || mode == Mode::Direct; }
bool console_is_ready() { return ready(g_mode); }
bool console_is_direct() { return g_mode == Mode::Direct; }
fs::path console_user_dir() { return g_userDir; }
void console_stop() { g_mode = Mode::Off; }

std::string console_status() {
    std::lock_guard<std::mutex> lock(g_queueMutex);
    const Mode state = g_mode.load();
    const char* mode = !ready(state) ? "none" : (state == Mode::Direct ? "phase2" : "phase1");
    char buf[192];
    snprintf(buf, sizeof(buf), "mode=%s ready=%d queued=%zu executed=%ld failed=%ld submitted=%ld",
             mode, ready(state) ? 1 : 0, g_commandQueue.size() + g_inFlight.load(),
             g_executed.load(), g_failed.load(), g_submitted.load());
    return buf;
}

bool console_queue_commands(const std::vector<std::string>& commands) {
    std::lock_guard<std::mutex> lock(g_queueMutex);
    if (!console_is_ready()) return false;
    g_commandQueue.insert(g_commandQueue.end(), commands.begin(), commands.end());
    return true;
}

static int advance_input(HWND window) {
    if (!g_delivery.active()) {
        std::lock_guard<std::mutex> lock(g_queueMutex);
        if (g_commandQueue.empty()) return 0;
        g_inFlight = g_commandQueue.size();
        g_delivery.take(g_commandQueue);
    }
    const int count = static_cast<int>(g_inFlight.load());
    const auto result = g_delivery.tick(GetTickCount64(),
        [window] { return focused(window); }, write_command_file,
        [window](phase1::Step step) { return send_step(window, step); });
    switch (result) {
    case phase1::Result::Pending:
        break;
    case phase1::Result::Retry:
        ap_log("Console: retrying command file with backoff. No input sent");
        break;
    case phase1::Result::Submitted:
        g_submitted += count;
        g_inFlight = 0;
        ap_log("Console: Phase 1 submitted %d command(s). Execution unverified", count);
        return count;
    case phase1::Result::WriteFailed:
    case phase1::Result::Interrupted:
        console_stop();
        g_failed += count;
        g_inFlight = 0;
        ap_log("Console: Phase 1 stopped (%s). Check %d command(s) in game before restarting. "
               "No automatic replay.", result == phase1::Result::WriteFailed
               ? "command file unavailable" : "input interrupted or ambiguous", count);
        break;
    }
    return 0;
}

int console_process_queue(HWND window, bool timer) {
    if (!is_game_window(window) || !console_is_ready() || !may_drain(console_is_direct(), timer,
            GetWindowThreadProcessId(window, nullptr), GetCurrentThreadId())) return 0;

    // Engine calls can pump nested window messages. Never drain recursively.
    static bool executing = false;
    if (executing) return 0;
    executing = true;
    int count = 0;
    if (console_is_direct()) {
        std::vector<std::string> batch;
        {
            std::lock_guard<std::mutex> lock(g_queueMutex);
            batch.swap(g_commandQueue);
        }
        if (!batch.empty()) count = phase2_execute_batch(batch);
    } else {
        count = advance_input(window);
    }
    executing = false;
    return count;
}
