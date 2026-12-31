/**
 * @file src/bindings/main.cpp
 * @brief Main nanobind entry point for lotm._core with deterministic submodule registration order.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>

namespace lotm::python {

    void register_core_bindings(nanobind::module_& m);
    void register_hash_bindings(nanobind::module_& m);
    void register_map_bindings(nanobind::module_& m);
    void register_big_bindings(nanobind::module_& m);
    void register_strings_bindings(nanobind::module_& m);
    void register_lua_bindings(nanobind::module_& m);
    void register_ini_bindings(nanobind::module_& m);

} // namespace lotm::python

NB_MODULE(_core, m) {
    // Register in strict dependency order so shared core types and `lotm._core.lua`
    // types/`LuaScriptWarning` are always initialized before downstream submodules reference them.
    lotm::python::register_core_bindings(m);
    lotm::python::register_hash_bindings(m);
    lotm::python::register_map_bindings(m);
    lotm::python::register_big_bindings(m);
    lotm::python::register_strings_bindings(m);
    lotm::python::register_lua_bindings(m);
    lotm::python::register_ini_bindings(m);
}
