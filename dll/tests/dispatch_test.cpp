// Real Win32 message dispatch with a hidden, message-only window and
// instrumented engine callbacks. Never call Stellaris or inject input.
#include "bridge.h"
#include "console.h"
#include <atomic>
#include <cstdio>
#include <cstring>
#include <thread>

static HWND window;
static DWORD owner;
static std::atomic<int> failures{0};
#define CHECK(expr) do { if (!(expr)) { std::printf("FAIL line %d: %s\n", __LINE__, #expr); ++failures; } } while (0)

static int constructed, destructed;
static std::string scenario;
static std::vector<char> heap;
static std::vector<std::string> executed;

// Emulate only the string fields the DLL's short/long round-trip checks read.
static void* __fastcall construct(void* buffer, const char* text) {
    CHECK(GetCurrentThreadId() == owner);
    ++constructed;
    auto data = static_cast<unsigned char*>(buffer);
    const size_t n = std::strlen(text);
    const size_t capacity = n < 16 ? (scenario == "bad-inline" ? n : 15) : n;
    const size_t size = scenario == "bad-layout" ? n + 1 : n;
    std::memcpy(data + 0x20, &size, sizeof(size));
    std::memcpy(data + 0x28, &capacity, sizeof(capacity));
    if (n < 16) {
        std::memcpy(data + 0x10, text, n + 1);
    } else {
        heap.assign(text, text + n + 1);
        if (scenario == "bad-terminator") heap.back() = '!';
        const char* storage = scenario == "borrowed-heap" ? text : heap.data();
        std::memcpy(data + 0x10, &storage, sizeof(storage));
    }
    return scenario == "bad-return" ? nullptr : buffer;
}

static void __fastcall destruct(void*) {
    CHECK(GetCurrentThreadId() == owner);
    ++destructed;
}

static void __fastcall execute(void* buffer) {
    CHECK(GetCurrentThreadId() == owner);
    // Test commands are all short enough for the inline string path.
    const auto text = static_cast<const char*>(buffer) + 0x10;
    if (std::strcmp(text, "fault") == 0) {
        RaiseException(0xE0000001, 0, 0, nullptr);
        return;
    }
    executed.emplace_back(text);
    if (executed.back() == "shutdown") DestroyWindow(window);
    if (executed.back() == "first") {
        CHECK(console_queue_commands({"later"}));
        CHECK(console_process_queue(window, true) == 0); // nested pump
    }
}

template<class Predicate>
static bool pump_until(Predicate done, bool sentOnly = false) {
    const ULONGLONG deadline = GetTickCount64() + 3000;
    while (!done() && GetTickCount64() < deadline) {
        MsgWaitForMultipleObjects(0, nullptr, FALSE, 10, QS_ALLINPUT);
        MSG msg;
        if (sentOnly) PeekMessageW(&msg, nullptr, 0, 0, PM_NOREMOVE | PM_QS_SENDMESSAGE);
        else while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
    }
    return done();
}

int main(int argc, char** argv) {
    owner = GetCurrentThreadId();
    if (argc > 2) scenario = argv[2];
    window = CreateWindowExW(0, L"STATIC", L"Stellaris dispatch test", 0, 0, 0, 0, 0,
                             HWND_MESSAGE, nullptr, GetModuleHandleW(nullptr), nullptr);
    if (!window || !console_init({construct, execute, destruct})) return 1;
    CHECK(!console_is_ready());
    CHECK(!console_queue_commands({"premature"}));
    std::atomic<bool> attached{false};
    std::thread worker([&] {
        CHECK(attach_game_window(window)); // deferred init is not the owner
        CHECK(!console_is_ready());
        CHECK(!console_activate(window)); // wrong thread cannot run the self-test
        CHECK(dispatch_flush_on_game_thread(100) == -1);
        attached = true;
    });
    // Cross-thread window queries can synchronously send WM_GETTEXT.
    CHECK(pump_until([&] { return attached.load(); }, true));
    worker.join();
    CHECK(constructed == 0);
    if (!pump_until(console_is_ready)) return 1;
    if (scenario == "engine-fault") {
        CHECK(console_is_direct() && constructed == 2 && destructed == 2);
        CHECK(console_queue_commands({"before", "fault", "after"}));
        CHECK(dispatch_flush_on_game_thread(100) == 3);
        CHECK(console_is_ready() && console_is_direct());
        CHECK((executed == std::vector<std::string>{"before", "after"}));
        CHECK(constructed == 5 && destructed == 4); // don't destroy the faulting string
        CHECK(console_status().find("queued=0 executed=2 failed=1 submitted=0") != std::string::npos);
        CHECK(console_process_queue(window, true) == 0);
        CHECK(console_queue_commands({"next"}));
        CHECK(dispatch_flush_on_game_thread(100) == 1);
        CHECK((executed == std::vector<std::string>{"before", "after", "next"}));
        CHECK(console_status().find("queued=0 executed=3 failed=1 submitted=0") != std::string::npos);
    } else if (!scenario.empty()) {
        const bool longProbe = scenario == "borrowed-heap" || scenario == "bad-terminator";
        CHECK(!console_is_direct());
        CHECK(constructed == (longProbe ? 2 : 1));
        CHECK(destructed == constructed - 1); // never destroy the invalid object
        CHECK(executed.empty());
    } else {
        if (!console_is_direct() || constructed != 2 || destructed != 2) return 1;
        // Service the synchronous send alone, even if a timer is also due.
        CHECK(console_queue_commands({"first", "second"}));
        std::atomic<int> flushed{-2};
        std::thread pipe([&] {
            CHECK(console_process_queue(window, false) == 0);
            HWND other = CreateWindowExW(0, L"STATIC", L"", 0, 0, 0, 0, 0,
                                         HWND_MESSAGE, nullptr, GetModuleHandleW(nullptr), nullptr);
            CHECK(other && console_process_queue(other, true) == 0);
            DestroyWindow(other);
            flushed = dispatch_flush_on_game_thread(1500);
        });
        CHECK(pump_until([&] { return flushed != -2; }, true));
        pipe.join();
        CHECK(flushed == 2);
        CHECK(pump_until([] { return executed.size() >= 3; }));
        CHECK((executed == std::vector<std::string>{"first", "second", "later"}));
        CHECK(console_status().find("executed=3 failed=0") != std::string::npos);

        CHECK(console_queue_commands({"stalled"}));
        std::thread blocked([] { CHECK(dispatch_flush_on_game_thread(40) == -1); });
        blocked.join(); // intentionally do not pump
        CHECK(executed.size() == 3);
        CHECK(pump_until([] { return executed.size() >= 4; }));
        CHECK(executed.back() == "stalled");
        CHECK(dispatch_flush_on_game_thread(100) == 0);
        CHECK(executed.size() == 4);

        CHECK(console_queue_commands({"shutdown", "unreachable"}));
        CHECK(dispatch_flush_on_game_thread(100) == 1);
        CHECK(executed.size() == 5 && executed.back() == "shutdown");
    }
    if (IsWindow(window)) DestroyWindow(window);
    CHECK(!console_is_ready());
    CHECK(dispatch_flush_on_game_thread(100) == -1);
    return failures ? 1 : 0;
}
