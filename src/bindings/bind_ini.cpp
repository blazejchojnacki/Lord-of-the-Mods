/**
 * @file src/bindings/bind_ini.cpp
 * @brief Binding .INI and .INC configuration parser features
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/variant.h>
#include <nanobind/stl/vector.h>

#include "lua_warnings.hpp"
#include "py_utils.hpp"
#include <core/path_utils.hpp>
#include <ini/exceptions.hpp>
#include <ini/lexer.hpp>
#include <ini/parser.hpp>
#include <ini/schema.hpp>

#include <cstddef>
#include <cstdint>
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
        using lotm::core::utf8_to_path;

        [[nodiscard]] const void* extract_ast_node_ptr(nb::handle item) {
            if (nb::isinstance<lotm::ini::ConstructLevel>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::ConstructLevel&>(item));
            }
            if (nb::isinstance<lotm::ini::StatementNode>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::StatementNode&>(item));
            }
            if (nb::isinstance<lotm::ini::CommentNode>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::CommentNode&>(item));
            }
            if (nb::isinstance<lotm::ini::IncludeNode>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::IncludeNode&>(item));
            }
            if (nb::isinstance<lotm::ini::DefineNode>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::DefineNode&>(item));
            }
            if (nb::isinstance<lotm::ini::ScriptNode>(item)) {
                return static_cast<const void*>(&nb::cast<const lotm::ini::ScriptNode&>(item));
            }
            throw nb::type_error(
                "Expected an INI AST node (ConstructLevel, StatementNode, CommentNode, IncludeNode, DefineNode, or ScriptNode)."
            );
        }

        [[nodiscard]] std::vector<std::string> extract_query_arg_patterns(const nb::args& args) {
            std::vector<std::string> owned;
            owned.reserve(args.size());
            for (nb::handle item : args) {
                if (!nb::isinstance<nb::str>(item)) {
                    throw nb::type_error("find_block()/find_all() argument patterns must be str instances.");
                }
                owned.push_back(nb::cast<std::string>(item));
            }
            return owned;
        }

        [[nodiscard]] std::vector<std::string_view> make_string_views(const std::vector<std::string>& owned) {
            std::vector<std::string_view> views;
            views.reserve(owned.size());
            for (const std::string& s : owned) {
                views.emplace_back(s);
            }
            return views;
        }

        void keep_destination_alive_for_subtree(nb::handle moved_node, nb::handle destination) {
            if (!nb::isinstance<lotm::ini::ConstructLevel>(moved_node)) {
                return;
            }
            const auto& root = nb::cast<const lotm::ini::ConstructLevel&>(moved_node);
            std::vector<const lotm::ini::ConstructLevel*> stack;
            stack.push_back(&root);

            while (!stack.empty()) {
                const lotm::ini::ConstructLevel* current = stack.back();
                stack.pop_back();
                for (const lotm::ini::AstNode& child : current->items) {
                    std::visit([&](const auto& concrete) {
                        nb::object proxy = nb::find(&concrete);
                        if (proxy.is_valid()) {
                            nb::keep_alive_obj(proxy, destination);
                        }
                        if constexpr (std::is_same_v<std::decay_t<decltype(concrete)>, lotm::ini::ConstructLevel>) {
                            stack.push_back(&concrete);
                        }
                        }, child);
                }
            }
        }

        template <typename ContainerT>
        void bind_ast_query_methods(nb::class_<ContainerT>& cls) {
            cls.def("find_block", [](ContainerT& self,
                std::string_view delimiter,
                const nb::args& args,
                std::optional<std::string_view> property,
                bool recursive) -> lotm::ini::ConstructLevel* {
                    const std::vector<std::string> owned_patterns = extract_query_arg_patterns(args);
                    const std::vector<std::string_view> pattern_views = make_string_views(owned_patterns);
                    return self.find_block(delimiter, pattern_views, property, recursive);
                },
                nb::arg("delimiter"),
                nb::arg("args"),
                nb::kw_only(),
                nb::arg("property") = nb::none(),
                nb::arg("recursive") = false,
                nb::rv_policy::reference_internal,
                "Finds the unique ConstructLevel matching delimiter, unordered arg glob patterns, and optional property; raises IniAmbiguousMatchError if multiple blocks match")
                .def("find_all", [](nb::handle self,
                    std::string_view delimiter,
                    const nb::args& args,
                    std::optional<std::string_view> property,
                    bool recursive) {
                        const std::vector<std::string> owned_patterns = extract_query_arg_patterns(args);
                        const std::vector<std::string_view> pattern_views = make_string_views(owned_patterns);
                        auto& obj = nb::cast<ContainerT&>(self);
                        return make_ptr_reference_list(self, obj.find_all(delimiter, pattern_views, property, recursive));
                    },
                    nb::arg("delimiter"),
                    nb::arg("args"),
                    nb::kw_only(),
                    nb::arg("property") = nb::none(),
                    nb::arg("recursive") = false,
                    "Finds all ConstructLevel blocks matching delimiter, unordered arg glob patterns, and optional property")
                .def("get_value", [](const ContainerT& self, std::string_view key, std::optional<std::string> default_val) {
                auto found = self.get_value(key);
                return found.has_value() ? found : default_val;
                    },
                    nb::arg("key"),
                    nb::arg("default") = nb::none(),
                    "Returns the last matching property value (SAGE override precedence) or default")
                .def("get_all_values", &ContainerT::get_all_values,
                    nb::arg("key"),
                    "Returns all matching property values in document order")
                .def("set_value", &ContainerT::set_value,
                    nb::arg("key"),
                    nb::arg("value"),
                    "Updates the last matching property in-place (preserving formatting and comments) or appends a new statement")
                .def("remove_value", &ContainerT::remove_value,
                    nb::arg("key"),
                    nb::kw_only(),
                    nb::arg("all_occurrences") = false,
                    "Removes the last (or all) matching property statements")
                .def("remove", [](ContainerT& self, const lotm::ini::ConstructLevel& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single ConstructLevel node from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const lotm::ini::StatementNode& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single StatementNode from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const lotm::ini::CommentNode& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single CommentNode from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const lotm::ini::IncludeNode& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single IncludeNode from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const lotm::ini::DefineNode& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single DefineNode from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const lotm::ini::ScriptNode& target) {
                return self.remove(target);
                    },
                    nb::arg("target"),
                    "Removes a single ScriptNode from this subtree by exact C++ object identity")
                .def("remove", [](ContainerT& self, const nb::sequence& targets) {
                if (nb::isinstance<nb::str>(targets) ||
                    nb::isinstance<nb::bytes>(targets) ||
                    nb::isinstance<nb::bytearray>(targets) ||
                    nb::isinstance<lotm::ini::ConstructFile>(targets)) {
                    throw nb::type_error("remove() expects AST node reference(s) from find_block()/find_all(), not str/bytes/bytearray/ConstructFile.");
                }
                std::vector<const void*> ptrs;
                ptrs.reserve(nb::len(targets));
                for (nb::handle item : targets) {
                    ptrs.push_back(extract_ast_node_ptr(item));
                }
                return self.remove_by_ptrs(ptrs);
                    },
                    nb::arg("targets"),
                    "Removes all matching AST node references from this subtree by exact C++ object identity and returns the count removed")
                .def("move_to", [](ContainerT& self,
                    nb::handle node,
                    nb::handle destination_handle,
                    std::optional<Py_ssize_t> index) {
                        const void* ptr = extract_ast_node_ptr(node);
                        if (nb::isinstance<lotm::ini::ConstructFile>(destination_handle)) {
                            auto& destination = nb::cast<lotm::ini::ConstructFile&>(destination_handle);
                            const std::size_t pos = index.has_value()
                                ? normalize_py_insert_index(*index, destination.size())
                                : destination.size();
                            self.move_to(ptr, destination, pos);
                            keep_destination_alive_for_subtree(node, destination_handle);
                            return;
                        }
                        if (nb::isinstance<lotm::ini::ConstructLevel>(destination_handle)) {
                            auto& destination = nb::cast<lotm::ini::ConstructLevel&>(destination_handle);
                            const std::size_t pos = index.has_value()
                                ? normalize_py_insert_index(*index, destination.size())
                                : destination.size();
                            self.move_to(ptr, destination, pos);
                            keep_destination_alive_for_subtree(node, destination_handle);
                            return;
                        }
                        throw nb::type_error("move_to() destination must be a ConstructFile or ConstructLevel.");
                    },
                    nb::arg("node"),
                    nb::arg("destination"),
                    nb::arg("index") = nb::none(),
                    nb::keep_alive<2, 3>(),
                    "Moves an AST node from this container's subtree into destination ConstructFile or ConstructLevel without copying");
        }

    } // namespace

    void register_ini_bindings(nb::module_& m) {
        auto sub = m.def_submodule("ini", "SAGE engine INI and INC configuration handling");

        nb::exception<lotm::ini::IniError> exc_ini(sub, "IniError", PyExc_ValueError);
        nb::exception<lotm::ini::IniParseError>(sub, "IniParseError", exc_ini);
        nb::exception<lotm::ini::IniIoError>(sub, "IniIoError", exc_ini);
        nb::exception<lotm::ini::IniSecurityError>(sub, "IniSecurityError", exc_ini);
        nb::exception<lotm::ini::IniAmbiguousMatchError>(sub, "IniAmbiguousMatchError", exc_ini);

        sub.attr("LuaScriptWarning") = nb::borrow<nb::object>(get_or_create_lua_script_warning());
        sub.attr("EncodeResult") = m.attr("EncodeResult");
        sub.attr("EncodingError") = m.attr("EncodingError");

        nb::enum_<lotm::ini::Arity>(sub, "Arity", "Expected argument count constraint for a block header delimiter rule")
            .value("Zero", lotm::ini::Arity::Zero, "Expects 0 header arguments")
            .value("One", lotm::ini::Arity::One, "Expects 1 header argument")
            .value("Two", lotm::ini::Arity::Two, "Expects 2 header arguments")
            .value("Any", lotm::ini::Arity::Any, "Accepts any number of header arguments");

        sub.attr("LEVEL_INDENT") = std::string{ lotm::ini::LEVEL_INDENT };
        sub.attr("MAX_INI_DEPTH") = lotm::ini::MAX_INI_DEPTH;
        sub.attr("MAX_INI_FILE_SIZE") = lotm::ini::MAX_INI_FILE_SIZE;
        sub.attr("SAGE_MAX_BLOCK_NAME_LEN") = lotm::ini::SAGE_MAX_BLOCK_NAME_LEN;
        sub.attr("SAGE_MAX_IDENTIFIER_LEN") = lotm::ini::SAGE_MAX_IDENTIFIER_LEN;
        sub.attr("DEFAULT_END") = std::string{ lotm::ini::DEFAULT_END };

        nb::class_<lotm::ini::ChildDelimiterSpec>(
            sub, "ChildDelimiterSpec", "Structured metadata for a permitted child delimiter rule under a DelimiterGroup"
        )
            .def_ro("raw_token", &lotm::ini::ChildDelimiterSpec::raw_token, "Raw schema rule string (e.g. 'Draw =', '= OVERRIDE')")
            .def_ro("delimiter", &lotm::ini::ChildDelimiterSpec::delimiter, "Normalized delimiter keyword without leading/trailing '=' or arity hints")
            .def_ro("expects_equals", &lotm::ini::ChildDelimiterSpec::expects_equals, "True if the rule canonically expects '=' in the block header")
            .def_ro("is_structured_value", &lotm::ini::ChildDelimiterSpec::is_structured_value, "True for '= <Keyword>' structured-value blocks")
            .def_ro("arity", &lotm::ini::ChildDelimiterSpec::arity, "Expected header argument count constraint")
            .def_ro("is_optional_wrapper", &lotm::ini::ChildDelimiterSpec::is_optional_wrapper, "True if this delimiter belongs to an optional wrapper schema level")
            .def("__eq__", [](const lotm::ini::ChildDelimiterSpec& self, const lotm::ini::ChildDelimiterSpec& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::ini::ChildDelimiterSpec& self) {
                return "<ChildDelimiterSpec raw_token='" + self.raw_token + "' delimiter='" + self.delimiter + "'>";
            });

        nb::class_<lotm::ini::DelimiterGroup>(
            sub, "DelimiterGroup", "Immutable handle to a pre-compiled schema group of delimiter levels"
        )
            .def(nb::init<>(), "Creates an empty DelimiterGroup")
            .def(nb::init<const std::vector<std::vector<std::string>>&, const std::vector<std::size_t>&, std::string_view>(),
                nb::arg("levels"),
                nb::arg("optional_levels") = std::vector<std::size_t>{},
                nb::arg("name") = "",
                "Prevalidates and compiles a sequence of delimiter string levels, optional level indices, and optional name into an immutable DelimiterGroup")
            .def_static("from_builtin", &lotm::ini::DelimiterGroup::from_builtin,
                nb::arg("group_index"),
                "Returns a zero-copy handle to a built-in INI/INC schema group by index")
            .def_static("builtin_count", &lotm::ini::DelimiterGroup::builtin_count,
                "Returns the total number of built-in INI/INC delimiter groups")
            .def_prop_ro("name", &lotm::ini::DelimiterGroup::name,
                "Canonical PascalCase schema name, or empty string for unnamed custom or empty groups")
            .def_prop_ro("is_static", &lotm::ini::DelimiterGroup::is_static,
                "True if backed directly by compile-time .rodata schema tables")
            .def_prop_ro("schema_index", &lotm::ini::DelimiterGroup::schema_index,
                "Built-in INI/INC group index, or None for custom or empty groups")
            .def_prop_ro("optional_levels", &lotm::ini::DelimiterGroup::optional_levels,
                "Sorted list of schema level indices marked as optional wrappers")
            .def("is_optional_level", &lotm::ini::DelimiterGroup::is_optional_level,
                nb::arg("schema_index"),
                "Returns True if the given schema level index is an optional wrapper level")
            .def("mandatory_depth_of", &lotm::ini::DelimiterGroup::mandatory_depth_of,
                nb::arg("schema_index"),
                "Counts mandatory (non-optional) levels strictly preceding schema_index")
            .def("first_schema_index_for_depth", &lotm::ini::DelimiterGroup::first_schema_index_for_depth,
                nb::arg("logical_depth"),
                "Returns the smallest schema level index mapping to logical_depth, or len(self) if none")
            .def("can_nest", [](const lotm::ini::DelimiterGroup& self,
                std::string_view parent_delimiter,
                std::string_view child_delimiter,
                std::optional<Py_ssize_t> level) {
                    std::optional<std::size_t> level_idx;
                    if (level.has_value()) {
                        if (*level < 0) {
                            return false;
                        }
                        level_idx = static_cast<std::size_t>(*level);
                    }
                    return self.can_nest(parent_delimiter, child_delimiter, level_idx);
                },
                nb::arg("parent_delimiter"),
                nb::arg("child_delimiter"),
                nb::kw_only(),
                nb::arg("level") = nb::none(),
                "Returns True if child_delimiter can appear directly inside parent_delimiter under this schema")
            .def("allowed_children", [](const lotm::ini::DelimiterGroup& self,
                std::optional<std::string_view> parent_delimiter,
                std::optional<Py_ssize_t> level) {
                    std::optional<std::size_t> level_idx;
                    if (level.has_value()) {
                        if (*level < 0) {
                            return std::vector<std::string>{};
                        }
                        level_idx = static_cast<std::size_t>(*level);
                    }
                    return self.allowed_children(parent_delimiter, level_idx);
                },
                nb::arg("parent_delimiter") = nb::none(),
                nb::kw_only(),
                nb::arg("level") = nb::none(),
                "Returns raw schema delimiter strings permitted directly inside parent_delimiter (or at level / L0)")
            .def("allowed_child_specs", [](const lotm::ini::DelimiterGroup& self,
                std::optional<std::string_view> parent_delimiter,
                std::optional<Py_ssize_t> level) {
                    std::optional<std::size_t> level_idx;
                    if (level.has_value()) {
                        if (*level < 0) {
                            return std::vector<lotm::ini::ChildDelimiterSpec>{};
                        }
                        level_idx = static_cast<std::size_t>(*level);
                    }
                    return self.allowed_child_specs(parent_delimiter, level_idx);
                },
                nb::arg("parent_delimiter") = nb::none(),
                nb::kw_only(),
                nb::arg("level") = nb::none(),
                "Returns structured ChildDelimiterSpec metadata for child blocks permitted directly inside parent_delimiter (or at level / L0)")
            .def("to_list", &lotm::ini::DelimiterGroup::to_strings,
                "Materializes all compiled levels as a nested list of raw delimiter strings")
            .def("__len__", &lotm::ini::DelimiterGroup::size)
            .def("__getitem__", [](const lotm::ini::DelimiterGroup& self, Py_ssize_t index) {
            const std::size_t idx = normalize_py_index(index, self.size());
            const auto level = self[idx];
            std::vector<std::string> out;
            out.reserve(level.size());
            for (const auto& rule : level) {
                out.emplace_back(rule.raw);
            }
            return out;
                }, nb::arg("index"), "Returns the list of raw delimiter strings at the given nesting level")
            .def("__iter__", [](const lotm::ini::DelimiterGroup& self) {
            return nb::cast(self.to_strings()).attr("__iter__")();
                }, "Iterates over nesting levels as lists of raw delimiter strings")
            .def("__eq__", [](const lotm::ini::DelimiterGroup& self, const lotm::ini::DelimiterGroup& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::DelimiterGroup& self) {
            std::string out = "<DelimiterGroup";
            if (!self.name().empty()) {
                out += " name='" + std::string{ self.name() } + "'";
            }
            out += " origin='";
            switch (self.origin()) {
            case lotm::ini::SchemaOrigin::Empty:
                out += "empty";
                break;
            case lotm::ini::SchemaOrigin::BuiltinIni:
                out += "builtin";
                break;
            case lotm::ini::SchemaOrigin::Custom:
                out += "custom";
                break;
            }
            out += "'";
            if (const auto idx = self.schema_index(); idx.has_value()) {
                out += " index=" + std::to_string(*idx);
            }
            out += " levels=" + std::to_string(self.size());
            if (const auto opt = self.optional_levels(); !opt.empty()) {
                out += " optional=[";
                for (std::size_t i = 0; i < opt.size(); ++i) {
                    if (i > 0) {
                        out += ", ";
                    }
                    out += std::to_string(opt[i]);
                }
                out += "]";
            }
            out += ">";
            return out;
                });

        nb::class_<lotm::ini::IniFormatOptions>(sub, "IniFormatOptions", "Configurable serialization rules for INI/INC AST printing and formatting")
            .def("__init__", [](lotm::ini::IniFormatOptions* t,
                std::string indent,
                bool enforce_equals,
                bool normalize_end_tokens,
                bool normalize_header_spacing,
                bool normalize_statement_equals,
                bool normalize_comments,
                bool coalesce_blank_lines,
                bool format_scripts,
                std::optional<lotm::lua::LuaFormatOptions> lua_options,
                bool preserve_trailing_newline) {
                    new (t) lotm::ini::IniFormatOptions{
                        std::move(indent),
                        enforce_equals,
                        normalize_end_tokens,
                        normalize_header_spacing,
                        normalize_statement_equals,
                        normalize_comments,
                        coalesce_blank_lines,
                        format_scripts,
                        std::move(lua_options),
                        preserve_trailing_newline
                    };
                },
                nb::arg("indent") = std::string{ lotm::ini::LEVEL_INDENT },
                nb::arg("enforce_equals") = false,
                nb::arg("normalize_end_tokens") = false,
                nb::arg("normalize_header_spacing") = false,
                nb::arg("normalize_statement_equals") = false,
                nb::arg("normalize_comments") = false,
                nb::arg("coalesce_blank_lines") = false,
                nb::arg("format_scripts") = false,
                nb::arg("lua_options") = nb::none(),
                nb::arg("preserve_trailing_newline") = false)
            .def_static("canonical", &lotm::ini::IniFormatOptions::canonical,
                nb::kw_only(),
                nb::arg("indent") = std::string{ lotm::ini::LEVEL_INDENT },
                "Returns an IniFormatOptions preset enabling all INI/INC style normalization rules, including embedded script formatting")
            .def_rw("indent", &lotm::ini::IniFormatOptions::indent, "Indentation string per nesting level")
            .def_rw("enforce_equals", &lotm::ini::IniFormatOptions::enforce_equals,
                "Emit canonical '=' for delimiters that canonically expect '='")
            .def_rw("normalize_end_tokens", &lotm::ini::IniFormatOptions::normalize_end_tokens,
                "Normalize End/END/end to 'End' and endscript to 'EndScript'")
            .def_rw("normalize_header_spacing", &lotm::ini::IniFormatOptions::normalize_header_spacing,
                "Collapse redundant internal whitespace in block and script headers")
            .def_rw("normalize_statement_equals", &lotm::ini::IniFormatOptions::normalize_statement_equals,
                "Normalize spacing around '=' in key-value statements to 'Key = Value'")
            .def_rw("normalize_comments", &lotm::ini::IniFormatOptions::normalize_comments,
                "Normalize comment prefixes ('//' or ';') to canonical '; '")
            .def_rw("coalesce_blank_lines", &lotm::ini::IniFormatOptions::coalesce_blank_lines,
                "Collapse runs of multiple consecutive blank lines into a single blank line")
            .def_rw("format_scripts", &lotm::ini::IniFormatOptions::format_scripts,
                "Format embedded BeginScript Lua bodies using lotm.lua")
            .def_rw("lua_options", &lotm::ini::IniFormatOptions::lua_options,
                "Optional LuaFormatOptions override for embedded BeginScript formatting (None inherits INI indent, comment, and blank-line settings)")
            .def_rw("preserve_trailing_newline", &lotm::ini::IniFormatOptions::preserve_trailing_newline,
                "Preserve original EOF trailing-newline state instead of emitting an extra blank line at EOF")
            .def("__eq__", [](const lotm::ini::IniFormatOptions& self, const lotm::ini::IniFormatOptions& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::IniFormatOptions& self) {
            auto b = [](bool v) { return v ? "True" : "False"; };
            return "<IniFormatOptions enforce_equals=" + std::string{ b(self.enforce_equals) } +
                " normalize_end_tokens=" + std::string{ b(self.normalize_end_tokens) } +
                " normalize_header_spacing=" + std::string{ b(self.normalize_header_spacing) } +
                " normalize_statement_equals=" + std::string{ b(self.normalize_statement_equals) } +
                " normalize_comments=" + std::string{ b(self.normalize_comments) } +
                " coalesce_blank_lines=" + std::string{ b(self.coalesce_blank_lines) } +
                " format_scripts=" + std::string{ b(self.format_scripts) } +
                " preserve_trailing_newline=" + std::string{ b(self.preserve_trailing_newline) } + ">";
                });

        nb::class_<lotm::ini::IniDiagnostic>(sub, "IniDiagnostic",
            "Structured AST validation or repair diagnostic for a SAGE .ini/.inc document")
            .def_ro("message", &lotm::ini::IniDiagnostic::message, "Human-readable diagnostic description")
            .def_prop_ro("severity", [](const lotm::ini::IniDiagnostic& self) {
            return std::string{ lotm::ini::diagnostic_severity_label(self.severity) };
                }, "Diagnostic severity ('error' or 'warning')")
            .def_ro("line", &lotm::ini::IniDiagnostic::line, "1-based source line number (0 for synthetic nodes)")
            .def_ro("column", &lotm::ini::IniDiagnostic::column, "1-based source column number")
            .def_ro("code", &lotm::ini::IniDiagnostic::code, "Machine-readable diagnostic code")
            .def("__eq__", [](const lotm::ini::IniDiagnostic& self, const lotm::ini::IniDiagnostic& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::IniDiagnostic& self) {
            return "<IniDiagnostic code='" + self.code + "' severity='" +
                std::string{ lotm::ini::diagnostic_severity_label(self.severity) } +
                "' line=" + std::to_string(self.line) + " column=" + std::to_string(self.column) + ">";
                });

        nb::class_<lotm::ini::CommentNode>(sub, "CommentNode", "Represents a standalone or block-internal comment")
            .def("__init__", [](lotm::ini::CommentNode* t, std::string text) {
            new (t) lotm::ini::CommentNode{ std::move(text), 0, 0 };
                }, nb::arg("text") = "")
            .def_rw("text", &lotm::ini::CommentNode::text, "Raw comment text")
            .def_ro("source_line", &lotm::ini::CommentNode::source_line, "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::ini::CommentNode::source_end_line, "1-based closing source line (0 for synthetic nodes)")
            .def("clone", &lotm::ini::CommentNode::clone, "Returns a copy of this CommentNode")
            .def("__eq__", [](const lotm::ini::CommentNode& self, const lotm::ini::CommentNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::CommentNode& self) {
            return "<CommentNode text='" + self.text + "'>";
                });

        nb::class_<lotm::ini::StatementNode>(sub, "StatementNode", "Represents a standard property assignment or value line")
            .def("__init__", [](lotm::ini::StatementNode* t, std::string text, std::string comment) {
            new (t) lotm::ini::StatementNode{ std::move(text), std::move(comment), 0 };
                }, nb::arg("text") = "", nb::arg("comment") = "")
            .def_rw("text", &lotm::ini::StatementNode::text, "Code statement text")
            .def_rw("comment", &lotm::ini::StatementNode::comment, "Optional inline comment")
            .def_prop_ro("key", [](const lotm::ini::StatementNode& self) { return std::string{ self.key() }; },
                "Parsed leading property key token (empty if statement text is blank)")
            .def_prop_ro("value", [](const lotm::ini::StatementNode& self) { return std::string{ self.value() }; },
                "Parsed property value text following key and optional '='")
            .def_prop_ro("has_equals", &lotm::ini::StatementNode::has_equals,
                "True if the statement uses an '=' separator between key and value")
            .def_ro("source_line", &lotm::ini::StatementNode::source_line, "1-based source line (0 for synthetic nodes)")
            .def("clone", &lotm::ini::StatementNode::clone, "Returns a copy of this StatementNode")
            .def("set_key_value", &lotm::ini::StatementNode::set_key_value,
                nb::arg("key"),
                nb::arg("value"),
                nb::kw_only(),
                nb::arg("has_equals") = nb::none(),
                "Mutates key and value in-place while preserving separator style when has_equals is None")
            .def("__eq__", [](const lotm::ini::StatementNode& self, const lotm::ini::StatementNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::StatementNode& self) {
            return "<StatementNode text='" + self.text + "'>";
                });

        nb::class_<lotm::ini::IncludeNode>(sub, "IncludeNode", "Represents a #include preprocessor directive")
            .def("__init__", [](lotm::ini::IncludeNode* t, std::string raw_path, std::string comment) {
            new (t) lotm::ini::IncludeNode{ std::move(raw_path), std::move(comment), 0 };
                }, nb::arg("raw_path") = "", nb::arg("comment") = "")
            .def_rw("raw_path", &lotm::ini::IncludeNode::raw_path, "Raw path token as written in the file")
            .def_rw("comment", &lotm::ini::IncludeNode::comment, "Optional inline comment")
            .def_prop_ro("clean_path", &lotm::ini::IncludeNode::clean_path,
                "Normalized path with surrounding quotes stripped and forward slashes")
            .def_ro("source_line", &lotm::ini::IncludeNode::source_line, "1-based source line (0 for synthetic nodes)")
            .def("clone", &lotm::ini::IncludeNode::clone, "Returns a copy of this IncludeNode")
            .def("__eq__", [](const lotm::ini::IncludeNode& self, const lotm::ini::IncludeNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::IncludeNode& self) {
            return "<IncludeNode raw_path='" + self.raw_path + "'>";
                });

        nb::class_<lotm::ini::DefineNode>(sub, "DefineNode", "Represents a #define preprocessor macro directive")
            .def("__init__", [](lotm::ini::DefineNode* t, std::string text, std::string comment) {
            new (t) lotm::ini::DefineNode{ std::move(text), std::move(comment), 0 };
                }, nb::arg("text") = "", nb::arg("comment") = "")
            .def_rw("text", &lotm::ini::DefineNode::text, "Macro definition text")
            .def_rw("comment", &lotm::ini::DefineNode::comment, "Optional inline comment")
            .def_ro("source_line", &lotm::ini::DefineNode::source_line, "1-based source line (0 for synthetic nodes)")
            .def("clone", &lotm::ini::DefineNode::clone, "Returns a copy of this DefineNode")
            .def("__eq__", [](const lotm::ini::DefineNode& self, const lotm::ini::DefineNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::DefineNode& self) {
            return "<DefineNode text='" + self.text + "'>";
                });

        nb::class_<lotm::ini::ScriptNode>(sub, "ScriptNode", "Represents an opaque embedded script block (BeginScript ... EndScript)")
            .def("__init__", [](lotm::ini::ScriptNode* t,
                std::string name,
                std::string identifier,
                std::string comment,
                std::string header_comment,
                std::string end_token,
                std::string end_comment,
                std::vector<std::string> content) {
                    new (t) lotm::ini::ScriptNode(
                        std::move(name),
                        std::move(identifier),
                        std::move(comment),
                        std::move(header_comment),
                        std::move(end_token),
                        std::move(end_comment),
                        std::move(content)
                    );
                },
                nb::arg("name") = "BeginScript",
                nb::arg("identifier") = "",
                nb::arg("comment") = "",
                nb::arg("header_comment") = "",
                nb::arg("end_token") = "EndScript",
                nb::arg("end_comment") = "",
                nb::arg("content") = std::vector<std::string>{})
            .def_prop_rw("name",
                [](const lotm::ini::ScriptNode& self) { return self.name; },
                [](lotm::ini::ScriptNode& self, std::string val) {
                    lotm::ini::validate_sage_bounds(val, self.identifier);
                    self.name = std::move(val);
                },
                "Opening script keyword")
            .def_prop_rw("identifier",
                [](const lotm::ini::ScriptNode& self) { return self.identifier; },
                [](lotm::ini::ScriptNode& self, std::string val) {
                    lotm::ini::validate_sage_bounds(self.name, val);
                    self.identifier = std::move(val);
                },
                "Optional script identifier")
            .def_rw("comment", &lotm::ini::ScriptNode::comment, "Leading comment block")
            .def_rw("header_comment", &lotm::ini::ScriptNode::header_comment, "Inline comment on the opening line")
            .def_rw("end_token", &lotm::ini::ScriptNode::end_token, "Closing script keyword")
            .def_rw("end_comment", &lotm::ini::ScriptNode::end_comment, "Inline comment on the closing line")
            .def_rw("content", &lotm::ini::ScriptNode::content, "Raw script body lines")
            .def_ro("source_line", &lotm::ini::ScriptNode::source_line, "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::ini::ScriptNode::source_end_line, "1-based closing source line (0 for synthetic or unclosed nodes)")
            .def("clone", &lotm::ini::ScriptNode::clone, "Returns a copy of this ScriptNode")
            .def("update", &lotm::ini::ScriptNode::update,
                nb::kw_only(),
                nb::arg("name") = nb::none(),
                nb::arg("identifier") = nb::none(),
                nb::arg("comment") = nb::none(),
                nb::arg("header_comment") = nb::none(),
                nb::arg("end_token") = nb::none(),
                nb::arg("end_comment") = nb::none(),
                nb::arg("content") = nb::none(),
                "Atomically validates SAGE bounds and updates one or more ScriptNode fields in-place")
            .def("print", [](const lotm::ini::ScriptNode& self,
                int level,
                std::string_view file_type,
                const std::optional<lotm::ini::IniFormatOptions>& options) {
                    const lotm::ini::IniFormatOptions opts = options.value_or(lotm::ini::IniFormatOptions{});
                    std::vector<std::string> script_warnings;
                    std::string rendered;
                    {
                        nb::gil_scoped_release release;
                        rendered = self.print(level, file_type, opts, "", &script_warnings);
                    }
                    emit_lua_warnings(script_warnings, 1);
                    return rendered;
                },
                nb::arg("level") = 0,
                nb::arg("file_type") = ".ini",
                nb::arg("options") = nb::none(),
                "Serializes the script block with consistent indentation")
            .def("__eq__", [](const lotm::ini::ScriptNode& self, const lotm::ini::ScriptNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::ScriptNode& self) {
            return "<ScriptNode name='" + self.name + "' identifier='" + self.identifier +
                "' lines=" + std::to_string(self.content.size()) + ">";
                });

        auto cls_construct_level = nb::class_<lotm::ini::ConstructLevel>(
            sub, "ConstructLevel", "Represents an inner block or defined object within a SAGE configuration file"
        );
        cls_construct_level
            .def("__init__", [](lotm::ini::ConstructLevel* t,
                std::string delimiter,
                std::vector<std::string> args,
                std::string property,
                bool has_equals,
                std::string comment,
                std::string header_comment,
                std::string end_token,
                std::string end_comment,
                bool expects_equals) {
                    new (t) lotm::ini::ConstructLevel(
                        std::move(delimiter),
                        std::move(args),
                        std::move(property),
                        has_equals,
                        std::move(comment),
                        std::move(header_comment),
                        std::move(end_token),
                        std::move(end_comment),
                        expects_equals
                    );
                },
                nb::arg("delimiter") = "",
                nb::arg("args") = std::vector<std::string>{},
                nb::arg("property") = "",
                nb::arg("has_equals") = false,
                nb::arg("comment") = "",
                nb::arg("header_comment") = "",
                nb::arg("end_token") = "",
                nb::arg("end_comment") = "",
                nb::arg("expects_equals") = false)
            .def_prop_rw("property",
                [](const lotm::ini::ConstructLevel& self) { return self.property; },
                [](lotm::ini::ConstructLevel& self, std::string val) {
                    lotm::ini::validate_construct_level_bounds(val, self.delimiter, self.args);
                    self.property = std::move(val);
                },
                "LHS property key for StructuredValue blocks, or empty string for ConstructClass blocks")
            .def_prop_rw("delimiter",
                [](const lotm::ini::ConstructLevel& self) { return self.delimiter; },
                [](lotm::ini::ConstructLevel& self, std::string val) {
                    lotm::ini::validate_construct_level_bounds(self.property, val, self.args);
                    self.delimiter = std::move(val);
                },
                "Block delimiter keyword without '=' (e.g. 'Object', 'Draw', 'FCurve')")
            .def_rw("has_equals", &lotm::ini::ConstructLevel::has_equals, "True if '=' was written in the block header")
            .def_prop_rw("args",
                [](const lotm::ini::ConstructLevel& self) { return self.args; },
                [](lotm::ini::ConstructLevel& self, std::vector<std::string> val) {
                    lotm::ini::validate_construct_level_bounds(self.property, self.delimiter, val);
                    self.args = std::move(val);
                },
                "Ordered quote-aware block header argument tokens")
            .def_rw("comment", &lotm::ini::ConstructLevel::comment, "Leading comment block")
            .def_rw("header_comment", &lotm::ini::ConstructLevel::header_comment, "Inline comment on the header line")
            .def_rw("end_token", &lotm::ini::ConstructLevel::end_token, "Closing keyword (End, END, end)")
            .def_rw("end_comment", &lotm::ini::ConstructLevel::end_comment, "Inline comment on the closing line")
            .def_rw("expects_equals", &lotm::ini::ConstructLevel::expects_equals,
                "Rule metadata indicating whether '=' is canonically expected when args are present")
            .def_ro("expected_arity", &lotm::ini::ConstructLevel::expected_arity,
                "Rule metadata recording the schema's expected header argument arity")
            .def_ro("source_line", &lotm::ini::ConstructLevel::source_line,
                "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::ini::ConstructLevel::source_end_line,
                "1-based closing source line (0 for synthetic or unclosed nodes)");

        bind_sequence_protocol<
            lotm::ini::ConstructLevel,
            lotm::ini::AstNode,
            &lotm::ini::ConstructLevel::items
        >(
            cls_construct_level,
            "items",
            "Child AST nodes contained in this block",
            "item",
            "Appends a child AST node to this block"
        );
        bind_ast_query_methods(cls_construct_level);

        cls_construct_level
            .def("clone", &lotm::ini::ConstructLevel::clone,
                "Returns a deep copy of this ConstructLevel and all nested children")
            .def("update", &lotm::ini::ConstructLevel::update,
                nb::kw_only(),
                nb::arg("delimiter") = nb::none(),
                nb::arg("args") = nb::none(),
                nb::arg("property") = nb::none(),
                nb::arg("has_equals") = nb::none(),
                nb::arg("comment") = nb::none(),
                nb::arg("header_comment") = nb::none(),
                nb::arg("end_token") = nb::none(),
                nb::arg("end_comment") = nb::none(),
                nb::arg("expects_equals") = nb::none(),
                nb::arg("expected_arity") = nb::none(),
                "Atomically validates SAGE bounds and updates one or more ConstructLevel fields in-place")
            .def("print", [](const lotm::ini::ConstructLevel& self,
                int level,
                std::string_view file_type,
                const std::optional<lotm::ini::IniFormatOptions>& options) {
                    const lotm::ini::IniFormatOptions opts = options.value_or(lotm::ini::IniFormatOptions{});
                    std::vector<std::string> script_warnings;
                    std::string rendered;
                    {
                        nb::gil_scoped_release release;
                        rendered = self.print(level, file_type, opts, "", &script_warnings);
                    }
                    emit_lua_warnings(script_warnings, 1);
                    return rendered;
                },
                nb::arg("level") = 0,
                nb::arg("file_type") = ".ini",
                nb::arg("options") = nb::none(),
                "Iteratively serializes this block and all nested children")
            .def("__eq__", [](const lotm::ini::ConstructLevel& self, const lotm::ini::ConstructLevel& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::ConstructLevel& self) {
            std::string out = "<ConstructLevel";
            if (!self.property.empty()) {
                out += " property='" + self.property + "'";
            }
            out += " delimiter='" + self.delimiter + "' args=[";
            for (std::size_t i = 0; i < self.args.size(); ++i) {
                if (i > 0) {
                    out += ", ";
                }
                out += "'" + self.args[i] + "'";
            }
            out += "] items=" + std::to_string(self.items.size()) + ">";
            return out;
                });

        auto cls_construct_file = nb::class_<lotm::ini::ConstructFile>(
            sub, "ConstructFile", "Root AST representation of a parsed SAGE .ini or .inc document"
        );
        cls_construct_file
            .def("__init__", [](lotm::ini::ConstructFile* t,
                const std::filesystem::path& name,
                bool strict,
                std::optional<std::string> file_content,
                nb::object max_bytes) {
                    std::string name_str = to_utf8(name);
                    const auto limit = parse_py_max_bytes(max_bytes, lotm::ini::MAX_INI_FILE_SIZE);
                    nb::gil_scoped_release release;
                    new (t) lotm::ini::ConstructFile(std::move(name_str), strict, std::move(file_content), limit);
                },
                nb::arg("name") = "",
                nb::arg("strict") = false,
                nb::arg("file_content") = nb::none(),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Initializes and parses a SAGE .ini or .inc configuration document")
            .def("__init__", [](lotm::ini::ConstructFile* t,
                const std::filesystem::path& name,
                std::vector<lotm::ini::DelimiterGroup> delimiters,
                int start_level,
                bool strict,
                std::optional<std::string> file_content,
                std::optional<std::size_t> active_group,
                nb::object max_bytes) {
                    std::string name_str = to_utf8(name);
                    const auto limit = parse_py_max_bytes(max_bytes, lotm::ini::MAX_INI_FILE_SIZE);
                    nb::gil_scoped_release release;
                    lotm::ini::ConstructFile tmp;
                    tmp.name = std::move(name_str);
                    tmp.delimiters = std::move(delimiters);
                    tmp.active_group = active_group;
                    tmp.start_level = start_level;
                    tmp.strict = strict;
                    tmp.file_content = std::move(file_content);
                    if (!tmp.name.empty() &&
                        (tmp.file_content.has_value() || std::filesystem::is_regular_file(utf8_to_path(tmp.name)))) {
                        tmp.construct_with_metadata(limit);
                    }
                    new (t) lotm::ini::ConstructFile(std::move(tmp));
                },
                nb::arg("name"),
                nb::arg("delimiters") = std::vector<lotm::ini::DelimiterGroup>{},
                nb::arg("start_level") = 0,
                nb::arg("strict") = false,
                nb::arg("file_content") = nb::none(),
                nb::arg("active_group") = nb::none(),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Initializes a ConstructFile with explicit metadata attributes")
            .def("__init__", [](lotm::ini::ConstructFile* t,
                const std::filesystem::path& name,
                bool strict,
                nb::object file_buffer,
                nb::object max_bytes) {
                    std::string name_str = to_utf8(name);
                    const auto limit = parse_py_max_bytes(max_bytes, lotm::ini::MAX_INI_FILE_SIZE);
                    ScopedPyBuffer py_buf(file_buffer);
                    nb::gil_scoped_release release;
                    new (t) lotm::ini::ConstructFile(std::move(name_str), strict, py_buf.as_span(), limit);
                },
                nb::arg("name"),
                nb::arg("strict"),
                nb::arg("file_buffer"),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Initializes and parses a configuration document from a Python memoryview or bytes buffer")
            .def_rw("name", &lotm::ini::ConstructFile::name, "File path or document name")
            .def_prop_ro("source_encoding",
                [](const lotm::ini::ConstructFile& self) { return self.source_encoding; },
                "Detected character encoding of the parsed source ('utf-8', 'utf-8-sig', 'cp1252', 'utf-16-le', 'utf-16-be')")
            .def_prop_ro("source_line_ending",
                [](const lotm::ini::ConstructFile& self) {
                    return std::string{ lotm::core::line_ending_str(self.source_line_ending) };
                },
                "Dominant source line ending detected during parsing ('\\r\\n' or '\\n')")
            .def_ro("has_bom", &lotm::ini::ConstructFile::has_bom,
                "True when the parsed source began with a UTF-8 or UTF-16 Byte Order Mark")
            .def_ro("has_trailing_newline", &lotm::ini::ConstructFile::has_trailing_newline,
                "True when the parsed source ended with a trailing newline")
            .def_rw("delimiters", &lotm::ini::ConstructFile::delimiters, "Active and observed schema delimiter groups")
            .def_rw("active_group", &lotm::ini::ConstructFile::active_group,
                "Index of the currently active DelimiterGroup in delimiters, or None")
            .def_rw("start_level", &lotm::ini::ConstructFile::start_level, "Recognized starting nesting depth")
            .def_rw("strict", &lotm::ini::ConstructFile::strict, "Whether to raise IniParseError on delimiter mismatches")
            .def_rw("file_content", &lotm::ini::ConstructFile::file_content, "Optional in-memory source buffer")
            .def_rw("current_level", &lotm::ini::ConstructFile::current_level, "Current parser nesting level")
            .def_rw("errors", &lotm::ini::ConstructFile::errors, "Accumulated non-strict parsing warnings and errors")
            .def_rw("warnings", &lotm::ini::ConstructFile::warnings, "Accumulated style warnings")
            .def("clone", &lotm::ini::ConstructFile::clone,
                "Returns a deep copy of this ConstructFile and all nested nodes")
            .def("construct", [](lotm::ini::ConstructFile& self, bool preserve_metadata) {
            nb::gil_scoped_release release;
            self.construct(preserve_metadata);
                },
                nb::arg("preserve_metadata") = false,
                "Parses or re-parses the document into its AST representation")
            .def("construct_with_metadata", [](lotm::ini::ConstructFile& self) {
            nb::gil_scoped_release release;
            self.construct_with_metadata();
                },
                "Parses or re-parses the document while preserving caller-supplied metadata");

        bind_sequence_protocol<
            lotm::ini::ConstructFile,
            lotm::ini::AstNode,
            &lotm::ini::ConstructFile::items
        >(
            cls_construct_file,
            "items",
            "Top-level AST nodes",
            "item",
            "Appends a top-level AST node to the document"
        );
        bind_ast_query_methods(cls_construct_file);

        cls_construct_file
            .def("validate_move", [](const lotm::ini::ConstructFile& self,
                nb::handle source_node,
                nb::handle target_parent,
                std::optional<Py_ssize_t> target_index) -> std::optional<std::string> {
                    const void* source_ptr = extract_ast_node_ptr(source_node);

                    const lotm::ini::ConstructLevel* target_lvl = nullptr;
                    if (target_parent.is_none()) {
                        target_lvl = nullptr;
                    }
                    else if (nb::isinstance<lotm::ini::ConstructFile>(target_parent)) {
                        const auto& target_file = nb::cast<const lotm::ini::ConstructFile&>(target_parent);
                        if (&target_file != &self) {
                            return std::string{ "Target parent does not belong to this ConstructFile." };
                        }
                        target_lvl = nullptr;
                    }
                    else if (nb::isinstance<lotm::ini::ConstructLevel>(target_parent)) {
                        target_lvl = &nb::cast<const lotm::ini::ConstructLevel&>(target_parent);
                    }
                    else {
                        throw nb::type_error("validate_move() target_parent must be a ConstructFile, ConstructLevel, or None.");
                    }

                    std::optional<std::size_t> idx_opt = std::nullopt;
                    if (target_index.has_value() && *target_index >= 0) {
                        idx_opt = static_cast<std::size_t>(*target_index);
                    }

                    nb::gil_scoped_release release;
                    return self.validate_move(source_ptr, target_lvl, idx_opt);
                },
                nb::arg("source_node"),
                nb::arg("target_parent").none(),
                nb::arg("target_index") = nb::none(),
                "Validates whether moving source_node under target_parent is legal, returning None if valid or an error reason string")
            .def("validate", [](const lotm::ini::ConstructFile& self,
                bool validate_scripts,
                nb::handle lua_dialect) {
                    const lotm::lua::LuaDialectId resolved = resolve_py_lua_dialect(lua_dialect);
                    nb::gil_scoped_release release;
                    return self.validate(validate_scripts, resolved);
                },
                nb::arg("validate_scripts") = true,
                nb::arg("lua_dialect") = lotm::lua::DEFAULT_LUA_DIALECT,
                "Validates the live AST iteratively (including embedded BeginScript Lua blocks by default) and returns structured IniDiagnostic findings")
            .def("repair", [](lotm::ini::ConstructFile& self, bool unsafe) {
            nb::gil_scoped_release release;
            return self.repair(unsafe);
                },
                nb::arg("unsafe") = false,
                "Applies non-destructive in-place AST repairs (pass unsafe=True to also comment out excess header tokens)")
            .def("print", [](const lotm::ini::ConstructFile& self,
                const std::optional<lotm::ini::IniFormatOptions>& options) {
                    const lotm::ini::IniFormatOptions opts = options.value_or(lotm::ini::IniFormatOptions{});
                    std::vector<std::string> script_warnings;
                    std::string rendered;
                    {
                        nb::gil_scoped_release release;
                        rendered = self.print(opts, &script_warnings);
                    }
                    emit_lua_warnings(script_warnings, 1);
                    return rendered;
                },
                nb::arg("options") = nb::none(),
                "Iteratively serializes the document back into formatted configuration text")
            .def("to_bytes", [](const lotm::ini::ConstructFile& self,
                const std::optional<lotm::ini::IniFormatOptions>& options,
                std::optional<std::string_view> encoding,
                std::optional<std::string_view> line_ending,
                bool strict_encoding,
                bool preserve_trailing_newline) {
                    const auto parsed_le = parse_py_line_ending(line_ending);
                    std::vector<std::string> script_warnings;
                    lotm::core::EncodeResult result;
                    {
                        nb::gil_scoped_release release;
                        result = self.to_bytes(
                            options,
                            encoding,
                            parsed_le,
                            strict_encoding,
                            preserve_trailing_newline,
                            &script_warnings
                        );
                    }
                    emit_lua_warnings(script_warnings, 1);
                    return result;
                },
                nb::arg("options") = nb::none(),
                nb::kw_only(),
                nb::arg("encoding") = nb::none(),
                nb::arg("line_ending") = nb::none(),
                nb::arg("strict_encoding") = true,
                nb::arg("preserve_trailing_newline") = true,
                "Serializes and encodes the configuration file into raw bytes preserving source encoding, BOM, and line endings")
            .def("__eq__", [](const lotm::ini::ConstructFile& self, const lotm::ini::ConstructFile& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::ini::ConstructFile& self) {
            return "<ConstructFile name='" + self.name + "' items=" + std::to_string(self.items.size()) +
                " errors=" + std::to_string(self.errors.size()) + ">";
                });

        sub.def("recognize_structure", [](const std::filesystem::path& file_path, std::optional<std::string_view> file_content) {
            const std::string path_str = to_utf8(file_path);
            nb::gil_scoped_release release;
            return lotm::ini::recognize_structure(path_str, file_content);
            },
            nb::arg("file_path"),
            nb::arg("file_content") = nb::none(),
            "Recognizes the delimiter group and starting nesting depth of a SAGE .ini or .inc file");

        sub.def("recognize_structure_buffer", [](const std::filesystem::path& file_path, nb::object file_buffer) {
            const std::string path_str = to_utf8(file_path);
            ScopedPyBuffer py_buf(file_buffer);
            std::string_view content_view(reinterpret_cast<const char*>(py_buf.view.buf), py_buf.view.len);
            nb::gil_scoped_release release;
            return lotm::ini::recognize_structure(path_str, content_view);
            },
            nb::arg("file_path"), nb::arg("file_buffer"),
            "Recognizes the delimiter group and starting nesting depth from a Python memoryview or bytes buffer");

        sub.def("validate_include", &lotm::ini::validate_include,
            nb::arg("node"),
            nb::arg("current_file"),
            nb::arg("virtual_root"),
            nb::call_guard<nb::gil_scoped_release>(),
            "Validates and resolves a #include directive path strictly within the virtual root jail");

        sub.def("load_file", [](const std::filesystem::path& full_path) {
            const std::string path_str = to_utf8(full_path);
            nb::gil_scoped_release release;
            return lotm::ini::load_file(path_str);
            },
            nb::arg("full_path"),
            "Loads and normalizes a structured (.ini, .inc) or raw (.txt) file");

        sub.def("scan_file_for_errors", [](const std::filesystem::path& file_path) {
            const std::string path_str = to_utf8(file_path);
            nb::gil_scoped_release release;
            return lotm::ini::scan_file_for_errors(path_str);
            },
            nb::arg("file_path"),
            "Parses a file in non-strict mode and returns any delimiter or level mismatch errors");
    }

} // namespace lotm::python
