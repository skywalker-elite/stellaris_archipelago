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
3. The deferred thread resolves the game profile, scans executable
   sections, starts the diagnostic pipe and waits up to 120 seconds for a
   visible, unowned window in the current process with "Stellaris" in
   its title. It subclasses that window and posts a setup message.
4. The window owner arms the timer and, if all three patterns matched,
   runs the string tests. Until this finishes, STATUS reports ready=0
   and the pipe rejects command writes. A missing window or invalid
   profile leaves delivery disabled.

## Command Execution

### Phase 2 — Direct Engine Call (preferred)

The DLL uses byte patterns in `engine_patterns.h` to locate three
internal Stellaris functions.

1. **StringConstruct** — builds the engine's internal string from a C string
2. **ExecuteCommand** — parses and dispatches a console command (same
   function the game's TweakerGUI debug panel uses)
3. **StringDestruct** — frees the engine string

The DLL automatically selects Phase 2 when each function pattern matches
exactly once in the executable PE sections and both string probes pass.
Otherwise it selects Phase 1 and logs the reason.

The constructor must return the supplied object. The probes check the
data at +0x10, size at +0x20, capacity at +0x28 and NUL terminator. A
short string must have inline capacity 15. A long string must point
outside the object and must not alias the input. The DLL skips the
destructor if the probe detects an invalid object.

The same window thread runs both the self-test and command batches.
A 200 ms timer drains pending commands. FLUSH uses SendMessageTimeout
with a 5 s limit. A timeout cannot tell whether a call already started.
The timer can still drain work left in the queue. An active batch runs
once, even if engine code pumps nested messages. As in upstream, a caught
exception increments `failed` and the DLL continues with the next command
without retrying the fault or switching to keyboard input. FLUSH counts
attempted commands, including caught faults. Only successful calls increment
`executed`. Window destruction stops dispatch. A fault can leave game state
uncertain, so inspect the result before resending anything.

### Phase 1 — SendInput Fallback

The DLL resolves the game's explicit `-userdir` or uses the Documents known
folder. Invalid explicit paths disable delivery. Keep Stellaris foregrounded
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

On each delivery connection the Python client checks STATUS and compares
PROFILE with its own directory using filesystem identity. A mismatched
profile, missing PROFILE response or unready DLL blocks delivery. The
dashboard's Test Pipe does the same checks without granting any items.

## Logging

`archipelago_dll.log` is written next to version.dll (i.e. next to
stellaris.exe) regardless of the process's working directory, and is
rotated to `.old` above 2 MB.

## AOB Patterns

The executor pattern is unchanged. The original constructor and destructor
patterns take priority. Only a missing original constructor selects the
4.6.2 pair. An ambiguous match in the selected set, or a missing member
of that set, selects Phase 1. No executable digest or version setting is
required.

On Windows x64 Steam build 27144646 the original constructor had no
match and the original destructor had three. The replacement pair was
identified by following the same stack object through construction,
execution and destruction in the game's own debug panel. The destructor
pattern retains the relative call displacement because masking it also
matches a second function. A future build may require a new pattern.
Verify the targets, calling convention and string ownership independently
before changing patterns. Never accept the first of multiple matches.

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

The dispatch tests use real Win32 messages with stand-in engine functions.
The pipe host supplies a disabled, minimized window and a temporary profile.
Neither exercises the game or proves that a command took effect.

Use a fresh source build for these tests. Follow the [prebuilt checks](prebuilt/README.md)
when updating the DLL for Git checkouts. The release workflow builds its own DLL.
