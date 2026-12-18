#pragma once
#include <windows.h>
#include <filesystem>
#include <string>
#include <vector>

bool console_init();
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
