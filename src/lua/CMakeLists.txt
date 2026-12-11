# @file src/lua/CMakeLists.txt
# @brief CMake for SAGE Lua 4.0 and extensible dialect engine (lotm_lua)
#
# Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
# Part of the Lord of the Mods (lotm) project.
# SPDX-License-Identifier: GPL-3.0-or-later

add_library(lotm_lua STATIC
    lexer.cpp
    parser.cpp
    linter.cpp
    formatter.cpp
    refactor.cpp
)

set_target_properties(lotm_lua PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>"
)

target_compile_options(lotm_lua PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

target_include_directories(lotm_lua PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/../../include
)

target_link_libraries(lotm_lua PUBLIC lotm_core)
target_compile_features(lotm_lua PUBLIC cxx_std_20)
