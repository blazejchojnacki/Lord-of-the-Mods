/**
 * @file src/bindings/py_utils.hpp
 * @brief Shared RAII Python Buffer Protocol wrapper and sequence binding helpers for nanobind modules.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <nanobind/nanobind.h>
#include <nanobind/make_iterator.h>
#include <nanobind/stl/vector.h>

#include <core/encoding.hpp>
#include <core/stable_vector.hpp>

#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string_view>
#include <utility>
#include <vector>

namespace lotm::python {

    /**
     * @brief RAII wrapper around Py_buffer for zero-copy Python Buffer Protocol ingestion.
     */
    struct ScopedPyBuffer {
        Py_buffer view{};
        bool valid{ false };

        explicit ScopedPyBuffer(nanobind::handle obj) {
            if (PyObject_GetBuffer(obj.ptr(), &view, PyBUF_SIMPLE) != 0) {
                throw nanobind::python_error();
            }
            valid = true;
        }

        ScopedPyBuffer(const ScopedPyBuffer&) = delete;
        ScopedPyBuffer& operator=(const ScopedPyBuffer&) = delete;

        ScopedPyBuffer(ScopedPyBuffer&& other) noexcept
            : view(other.view), valid(other.valid) {
            other.valid = false;
        }

        ScopedPyBuffer& operator=(ScopedPyBuffer&& other) noexcept {
            if (this != &other) {
                if (valid) {
                    PyBuffer_Release(&view);
                }
                view = other.view;
                valid = other.valid;
                other.valid = false;
            }
            return *this;
        }

        ~ScopedPyBuffer() {
            if (valid) {
                PyBuffer_Release(&view);
            }
        }

        [[nodiscard]] std::span<const uint8_t> as_span() const noexcept {
            return std::span<const uint8_t>(
                static_cast<const uint8_t*>(view.buf),
                static_cast<std::size_t>(view.len)
            );
        }
    };

    /**
     * @brief Parses an optional Python line_ending literal ('\n' or '\r\n') into lotm::core::LineEnding.
     */
    [[nodiscard]] inline std::optional<lotm::core::LineEnding> parse_py_line_ending(
        const std::optional<std::string_view>& value
    ) {
        if (!value.has_value()) {
            return std::nullopt;
        }
        const auto parsed = lotm::core::parse_line_ending(*value);
        if (!parsed.has_value()) {
            throw nanobind::value_error("Invalid line_ending (expected '\\n' or '\\r\\n').");
        }
        return *parsed;
    }

    /**
     * @brief Validates an optional Python `max_bytes` ceiling against `[0, hard_cap]`.
     */
    [[nodiscard]] inline std::optional<std::size_t> parse_py_max_bytes(
        nanobind::handle max_bytes,
        std::size_t hard_cap = lotm::core::MAX_TEXT_FILE_SIZE
    ) {
        if (max_bytes.is_none()) {
            return std::nullopt;
        }
        if (nanobind::isinstance<nanobind::bool_>(max_bytes) ||
            !nanobind::isinstance<nanobind::int_>(max_bytes)) {
            throw nanobind::type_error("max_bytes must be an integer or None.");
        }
        Py_ssize_t value = 0;
        try {
            value = nanobind::cast<Py_ssize_t>(max_bytes);
        }
        catch (const nanobind::cast_error&) {
            throw nanobind::value_error(
                ("max_bytes must be between 0 and " + std::to_string(hard_cap) + ".").c_str()
            );
        }
        if (value < 0 || static_cast<std::size_t>(value) > hard_cap) {
            throw nanobind::value_error(
                ("max_bytes must be between 0 and " + std::to_string(hard_cap) + ".").c_str()
            );
        }
        return static_cast<std::size_t>(value);
    }

    /**
     * @brief Normalizes signed Python sequence indices with bounds validation.
     */
    [[nodiscard]] inline std::size_t normalize_py_index(Py_ssize_t index, std::size_t size) {
        if (index < 0) {
            index += static_cast<Py_ssize_t>(size);
        }
        if (index < 0 || static_cast<std::size_t>(index) >= size) {
            throw nanobind::index_error("Index out of range");
        }
        return static_cast<std::size_t>(index);
    }

    /**
     * @brief Normalizes signed Python insert indices matching `list.insert` clamping semantics.
     */
    [[nodiscard]] inline std::size_t normalize_py_insert_index(Py_ssize_t index, std::size_t size) noexcept {
        if (index < 0) {
            index += static_cast<Py_ssize_t>(size);
            if (index < 0) {
                return 0;
            }
        }
        if (static_cast<std::size_t>(index) > size) {
            return size;
        }
        return static_cast<std::size_t>(index);
    }

    /**
     * @brief Builds a Python list of internal references to elements in a heap-stable container.
     */
    template <typename ContainerT, typename ElemT>
    [[nodiscard]] nanobind::list make_reference_list(nanobind::handle self, ContainerT& container) {
        nanobind::list result;
        for (ElemT& elem : container) {
            result.append(nanobind::cast(elem, nanobind::rv_policy::reference_internal, self));
        }
        return result;
    }

    /**
     * @brief Builds a Python list of internal references from non-owning element pointers.
     */
    template <typename ElemT>
    [[nodiscard]] nanobind::list make_ptr_reference_list(
        nanobind::handle self,
        const std::vector<ElemT*>& ptrs
    ) {
        nanobind::list result;
        for (ElemT* ptr : ptrs) {
            result.append(nanobind::cast(*ptr, nanobind::rv_policy::reference_internal, self));
        }
        return result;
    }

    /**
     * @brief Binds standard Python sequence and positional mutation methods
     *        (property, append, insert, pop, move, clear, len, getitem, setitem, delitem, iter)
     *        with internal reference semantics over a lotm::core::StableVector member.
     */
    template <typename ContainerT, typename ItemT, auto StorageMember>
    void bind_sequence_protocol(
        nanobind::class_<ContainerT>& cls,
        const char* prop_name,
        const char* prop_doc,
        const char* item_arg_name,
        const char* append_doc
    ) {
        namespace nb = nanobind;
        cls.def_prop_rw(prop_name,
            [](nb::handle self) {
                auto& obj = nb::cast<ContainerT&>(self);
                return make_reference_list<lotm::core::StableVector<ItemT>, ItemT>(self, obj.*StorageMember);
            },
            [](ContainerT& self, std::vector<ItemT> new_items) {
                (self.*StorageMember).assign_from(std::move(new_items));
            },
            prop_doc)
            .def("append", [](ContainerT& self, ItemT item) {
            self.append(std::move(item));
                }, nb::arg(item_arg_name), append_doc)
            .def("insert", [](ContainerT& self, Py_ssize_t index, ItemT item) {
            const std::size_t pos = normalize_py_insert_index(index, self.size());
            (self.*StorageMember).insert_at(pos, std::move(item));
                }, nb::arg("index"), nb::arg(item_arg_name),
                    "Inserts a child node at index without reallocating or retiring existing siblings")
            .def("pop", [](ContainerT& self, Py_ssize_t index) -> ItemT {
            const std::size_t pos = normalize_py_index(index, self.size());
            return (self.*StorageMember).pop_at(pos);
                }, nb::arg("index") = -1,
                    "Removes and returns a detached copy of the node at index")
            .def("move", [](ContainerT& self, Py_ssize_t from_index, Py_ssize_t to_index) {
            const std::size_t src = normalize_py_index(from_index, self.size());
            const std::size_t dst = normalize_py_index(to_index, self.size());
            (self.*StorageMember).move_element(src, dst);
                }, nb::arg("from_index"), nb::arg("to_index"),
                    "Moves a child node from from_index to to_index in-place while preserving proxy identity")
            .def("clear", [](ContainerT& self) {
            (self.*StorageMember).clear();
                }, "Removes all child nodes from this container")
            .def("__len__", [](const ContainerT& self) { return self.size(); })
            .def("__getitem__", [](ContainerT& self, Py_ssize_t index) -> ItemT& {
            return (self.*StorageMember)[normalize_py_index(index, self.size())];
                }, nb::arg("index"), nb::rv_policy::reference_internal)
            .def("__setitem__", [](ContainerT& self, Py_ssize_t index, ItemT item) {
            (self.*StorageMember).replace_at(normalize_py_index(index, self.size()), std::move(item));
                }, nb::arg("index"), nb::arg(item_arg_name))
            .def("__delitem__", [](ContainerT& self, Py_ssize_t index) {
            (self.*StorageMember).erase_at(normalize_py_index(index, self.size()));
                }, nb::arg("index"))
            .def("__iter__", [](ContainerT& self) {
            return nb::make_iterator<nb::rv_policy::reference_internal>(
                nb::type<ContainerT>(), "iterator", self.begin(), self.end()
            );
                }, nb::keep_alive<0, 1>());
    }

} // namespace lotm::python
