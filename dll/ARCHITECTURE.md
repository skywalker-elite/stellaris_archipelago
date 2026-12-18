# DLL Bridge Architecture

Proxy DLL (version.dll) loaded into stellaris.exe. Provides a named pipe
server for commands from the Python client. The window procedure runs
engine calls or advances a nonblocking keyboard sequence.

## Initialization

1. DllMain: opens the log (next to the DLL) and nothing else. No
   LoadLibrary, no threads — both are unsafe under the loader lock.
2. First proxied call (any of the 17 version.dll exports): lazily loads
   the real `System32\version.dll` (InitOnceExecuteOnce) and starts the
   deferred-init thread (InterlockedCompareExchange, first call wins).
   If the real DLL can't be loaded the proxied functions return
   FALSE/0 instead of aborting the game.
3. Deferred thread (after 3 s, wrapped in SEH so a fault is logged):
   console_init → bridge_start → find the game window → subclass its
   WndProc and arm a timer (200 ms for Phase 2, 30 ms for Phase 1).

Window discovery prefers the visible top-level window titled "Stellaris";
only Phase 2 may fall back to another visible top-level window of the
same process after 20 s. Phase 1 requires a matching title.

## Command Execution

### Phase 2 — Direct Engine Call (preferred)

Three internal Stellaris functions are located by AOB pattern scanning:

1. **StringConstruct** — builds the engine's internal string from a C string
2. **ExecuteCommand** — parses and dispatches a console command (same
   function the game's TweakerGUI debug panel uses)
3. **StringDestruct** — frees the engine string

Phase 2 is enabled only if all of the following hold, otherwise the DLL
falls back to Phase 1 and says why in the log:

- each pattern matches **exactly once**, scanning only the executable
  PE sections of stellaris.exe (`scanner.h`). An ambiguous pattern after
  a game update is treated as "not found" — calling the wrong function
  with an engine string is a guaranteed crash;
- a **round-trip self-test** of StringConstruct/StringDestruct on a short
  (inline) and a long (heap) string reproduces the expected object
  layout (MSVC std::string at +0x10: data, size at +0x20, capacity at
  +0x28).

Commands run on the game thread: the 200 ms WM_TIMER drains the queue,
and FLUSH from the pipe thread is marshalled with SendMessageTimeout
(5 s, below the client's 10 s pipe timeout, so a busy game thread yields
"queued" rather than a client-side timeout). Each command runs inside
SEH; an exception is logged with the offending command and counted, and
the batch is never re-queued (the same command would throw again).

### Phase 1 — SendInput Fallback

The DLL resolves the game's explicit `-userdir` or uses the Documents known
folder. Invalid explicit paths disable Phase 1. Keep Stellaris foregrounded
with the console closed and avoid typing during input. A timer advances a
single FIFO batch one step at a time, returning to the message pump between
grave, backspace, `run ap_bridge_commands.txt`, Enter and grave. Neither
FLUSH nor disconnect bypasses this sequence. The DLL replaces the command
file after a successful write and close, and leaves it alone until the
batch finishes. Failed writes back off for 1, 2, 4, 8 and 16 s.

Before starting, background or minimized windows and held modifiers defer
delivery without forcing focus. The DLL checks focus again before each
SendInput and tracks grave keydowns seen by the window. It cannot read
Stellaris's internal console state. SendInput is global and focus can
still change during a system call. Interrupted input, missing toggles,
long mid-sequence stalls and exhausted write retries stop delivery for
the session. Check the in-game result and the DLL log before restarting.
A second batch cannot overtake or replay the interrupted one. Destroying
the window disarms the timer.

## Protocol

```
EFFECT <script>     → OK                       (queued as "effect <script>")
EVENT <id>          → OK                       (queued as "event <id>")
RAW <command>       → OK
BATCH <a>|<b>|<c>   → OK BATCH 3
FLUSH               → OK FLUSHED <n>           (-1 = deferred or unavailable)
PING                → PONG READY | PONG NOT_READY
PROFILE             → PROFILE <game user directory in UTF-8>
STATUS              → STATUS mode=phase2|phase1|none ready=1 queued=0 executed=12 failed=0 submitted=0
```

In Phase 1, `submitted` counts commands sent via simulated input.
`executed` counts successful direct engine calls only. Neither counter
confirms an effect in the save. The Python bridge still persists processed
indices after pipe acceptance. A failed or deferred batch may therefore
lose items. Blind replay risks duplicate grants.

The Python client (`client/pipe_client.py`) exposes STATUS as
`PipeClient.status()`. The bridge logs the mode once per game session and
warns when the SendInput fallback is active; the dashboard's Test Pipe
shows the same.

## Logging

`archipelago_dll.log` is written next to version.dll (i.e. next to
stellaris.exe) regardless of the process's working directory, and is
rotated to `.old` above 2 MB.

## AOB Patterns

Patterns are derived from Ghidra analysis of stellaris.exe. If a game
update breaks them, only the PAT_* strings in console.cpp need updating —
find the same functions in the new binary and rebuild the signatures.
The log tells you which one failed and whether it was missing or
ambiguous.

## Build and test

```
cmake -B build -S . -A x64
cmake --build build --config Release

# with tests
cmake -B build-test -S . -A x64 -DBUILD_TESTING=ON
cmake --build build-test --config Release
ctest --test-dir build-test -C Release --output-on-failure
python ..\scripts\check_dll_pipe.py            # pipe protocol via a host process
```

Use a fresh source build for these tests. The checked-in prebuilt DLL
may predate these changes. Follow the release workflow for distribution.
