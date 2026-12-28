/**
 * @file src/bindings/bind_strings.cpp
 * @brief Binding SAGE .str localization parser, AST, and serializer features
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/variant.h>
#include <nanobind/stl/vector.h>

#include "py_utils.hpp"
#include <core/path_utils.hpp>
#include <strings/exceptions.hpp>
#include <strings/str_ast.hpp>
#include <strings/str_parser.hpp>

#include <filesystem>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace lotm::python {

    namespace {

        using lotm::core::to_utf8;

    } // namespace

    void register_strings_bindings(nb::module_& m) {
        auto sub = m.def_submodule("strings", "SAGE engine .str localization handling");

        nb::exception<lotm::strings::StrError> exc_str(sub, "StrError", PyExc_ValueError);
        nb::exception<lotm::strings::StrParseError>(sub, "StrParseError", exc_str);
        nb::exception<lotm::strings::StrIoError>(sub, "StrIoError", exc_str);
        nb::exception<lotm::strings::StrSecurityError>(sub, "StrSecurityError", exc_str);
        nb::exception<lotm::strings::StrAmbiguousMatchError>(sub, "StrAmbiguousMatchError", exc_str);

        sub.attr("EncodeResult") = m.attr("EncodeResult");
        sub.attr("EncodingError") = m.attr("EncodingError");

        sub.attr("LEVEL_INDENT") = std::string{ lotm::strings::LEVEL_INDENT };
        sub.attr("DEFAULT_END") = std::string{ lotm::strings::DEFAULT_END };
        sub.attr("MAX_STR_FILE_SIZE") = lotm::strings::MAX_STR_FILE_SIZE;
        sub.attr("SAGE_MAX_BLOCK_NAME_LEN") = lotm::strings::SAGE_MAX_BLOCK_NAME_LEN;
        sub.attr("SAGE_MAX_IDENTIFIER_LEN") = lotm::strings::SAGE_MAX_IDENTIFIER_LEN;

        nb::class_<lotm::strings::StrFormatOptions>(
            sub, "StrFormatOptions", "Configurable serialization rules for SAGE .str localization files"
        )
            .def("__init__", [](lotm::strings::StrFormatOptions* t,
                std::string indent,
                bool normalize_end_tokens,
                bool normalize_header_spacing,
                bool normalize_comments,
                bool coalesce_blank_lines,
                bool preserve_trailing_newline) {
                    new (t) lotm::strings::StrFormatOptions{
                        std::move(indent),
                        normalize_end_tokens,
                        normalize_header_spacing,
                        normalize_comments,
                        coalesce_blank_lines,
                        preserve_trailing_newline
                    };
                },
                nb::arg("indent") = std::string{ lotm::strings::LEVEL_INDENT },
                nb::arg("normalize_end_tokens") = false,
                nb::arg("normalize_header_spacing") = false,
                nb::arg("normalize_comments") = false,
                nb::arg("coalesce_blank_lines") = false,
                nb::arg("preserve_trailing_newline") = false)
            .def_static("canonical", &lotm::strings::StrFormatOptions::canonical,
                nb::kw_only(),
                nb::arg("indent") = std::string{ lotm::strings::LEVEL_INDENT },
                "Returns a StrFormatOptions preset enabling all style normalization rules")
            .def_rw("indent", &lotm::strings::StrFormatOptions::indent, "Indentation string for entry body lines")
            .def_rw("normalize_end_tokens", &lotm::strings::StrFormatOptions::normalize_end_tokens,
                "Normalize End/END/end closing tokens to canonical 'End'")
            .def_rw("normalize_header_spacing", &lotm::strings::StrFormatOptions::normalize_header_spacing,
                "Collapse redundant whitespace in entry category and identifier headers")
            .def_rw("normalize_comments", &lotm::strings::StrFormatOptions::normalize_comments,
                "Normalize comment prefixes ('//' or ';') to canonical '; '")
            .def_rw("coalesce_blank_lines", &lotm::strings::StrFormatOptions::coalesce_blank_lines,
                "Collapse runs of multiple consecutive blank lines into a single blank line")
            .def_rw("preserve_trailing_newline", &lotm::strings::StrFormatOptions::preserve_trailing_newline,
                "Preserve original EOF trailing-newline state instead of emitting an extra blank line at EOF")
            .def("__eq__", [](const lotm::strings::StrFormatOptions& self, const lotm::strings::StrFormatOptions& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::strings::StrFormatOptions& self) {
            auto b = [](bool v) { return v ? "True" : "False"; };
            return "<StrFormatOptions normalize_end_tokens=" + std::string{ b(self.normalize_end_tokens) } +
                " normalize_header_spacing=" + std::string{ b(self.normalize_header_spacing) } +
                " normalize_comments=" + std::string{ b(self.normalize_comments) } +
                " coalesce_blank_lines=" + std::string{ b(self.coalesce_blank_lines) } +
                " preserve_trailing_newline=" + std::string{ b(self.preserve_trailing_newline) } + ">";
                });

        nb::class_<lotm::strings::StrDiagnostic>(
            sub, "StrDiagnostic", "Structured AST validation diagnostic for a SAGE .str localization document"
        )
            .def_ro("message", &lotm::strings::StrDiagnostic::message, "Human-readable diagnostic description")
            .def_prop_ro("severity", [](const lotm::strings::StrDiagnostic& self) {
                return std::string{ lotm::strings::diagnostic_severity_label(self.severity) };
            }, "Diagnostic severity ('error' or 'warning')")
            .def_ro("line", &lotm::strings::StrDiagnostic::line, "1-based source line number (0 for synthetic nodes)")
            .def_ro("column", &lotm::strings::StrDiagnostic::column, "1-based source column number")
            .def_ro("code", &lotm::strings::StrDiagnostic::code, "Machine-readable diagnostic code")
            .def("__eq__", [](const lotm::strings::StrDiagnostic& self, const lotm::strings::StrDiagnostic& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::strings::StrDiagnostic& self) {
                return "<StrDiagnostic code='" + self.code + "' severity='" +
                    std::string{ lotm::strings::diagnostic_severity_label(self.severity) } +
                    "' line=" + std::to_string(self.line) + " column=" + std::to_string(self.column) + ">";
            });

        nb::class_<lotm::strings::CommentNode>(sub, "CommentNode", "Represents a standalone or entry-internal comment")
            .def("__init__", [](lotm::strings::CommentNode* t, std::string text) {
                new (t) lotm::strings::CommentNode{ std::move(text), 0, 0 };
            }, nb::arg("text") = "")
            .def_rw("text", &lotm::strings::CommentNode::text, "Raw comment text")
            .def_ro("source_line", &lotm::strings::CommentNode::source_line, "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::strings::CommentNode::source_end_line, "1-based closing source line (0 for synthetic nodes)")
            .def("clone", &lotm::strings::CommentNode::clone, "Returns a copy of this CommentNode")
            .def("__eq__", [](const lotm::strings::CommentNode& self, const lotm::strings::CommentNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::strings::CommentNode& self) {
            return "<CommentNode text='" + self.text + "'>";
                });

        nb::class_<lotm::strings::StatementNode>(sub, "StatementNode", "Represents a localized string line or orphaned statement")
            .def("__init__", [](lotm::strings::StatementNode* t, std::string text, std::string comment) {
                new (t) lotm::strings::StatementNode{ std::move(text), std::move(comment), 0, 0 };
            }, nb::arg("text") = "", nb::arg("comment") = "")
            .def_rw("text", &lotm::strings::StatementNode::text, "Statement text")
            .def_rw("comment", &lotm::strings::StatementNode::comment, "Optional inline comment")
            .def_ro("source_line", &lotm::strings::StatementNode::source_line, "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::strings::StatementNode::source_end_line, "1-based closing source line (0 for synthetic nodes)")
            .def("clone", &lotm::strings::StatementNode::clone, "Returns a copy of this StatementNode")
            .def("__eq__", [](const lotm::strings::StatementNode& self, const lotm::strings::StatementNode& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::strings::StatementNode& self) {
            return "<StatementNode text='" + self.text + "'>";
                });

        auto cls_str_entry = nb::class_<lotm::strings::StrEntry>(
            sub, "StrEntry", "Represents a single localized string entry inside a SAGE .str file"
        );
        cls_str_entry
            .def("__init__", [](lotm::strings::StrEntry* t,
                std::string category,
                std::string identifier,
                std::string comment,
                std::string header_comment,
                std::string end_token,
                std::string end_comment,
                std::vector<lotm::strings::StrChildNode> items) {
                    new (t) lotm::strings::StrEntry(
                        std::move(category),
                        std::move(identifier),
                        std::move(comment),
                        std::move(header_comment),
                        std::move(end_token),
                        std::move(end_comment),
                        lotm::core::StableVector<lotm::strings::StrChildNode>{ std::move(items) }
                    );
                },
                nb::arg("category"),
                nb::arg("identifier"),
                nb::arg("comment") = "",
                nb::arg("header_comment") = "",
                nb::arg("end_token") = "End",
                nb::arg("end_comment") = "",
                nb::arg("items") = std::vector<lotm::strings::StrChildNode>{})
            .def_prop_rw("category",
                [](const lotm::strings::StrEntry& self) { return self.category; },
                [](lotm::strings::StrEntry& self, std::string val) {
                    lotm::strings::validate_str_bounds(val, self.identifier);
                    self.category = std::move(val);
                },
                "Localization string category prefix")
            .def_prop_rw("identifier",
                [](const lotm::strings::StrEntry& self) { return self.identifier; },
                [](lotm::strings::StrEntry& self, std::string val) {
                    lotm::strings::validate_str_bounds(self.category, val);
                    self.identifier = std::move(val);
                },
                "Localization key identifier")
            .def_rw("comment", &lotm::strings::StrEntry::comment, "Leading comment block")
            .def_rw("header_comment", &lotm::strings::StrEntry::header_comment, "Inline comment on the header line")
            .def_rw("end_token", &lotm::strings::StrEntry::end_token, "Closing keyword")
            .def_rw("end_comment", &lotm::strings::StrEntry::end_comment, "Inline comment on the closing line")
            .def_ro("source_line", &lotm::strings::StrEntry::source_line, "1-based opening source line (0 for synthetic nodes)")
            .def_ro("source_end_line", &lotm::strings::StrEntry::source_end_line, "1-based closing source line (0 for synthetic or unclosed nodes)")
            .def("update", &lotm::strings::StrEntry::update,
                nb::kw_only(),
                nb::arg("category") = nb::none(),
                nb::arg("identifier") = nb::none(),
                nb::arg("comment") = nb::none(),
                nb::arg("header_comment") = nb::none(),
                nb::arg("end_token") = nb::none(),
                nb::arg("end_comment") = nb::none(),
                "Atomically validates SAGE bounds and updates one or more StrEntry fields in-place");

        bind_sequence_protocol<
            lotm::strings::StrEntry,
            lotm::strings::StrChildNode,
            &lotm::strings::StrEntry::items
        >(
            cls_str_entry,
            "items",
            "Child comment and statement nodes",
            "item",
            "Appends a child node to this localization entry"
        );

        cls_str_entry
            .def("clone", &lotm::strings::StrEntry::clone,
                "Returns a deep copy of this StrEntry")
            .def("get_text", [](const lotm::strings::StrEntry& self, std::optional<std::string> default_val) {
            auto found = self.get_text();
            return found.has_value() ? found : default_val;
                },
                nb::arg("default") = nb::none(),
                "Returns the unquoted localized text of the last statement in this entry or default")
            .def("set_text", &lotm::strings::StrEntry::set_text,
                nb::arg("text"),
                "Updates the last statement text in-place (quoting and escaping quotes) or appends a new statement")
            .def("print", [](const lotm::strings::StrEntry& self,
                const std::optional<lotm::strings::StrFormatOptions>& options) {
                    const lotm::strings::StrFormatOptions opts = options.value_or(lotm::strings::StrFormatOptions{});
                    nb::gil_scoped_release release;
                    return self.print(opts);
                },
                nb::arg("options") = nb::none(),
                "Serializes the localization entry")
            .def("__eq__", [](const lotm::strings::StrEntry& self, const lotm::strings::StrEntry& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::strings::StrEntry& self) {
            return "<StrEntry category='" + self.category + "' identifier='" + self.identifier + "'>";
                });

        auto cls_str_doc = nb::class_<lotm::strings::StrDocument>(
            sub, "StrDocument", "Flat AST representation for SAGE .str localization files"
        );
        cls_str_doc
            .def(nb::init<std::string, std::vector<lotm::strings::StrDocEntry>, std::vector<std::string>>(),
                nb::arg("name") = "",
                nb::arg("entries") = std::vector<lotm::strings::StrDocEntry>{},
                nb::arg("errors") = std::vector<std::string>{})
            .def_rw("name", &lotm::strings::StrDocument::name, "Document file path or identifier")
            .def_prop_ro("source_encoding",
                [](const lotm::strings::StrDocument& self) { return self.source_encoding; },
                "Detected character encoding of the parsed source ('utf-8', 'utf-8-sig', 'cp1252', 'utf-16-le', 'utf-16-be')")
            .def_prop_ro("source_line_ending",
                [](const lotm::strings::StrDocument& self) {
                    return std::string{ lotm::core::line_ending_str(self.source_line_ending) };
                },
                "Dominant source line ending detected during parsing ('\\r\\n' or '\\n')")
            .def_ro("has_bom", &lotm::strings::StrDocument::has_bom,
                "True when the parsed source began with a UTF-8 or UTF-16 Byte Order Mark")
            .def_ro("has_trailing_newline", &lotm::strings::StrDocument::has_trailing_newline,
                "True when the parsed source ended with a trailing newline")
            .def_rw("errors", &lotm::strings::StrDocument::errors, "Non-strict parsing warnings and errors");

        bind_sequence_protocol<
            lotm::strings::StrDocument,
            lotm::strings::StrDocEntry,
            &lotm::strings::StrDocument::entries
        >(
            cls_str_doc,
            "entries",
            "Top-level localization entries, comments, and statements",
            "entry",
            "Appends a top-level entry to the document"
        );

        cls_str_doc
            .def("clone", &lotm::strings::StrDocument::clone,
                "Returns a deep copy of this StrDocument")
            .def("find_entry",
                static_cast<lotm::strings::StrEntry * (lotm::strings::StrDocument::*)(
                    std::string_view,
                    std::optional<std::string_view>
                    )>(&lotm::strings::StrDocument::find_entry),
                nb::arg("category_or_key"),
                nb::arg("identifier") = nb::none(),
                nb::rv_policy::reference_internal,
                "Finds the unique StrEntry matching a wildcard 'CATEGORY:Identifier' key or (category, optional identifier); raises StrAmbiguousMatchError if multiple entries match")
            .def("find_all", [](nb::handle self,
                std::string_view category_or_key,
                std::optional<std::string_view> identifier) {
                    auto& obj = nb::cast<lotm::strings::StrDocument&>(self);
                    return make_ptr_reference_list(self, obj.find_all(category_or_key, identifier));
                },
                nb::arg("category_or_key"),
                nb::arg("identifier") = nb::none(),
                "Finds all StrEntry blocks matching a wildcard 'CATEGORY:Identifier' key or (category, optional identifier)")
            .def("get_text", [](const lotm::strings::StrDocument& self, std::string_view key, std::optional<std::string> default_val) {
            auto found = self.get_text(key);
            return found.has_value() ? found : default_val;
                },
                nb::arg("key"),
                nb::arg("default") = nb::none(),
                "Returns the unquoted localized text of the last matching StrEntry (SAGE override precedence) or default")
            .def("set_text", &lotm::strings::StrDocument::set_text,
                nb::arg("key"),
                nb::arg("text"),
                "Updates the last matching StrEntry in-place (preserving comments) or appends a new StrEntry")
            .def("remove", [](lotm::strings::StrDocument& self, const lotm::strings::StrEntry& target) {
            return self.remove(target);
                },
                nb::arg("target"),
                "Removes a single StrEntry node by exact C++ object identity")
            .def("remove", [](lotm::strings::StrDocument& self, const lotm::strings::CommentNode& target) {
            return self.remove(target);
                },
                nb::arg("target"),
                "Removes a single CommentNode by exact C++ object identity")
            .def("remove", [](lotm::strings::StrDocument& self, const lotm::strings::StatementNode& target) {
            return self.remove(target);
                },
                nb::arg("target"),
                "Removes a single StatementNode by exact C++ object identity")
            .def("remove", [](lotm::strings::StrDocument& self, const nb::sequence& targets) {
            if (nb::isinstance<nb::str>(targets) ||
                nb::isinstance<nb::bytes>(targets) ||
                nb::isinstance<nb::bytearray>(targets)) {
                throw nb::type_error("remove() expects AST node reference(s) from find_entry()/find_all(), not str/bytes/bytearray.");
            }
            std::vector<const void*> ptrs;
            ptrs.reserve(nb::len(targets));
            for (nb::handle item : targets) {
                if (nb::isinstance<lotm::strings::StrEntry>(item)) {
                    ptrs.push_back(static_cast<const void*>(&nb::cast<const lotm::strings::StrEntry&>(item)));
                }
                else if (nb::isinstance<lotm::strings::CommentNode>(item)) {
                    ptrs.push_back(static_cast<const void*>(&nb::cast<const lotm::strings::CommentNode&>(item)));
                }
                else if (nb::isinstance<lotm::strings::StatementNode>(item)) {
                    ptrs.push_back(static_cast<const void*>(&nb::cast<const lotm::strings::StatementNode&>(item)));
                }
                else {
                    throw nb::type_error("Expected StrEntry, CommentNode, or StatementNode inside remove() sequence.");
                }
            }
            return self.remove_by_ptrs(ptrs);
                },
                nb::arg("targets"),
                "Removes all matching AST node references by exact C++ object identity and returns the number removed")
            .def("validate", [](const lotm::strings::StrDocument& self) {
                nb::gil_scoped_release release;
                return self.validate();
            }, "Validates the live .str AST (mirroring StrParser errors and duplicate-key warnings)")
            .def("find_duplicates", [](const lotm::strings::StrDocument& self) {
                nb::gil_scoped_release release;
                return self.find_duplicates();
            }, "Returns a mapping of lowercase canonical 'category:identifier' keys to 0-based indices into entries for all duplicate keys")
            .def("print", [](const lotm::strings::StrDocument& self,
                const std::optional<lotm::strings::StrFormatOptions>& options) {
                    const lotm::strings::StrFormatOptions opts = options.value_or(lotm::strings::StrFormatOptions{});
                    nb::gil_scoped_release release;
                    return self.print(opts);
                },
                nb::arg("options") = nb::none(),
                "Serializes the entire .str document")
            .def("to_bytes", [](const lotm::strings::StrDocument& self,
                const std::optional<lotm::strings::StrFormatOptions>& options,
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
                "Serializes and encodes the .str document into raw bytes preserving source encoding, BOM, and line endings")
            .def("__eq__", [](const lotm::strings::StrDocument& self, const lotm::strings::StrDocument& other) {
            return self == other;
                })
            .def("__repr__", [](const lotm::strings::StrDocument& self) {
            return "<StrDocument name='" + self.name + "' entries=" + std::to_string(self.entries.size()) +
                " errors=" + std::to_string(self.errors.size()) + ">";
                });

        nb::class_<lotm::strings::StrParser>(sub, "StrParser", "Dedicated single-level parser for SAGE .str localization files")
            .def_static("parse_file", [](const std::filesystem::path& file_path,
                bool strict,
                std::optional<std::string_view> file_content,
                nb::object max_bytes) {
                    const std::string path_str = to_utf8(file_path);
                    const auto limit = parse_py_max_bytes(max_bytes, lotm::strings::MAX_STR_FILE_SIZE);
                    nb::gil_scoped_release release;
                    return lotm::strings::StrParser::parse_file(path_str, strict, file_content, limit);
                },
                nb::arg("file_path"),
                nb::arg("strict") = false,
                nb::arg("file_content") = nb::none(),
                nb::kw_only(),
                nb::arg("max_bytes") = nb::none(),
                "Parses a SAGE .str file from disk or an in-memory string");

        sub.def("parse_str_buffer", [](const std::filesystem::path& file_path,
            bool strict,
            nb::object file_buffer,
            nb::object max_bytes) {
                const std::string path_str = to_utf8(file_path);
                const auto limit = parse_py_max_bytes(max_bytes, lotm::strings::MAX_STR_FILE_SIZE);
                ScopedPyBuffer py_buf(file_buffer);
                nb::gil_scoped_release release;
                return lotm::strings::StrParser::parse_buffer(path_str, py_buf.as_span(), strict, limit);
            },
            nb::arg("file_path"),
            nb::arg("strict"),
            nb::arg("file_buffer"),
            nb::kw_only(),
            nb::arg("max_bytes") = nb::none(),
            "Parses a SAGE .str file directly from a Python memoryview or bytes buffer");

        sub.def("scan_str_for_errors", [](const std::filesystem::path& file_path) {
            const std::string path_str = to_utf8(file_path);
            nb::gil_scoped_release release;
            return lotm::strings::scan_str_for_errors(path_str);
            },
            nb::arg("file_path"),
            "Parses a .str file in non-strict mode and returns any structural or fatal diagnostics");
    }

} // namespace lotm::python
