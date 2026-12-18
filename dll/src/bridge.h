#pragma once
#include <windows.h>

bool bridge_start();
bool attach_game_window(HWND hwnd);
bool is_game_window(HWND hwnd);
void bridge_stop();

// Implemented in dllmain.cpp. Marshals a queue flush onto the game thread
// via SendMessageTimeout so Phase 2 engine calls run in the correct thread
// context. Phase 1 always returns -1 (timer driven). For Phase 2,
// returns the number of commands flushed, or -1 if the game
// window hasn't been hooked yet or the game thread didn't answer within
// timeout_ms. A timeout does not cancel a call already in progress.
int dispatch_flush_on_game_thread(DWORD timeout_ms);
