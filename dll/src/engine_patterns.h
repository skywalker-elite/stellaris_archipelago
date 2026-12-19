#pragma once

namespace engine_patterns {
// Original Stellaris command and string patterns.
// Wildcards (??) cover bytes that may change between game versions:
// RIP-relative offsets, stack frame sizes, and local variable offsets.

// FUN_1415d2860 — ExecuteCommand (debug panel command executor)
// Loads the console singleton internally, logs the command, then dispatches it.
inline constexpr char PAT_EXECUTE_COMMAND[] =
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
inline constexpr char PAT_STRING_CONSTRUCT[] =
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
inline constexpr char PAT_STRING_DESTRUCT[] =
    "40 53 "            // PUSH RBX
    "48 83 EC 20 "      // SUB RSP, 0x20
    "48 83 79 28 10 "   // CMP [RCX+0x28], 0x10  (capacity vs SSO threshold)
    "48 8B D9 "         // MOV RBX, RCX
    "72 ?? "            // JC short (skip free if SSO)
    "83 39 01 "         // CMP [RCX], 1  (ref count check)
    "74 ??";            // JZ short (skip free if shared)

// Windows x64 4.6.2, Steam build 27144646. Both helpers were identified
// in the same debug-panel command paths and tested together in game.
// Match the constructor through initialization of its string-length loop.
inline constexpr char PAT_STRING_CONSTRUCT_462[] =
    "40 53 48 83 EC 20 48 8B D9 33 C0 89 01 "
    "48 89 41 08 48 89 41 10 48 89 41 20 "
    "48 C7 41 28 0F 00 00 00 88 41 10 49 C7 C0 FF FF FF FF";

// Keep the relative call displacement. Masking it also matches a second
// helper with the same instructions. A changed call must fail closed.
inline constexpr char PAT_STRING_DESTRUCT_462[] =
    "40 53 48 83 EC 20 48 83 79 28 10 48 8B D9 "
    "72 0E 83 39 01 74 09 48 8B 49 10 E8 82 88 BB 01 "
    "C6 43 10 00 48 C7 43 20 00 00 00 00 48 C7 43 28 0F 00 00 00";
} // namespace engine_patterns
