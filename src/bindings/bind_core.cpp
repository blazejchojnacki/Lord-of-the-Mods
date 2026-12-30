/**
 * @file src/bindings/bind_core.cpp
 * @brief Shared lotm._core bindings for EncodeResult, EncodingError, native text encoding, and NTFS path guards.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>

#include "py_utils.hpp"
#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/path_utils.hpp>

#include <optional>
#include <string>
#include <string_view>

namespace nb = nanobind;

namespace lotm::python {

    void register_core_bindings(nb::module_& m) {
        nb::exception<lotm::core::EncodingError>(m, "EncodingError", PyExc_ValueError);

        nb::class_<lotm::core::EncodeResult>(
            m, "EncodeResult", "Result of encoding serialized UTF-8 text into raw bytes"
        )
            .def_prop_ro("data", [](const lotm::core::EncodeResult& self) {
                return nb::bytes(self.data.data(), self.data.size());
            }, "Encoded raw byte payload")
            .def_ro("encoding", &lotm::core::EncodeResult::encoding, "Canonical codec name actually used to encode data")
            .def_ro("fell_back_to_utf8", &lotm::core::EncodeResult::fell_back_to_utf8,
                "True when strict_encoding=False fell back from a legacy codec to UTF-8")
            .def_ro("warning", &lotm::core::EncodeResult::warning,
                "Human-readable fallback warning message, or None when encoded cleanly")
            .def("__eq__", [](const lotm::core::EncodeResult& self, const lotm::core::EncodeResult& other) {
                return self == other;
            })
            .def("__repr__", [](const lotm::core::EncodeResult& self) {
                return "<EncodeResult encoding='" + self.encoding +
                    "' bytes=" + std::to_string(self.data.size()) +
                    " fell_back_to_utf8=" + std::string(self.fell_back_to_utf8 ? "True" : "False") + ">";
            });

        m.def("encode_text", [](std::string_view text,
            std::string_view encoding,
            std::optional<std::string_view> line_ending,
            bool strict_encoding,
            std::string_view context) {
                const auto le = parse_py_line_ending(line_ending);
                nb::gil_scoped_release release;
                lotm::core::SourceTextMetadata meta{};
                return lotm::core::encode_text(
                    text,
                    meta,
                    encoding,
                    le,
                    strict_encoding,
                    context,
                    le.has_value()
                );
            },
            nb::arg("text"),
            nb::kw_only(),
            nb::arg("encoding") = "utf-8",
            nb::arg("line_ending") = nb::none(),
            nb::arg("strict_encoding") = true,
            nb::arg("context") = "",
            "Encodes UTF-8 text into raw bytes using one of the 5 native codecs");

        m.def("is_unsafe_ntfs_component", &lotm::core::is_unsafe_ntfs_component,
            nb::arg("name"),
            "Returns True if a single path component is unsafe on Windows NTFS");

        m.def("has_win32_namespace_prefix", &lotm::core::has_win32_namespace_prefix,
            nb::arg("path"),
            "Returns True if path begins with an extended Win32 or NT namespace prefix (checks '\\' separators only)");

        m.def("is_drive_relative_path", &lotm::core::is_drive_relative_path,
            nb::arg("path"),
            "Returns True if path is a Windows drive-relative path (checks '\\' separators only)");
    }

} // namespace lotm::python
