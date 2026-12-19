#pragma once
#include <windows.h>
#include <filesystem>
#include <string>
#include <vector>

// The scanner resolves all three functions or none. Passing them as a
// group also lets the dispatch test supply instrumented stand-ins.
struct EngineFunctions {
    void* (__fastcall* construct)(void*, const char*) = nullptr;
    void  (__fastcall* execute)(void*) = nullptr;
    void  (__fastcall* destruct)(void*) = nullptr;

    bool complete() const { return construct && execute && destruct; }
};

EngineFunctions locate_engine(HMODULE exe);
bool console_init(EngineFunctions engine);
bool console_activate(HWND window);
bool console_queue_commands(const std::vector<std::string>& commands);
int console_process_queue(HWND window, bool timer);
void console_observe_input(UINT msg, WPARAM wp, LPARAM lp);
void console_stop();
bool console_is_ready();
bool console_is_direct();
std::filesystem::path console_user_dir();

// Human/machine readable state for the STATUS pipe command, e.g.
//   "mode=phase2 ready=1 queued=0 executed=12 failed=0 submitted=0"
// submitted counts Phase 1 input submissions, not confirmed effects.
std::string console_status();
