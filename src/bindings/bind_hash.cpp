/**
 * @file src/bindings/bind_hash.cpp
 * @brief Nanobind STABLE_ABI bindings for lotm._core.hash (XXH3-64 buffer, file, and streaming hashing).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/string.h>

#include "py_utils.hpp"
#include <core/exceptions.hpp>
#include <core/hash.hpp>
#include <core/path_utils.hpp>

#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <string_view>

namespace nb = nanobind;

namespace lotm::python {

    namespace {

        [[nodiscard]] std::size_t parse_hash_chunk_size(nb::handle chunk_size) {
            if (nb::isinstance<nb::bool_>(chunk_size) || !nb::isinstance<nb::int_>(chunk_size)) {
                throw nb::type_error("chunk_size must be an integer.");
            }
            Py_ssize_t value = 0;
            try {
                value = nb::cast<Py_ssize_t>(chunk_size);
            }
            catch (const nb::cast_error&) {
                throw nb::value_error(
                    ("chunk_size must be between 1 and " +
                        std::to_string(lotm::core::kMaxHashChunkSize) + ".").c_str()
                );
            }
            if (value < 1 || static_cast<std::size_t>(value) > lotm::core::kMaxHashChunkSize) {
                throw nb::value_error(
                    ("chunk_size must be between 1 and " +
                        std::to_string(lotm::core::kMaxHashChunkSize) + ".").c_str()
                );
            }
            return static_cast<std::size_t>(value);
        }

        [[nodiscard]] nb::object decode_utf8_replace(std::string_view text) {
            PyObject* py_str = PyUnicode_DecodeUTF8(
                text.data(),
                static_cast<Py_ssize_t>(text.size()),
                "replace"
            );
            if (py_str == nullptr) {
                throw nb::python_error();
            }
            return nb::steal<nb::object>(py_str);
        }

        [[noreturn]] void raise_py_io_error(
            const lotm::core::IoError& err,
            const std::filesystem::path& path
        ) {
            const std::string filename = lotm::core::to_utf8(path);
            nb::object py_msg = decode_utf8_replace(err.what());
            nb::object builtins = nb::module_::import_("builtins");
            nb::object exc;
            if (err.is_directory()) {
                nb::object errno_mod = nb::module_::import_("errno");
                exc = builtins.attr("IsADirectoryError")(
                    errno_mod.attr("EISDIR"),
                    py_msg,
                    decode_utf8_replace(filename)
                );
            }
            else if (err.win32_error() != 0u) {
                exc = builtins.attr("OSError")(
                    nb::none(),
                    py_msg,
                    decode_utf8_replace(filename),
                    nb::int_(err.win32_error())
                );
            }
            else {
                exc = builtins.attr("OSError")(py_msg);
            }
            nb::handle exc_type = exc.type();
            PyErr_SetObject(exc_type.ptr(), exc.ptr());
            throw nb::python_error();
        }

    } // namespace

    void register_hash_bindings(nb::module_& m) {
        auto sub = m.def_submodule("hash", "Native XXH3-64 hashing utilities");

        nb::exception<lotm::core::HashCancelledError>(sub, "HashCancelledError", PyExc_RuntimeError);

        sub.attr("DEFAULT_HASH_CHUNK_SIZE") = lotm::core::kDefaultHashChunkSize;
        sub.attr("MAX_HASH_CHUNK_SIZE") = lotm::core::kMaxHashChunkSize;

        nb::class_<lotm::core::Xxh3_64Hasher>(
            sub, "Xxh3_64Hasher", "Incremental streaming XXH3-64 hasher"
        )
            .def("__init__", [](lotm::core::Xxh3_64Hasher* self, nb::object data) {
                std::optional<ScopedPyBuffer> py_buf;
                if (!data.is_none()) {
                    py_buf.emplace(data);
                }
                new (self) lotm::core::Xxh3_64Hasher();
                if (py_buf.has_value()) {
                    const auto bytes = std::as_bytes(py_buf->as_span());
                    nb::gil_scoped_release release;
                    self->update(bytes);
                }
            },
            nb::arg("data") = nb::none(),
            "Creates a new XXH3-64 streaming hasher, optionally seeded with initial buffer data")
            .def("update", [](lotm::core::Xxh3_64Hasher& self, nb::object data) {
                ScopedPyBuffer py_buf(data);
                const auto bytes = std::as_bytes(py_buf.as_span());
                nb::gil_scoped_release release;
                self.update(bytes);
            }, nb::arg("data"), "Feeds bytes-like buffer data into the running XXH3-64 state")
            .def("digest", &lotm::core::Xxh3_64Hasher::digest,
                "Returns the current unsigned 64-bit integer XXH3 digest without mutating state")
            .def("hexdigest", &lotm::core::Xxh3_64Hasher::hexdigest,
                "Returns the current XXH3-64 digest as 16 lowercase hexadecimal characters")
            .def("reset", &lotm::core::Xxh3_64Hasher::reset,
                "Resets the hasher back to its initial empty-input state")
            .def("copy", &lotm::core::Xxh3_64Hasher::copy,
                "Returns an independent copy of the current hasher state")
            .def("__repr__", [](const lotm::core::Xxh3_64Hasher& self) {
                return "<Xxh3_64Hasher hexdigest='" + self.hexdigest() + "'>";
            });

        sub.def("xxh3_64_bytes", [](nb::object data) {
            ScopedPyBuffer py_buf(data);
            const auto bytes = std::as_bytes(py_buf.as_span());
            std::uint64_t digest = 0u;
            {
                nb::gil_scoped_release release;
                digest = lotm::core::xxh3_64(bytes);
            }
            return lotm::core::format_xxh3_64(digest);
        }, nb::arg("data"), "Computes the 16-character lowercase hex XXH3-64 digest of a buffer");

        sub.def("xxh3_64_file", [](const std::filesystem::path& file_path,
            nb::handle chunk_size_obj,
            nb::object on_progress_obj,
            nb::object is_cancelled_obj) {
                const std::size_t chunk_size = parse_hash_chunk_size(chunk_size_obj);

                lotm::core::HashProgressCallback cpp_progress;
                if (!on_progress_obj.is_none()) {
                    if (!PyCallable_Check(on_progress_obj.ptr())) {
                        throw nb::type_error("on_progress must be callable or None.");
                    }
                    cpp_progress = [&on_progress_obj](std::uint64_t bytes_read, std::uint64_t total_bytes) {
                        nb::gil_scoped_acquire acquire;
                        on_progress_obj(bytes_read, total_bytes);
                    };
                }

                lotm::core::HashCancelCallback cpp_cancel;
                if (!is_cancelled_obj.is_none()) {
                    if (!PyCallable_Check(is_cancelled_obj.ptr())) {
                        throw nb::type_error("is_cancelled must be callable or None.");
                    }
                    cpp_cancel = [&is_cancelled_obj]() -> bool {
                        nb::gil_scoped_acquire acquire;
                        return nb::cast<bool>(nb::bool_(is_cancelled_obj()));
                    };
                }

                std::uint64_t digest = 0u;
                std::optional<lotm::core::IoError> io_err;
                {
                    nb::gil_scoped_release release;
                    try {
                        digest = lotm::core::xxh3_64_file(
                            file_path,
                            chunk_size,
                            cpp_progress,
                            cpp_cancel
                        );
                    }
                    catch (const lotm::core::IoError& err) {
                        io_err.emplace(err);
                    }
                }
                if (io_err.has_value()) {
                    raise_py_io_error(*io_err, file_path);
                }
                return lotm::core::format_xxh3_64(digest);
            },
            nb::arg("path"),
            nb::kw_only(),
            nb::arg("chunk_size") = lotm::core::kDefaultHashChunkSize,
            nb::arg("on_progress") = nb::none(),
            nb::arg("is_cancelled") = nb::none(),
            "Streams a file sequentially and returns its 16-character lowercase hex XXH3-64 digest");
    }

} // namespace lotm::python
