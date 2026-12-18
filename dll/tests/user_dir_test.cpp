#include "user_dir.h"
#include <cstdio>
#include <fstream>

namespace fs = std::filesystem;
static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { printf("FAIL line %d: %s\n", __LINE__, #cond); ++failures; } } while (0)

static fs::path docs;
static int lookups = 0;
static fs::path fake_documents() {
    ++lookups;
    return docs;
}

int main() {
    const fs::path root = fs::temp_directory_path() /
        (L"ap-profile-" + std::to_wstring(GetCurrentProcessId()));
    if (!fs::create_directory(root)) return 1;
    docs = root / L"Moved Documents";
    const fs::path normal = docs / L"Paradox Interactive" / L"Stellaris";
    const fs::path custom = root / L"\u661f\u6d77  AP";
    fs::create_directories(normal);
    fs::create_directory(custom);
    std::ofstream(root / L"file.txt") << "test";

    fs::path selected;
    std::string error;
    auto resolve = [&](const std::wstring& args) {
        const std::wstring cmd = L"\"some game.exe\" " + args;
        return ap_profile::resolve(cmd.c_str(), fake_documents, selected, error);
    };
    CHECK(resolve(L"-logall -userdirectory=ignored"));
    CHECK(selected == normal);
    CHECK(lookups == 1);

    const auto quoted = L"\"" + custom.wstring() + L"\"";
    CHECK(resolve(L"-logall -userdir=" + quoted));
    CHECK(selected == custom);
    CHECK(resolve(L"-userdir  \t" + quoted + L" -logall"));
    CHECK(selected == custom);
    CHECK(resolve(L"\"-userdir=" + custom.generic_wstring() + L"\" -logall"));
    CHECK(selected == custom);

    auto invalid = [&](const std::wstring& args) {
        CHECK(!resolve(args));
        CHECK(!error.empty());
        CHECK(selected.empty());
    };
    invalid(L"-userdir");
    invalid(L"-userdir=");
    invalid(L"-userdir \"\"");
    invalid(L"-userdir -logall");
    invalid(L"-userdir=.");
    invalid(L"-userdir=\"relative folder\"");
    invalid(L"-userdir=\"" + (root / L"missing").wstring() + L"\"");
    invalid(L"-userdir=\"" + (root / L"file.txt").wstring() + L"\"");
    invalid(L"-userdir " + quoted + L" -userdir=" + quoted);
    invalid(L"-userdir= -userdir " + quoted);
    CHECK(lookups == 1);
    docs.clear();
    invalid(L"-logall");
    CHECK(lookups == 2);

    fs::remove_all(root);
    if (failures) return 1;
    printf("user_dir_test: all checks passed\n");
    return 0;
}
