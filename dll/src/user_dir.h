#pragma once

#include <windows.h>
#include <shellapi.h>
#include <shlobj.h>
#include <filesystem>
#include <memory>
#include <string>
#include <system_error>

namespace ap_profile {

inline std::filesystem::path documents() {
    PWSTR raw = nullptr;
    const HRESULT hr = SHGetKnownFolderPath(FOLDERID_Documents, 0, nullptr, &raw);
    std::unique_ptr<wchar_t, decltype(&CoTaskMemFree)> path(raw, CoTaskMemFree);
    if (FAILED(hr) || !raw) return {};
    return raw;
}

// Read the game's arguments, not STELLARIS_USER_DIR from a possibly
// unrelated parent process. Only a missing option permits fallback.
inline bool resolve(const wchar_t* command_line, std::filesystem::path (*get_documents)(),
                    std::filesystem::path& result, std::string& error) {
    result.clear();
    error.clear();
    int argc = 0;
    std::unique_ptr<LPWSTR, decltype(&LocalFree)> args(
        CommandLineToArgvW(command_line, &argc), LocalFree);
    if (!args) {
        error = "CommandLineToArgvW failed (" + std::to_string(GetLastError()) + ")";
        return false;
    }

    std::filesystem::path dir;
    const std::wstring prefix = L"-userdir=";
    bool specified = false;
    for (int i = 1; i < argc; ++i) {
        const std::wstring arg(args.get()[i]);
        if (arg != L"-userdir" && arg.rfind(prefix, 0) != 0) continue;
        if (specified) {
            error = "More than one -userdir option; specify exactly one profile";
            return false;
        }
        specified = true;
        if (arg == L"-userdir") {
            if (++i < argc) dir = args.get()[i];
        } else {
            dir = arg.substr(prefix.size());
        }
        if (!dir.is_absolute()) {
            error = "-userdir requires an absolute directory path";
            return false;
        }
    }
    if (!specified) {
        dir = get_documents();
        if (dir.empty()) {
            error = "Cannot locate Windows Documents; specify -userdir";
            return false;
        }
        dir /= L"Paradox Interactive";
        dir /= L"Stellaris";
    }
    std::error_code ec;
    if (!std::filesystem::is_directory(dir, ec)) {
        error = specified ? "Invalid -userdir: " : "Missing Stellaris profile: ";
        error += dir.u8string();
        if (ec) error += " (error " + std::to_string(ec.value()) + ")";
        return false;
    }
    result = dir;
    return true;
}

}  // namespace ap_profile

inline bool resolve_user_dir(std::filesystem::path& result, std::string& error) {
    return ap_profile::resolve(GetCommandLineW(), ap_profile::documents, result, error);
}
