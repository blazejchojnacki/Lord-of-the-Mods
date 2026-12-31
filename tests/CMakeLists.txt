# @file tests/CMakeLists.txt
# @brief CMake for CPP testing
#
# Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
# Part of the Lord of the Mods (lotm) project.
# SPDX-License-Identifier: GPL-3.0-or-later

cmake_minimum_required(VERSION 3.20)
project(lotm_tests LANGUAGES CXX)

include(FetchContent)

FetchContent_Declare(
    Catch2
    GIT_REPOSITORY https://github.com/catchorg/Catch2.git
    GIT_TAG        v3.5.2
)
FetchContent_MakeAvailable(Catch2)

# Core
add_executable(lotm_core_tests
    cpp/main.cpp
    cpp/core/test_endian.cpp
    cpp/core/test_path_utils.cpp
    cpp/core/test_core_io.cpp
    cpp/core/test_hash.cpp
)

target_link_libraries(lotm_core_tests PRIVATE
    lotm_core
    Catch2::Catch2
)

target_compile_features(lotm_core_tests PRIVATE cxx_std_20)

target_compile_options(lotm_core_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

# BIG
add_executable(lotm_big_tests
    cpp/main.cpp
    cpp/big/test_big_archive.cpp
    cpp/big/test_big_safe_mode.cpp
    cpp/big/test_big_packer.cpp
    cpp/big/test_big_diff.cpp
    cpp/big/test_big_overlay.cpp
)

target_link_libraries(lotm_big_tests PRIVATE
    lotm_core
    lotm_big
    Catch2::Catch2
)

target_compile_features(lotm_big_tests PRIVATE cxx_std_20)

target_compile_options(lotm_big_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

# INI
add_executable(lotm_ini_tests
    cpp/main.cpp
    cpp/ini/test_ast.cpp
    cpp/ini/test_lexer.cpp
    cpp/ini/test_schema.cpp
    cpp/ini/test_serializer.cpp
    cpp/ini/test_recognize.cpp
    cpp/ini/test_include.cpp
    cpp/ini/test_ini.cpp
    cpp/ini/test_diagnostics_repair.cpp
    cpp/ini/test_io.cpp
    cpp/ini/test_encoding.cpp
    cpp/ini/test_memory.cpp
)

target_link_libraries(lotm_ini_tests PRIVATE
    lotm_core
    lotm_ini
    Catch2::Catch2
)

target_compile_features(lotm_ini_tests PRIVATE cxx_std_20)

target_compile_options(lotm_ini_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

# Strings (.str)
add_executable(lotm_strings_tests
    cpp/main.cpp
    cpp/strings/test_str_ast.cpp
    cpp/strings/test_str_parser.cpp
)

target_link_libraries(lotm_strings_tests PRIVATE
    lotm_core
    lotm_strings
    Catch2::Catch2
)

target_compile_features(lotm_strings_tests PRIVATE cxx_std_20)

target_compile_options(lotm_strings_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

# Lua
add_executable(lotm_lua_tests
    cpp/main.cpp
    cpp/lua/test_lua_lexer.cpp
    cpp/lua/test_lua_parser.cpp
    cpp/lua/test_lua_linter.cpp
    cpp/lua/test_lua_formatter.cpp
    cpp/lua/test_lua_refactor.cpp
)

target_link_libraries(lotm_lua_tests PRIVATE
    lotm_core
    lotm_lua
    Catch2::Catch2
)

target_compile_features(lotm_lua_tests PRIVATE cxx_std_20)

target_compile_options(lotm_lua_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

# Map (.map)
add_executable(lotm_map_tests
    cpp/main.cpp
    cpp/map/test_refpack.cpp
    cpp/map/test_map_chunks.cpp
    cpp/map/test_map_world_scripts.cpp
    cpp/map/test_map_terrain.cpp
)

target_link_libraries(lotm_map_tests PRIVATE
    lotm_core
    lotm_map
    Catch2::Catch2
)

target_compile_features(lotm_map_tests PRIVATE cxx_std_20)

target_compile_options(lotm_map_tests PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

include(CTest)
include(Catch)
catch_discover_tests(lotm_core_tests)
catch_discover_tests(lotm_big_tests)
catch_discover_tests(lotm_ini_tests)
catch_discover_tests(lotm_strings_tests)
catch_discover_tests(lotm_lua_tests)
catch_discover_tests(lotm_map_tests)
