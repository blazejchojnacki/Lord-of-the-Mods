# @file src/map/CMakeLists.txt
# @brief CMake for EA SAGE .map engine (lotm_map)
#
# Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
# Part of the Lord of the Mods (lotm) project.
# SPDX-License-Identifier: GPL-3.0-or-later

add_library(lotm_map STATIC
    refpack.cpp
    dict.cpp
    chunk.cpp
    references.cpp
    scripts.cpp
    world.cpp
    terrain.cpp
)

set_target_properties(lotm_map PROPERTIES
    POSITION_INDEPENDENT_CODE ON
    MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>"
)

target_compile_options(lotm_map PRIVATE
    $<$<CXX_COMPILER_ID:MSVC>:/W4 /permissive->
    $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-Wall -Wextra -Wpedantic>
)

target_include_directories(lotm_map PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/../../include
)

target_link_libraries(lotm_map PUBLIC lotm_core)
target_compile_features(lotm_map PUBLIC cxx_std_20)
