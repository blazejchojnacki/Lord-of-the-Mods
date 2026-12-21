/**
 * @file src/bindings/bind_big.cpp
 * @brief Binding .BIG features
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <nanobind/nanobind.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/string_view.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/vector.h>
#include <nanobind/stl/pair.h>
#include <nanobind/stl/function.h>

#include "py_utils.hpp"
#include <big/big_archive.hpp>
#include <big/big_diff.hpp>
#include <big/big_overlay.hpp>
#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <big/types.hpp>
#include <core/path_utils.hpp>

#include <cstdint>
#include <cstring>
#include <exception>
#include <filesystem>
#include <functional>
#include <limits>
#include <optional>
#include <span>
#include <string>
#include <utility>
#include <vector>

namespace nb = nanobind;

namespace lotm::python {

    namespace {

        // Helper allocator to allocate Python bytes object and return its internal mutable buffer safely
        struct PythonBytesAllocator {
            PyObject* bytes_obj{ nullptr };

            ~PythonBytesAllocator() {
                if (bytes_obj) {
                    nb::gil_scoped_acquire acquire;
                    Py_DECREF(bytes_obj);
                }
            }

            uint8_t* allocate(std::size_t size) {
                nb::gil_scoped_acquire acquire;
                if (bytes_obj) {
                    Py_DECREF(bytes_obj);
                    bytes_obj = nullptr;
                }
                bytes_obj = PyBytes_FromStringAndSize(nullptr, static_cast<Py_ssize_t>(size));
                if (!bytes_obj) {
                    PyErr_Clear();
                    throw std::bad_alloc();
                }
                return reinterpret_cast<uint8_t*>(PyBytes_AsString(bytes_obj));
            }

            nb::bytes steal() {
                if (!bytes_obj) throw std::runtime_error("Buffer was never allocated");
                PyObject* tmp = bytes_obj;
                bytes_obj = nullptr;
                return nb::steal<nb::bytes>(tmp);
            }
        };

        struct ParsedFilter {
            std::string glob_pattern;
            std::vector<std::string> exact_entries;
            bool is_exact{ false };
        };

        ParsedFilter parse_filter_pattern(const nb::object& filter_obj) {
            ParsedFilter parsed;
            if (filter_obj.is_none()) {
                return parsed;
            }
            if (nb::isinstance<nb::str>(filter_obj)) {
                parsed.glob_pattern = nb::cast<std::string>(filter_obj);
                return parsed;
            }
            if (nb::isinstance<nb::bytes>(filter_obj) || nb::isinstance<nb::bytearray>(filter_obj)) {
                throw nb::type_error("filter_pattern must be str, Sequence[str], or None.");
            }
            if (nb::isinstance<nb::sequence>(filter_obj)) {
                parsed.is_exact = true;
                nb::sequence seq = nb::borrow<nb::sequence>(filter_obj);
                parsed.exact_entries.reserve(nb::len(seq));
                for (nb::handle item : seq) {
                    if (!nb::isinstance<nb::str>(item)) {
                        throw nb::type_error("filter_pattern sequence elements must be str instances.");
                    }
                    parsed.exact_entries.push_back(nb::cast<std::string>(item));
                }
                return parsed;
            }
            throw nb::type_error("filter_pattern must be str, Sequence[str], or None.");
        }

        std::optional<std::size_t> parse_max_bytes(std::optional<Py_ssize_t> max_bytes) {
            if (!max_bytes.has_value()) {
                return std::nullopt;
            }
            if (*max_bytes < 0) {
                throw nb::value_error("max_bytes must be non-negative.");
            }
            return static_cast<std::size_t>(*max_bytes);
        }

        std::size_t parse_offset(Py_ssize_t offset) {
            if (offset < 0) {
                throw nb::value_error("offset must be non-negative.");
            }
            return static_cast<std::size_t>(offset);
        }

        void warn_zero_max_bytes() {
            if (PyErr_WarnEx(
                PyExc_UserWarning,
                "read_entry() called with max_bytes=0 returns b'' and cannot be distinguished from an empty entry.",
                1
            ) < 0) {
                throw nb::python_error();
            }
        }

        // Wraps a Python callable by reference to avoid Py_DECREF while the GIL is released
        lotm::big::ProgressCallback make_safe_progress_cb(const nb::object& cb) {
            if (cb.is_none()) {
                return {};
            }
            return [&cb](const lotm::big::ProgressReport& report) -> bool {
                nb::gil_scoped_acquire acquire;
                nb::object res = cb(report);
                if (res.is_none()) {
                    return true;
                }
                return nb::cast<bool>(res);
                };
        }

        // Wraps a Python chunk callback with zero-copy memoryview creation, release guard, and GIL acquisition
        lotm::big::ChunkCallback make_safe_chunk_cb(const nb::object& cb) {
            if (cb.is_none()) {
                return {};
            }
            return [&cb](std::span<const uint8_t> chunk) -> bool {
                nb::gil_scoped_acquire acquire;
                static char empty_sentinel = '\0';
                char* data_ptr = chunk.empty()
                    ? &empty_sentinel
                    : const_cast<char*>(reinterpret_cast<const char*>(chunk.data()));
                PyObject* raw_mv = PyMemoryView_FromMemory(
                    data_ptr,
                    static_cast<Py_ssize_t>(chunk.size()),
                    PyBUF_READ
                );
                if (!raw_mv) {
                    throw nb::python_error();
                }
                nb::object mv = nb::steal(raw_mv);
                struct ScopedMemoryViewRelease {
                    PyObject* obj;
                    ~ScopedMemoryViewRelease() noexcept {
                        PyObject* exc = PyErr_GetRaisedException();
                        PyObject* res = PyObject_CallMethod(obj, "release", nullptr);
                        Py_XDECREF(res);
                        if (PyErr_Occurred()) {
                            PyErr_Clear();
                        }
                        if (exc) {
                            PyErr_SetRaisedException(exc);
                        }
                    }
                } mv_guard{ mv.ptr() };

                nb::object res = cb(mv);
                return res.is_none() ? true : nb::cast<bool>(res);
                };
        }

        template <typename BaseT, typename TargetT>
        void bind_diff_pair(nb::class_<lotm::big::BigDiff>& cls) {
            cls.def_static("compare", [](const BaseT& base, const TargetT& target, const nb::object& filter_pattern, nb::object cb) {
                const ParsedFilter filter = parse_filter_pattern(filter_pattern);
                auto safe_cb = make_safe_progress_cb(cb);
                nb::gil_scoped_release release;
                if (filter.is_exact) {
                    return lotm::big::BigDiff::compare_exact(base, target, filter.exact_entries, safe_cb);
                }
                return lotm::big::BigDiff::compare(base, target, filter.glob_pattern, safe_cb);
                },
                nb::arg("base"), nb::arg("target"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                "Compares two open archive or overlay handles")
                .def_static("create_patch_to_memory", [](const BaseT& base, const TargetT& target, const nb::object& filter_pattern, nb::object cb) {
                const ParsedFilter filter = parse_filter_pattern(filter_pattern);
                auto safe_cb = make_safe_progress_cb(cb);

                PythonBytesAllocator allocator;
                {
                    nb::gil_scoped_release release;
                    if (filter.is_exact) {
                        lotm::big::BigDiff::create_patch_to_memory_exact(
                            base, target,
                            [&](std::size_t s) { return allocator.allocate(s); },
                            filter.exact_entries, safe_cb
                        );
                    }
                    else {
                        lotm::big::BigDiff::create_patch_to_memory(
                            base, target,
                            [&](std::size_t s) { return allocator.allocate(s); },
                            filter.glob_pattern, safe_cb
                        );
                    }
                }
                return allocator.steal();
                    },
                    nb::arg("base"), nb::arg("target"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                    "Packs only added and modified entries between two open archive or overlay handles into memory")
                .def_static("create_patch", [](const BaseT& base, const TargetT& target, const std::filesystem::path& output_file, const nb::object& filter_pattern, nb::object cb) {
                const ParsedFilter filter = parse_filter_pattern(filter_pattern);
                auto safe_cb = make_safe_progress_cb(cb);

                // Release GIL for the duration of the C++ diff and disk I/O
                nb::gil_scoped_release release;
                if (filter.is_exact) {
                    lotm::big::BigDiff::create_patch_exact(base, target, output_file, filter.exact_entries, safe_cb);
                }
                else {
                    lotm::big::BigDiff::create_patch(base, target, output_file, filter.glob_pattern, safe_cb);
                }
                    },
                    nb::arg("base"), nb::arg("target"), nb::arg("output_file"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                    "Packs only added and modified entries between two open archive or overlay handles into a patch file");
        }
    } // namespace

    void register_big_bindings(nb::module_& m) {
        auto sub = m.def_submodule("big", "BIG archive handling");

        // Register custom exceptions
        nb::exception<lotm::big::BigArchiveError> exc_archive(sub, "BigArchiveError", PyExc_RuntimeError);
        nb::exception<lotm::big::BigFormatError>(sub, "BigFormatError", exc_archive);
        nb::exception<lotm::big::BigSecurityError>(sub, "BigSecurityError", exc_archive);
        nb::exception<lotm::big::BigEntryNotFoundError>(
            sub,
            "BigEntryNotFoundError",
            nb::make_tuple(exc_archive, nb::handle(PyExc_KeyError))
        );
        nb::exception<lotm::big::BigCancelledError>(sub, "BigCancelledError", exc_archive);

        nb::register_exception_translator(
            [](const std::exception_ptr& p, void* payload) {
                try {
                    std::rethrow_exception(p);
                }
                catch (const std::filesystem::filesystem_error& e) {
                    PyErr_SetString(static_cast<PyObject*>(payload), e.what());
                }
            },
            exc_archive.ptr()
        );

        nb::class_<lotm::big::BigEntry>(sub, "BigEntry", "Metadata record for an entry inside a BIG4 archive")
            .def_ro("offset", &lotm::big::BigEntry::offset, "Byte offset within archive")
            .def_ro("size", &lotm::big::BigEntry::size, "Size of uncompressed data in bytes")
            .def_ro("name", &lotm::big::BigEntry::name, "Internal path of the entry")
            .def("__eq__", [](const lotm::big::BigEntry& self, const lotm::big::BigEntry& other) { return self == other; })
            .def("__lt__", [](const lotm::big::BigEntry& self, const lotm::big::BigEntry& other) { return self < other; })
            .def("__hash__", [](const lotm::big::BigEntry& self) { return std::hash<lotm::big::BigEntry>{}(self); })
            .def("__repr__", [](const lotm::big::BigEntry& entry) {
            return "<BigEntry name='" + entry.name + "' size=" + std::to_string(entry.size) +
                " offset=" + std::to_string(entry.offset) + ">";
                });

        nb::class_<lotm::big::BigOverwriteEntry>(sub, "BigOverwriteEntry", "Collision record for an existing destination path that would be overwritten by extraction")
            .def_ro("entry", &lotm::big::BigOverwriteEntry::entry, "Incoming BigEntry metadata record")
            .def_ro("target_path", &lotm::big::BigOverwriteEntry::target_path, "Canonical destination path on disk")
            .def_ro("existing_size", &lotm::big::BigOverwriteEntry::existing_size, "Size in bytes of the existing file on disk (0 if directory)")
            .def_ro("is_directory", &lotm::big::BigOverwriteEntry::is_directory, "True if target_path is an existing directory collision")
            .def_prop_ro("name", [](const lotm::big::BigOverwriteEntry& self) { return self.entry.name; }, "Internal path of the incoming entry")
            .def_prop_ro("size", [](const lotm::big::BigOverwriteEntry& self) { return self.entry.size; }, "Size of the incoming entry in bytes")
            .def_prop_ro("offset", [](const lotm::big::BigOverwriteEntry& self) { return self.entry.offset; }, "Byte offset of the incoming entry within the archive")
            .def("__eq__", [](const lotm::big::BigOverwriteEntry& self, const lotm::big::BigOverwriteEntry& other) { return self == other; })
            .def("__lt__", [](const lotm::big::BigOverwriteEntry& self, const lotm::big::BigOverwriteEntry& other) { return self < other; })
            .def("__hash__", [](const lotm::big::BigOverwriteEntry& self) { return std::hash<lotm::big::BigOverwriteEntry>{}(self); })
            .def("__repr__", [](const lotm::big::BigOverwriteEntry& self) {
            if (self.is_directory) {
                return "<BigOverwriteEntry name='" + self.entry.name + "' is_directory=True>";
            }
            return "<BigOverwriteEntry name='" + self.entry.name +
                "' existing_size=" + std::to_string(self.existing_size) +
                " incoming_size=" + std::to_string(self.entry.size) + ">";
                });

        nb::class_<lotm::big::ProgressReport>(sub, "ProgressReport", "Granular byte and file telemetry report for BIG4 operations")
            .def_ro("entry_name", &lotm::big::ProgressReport::entry_name, "Internal path of the active entry")
            .def_ro("bytes_transferred", &lotm::big::ProgressReport::bytes_transferred, "Bytes processed for the current entry")
            .def_ro("file_size", &lotm::big::ProgressReport::file_size, "Total uncompressed size of the current entry in bytes")
            .def_ro("total_bytes_transferred", &lotm::big::ProgressReport::total_bytes_transferred, "Cumulative payload bytes processed across the operation")
            .def_ro("total_archive_size", &lotm::big::ProgressReport::total_archive_size, "Total payload bytes scheduled for the operation")
            .def("__repr__", [](const lotm::big::ProgressReport& r) {
            return "<ProgressReport entry_name='" + r.entry_name +
                "' bytes=" + std::to_string(r.bytes_transferred) + "/" + std::to_string(r.file_size) +
                " total=" + std::to_string(r.total_bytes_transferred) + "/" + std::to_string(r.total_archive_size) + ">";
                });

        nb::class_<lotm::big::BigArchive>(sub, "BigArchive", "Parser and extractor for BIG4 archives")
            .def(nb::init<std::filesystem::path>(), nb::arg("file_path"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Open a BIG archive from disk and parses its header index")
            .def_prop_ro("file_path", [](const lotm::big::BigArchive& self) { return self.file_path(); },
                "Absolute path to the bound archive on disk")
            .def_prop_ro("closed", &lotm::big::BigArchive::is_closed,
                "True if the archive has been closed")
            .def("close", &lotm::big::BigArchive::close,
                "Closes the archive and releases its in-memory index")
            .def("__enter__", [](nb::object self) {
            if (nb::cast<const lotm::big::BigArchive&>(self).is_closed()) {
                throw lotm::big::BigArchiveError("Cannot enter context with a closed archive.");
            }
            return self;
                },
                "Enters the runtime context related to this archive")
            .def("__exit__", [](lotm::big::BigArchive& self, nb::handle, nb::handle, nb::handle) {
            self.close();
                },
                nb::arg("exc_type") = nb::none(),
                nb::arg("exc_val") = nb::none(),
                nb::arg("exc_tb") = nb::none(),
                "Exits the runtime context and closes the archive")
            .def("get_entries", [](const lotm::big::BigArchive& self, const nb::object& filter_pattern) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            nb::gil_scoped_release release;
            if (filter.is_exact) {
                return self.get_entries_exact(filter.exact_entries);
            }
            return self.get_entries(filter.glob_pattern);
                },
                nb::arg("filter_pattern").none() = "",
                "Returns list of indexed file entries")
            .def("find_overwrites", [](const lotm::big::BigArchive& self, const std::filesystem::path& output_dir, const nb::object& filter_pattern) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            nb::gil_scoped_release release;
            if (filter.is_exact) {
                return self.find_overwrites_exact(output_dir, filter.exact_entries);
            }
            return self.find_overwrites(output_dir, filter.glob_pattern);
                },
                nb::arg("output_dir"), nb::arg("filter_pattern").none() = "",
                "Scans output_dir for existing files or directories that would be overwritten by extraction")
            .def("resolve", &lotm::big::BigArchive::resolve,
                nb::arg("entry_name"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Resolves the BigEntry metadata record for a specific internal path")
            .def("read_entry", [](const lotm::big::BigArchive& self, std::string_view entry_name, std::optional<Py_ssize_t> max_bytes, Py_ssize_t offset) {
            const auto limit = parse_max_bytes(max_bytes);
            const std::size_t start_offset = parse_offset(offset);
            PythonBytesAllocator allocator;
            {
                nb::gil_scoped_release release;
                if (self.is_closed()) {
                    throw lotm::big::BigArchiveError("Cannot read from a closed archive.");
                }
                const auto& entry = self.resolve(entry_name);
                self.read_entry_into(
                    entry,
                    [&](std::size_t s) { return allocator.allocate(s); },
                    limit,
                    start_offset
                );
            }
            if (limit.has_value() && *limit == 0) {
                warn_zero_max_bytes();
            }
            return allocator.steal();
                },
                nb::arg("entry"), nb::arg("max_bytes") = nb::none(), nb::kw_only(), nb::arg("offset") = 0,
                "Reads a single entry by path directly into memory as a buffer-protocol bytes object")
            .def("read_entry", [](const lotm::big::BigArchive& self, const lotm::big::BigEntry& entry, std::optional<Py_ssize_t> max_bytes, Py_ssize_t offset) {
            const auto limit = parse_max_bytes(max_bytes);
            const std::size_t start_offset = parse_offset(offset);
            PythonBytesAllocator allocator;
            {
                nb::gil_scoped_release release;
                self.read_entry_into(
                    entry,
                    [&](std::size_t s) { return allocator.allocate(s); },
                    limit,
                    start_offset
                );
            }
            if (limit.has_value() && *limit == 0) {
                warn_zero_max_bytes();
            }
            return allocator.steal();
                },
                nb::arg("entry"), nb::arg("max_bytes") = nb::none(), nb::kw_only(), nb::arg("offset") = 0,
                "Reads a single BigEntry record directly into memory as a buffer-protocol bytes object")
            .def("extract_entry_to_file", [](const lotm::big::BigArchive& self, std::string_view entry_name, const std::filesystem::path& destination_file, nb::object cb, bool atomic) {
            auto safe_cb = make_safe_progress_cb(cb);
            nb::gil_scoped_release release;
            return self.extract_entry_to_file(entry_name, destination_file, safe_cb, atomic);
                },
                nb::arg("entry_name"), nb::arg("destination_file"), nb::kw_only(), nb::arg("progress_callback") = nb::none(), nb::arg("atomic") = true,
                "Extracts a single entry by path directly to destination_file and returns bytes written")
            .def("extract_entry_to_file", [](const lotm::big::BigArchive& self, const lotm::big::BigEntry& entry, const std::filesystem::path& destination_file, nb::object cb, bool atomic) {
            auto safe_cb = make_safe_progress_cb(cb);
            nb::gil_scoped_release release;
            return self.extract_entry_to_file(entry, destination_file, safe_cb, atomic);
                },
                nb::arg("entry_name"), nb::arg("destination_file"), nb::kw_only(), nb::arg("progress_callback") = nb::none(), nb::arg("atomic") = true,
                "Extracts a single BigEntry record directly to destination_file and returns bytes written")
            .def("stream_entry", [](const lotm::big::BigArchive& self, std::string_view entry_name, nb::object cb) {
            auto safe_cb = make_safe_chunk_cb(cb);
            if (!safe_cb) return;
            nb::gil_scoped_release release;
            self.stream_entry(entry_name, safe_cb);
                },
                nb::arg("entry"), nb::arg("chunk_callback"),
                "Streams an entry's payload in chunks to the provided callback.")
            .def("stream_entry", [](const lotm::big::BigArchive& self, const lotm::big::BigEntry& entry, nb::object cb) {
            auto safe_cb = make_safe_chunk_cb(cb);
            if (!safe_cb) return;
            nb::gil_scoped_release release;
            self.stream_entry(entry, safe_cb);
                },
                nb::arg("entry"), nb::arg("chunk_callback"),
                "Streams a BigEntry payload in chunks to the provided callback.")
            .def("extract_all", [](const lotm::big::BigArchive& self, const std::filesystem::path& out_dir, nb::object cb, const nb::object& filter_pattern, bool create_directories, bool safe_mode) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            auto safe_cb = make_safe_progress_cb(cb);

            // Release GIL for the duration of the C++ disk I/O
            nb::gil_scoped_release release;
            if (filter.is_exact) {
                self.extract_entries(out_dir, filter.exact_entries, safe_cb, create_directories, safe_mode);
            }
            else {
                self.extract_all(out_dir, safe_cb, filter.glob_pattern, create_directories, safe_mode);
            }
                },
                nb::arg("output_dir"), nb::arg("progress_callback") = nb::none(), nb::arg("filter_pattern").none() = "", nb::arg("create_directories") = true, nb::arg("safe_mode") = false,
                "Extracts all contained files into the specified directory");

        nb::class_<lotm::big::BigPacker>(sub, "BigPacker", "Packing engine for BIG4 archives")
            .def_static("pack_from_directory", [](const std::filesystem::path& source_dir, const std::filesystem::path& output_file, nb::object cb) {
            auto safe_cb = make_safe_progress_cb(cb);

            // Release GIL for the duration of the C++ disk I/O
            nb::gil_scoped_release release;
            lotm::big::BigPacker::pack_from_directory(source_dir, output_file, safe_cb);
                },
                nb::arg("source_dir"), nb::arg("output_file"), nb::arg("progress_callback") = nb::none(),
                "Packs a directory tree into a compliant BIG4 archive")
            .def_static("pack_from_sources", [](const nb::sequence& sources, const std::filesystem::path& output_file, nb::object cb) {
            if (nb::isinstance<nb::str>(sources) || nb::isinstance<nb::bytes>(sources) || nb::isinstance<nb::bytearray>(sources)) {
                throw nb::type_error("sources must be a sequence of source descriptor tuples, not str or bytes.");
            }
            auto safe_cb = make_safe_progress_cb(cb);

            const std::size_t count = nb::len(sources);
            std::vector<ScopedPyBuffer> pinned_buffers;
            pinned_buffers.reserve(count);
            std::vector<lotm::big::PackSourceItem> items;
            items.reserve(count);

            for (nb::handle raw_item : sources) {
                if (!nb::isinstance<nb::sequence>(raw_item) ||
                    nb::isinstance<nb::str>(raw_item) ||
                    nb::isinstance<nb::bytes>(raw_item) ||
                    nb::isinstance<nb::bytearray>(raw_item)) {
                    throw nb::type_error("Each source descriptor must be a 2-tuple (name, buffer) or 4-tuple (name, archive_path, offset, size).");
                }
                nb::sequence tup = nb::borrow<nb::sequence>(raw_item);
                const std::size_t arity = nb::len(tup);
                if (arity == 2) {
                    std::string entry_name = nb::cast<std::string>(tup[0]);
                    pinned_buffers.emplace_back(tup[1]);
                    items.push_back(lotm::big::PackSourceItem::from_memory(
                        std::move(entry_name),
                        pinned_buffers.back().as_span()
                    ));
                }
                else if (arity == 4) {
                    std::string entry_name = nb::cast<std::string>(tup[0]);
                    std::filesystem::path archive_path = nb::cast<std::filesystem::path>(tup[1]);
                    const int64_t raw_offset = nb::cast<int64_t>(tup[2]);
                    const int64_t raw_size = nb::cast<int64_t>(tup[3]);
                    if (raw_offset < 0 || raw_offset > std::numeric_limits<uint32_t>::max() ||
                        raw_size < 0 || raw_size > std::numeric_limits<uint32_t>::max()) {
                        throw nb::value_error("Archive slice offset and size must be within 32-bit unsigned bounds.");
                    }
                    items.push_back(lotm::big::PackSourceItem::from_archive_slice(
                        std::move(entry_name),
                        std::move(archive_path),
                        static_cast<uint32_t>(raw_offset),
                        static_cast<uint32_t>(raw_size)
                    ));
                }
                else {
                    throw nb::value_error("Source descriptor must have length 2 (name, buffer) or 4 (name, archive_path, offset, size).");
                }
            }

            {
                // Release GIL for the duration of the C++ streaming repack and disk I/O
                nb::gil_scoped_release release;
                lotm::big::BigPacker::pack_from_sources(
                    std::span<const lotm::big::PackSourceItem>(items),
                    output_file,
                    safe_cb
                );
            }
                },
                nb::arg("sources"), nb::arg("output_file"), nb::arg("progress_callback") = nb::none(),
                "Streams a mix of in-memory buffers and on-disk BIG4 archive byte ranges into a compliant BIG4 archive")
            .def_static("pack_to_memory", [](const std::filesystem::path& source_dir, nb::object cb) {
            auto safe_cb = make_safe_progress_cb(cb);

            PythonBytesAllocator allocator;
            {
                // Release GIL for the duration of the C++ disk I/O and serialization
                nb::gil_scoped_release release;
                lotm::big::BigPacker::pack_to_memory(
                    source_dir,
                    [&](std::size_t s) { return allocator.allocate(s); },
                    safe_cb
                );
            }
            return allocator.steal();
                },
                nb::arg("source"), nb::arg("progress_callback") = nb::none(),
                "Packs a directory tree directly into an in-memory BIG4 archive bytes object")
            .def_static("pack_to_memory", [](const std::vector<std::pair<std::string, nb::object>>& files, nb::object cb) {
            auto safe_cb = make_safe_progress_cb(cb);

            std::vector<ScopedPyBuffer> pinned_buffers;
            pinned_buffers.reserve(files.size());
            std::vector<std::pair<std::string, std::span<const uint8_t>>> span_files;
            span_files.reserve(files.size());

            for (const auto& [path, buf_obj] : files) {
                pinned_buffers.emplace_back(buf_obj);
                span_files.emplace_back(path, pinned_buffers.back().as_span());
            }

            PythonBytesAllocator allocator;
            {
                nb::gil_scoped_release release;
                lotm::big::BigPacker::pack_to_memory(
                    std::span<const std::pair<std::string, std::span<const uint8_t>>>(span_files),
                    [&](std::size_t s) { return allocator.allocate(s); },
                    safe_cb
                );
            }
            return allocator.steal();
                },
                nb::arg("source"), nb::arg("progress_callback") = nb::none(),
                "Packs a sequence of (path, buffer) pairs directly into an in-memory BIG4 archive bytes object");

        nb::class_<lotm::big::BigDiffModifiedEntry>(sub, "BigDiffModifiedEntry", "Paired baseline and target entry metadata for a modified archive file")
            .def_ro("base_entry", &lotm::big::BigDiffModifiedEntry::base_entry, "Baseline BigEntry metadata record")
            .def_ro("target_entry", &lotm::big::BigDiffModifiedEntry::target_entry, "Target BigEntry metadata record")
            .def_ro("size_delta", &lotm::big::BigDiffModifiedEntry::size_delta, "Signed byte size difference (target.size - base.size)")
            .def_prop_ro("name", [](const lotm::big::BigDiffModifiedEntry& self) { return self.target_entry.name; }, "Internal path of the target entry")
            .def_prop_ro("size", [](const lotm::big::BigDiffModifiedEntry& self) { return self.target_entry.size; }, "Size of the target entry in bytes")
            .def_prop_ro("offset", [](const lotm::big::BigDiffModifiedEntry& self) { return self.target_entry.offset; }, "Byte offset of the target entry within its archive")
            .def("__eq__", [](const lotm::big::BigDiffModifiedEntry& self, const lotm::big::BigDiffModifiedEntry& other) { return self == other; })
            .def("__lt__", [](const lotm::big::BigDiffModifiedEntry& self, const lotm::big::BigDiffModifiedEntry& other) { return self < other; })
            .def("__hash__", [](const lotm::big::BigDiffModifiedEntry& self) { return std::hash<lotm::big::BigDiffModifiedEntry>{}(self); })
            .def("__repr__", [](const lotm::big::BigDiffModifiedEntry& self) {
            const std::string delta_prefix = self.size_delta >= 0 ? "+" : "";
            return "<BigDiffModifiedEntry name='" + self.target_entry.name +
                "' base_size=" + std::to_string(self.base_entry.size) +
                " target_size=" + std::to_string(self.target_entry.size) +
                " size_delta=" + delta_prefix + std::to_string(self.size_delta) + ">";
                });

        nb::class_<lotm::big::BigDiffResult>(sub, "BigDiffResult", "Comparison result categorizing entries between two BIG4 archives")
            .def_ro("added", &lotm::big::BigDiffResult::added, "Entries present only in the target archive")
            .def_ro("removed", &lotm::big::BigDiffResult::removed, "Entries present only in the base archive")
            .def_ro("modified", &lotm::big::BigDiffResult::modified, "Entries present in both archives with differing content")
            .def_ro("unchanged", &lotm::big::BigDiffResult::unchanged, "Entries present in both archives with identical content")
            .def_prop_ro("has_differences", &lotm::big::BigDiffResult::has_differences, "True if any entries were added, removed, or modified")
            .def("__repr__", [](const lotm::big::BigDiffResult& res) {
            return "<BigDiffResult added=" + std::to_string(res.added.size()) +
                " removed=" + std::to_string(res.removed.size()) +
                " modified=" + std::to_string(res.modified.size()) +
                " unchanged=" + std::to_string(res.unchanged.size()) + ">";
                });

        auto diff_cls = nb::class_<lotm::big::BigDiff>(sub, "BigDiff", "Comparison and delta patch engine for BIG4 archives");
        bind_diff_pair<lotm::big::BigArchive, lotm::big::BigArchive>(diff_cls);
        bind_diff_pair<lotm::big::BigOverlay, lotm::big::BigOverlay>(diff_cls);
        bind_diff_pair<lotm::big::BigArchive, lotm::big::BigOverlay>(diff_cls);
        bind_diff_pair<lotm::big::BigOverlay, lotm::big::BigArchive>(diff_cls);

        diff_cls
            .def_static("compare", [](const std::filesystem::path& base, const std::filesystem::path& target, const nb::object& filter_pattern, nb::object cb) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            auto safe_cb = make_safe_progress_cb(cb);
            nb::gil_scoped_release release;
            const lotm::big::BigArchive base_arc(base);
            const lotm::big::BigArchive target_arc(target);
            if (filter.is_exact) {
                return lotm::big::BigDiff::compare_exact(base_arc, target_arc, filter.exact_entries, safe_cb);
            }
            return lotm::big::BigDiff::compare(base_arc, target_arc, filter.glob_pattern, safe_cb);
                },
                nb::arg("base"), nb::arg("target"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                "Compares two BIG4 archive files on disk")
            .def_static("create_patch_to_memory", [](const std::filesystem::path& base, const std::filesystem::path& target, const nb::object& filter_pattern, nb::object cb) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            auto safe_cb = make_safe_progress_cb(cb);

            PythonBytesAllocator allocator;
            {
                nb::gil_scoped_release release;
                const lotm::big::BigArchive base_arc(base);
                const lotm::big::BigArchive target_arc(target);
                if (filter.is_exact) {
                    lotm::big::BigDiff::create_patch_to_memory_exact(
                        base_arc, target_arc,
                        [&](std::size_t s) { return allocator.allocate(s); },
                        filter.exact_entries, safe_cb
                    );
                }
                else {
                    lotm::big::BigDiff::create_patch_to_memory(
                        base_arc, target_arc,
                        [&](std::size_t s) { return allocator.allocate(s); },
                        filter.glob_pattern, safe_cb
                    );
                }
            }
            return allocator.steal();
                },
                nb::arg("base"), nb::arg("target"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                "Packs only added and modified entries between two BIG4 files on disk into memory")
            .def_static("create_patch", [](const std::filesystem::path& base, const std::filesystem::path& target, const std::filesystem::path& output_file, const nb::object& filter_pattern, nb::object cb) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            auto safe_cb = make_safe_progress_cb(cb);

            // Release GIL for the duration of the C++ diff and disk I/O
            nb::gil_scoped_release release;
            const lotm::big::BigArchive base_arc(base);
            const lotm::big::BigArchive target_arc(target);
            if (filter.is_exact) {
                lotm::big::BigDiff::create_patch_exact(base_arc, target_arc, output_file, filter.exact_entries, safe_cb);
            }
            else {
                lotm::big::BigDiff::create_patch(base_arc, target_arc, output_file, filter.glob_pattern, safe_cb);
            }
                },
                nb::arg("base"), nb::arg("target"), nb::arg("output_file"), nb::arg("filter_pattern").none() = "", nb::arg("progress_callback") = nb::none(),
                "Packs only added and modified entries between two BIG4 files on disk into a patch file");

        nb::class_<lotm::big::BigOverlayEntry>(sub, "BigOverlayEntry", "Effective entry record resolved across a SAGE archive load order")
            .def_ro("entry", &lotm::big::BigOverlayEntry::entry, "Winning BigEntry metadata record")
            .def_ro("source_archive", &lotm::big::BigOverlayEntry::source_archive, "Path to the archive providing the winning entry")
            .def_ro("override_count", &lotm::big::BigOverlayEntry::override_count, "Number of earlier archives overridden by this entry")
            .def_prop_ro("name", [](const lotm::big::BigOverlayEntry& self) { return self.entry.name; }, "Internal path of the entry")
            .def_prop_ro("size", [](const lotm::big::BigOverlayEntry& self) { return self.entry.size; }, "Size of uncompressed data in bytes")
            .def_prop_ro("offset", [](const lotm::big::BigOverlayEntry& self) { return self.entry.offset; }, "Byte offset within the winning archive")
            .def("__eq__", [](const lotm::big::BigOverlayEntry& self, const lotm::big::BigOverlayEntry& other) { return self == other; })
            .def("__lt__", [](const lotm::big::BigOverlayEntry& self, const lotm::big::BigOverlayEntry& other) { return self < other; })
            .def("__hash__", [](const lotm::big::BigOverlayEntry& self) { return std::hash<lotm::big::BigOverlayEntry>{}(self); })
            .def("__repr__", [](const lotm::big::BigOverlayEntry& self) {
            const std::string filename = lotm::core::to_utf8(self.source_archive.filename());
            return "<BigOverlayEntry name='" + self.entry.name + "' source='" + filename +
                "' overrides=" + std::to_string(self.override_count) + ">";
                });

        nb::class_<lotm::big::BigOverlay>(sub, "BigOverlay", "SAGE engine load-order emulator and virtual archive overlay")
            .def(nb::init<>(), "Initializes an empty SAGE archive overlay")
            .def_prop_ro("closed", &lotm::big::BigOverlay::is_closed, "True if the overlay has been closed")
            .def("close", &lotm::big::BigOverlay::close, "Closes the overlay and releases its mounted index tables")
            .def("__enter__", [](nb::object self) {
            if (nb::cast<const lotm::big::BigOverlay&>(self).is_closed()) throw lotm::big::BigArchiveError("Cannot enter context with a closed overlay.");
            return self;
                }, "Enters the runtime context related to this overlay")
            .def("__exit__", [](lotm::big::BigOverlay& self, nb::handle, nb::handle, nb::handle) {
            self.close();
                }, nb::arg("exc_type") = nb::none(), nb::arg("exc_val") = nb::none(), nb::arg("exc_tb") = nb::none(),
                    "Exits the runtime context and closes the overlay")
            .def_static("from_directory", &lotm::big::BigOverlay::from_directory,
                nb::arg("dir_path"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Scans a directory for .big files, sorts them alphabetically, and mounts them")
            .def_static("from_archives", &lotm::big::BigOverlay::from_archives,
                nb::arg("archive_paths"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Mounts a sequence of .big archive files in the specified load order")
            .def("mount", &lotm::big::BigOverlay::mount,
                nb::arg("archive_path"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Mounts a single .big archive on top of the current overlay")
            .def_prop_ro("mounted_archives", &lotm::big::BigOverlay::get_mounted_archives,
                "List of mounted archive paths in load order")
            .def("get_entries", [](const lotm::big::BigOverlay& self, const nb::object& filter_pattern) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            nb::gil_scoped_release release;
            if (filter.is_exact) {
                return self.get_entries_exact(filter.exact_entries);
            }
            return self.get_entries(filter.glob_pattern);
                },
                nb::arg("filter_pattern").none() = "",
                "Returns all effective entries in the overlay sorted alphabetically")
            .def("resolve", &lotm::big::BigOverlay::resolve,
                nb::arg("entry_name"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Resolves the winning BigOverlayEntry for a specific internal path")
            .def("resolve_all", &lotm::big::BigOverlay::resolve_all,
                nb::arg("entry_name"),
                nb::call_guard<nb::gil_scoped_release>(),
                "Resolves the full load-order override chain (oldest first, winning entry last)")
            .def("find_overwrites", [](const lotm::big::BigOverlay& self, const std::filesystem::path& output_dir, const nb::object& filter_pattern) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            nb::gil_scoped_release release;
            if (filter.is_exact) {
                return self.find_overwrites_exact(output_dir, filter.exact_entries);
            }
            return self.find_overwrites(output_dir, filter.glob_pattern);
                },
                nb::arg("output_dir"), nb::arg("filter_pattern").none() = "",
                "Scans output_dir for existing files or directories that would be overwritten by overlay extraction")
            .def("extract_all", [](const lotm::big::BigOverlay& self, const std::filesystem::path& out_dir, nb::object cb, const nb::object& filter_pattern, bool create_directories, bool safe_mode) {
            const ParsedFilter filter = parse_filter_pattern(filter_pattern);
            auto safe_cb = make_safe_progress_cb(cb);

            nb::gil_scoped_release release;
            if (filter.is_exact) {
                self.extract_entries(out_dir, filter.exact_entries, safe_cb, create_directories, safe_mode);
            }
            else {
                self.extract_all(out_dir, safe_cb, filter.glob_pattern, create_directories, safe_mode);
            }
                },
                nb::arg("output_dir"), nb::arg("progress_callback") = nb::none(), nb::arg("filter_pattern").none() = "", nb::arg("create_directories") = true, nb::arg("safe_mode") = false,
                "Extracts all effective winning overlay entries into the specified directory")
            .def("read_entry", [](const lotm::big::BigOverlay& self, std::string_view entry_name, std::optional<Py_ssize_t> max_bytes, Py_ssize_t offset) {
            const auto limit = parse_max_bytes(max_bytes);
            const std::size_t start_offset = parse_offset(offset);
            PythonBytesAllocator allocator;
            {
                nb::gil_scoped_release release;
                self.read_entry_into(
                    entry_name,
                    [&](std::size_t s) { return allocator.allocate(s); },
                    limit,
                    start_offset
                );
            }
            if (limit.has_value() && *limit == 0) {
                warn_zero_max_bytes();
            }
            return allocator.steal();
                },
                nb::arg("entry_name"), nb::arg("max_bytes") = nb::none(), nb::kw_only(), nb::arg("offset") = 0,
                "Reads the effective winning entry payload directly into memory as bytes")
            .def("extract_entry_to_file", [](const lotm::big::BigOverlay& self, std::string_view entry_name, const std::filesystem::path& destination_file, nb::object cb, bool atomic) {
            auto safe_cb = make_safe_progress_cb(cb);
            nb::gil_scoped_release release;
            return self.extract_entry_to_file(entry_name, destination_file, safe_cb, atomic);
                },
                nb::arg("entry_name"), nb::arg("destination_file"), nb::kw_only(), nb::arg("progress_callback") = nb::none(), nb::arg("atomic") = true,
                "Extracts the effective winning entry payload directly to destination_file and returns bytes written")
            .def("stream_entry", [](const lotm::big::BigOverlay& self, std::string_view entry_name, nb::object cb) {
            auto safe_cb = make_safe_chunk_cb(cb);
            if (!safe_cb) return;
            nb::gil_scoped_release release;
            self.stream_entry(entry_name, safe_cb);
                },
                nb::arg("entry_name"), nb::arg("chunk_callback"),
                "Streams the effective winning entry payload in chunks to the provided callback.");
    }

} // namespace lotm::python
