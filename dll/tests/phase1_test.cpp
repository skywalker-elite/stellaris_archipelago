// Drive the production state machine with a fake clock. Never inject input.
#include "phase1.h"
#include <cstdio>

using namespace phase1;
static int failures;
#define CHECK(expr) do { if (!(expr)) { std::printf("FAIL line %d: %s\n", __LINE__, #expr); ++failures; } } while (0)

struct Fixture {
    Delivery delivery;
    bool focused = true;
    bool writable = true;
    bool focusAfterWrite = true;
    bool fullInput = true;
    std::vector<Step> sent;
    std::vector<std::string> files;

    Fixture() {
        std::vector<std::string> pending{"first"};
        delivery.take(pending);
        CHECK(pending.empty());
    }

    Result tick(std::uint64_t now) {
        return delivery.tick(now, [&] { return focused; },
            [&](const std::vector<std::string>& batch) {
                CHECK(batch.size() == 1);
                files.push_back(batch.at(0));
                focused = focusAfterWrite;
                return writable;
            },
            [&](Step step) {
                sent.push_back(step);
                return fullInput;
            });
    }
};

static void test_command_file() {
    namespace fs = std::filesystem;
    const auto profile = fs::temp_directory_path() / ("AP test-" +
        std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
    if (!fs::create_directory(profile)) {
        CHECK(false);
        return;
    }
    const auto target = profile / "commands.txt";
    CHECK(!write_commands(profile / "missing" / "commands.txt", {"discard"}));
    CHECK(write_commands(target, {"first", "second"}));
    CHECK(write_commands(target, {"replacement"}));
    {
        std::ifstream file(target);
        std::string line;
        CHECK(std::getline(file, line) && line == "replacement");
        CHECK(!std::getline(file, line));
    }
    CHECK(fs::remove(target));
    CHECK(fs::create_directory(target));
    CHECK(!write_commands(target, {"do not run"})); // rename must fail
    CHECK(fs::is_directory(target));
    CHECK(fs::remove(target));
    CHECK(fs::is_empty(profile)); // no staging files after either path
    CHECK(fs::remove(profile));
}

int main() {
    test_command_file();
    // A pipe thread must never invoke the engine, even via a timer.
    CHECK(!may_drain(true, false, 42, 17));
    CHECK(!may_drain(true, true, 42, 17));
    CHECK(!may_drain(true, true, 0, 0));
    CHECK(may_drain(true, false, 42, 42));
    CHECK(may_drain(true, true, 42, 42));
    CHECK(!may_drain(false, false, 42, 42));
    CHECK(may_drain(false, true, 42, 42));

    Fixture f;
    f.focused = false; // minimized or background
    CHECK(f.tick(0) == Result::Pending && f.files.empty());
    f.focused = true;
    f.delivery.toggle(); // console already manually open
    CHECK(f.tick(10) == Result::Pending && f.files.empty());
    f.delivery.toggle();
    f.writable = false;
    CHECK(f.tick(20) == Result::Retry && f.sent.empty());
    std::vector<std::string> later{"second"};
    f.delivery.take(later);
    CHECK(later.size() == 1);
    f.writable = true;
    CHECK(f.tick(1019) == Result::Pending && f.files.size() == 1);
    CHECK(f.tick(1020) == Result::Pending && f.sent.size() == 1);
    CHECK(f.tick(1169) == Result::Pending && f.sent.size() == 1);
    f.delivery.toggle();
    CHECK(f.tick(1170) == Result::Pending);
    CHECK(f.tick(1200) == Result::Pending);
    CHECK(f.tick(1230) == Result::Pending);
    CHECK(f.tick(1310) == Result::Pending);
    f.delivery.toggle();
    CHECK(f.tick(1390) == Result::Submitted);
    CHECK(!f.delivery.active());
    CHECK((f.sent == std::vector<Step>{Step::Open, Step::Clear, Step::Type, Step::Enter, Step::Close}));
    f.delivery.take(later);
    CHECK(later.empty());
    CHECK(f.tick(1400) == Result::Pending);
    CHECK((f.files == std::vector<std::string>{"first", "first", "second"}));

    Fixture blocked;
    blocked.writable = false;
    for (int t : {0, 1000, 3000, 7000, 15000}) CHECK(blocked.tick(t) == Result::Retry);
    CHECK(blocked.tick(31000) == Result::WriteFailed && blocked.sent.empty());
    blocked.writable = true;
    CHECK(blocked.tick(60000) == Result::WriteFailed && blocked.sent.empty());

    Fixture delayed;
    delayed.focusAfterWrite = false;
    CHECK(delayed.tick(0) == Result::Pending && delayed.sent.empty());

    Fixture noToggle;
    noToggle.tick(0);
    CHECK(noToggle.tick(150) == Result::Interrupted && noToggle.sent.size() == 1);

    Fixture stall;
    stall.tick(0);
    stall.delivery.toggle();
    CHECK(stall.tick(3000) == Result::Interrupted && stall.sent.size() == 1);

    Fixture focusLoss;
    focusLoss.tick(0);
    focusLoss.delivery.toggle();
    focusLoss.delivery.interrupt(); // regained focus before next timer
    CHECK(focusLoss.tick(150) == Result::Interrupted && focusLoss.sent.size() == 1);

    Fixture partial;
    partial.tick(0);
    partial.delivery.toggle();
    partial.tick(150);
    partial.fullInput = false;
    CHECK(partial.tick(180) == Result::Interrupted && partial.sent.back() == Step::Type);
    partial.fullInput = true;
    CHECK(partial.tick(500) == Result::Interrupted && partial.sent.size() == 3);

    Fixture afterEnter;
    afterEnter.tick(0);
    afterEnter.delivery.toggle();
    afterEnter.tick(150);
    afterEnter.tick(180);
    afterEnter.tick(210);
    afterEnter.focused = false;
    CHECK(afterEnter.tick(290) == Result::Interrupted && afterEnter.sent.back() == Step::Enter);
    afterEnter.focused = true;
    CHECK(afterEnter.tick(500) == Result::Interrupted && afterEnter.sent.size() == 4);

    if (!failures) std::puts("phase1_test: all checks passed");
    return failures ? 1 : 0;
}
