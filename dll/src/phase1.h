#pragma once
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

// Synchronous FLUSH may drain Phase 2 only. Never advance keyboard
// input from a nested SendMessage or call the engine from the pipe thread.
inline bool may_drain(bool direct, bool timer, unsigned long owner, unsigned long caller) {
    return owner != 0 && owner == caller && (direct || timer);
}

namespace phase1 {

// Stage on the same volume. Never truncate an earlier command file on a
// failed write, or reuse another process's staging directory.
inline bool write_commands(const std::filesystem::path& target,
                           const std::vector<std::string>& commands) {
    namespace fs = std::filesystem;
    auto stage = target;
    stage += ".stage-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count());
    std::error_code ec;
    if (!fs::create_directory(stage, ec)) return false;

    const auto pending = stage / target.filename();
    std::ofstream file(pending);
    for (const auto& cmd : commands) file << cmd << "\n";
    file.close(); // Check flush and close errors before publishing the batch.
    if (file) fs::rename(pending, target, ec);
    const bool replaced = file && !ec;
    if (!replaced) fs::remove(pending, ec);
    fs::remove(stage, ec);
    return replaced;
}

enum class Step { Open, Clear, Type, Enter, Close, Settle };
enum class Result { Pending, Retry, Submitted, Interrupted, WriteFailed };

// Only the game window thread touches this state. Return to the message
// pump after every SendInput call, without sleeping or polling for events.
class Delivery {
    using Time = std::uint64_t;
    Step step = Step::Open;
    Time due = 0;
    unsigned failures = 0;
    bool toggled = false;
    Result terminal = Result::Pending;
    std::vector<std::string> batch;

public:
    bool active() const { return !batch.empty(); }

    // Keep the current batch ahead of later pipe writes even during backoff.
    void take(std::vector<std::string>& pending) {
        if (!active()) batch.swap(pending);
    }

    void interrupt() {
        if (step != Step::Open) terminal = Result::Interrupted;
    }

    // Track non-repeating grave keydowns observed by the window, including
    // manual toggles. This checks the input sequence, not engine UI state.
    void toggle() { toggled = !toggled; }

    template<class Focus, class Write, class Send>
    Result tick(Time now, Focus focused, Write write, Send send) {
        if (!active()) return Result::Pending;
        if (terminal != Result::Pending) return terminal;
        if (now < due) return Result::Pending;

        if (step == Step::Open) {
            if (toggled || !focused()) return Result::Pending;
            if (!write(batch)) {
                if (++failures >= 6) return terminal = Result::WriteFailed;
                due = now + (1000ULL << (failures - 1)); // 1, 2, 4, 8, 16 s
                return Result::Retry;
            }
            // Redirected storage may be slow. Re-check immediately before input.
            if (!focused()) return Result::Pending;
        } else {
            // Don't resume a half-typed command after a loading stall, lost
            // focus or missing toggle. Even a partial SendInput is ambiguous.
            const bool expectOpen = step != Step::Settle;
            if (now > due + 2000 || !focused() || toggled != expectOpen)
                return terminal = Result::Interrupted;
        }

        if (step == Step::Settle) {
            step = Step::Open;
            failures = 0;
            batch.clear();
            return Result::Submitted;
        }

        if (!send(step)) return terminal = Result::Interrupted;
        switch (step) {
        case Step::Open:  step = Step::Clear;  due = now + 150; break;
        case Step::Clear: step = Step::Type;   due = now + 30;  break;
        case Step::Type:  step = Step::Enter;  due = now + 30;  break;
        case Step::Enter: step = Step::Close;  due = now + 80;  break;
        case Step::Close: step = Step::Settle; due = now + 80;  break;
        case Step::Settle: break;
        }
        return Result::Pending;
    }
};
} // namespace phase1
