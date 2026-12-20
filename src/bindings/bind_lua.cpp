/**
 * @file src/bindings/bind_lua.cpp
 * @brief Binding SAGE Lua 4.0 and extensible dialect engine features into lotm._core.lua.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/vector.h>

#include "lua_warnings.hpp"
#include "py_utils.hpp"

#include <core/path_utils.hpp>
#include <lua/ast.hpp>
#include <lua/dialect.hpp>
#include <lua/exceptions.hpp>
#include <lua/formatter.hpp>
#include <lua/linter.hpp>
#include <lua/options.hpp>
#include <lua/sage_api.hpp>

#include <cstddef>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace lotm::python {

    namespace {

        using lotm::core::to_utf8;

        struct LuaDialectInfo {
            lotm::lua::LuaDialectId id{ lotm::lua::DEFAULT_LUA_DIALECT };
            std::string version{};
            std::string display_name{};
            std::vector<std::string> aliases{};

            [[nodiscard]] bool operator==(const LuaDialectInfo&) const = default;
        };

        [[nodiscard]] std::vector<LuaDialectInfo> build_dialect_infos() {
            std::vector<LuaDialectInfo> out;
            const auto dialects = lotm::lua::registered_dialects();
            out.reserve(dialects.size());
            for (const lotm::lua::LuaDialectProfile* profile : dialects) {
                LuaDialectInfo info;
                info.id = profile->id;
                info.version = std::string{ profile->version };
                info.display_name = std::string{ profile->display_name };
                info.aliases.reserve(profile->aliases.size());
                for (const std::string_view alias : profile->aliases) {
                    info.aliases.emplace_back(alias);
                }
                out.push_back(std::move(info));
            }
            return out;
        }

        [[nodiscard]] std::vector<lotm::lua::SageApiSpec> copy_sage_api_specs() {
            const auto specs = lotm::lua::sage_api_functions();
            return std::vector<lotm::lua::SageApiSpec>(specs.begin(), specs.end());
        }

    } // namespace

    void register_lua_bindings(nb::module_& m) {
        auto sub = m.def_submodule("lua", "SAGE engine Lua 4.0 and extensible dialect engine");

        nb::exception<lotm::lua::LuaError> exc_lua(sub, "LuaError", PyExc_ValueError);
        nb::exception<lotm::lua::LuaParseError>(sub, "LuaParseError", exc_lua);
        nb::exception<lotm::lua::LuaIoError>(sub, "LuaIoError", exc_lua);
        nb::exception<lotm::lua::LuaSecurityError>(sub, "LuaSecurityError", exc_lua);

        sub.attr("LuaScriptWarning") = nb::borrow<nb::object>(get_or_create_lua_script_warning());
        sub.attr("EncodeResult") = m.attr("EncodeResult");
        sub.attr("EncodingError") = m.attr("EncodingError");

        sub.attr("LEVEL_INDENT") = std::string{ lotm::lua::LEVEL_INDENT };
        sub.attr("MAX_LUA_DEPTH") = lotm::lua::MAX_LUA_DEPTH;
        sub.attr("MAX_LUA_SCRIPT_SIZE") = lotm::lua::MAX_LUA_SCRIPT_SIZE;
        sub.attr("SAGE_API_VARIADIC") = lotm::lua::SAGE_API_VARIADIC;
        sub.attr("DEFAULT_LUA_VERSION") = std::string{
            lotm::lua::get_dialect_profile(lotm::lua::DEFAULT_LUA_DIALECT).version
        };

        nb::enum_<lotm::lua::LuaDialectId>(
            sub, "LuaDialect", "Registered Lua language version dialect profile"
        )
            .value("Lua40", lotm::lua::LuaDialectId::Lua40, "Lua 4.0 (4.0.1) embedded in EA SAGE (BFME2 / RotWK)");

        nb::enum_<lotm::lua::SageApiParamKind>(
            sub, "SageApiParamKind", "Semantic category for a SAGE Lua hook primary string argument"
        )
            .value("Any", lotm::lua::SageApiParamKind::Any)
            .value("AnimState", lotm::lua::SageApiParamKind::AnimState)
            .value("TransitionState", lotm::lua::SageApiParamKind::TransitionState)
            .value("SubObject", lotm::lua::SageApiParamKind::SubObject)
            .value("Upgrade", lotm::lua::SageApiParamKind::Upgrade)
            .value("AudioEvent", lotm::lua::SageApiParamKind::AudioEvent)
            .value("ModelCondition", lotm::lua::SageApiParamKind::ModelCondition)
            .value("ObjectStatus", lotm::lua::SageApiParamKind::ObjectStatus)
            .value("SpecialPower", lotm::lua::SageApiParamKind::SpecialPower)
            .value("WeaponName", lotm::lua::SageApiParamKind::WeaponName)
            .value("ScriptAction", lotm::lua::SageApiParamKind::ScriptAction)
            .value("ScriptCondition", lotm::lua::SageApiParamKind::ScriptCondition)
            .value("StringLiteral", lotm::lua::SageApiParamKind::StringLiteral);

        nb::class_<LuaDialectInfo>(
            sub, "LuaDialectInfo", "Metadata describing a registered Lua dialect version profile"
        )
            .def_ro("id", &LuaDialectInfo::id, "LuaDialect enum identifier")
            .def_ro("version", &LuaDialectInfo::version, "Canonical version string (e.g. '4.0')")
            .def_ro("display_name", &LuaDialectInfo::display_name, "Human-readable dialect label")
            .def_ro("aliases", &LuaDialectInfo::aliases, "Recognised version and game aliases")
            .def("__eq__", [](const LuaDialectInfo& self, const LuaDialectInfo& other) {
                return self == other;
            })
            .def("__repr__", [](const LuaDialectInfo& self) {
                return "<LuaDialectInfo version='" + self.version + "' display_name='" + self.display_name + "'>";
            });

        nb::class_<lotm::lua::SageApiSpec>(
            sub, "SageApiSpec", "Compile-time arity and argument metadata for a SAGE engine Lua hook"
        )
            .def_prop_ro("name", [](const lotm::lua::SageApiSpec& self) { return std::string{ self.name }; },
                "Exact case-sensitive SAGE engine function name")
            .def_ro("min_args", &lotm::lua::SageApiSpec::min_args, "Minimum accepted argument count")
            .def_ro("max_args", &lotm::lua::SageApiSpec::max_args, "Maximum accepted argument count (SAGE_API_VARIADIC if unbounded)")
            .def_ro("primary_param_kind", &lotm::lua::SageApiSpec::primary_param_kind, "Semantic category of the primary string parameter")
            .def_ro("primary_param_index", &lotm::lua::SageApiSpec::primary_param_index, "0-based index of the primary string parameter")
            .def_ro("requires_string_arg", &lotm::lua::SageApiSpec::requires_string_arg, "True when the primary argument should be a string")
            .def("__repr__", [](const lotm::lua::SageApiSpec& self) {
                return "<SageApiSpec name='" + std::string{ self.name } + "' min_args=" +
                    std::to_string(self.min_args) + ">";
            });

        nb::class_<lotm::lua::LuaDiagnostic>(
            sub, "LuaDiagnostic", "Structured Lua validation, dialect-compatibility, or linting diagnostic"
        )
            .def_ro("message", &lotm::lua::LuaDiagnostic::message, "Human-readable diagnostic description")
            .def_prop_ro("severity", [](const lotm::lua::LuaDiagnostic& self) {
                return std::string{ lotm::lua::diagnostic_severity_label(self.severity) };
            }, "Diagnostic severity ('error' or 'warning')")
            .def_ro("line", &lotm::lua::LuaDiagnostic::line, "1-based source line number")
            .def_ro("column", &lotm::lua::LuaDiagnostic::column, "1-based source column number")
            .def_ro("code", &lotm::lua::LuaDiagnostic::code, "Machine-readable diagnostic code")
            .def("__eq__", [](const lotm::lua::LuaDiagnostic& self, const lotm::lua::LuaDiagnostic& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaDiagnostic& self) {
                return "<LuaDiagnostic severity='" +
                    std::string{ lotm::lua::diagnostic_severity_label(self.severity) } +
                    "' code='" + self.code + "' line=" + std::to_string(self.line) +
                    " column=" + std::to_string(self.column) + ">";
            });

        nb::class_<lotm::lua::LuaFormatOptions>(
            sub, "LuaFormatOptions", "Configurable formatting rules for SAGE Lua script serialisation"
        )
            .def("__init__", [](lotm::lua::LuaFormatOptions* t,
                std::string indent,
                bool expand_single_line_blocks,
                bool normalize_operator_spacing,
                bool normalize_comments,
                bool coalesce_blank_lines,
                bool allow_ini_comments,
                nb::handle dialect) {
                    const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                    new (t) lotm::lua::LuaFormatOptions{
                        std::move(indent),
                        expand_single_line_blocks,
                        normalize_operator_spacing,
                        normalize_comments,
                        coalesce_blank_lines,
                        allow_ini_comments,
                        resolved
                    };
                },
                nb::arg("indent") = std::string{ lotm::lua::LEVEL_INDENT },
                nb::arg("expand_single_line_blocks") = true,
                nb::arg("normalize_operator_spacing") = true,
                nb::arg("normalize_comments") = false,
                nb::arg("coalesce_blank_lines") = false,
                nb::arg("allow_ini_comments") = false,
                nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT)
            .def_static("canonical", [](std::string indent, bool allow_ini_comments, nb::handle dialect) {
                return lotm::lua::LuaFormatOptions::canonical(
                    std::move(indent),
                    allow_ini_comments,
                    resolve_py_lua_dialect(dialect)
                );
                },
                nb::kw_only(),
                nb::arg("indent") = std::string{ lotm::lua::LEVEL_INDENT },
                nb::arg("allow_ini_comments") = false,
                nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
                "Returns a LuaFormatOptions preset enabling all Lua style normalisation rules")
            .def_rw("indent", &lotm::lua::LuaFormatOptions::indent, "Indentation unit per nesting level")
            .def_rw("expand_single_line_blocks", &lotm::lua::LuaFormatOptions::expand_single_line_blocks,
                "Split single-line control blocks into multi-line indented blocks")
            .def_rw("normalize_operator_spacing", &lotm::lua::LuaFormatOptions::normalize_operator_spacing,
                "Normalise spacing around binary operators, commas, and parentheses")
            .def_rw("normalize_comments", &lotm::lua::LuaFormatOptions::normalize_comments,
                "Normalise spacing after comment markers (--, ;, //)")
            .def_rw("coalesce_blank_lines", &lotm::lua::LuaFormatOptions::coalesce_blank_lines,
                "Collapse runs of multiple consecutive blank lines to a single blank line")
            .def_rw("allow_ini_comments", &lotm::lua::LuaFormatOptions::allow_ini_comments,
                "Treat ';' and '//' outside strings as SAGE INI line comments")
            .def_prop_rw("dialect",
                [](const lotm::lua::LuaFormatOptions& self) { return self.dialect; },
                [](lotm::lua::LuaFormatOptions& self, nb::handle val) {
                    self.dialect = resolve_py_lua_dialect(val);
                },
                "Target Lua language dialect profile")
            .def("__eq__", [](const lotm::lua::LuaFormatOptions& self, const lotm::lua::LuaFormatOptions& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaFormatOptions& self) {
                auto b = [](bool v) { return v ? "True" : "False"; };
                return "<LuaFormatOptions expand_single_line_blocks=" + std::string{ b(self.expand_single_line_blocks) } +
                    " normalize_operator_spacing=" + std::string{ b(self.normalize_operator_spacing) } +
                    " normalize_comments=" + std::string{ b(self.normalize_comments) } +
                    " coalesce_blank_lines=" + std::string{ b(self.coalesce_blank_lines) } +
                    " allow_ini_comments=" + std::string{ b(self.allow_ini_comments) } +
                    " dialect='" + std::string{ lotm::lua::get_dialect_profile(self.dialect).version } + "'>";
            });

        nb::class_<lotm::lua::LuaFormatResult>(
            sub, "LuaFormatResult", "Deterministic Lua formatting output with error-fallback metadata"
        )
            .def_ro("formatted_text", &lotm::lua::LuaFormatResult::formatted_text, "Formatted or raw fallback Lua source")
            .def_ro("diagnostics", &lotm::lua::LuaFormatResult::diagnostics, "Lexical, structural, and compatibility diagnostics")
            .def_ro("had_errors", &lotm::lua::LuaFormatResult::had_errors, "True when formatting fell back non-destructively due to errors")
            .def("__eq__", [](const lotm::lua::LuaFormatResult& self, const lotm::lua::LuaFormatResult& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaFormatResult& self) {
                return "<LuaFormatResult had_errors=" + std::string(self.had_errors ? "True" : "False") +
                    " diagnostics=" + std::to_string(self.diagnostics.size()) + ">";
            });

        nb::class_<lotm::lua::LuaLintOptions>(
            sub, "LuaLintOptions", "Configurable options for static Lua linting and SAGE API analysis"
        )
            .def("__init__", [](lotm::lua::LuaLintOptions* t,
                bool allow_ini_comments,
                nb::handle dialect,
                std::vector<std::string> allowed_globals,
                bool check_unused_locals,
                bool check_shadowed_locals,
                bool check_unreachable_code,
                bool check_sage_api,
                bool check_unknown_globals) {
                    new (t) lotm::lua::LuaLintOptions{
                        allow_ini_comments,
                        resolve_py_lua_dialect(dialect),
                        std::move(allowed_globals),
                        check_unused_locals,
                        check_shadowed_locals,
                        check_unreachable_code,
                        check_sage_api,
                        check_unknown_globals
                    };
                },
                nb::arg("allow_ini_comments") = false,
                nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
                nb::arg("allowed_globals") = std::vector<std::string>{},
                nb::arg("check_unused_locals") = true,
                nb::arg("check_shadowed_locals") = true,
                nb::arg("check_unreachable_code") = true,
                nb::arg("check_sage_api") = true,
                nb::arg("check_unknown_globals") = false)
            .def_rw("allow_ini_comments", &lotm::lua::LuaLintOptions::allow_ini_comments)
            .def_prop_rw("dialect",
                [](const lotm::lua::LuaLintOptions& self) { return self.dialect; },
                [](lotm::lua::LuaLintOptions& self, nb::handle val) {
                    self.dialect = resolve_py_lua_dialect(val);
                })
            .def_rw("allowed_globals", &lotm::lua::LuaLintOptions::allowed_globals)
            .def_rw("check_unused_locals", &lotm::lua::LuaLintOptions::check_unused_locals)
            .def_rw("check_shadowed_locals", &lotm::lua::LuaLintOptions::check_shadowed_locals)
            .def_rw("check_unreachable_code", &lotm::lua::LuaLintOptions::check_unreachable_code)
            .def_rw("check_sage_api", &lotm::lua::LuaLintOptions::check_sage_api)
            .def_rw("check_unknown_globals", &lotm::lua::LuaLintOptions::check_unknown_globals)
            .def("__eq__", [](const lotm::lua::LuaLintOptions& self, const lotm::lua::LuaLintOptions& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaLintOptions& self) {
                return "<LuaLintOptions dialect='" +
                    std::string{ lotm::lua::get_dialect_profile(self.dialect).version } +
                    "' allow_ini_comments=" + std::string(self.allow_ini_comments ? "True" : "False") + ">";
            });

        nb::class_<lotm::lua::LuaStringArg>(
            sub, "LuaStringArg", "Captured string literal argument inside a Lua function call"
        )
            .def_ro("arg_index", &lotm::lua::LuaStringArg::arg_index, "0-based argument position")
            .def_ro("value", &lotm::lua::LuaStringArg::value, "Decoded string literal value")
            .def_ro("line", &lotm::lua::LuaStringArg::line, "1-based source line number")
            .def_ro("column", &lotm::lua::LuaStringArg::column, "1-based source column number")
            .def_ro("byte_offset", &lotm::lua::LuaStringArg::byte_offset, "Byte offset in UTF-8 source")
            .def_ro("byte_length", &lotm::lua::LuaStringArg::byte_length, "Byte length including quote delimiters")
            .def("__eq__", [](const lotm::lua::LuaStringArg& self, const lotm::lua::LuaStringArg& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaStringArg& self) {
                return "<LuaStringArg arg_index=" + std::to_string(self.arg_index) +
                    " value='" + self.value + "'>";
            });

        nb::class_<lotm::lua::LuaCallSite>(
            sub, "LuaCallSite", "Extracted Lua function call site with argument metadata"
        )
            .def_ro("callee", &lotm::lua::LuaCallSite::callee, "Invoked function or method name")
            .def_ro("string_args", &lotm::lua::LuaCallSite::string_args, "Captured string literal arguments")
            .def_ro("arg_count", &lotm::lua::LuaCallSite::arg_count, "Total argument count")
            .def_ro("line", &lotm::lua::LuaCallSite::line, "1-based call start line")
            .def_ro("column", &lotm::lua::LuaCallSite::column, "1-based call start column")
            .def_ro("byte_offset", &lotm::lua::LuaCallSite::byte_offset, "Call start byte offset")
            .def_ro("byte_length", &lotm::lua::LuaCallSite::byte_length, "Call span byte length")
            .def("__eq__", [](const lotm::lua::LuaCallSite& self, const lotm::lua::LuaCallSite& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaCallSite& self) {
                return "<LuaCallSite callee='" + self.callee + "' arg_count=" +
                    std::to_string(self.arg_count) + " line=" + std::to_string(self.line) + ">";
            });

        nb::class_<lotm::lua::LuaFunctionInfo>(
            sub, "LuaFunctionInfo", "Extracted Lua function declaration metadata"
        )
            .def_ro("name", &lotm::lua::LuaFunctionInfo::name, "Function name (empty for anonymous functions)")
            .def_ro("params", &lotm::lua::LuaFunctionInfo::params, "Ordered parameter names")
            .def_ro("is_local", &lotm::lua::LuaFunctionInfo::is_local, "True if declared with 'local function'")
            .def_ro("is_vararg", &lotm::lua::LuaFunctionInfo::is_vararg, "True if parameter list ends with '...'")
            .def_ro("start_line", &lotm::lua::LuaFunctionInfo::start_line, "1-based opening line")
            .def_ro("end_line", &lotm::lua::LuaFunctionInfo::end_line, "1-based closing 'end' line (0 if unclosed)")
            .def("__eq__", [](const lotm::lua::LuaFunctionInfo& self, const lotm::lua::LuaFunctionInfo& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaFunctionInfo& self) {
                return "<LuaFunctionInfo name='" + self.name + "' params=" +
                    std::to_string(self.params.size()) + " line=" + std::to_string(self.start_line) + ">";
            });

        nb::class_<lotm::lua::LuaLocalInfo>(
            sub, "LuaLocalInfo", "Extracted local variable, parameter, or loop-variable declaration"
        )
            .def_ro("name", &lotm::lua::LuaLocalInfo::name, "Declared local identifier name")
            .def_ro("line", &lotm::lua::LuaLocalInfo::line, "1-based declaration line")
            .def_ro("column", &lotm::lua::LuaLocalInfo::column, "1-based declaration column")
            .def_ro("scope_depth", &lotm::lua::LuaLocalInfo::scope_depth, "0-based enclosing block scope depth")
            .def_ro("is_param", &lotm::lua::LuaLocalInfo::is_param, "True when declared as a function parameter")
            .def("__eq__", [](const lotm::lua::LuaLocalInfo& self, const lotm::lua::LuaLocalInfo& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaLocalInfo& self) {
                return "<LuaLocalInfo name='" + self.name + "' line=" + std::to_string(self.line) + ">";
            });

        nb::class_<lotm::lua::LuaDocument>(
            sub, "LuaDocument", "Parsed structural representation of a SAGE Lua script or BeginScript block"
        )
            .def_rw("name", &lotm::lua::LuaDocument::name, "Logical script path or source name")
            .def_prop_rw("source",
                [](const lotm::lua::LuaDocument& self) { return self.source; },
                [](lotm::lua::LuaDocument& self, std::string new_source) {
                    nb::gil_scoped_release release;
                    self.set_source(std::move(new_source), false);
                },
                "UTF-8 Lua source text (assigning automatically re-parses structural metadata)")
            .def_ro("source_encoding", &lotm::lua::LuaDocument::source_encoding, "Detected source character encoding")
            .def_prop_ro("source_line_ending",
                [](const lotm::lua::LuaDocument& self) {
                    return std::string{ lotm::core::line_ending_str(self.source_line_ending) };
                },
                "Dominant source line ending detected during parsing ('\\r\\n' or '\\n')")
            .def_ro("has_bom", &lotm::lua::LuaDocument::has_bom,
                "True when the parsed source began with a UTF-8 or UTF-16 Byte Order Mark")
            .def_ro("has_trailing_newline", &lotm::lua::LuaDocument::has_trailing_newline,
                "True when the parsed source ended with a trailing newline")
            .def_ro("dialect", &lotm::lua::LuaDocument::dialect, "Active LuaDialect profile")
            .def_ro("allow_ini_comments", &lotm::lua::LuaDocument::allow_ini_comments,
                "True when SAGE INI ';' and '//' comments are enabled")
            .def_ro("functions", &lotm::lua::LuaDocument::functions, "Extracted function declarations")
            .def_ro("calls", &lotm::lua::LuaDocument::calls, "Extracted function call sites")
            .def_ro("locals", &lotm::lua::LuaDocument::locals, "Extracted local declarations")
            .def_ro("globals", &lotm::lua::LuaDocument::globals, "Deduplicated global identifier references")
            .def_ro("diagnostics", &lotm::lua::LuaDocument::diagnostics, "Lexical, structural, and compatibility diagnostics")
            .def_prop_ro("has_errors", &lotm::lua::LuaDocument::has_errors,
                "True if any diagnostic has severity 'error'")
            .def("clone", &lotm::lua::LuaDocument::clone, "Returns a deep copy of this LuaDocument")
            .def("set_source", [](lotm::lua::LuaDocument& self, std::string new_source, bool strict) {
                nb::gil_scoped_release release;
                self.set_source(std::move(new_source), strict);
                },
                nb::arg("new_source"),
                nb::arg("strict") = false,
                "Replaces source text with strong exception safety and refreshes extracted metadata")
            .def("reparse", [](lotm::lua::LuaDocument& self, bool strict) {
                nb::gil_scoped_release release;
                self.reparse(strict);
                },
                nb::arg("strict") = false,
                "Re-parses the current source text to refresh functions, calls, locals, globals, and diagnostics")
            .def("print", [](const lotm::lua::LuaDocument& self,
                const std::optional<lotm::lua::LuaFormatOptions>& options) {
                    nb::gil_scoped_release release;
                    return self.print(options);
                },
                nb::arg("options") = nb::none(),
                "Returns source verbatim when options is None, or formats deterministically with options")
            .def("to_bytes", [](const lotm::lua::LuaDocument& self,
                const std::optional<lotm::lua::LuaFormatOptions>& options,
                std::optional<std::string_view> encoding,
                std::optional<std::string_view> line_ending,
                bool strict_encoding,
                bool preserve_trailing_newline) {
                    const auto parsed_le = parse_py_line_ending(line_ending);
                    nb::gil_scoped_release release;
                    return self.to_bytes(
                        options,
                        encoding,
                        parsed_le,
                        strict_encoding,
                        preserve_trailing_newline
                    );
                },
                nb::arg("options") = nb::none(),
                nb::kw_only(),
                nb::arg("encoding") = nb::none(),
                nb::arg("line_ending") = nb::none(),
                nb::arg("strict_encoding") = true,
                nb::arg("preserve_trailing_newline") = true,
                "Serializes and encodes the Lua document into raw bytes preserving source encoding, BOM, and line endings")
            .def("__eq__", [](const lotm::lua::LuaDocument& self, const lotm::lua::LuaDocument& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::lua::LuaDocument& self) {
                return "<LuaDocument name='" + self.name + "' functions=" +
                    std::to_string(self.functions.size()) + " calls=" +
                    std::to_string(self.calls.size()) + " diagnostics=" +
                    std::to_string(self.diagnostics.size()) + ">";
            });

        nb::class_<lotm::lua::LuaParser>(sub, "LuaParser", "Iterative zero-copy parser for SAGE Lua files and scripts")
            .def_static("parse_file", [](const std::filesystem::path& file_path,
                bool strict,
                std::optional<std::string_view> file_content,
                bool allow_ini_comments,
                nb::handle dialect,
                std::optional<Py_ssize_t> max_bytes) {
                    const std::string path_str = to_utf8(file_path);
                    const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                    const auto limit = parse_py_max_bytes(max_bytes, lotm::lua::MAX_LUA_SCRIPT_SIZE);
                    nb::gil_scoped_release release;
                    return lotm::lua::LuaParser::parse_file(path_str, strict, file_content, allow_ini_comments, resolved, limit);
                },
                nb::arg("file_path"),
                nb::arg("strict") = false,
                nb::arg("file_content") = nb::none(),
                nb::arg("allow_ini_comments") = false,
                nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Parses a standalone .lua file from disk or an in-memory string")
            .def_static("parse_string", [](std::string_view source,
                std::string_view source_name,
                bool strict,
                bool allow_ini_comments,
                nb::handle dialect) {
                    const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                    nb::gil_scoped_release release;
                    return lotm::lua::LuaParser::parse_string(source, source_name, strict, allow_ini_comments, resolved);
                },
                nb::arg("source"),
                nb::arg("source_name") = "<script>",
                nb::arg("strict") = false,
                nb::arg("allow_ini_comments") = true,
                nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
                "Parses an inline Lua script string (defaults to allow_ini_comments=True for BeginScript)");

        sub.def("parse_lua_buffer", [](const std::filesystem::path& file_path,
            nb::object file_buffer,
            bool strict,
            bool allow_ini_comments,
            nb::handle dialect,
            std::optional<Py_ssize_t> max_bytes) {
                const std::string path_str = to_utf8(file_path);
                const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                const auto limit = parse_py_max_bytes(max_bytes, lotm::lua::MAX_LUA_SCRIPT_SIZE);
                ScopedPyBuffer py_buf(file_buffer);
                nb::gil_scoped_release release;
                return lotm::lua::LuaParser::parse_buffer(path_str, py_buf.as_span(), strict, allow_ini_comments, resolved, limit);
            },
            nb::arg("file_path"),
            nb::arg("file_buffer"),
            nb::arg("strict") = false,
            nb::arg("allow_ini_comments") = false,
            nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
            nb::kw_only(),
            nb::arg("max_bytes") = nb::none(),
            "Parses a .lua file directly from a Python Buffer Protocol object zero-copy");

        sub.def("available_dialects", &build_dialect_infos,
            "Returns metadata for all registered Lua dialect version profiles");

        sub.def("resolve_dialect", [](nb::handle dialect) {
            return resolve_py_lua_dialect(dialect);
            },
            nb::arg("dialect"),
            "Resolves a LuaDialect enum or version/alias string to its canonical LuaDialect");

        sub.def("sage_api_functions", &copy_sage_api_specs,
            "Returns the compile-time registry of known SAGE engine Lua hooks");

        sub.def("find_sage_api_function", [](std::string_view name) -> std::optional<lotm::lua::SageApiSpec> {
            if (const auto* spec = lotm::lua::find_sage_api_function(name)) {
                return *spec;
            }
            return std::nullopt;
            },
            nb::arg("name"),
            "Looks up a SAGE engine Lua hook specification by exact case-sensitive name");

        sub.def("format_lua", [](std::string_view source,
            const std::optional<lotm::lua::LuaFormatOptions>& options,
            std::size_t base_indent_level) {
                const lotm::lua::LuaFormatOptions opts = options.value_or(lotm::lua::LuaFormatOptions{});
                nb::gil_scoped_release release;
                return lotm::lua::format_lua(source, opts, base_indent_level);
            },
            nb::arg("source"),
            nb::arg("options") = nb::none(),
            nb::arg("base_indent_level") = 0,
            "Formats Lua source deterministically, falling back non-destructively on errors");

        sub.def("validate_lua", [](std::string_view source,
            bool allow_ini_comments,
            nb::handle dialect) {
                const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                nb::gil_scoped_release release;
                return lotm::lua::validate_lua(source, allow_ini_comments, resolved);
            },
            nb::arg("source"),
            nb::arg("allow_ini_comments") = false,
            nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
            "Validates Lua lexical, structural, and dialect-compatibility rules");

        sub.def("lint_lua", [](std::string_view source,
            const std::optional<lotm::lua::LuaLintOptions>& options) {
                const lotm::lua::LuaLintOptions opts = options.value_or(lotm::lua::LuaLintOptions{});
                nb::gil_scoped_release release;
                return lotm::lua::lint_lua(source, opts);
            },
            nb::arg("source"),
            nb::arg("options") = nb::none(),
            "Runs lexical, structural, dialect-compatibility, and static SAGE API linting");

        sub.def("minify_lua", [](std::string_view source,
            bool allow_ini_comments,
            nb::handle dialect) {
                const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                nb::gil_scoped_release release;
                return lotm::lua::minify_lua(source, allow_ini_comments, resolved);
            },
            nb::arg("source"),
            nb::arg("allow_ini_comments") = false,
            nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
            "Strips comments and non-semantic whitespace for compact release archive packing");

        sub.def("rename_string_argument", [](std::string_view source,
            const std::vector<std::string>& function_names,
            std::string_view old_value,
            std::string_view new_value,
            bool allow_ini_comments,
            nb::handle dialect) {
                const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                std::vector<std::string_view> fn_views;
                fn_views.reserve(function_names.size());
                for (const std::string& fn : function_names) {
                    fn_views.emplace_back(fn);
                }
                nb::gil_scoped_release release;
                return lotm::lua::rename_string_argument(
                    source, fn_views, old_value, new_value, allow_ini_comments, resolved
                );
            },
            nb::arg("source"),
            nb::arg("function_names"),
            nb::arg("old_value"),
            nb::arg("new_value"),
            nb::arg("allow_ini_comments") = false,
            nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
            "Replaces matching string literal arguments in target function calls using exact lexer byte offsets");

        sub.def("rename_symbol", [](std::string_view source,
            std::string_view old_name,
            std::string_view new_name,
            bool allow_ini_comments,
            nb::handle dialect) {
                const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(dialect);
                nb::gil_scoped_release release;
                return lotm::lua::rename_symbol(source, old_name, new_name, allow_ini_comments, resolved);
            },
            nb::arg("source"),
            nb::arg("old_name"),
            nb::arg("new_name"),
            nb::arg("allow_ini_comments") = false,
            nb::arg("dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
            "Renames identifier symbol tokens using exact lexer byte offsets without touching strings, comments, or fields");
    }

} // namespace lotm::python

