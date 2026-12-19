cmake_minimum_required(VERSION 3.20)
project(StellarisBridge VERSION 0.5.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Static CRT: version.dll is a load-time import of stellaris.exe, so a
# missing vcruntime140/msvcp140 on the player's machine would abort the
# game launch entirely with an opaque loader error. /MT removes the
# VC++ redistributable dependency.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")

set(BRIDGE_SOURCES
    src/dllmain.cpp
    src/proxy.cpp
    src/bridge.cpp
    src/console.cpp
    src/logging.cpp
)

add_library(version SHARED ${BRIDGE_SOURCES} version.def)

target_compile_definitions(version PRIVATE
    WIN32_LEAN_AND_MEAN
    NOMINMAX
    _CRT_SECURE_NO_WARNINGS
)

target_link_libraries(version PRIVATE
    kernel32 user32 shell32 ole32
)

set_target_properties(version PROPERTIES
    OUTPUT_NAME "version"
    PREFIX ""
    SUFFIX ".dll"
)

# Unit test for the pattern scanner (the safety-critical part): a plain
# console exe, off by default so a player's build-dll stays a single DLL.
option(BUILD_TESTING "Build dll/tests" OFF)
if(BUILD_TESTING)
    enable_testing()
    add_executable(scanner_test tests/scanner_test.cpp)
    target_include_directories(scanner_test PRIVATE src)
    target_compile_definitions(scanner_test PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX _CRT_SECURE_NO_WARNINGS)
    add_test(NAME scanner_test COMMAND scanner_test)

    add_executable(phase1_test tests/phase1_test.cpp)
    target_include_directories(phase1_test PRIVATE src)
    add_test(NAME phase1_test COMMAND phase1_test)

    add_executable(user_dir_test tests/user_dir_test.cpp)
    target_include_directories(user_dir_test PRIVATE src)
    target_compile_definitions(user_dir_test PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
    target_link_libraries(user_dir_test PRIVATE shell32 ole32)
    add_test(NAME user_dir_test COMMAND user_dir_test)

    add_executable(dispatch_test tests/dispatch_test.cpp ${BRIDGE_SOURCES})
    target_include_directories(dispatch_test PRIVATE src)
    target_compile_definitions(dispatch_test PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX _CRT_SECURE_NO_WARNINGS)
    target_link_libraries(dispatch_test PRIVATE user32 shell32 ole32)
    add_test(NAME phase2_dispatch COMMAND dispatch_test "-userdir=$<TARGET_FILE_DIR:dispatch_test>")
    add_test(NAME phase2_fallback COMMAND dispatch_test "-userdir=$<TARGET_FILE_DIR:dispatch_test>" bad-layout)
    foreach(scenario IN ITEMS patterns bad-inline bad-return borrowed-heap bad-terminator engine-fault)
        add_test(NAME phase2_${scenario} COMMAND dispatch_test "-userdir=$<TARGET_FILE_DIR:dispatch_test>" ${scenario})
        set_tests_properties(phase2_${scenario} PROPERTIES TIMEOUT 15)
    endforeach()

    set_tests_properties(phase2_dispatch phase2_fallback PROPERTIES TIMEOUT 15)

    # Host process for scripts/check_dll_pipe.py (drives the real pipe server).
    add_executable(pipe_host tests/pipe_host.cpp)
    target_compile_definitions(pipe_host PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX _CRT_SECURE_NO_WARNINGS)
endif()
