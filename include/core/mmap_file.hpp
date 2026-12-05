/**
 * @file include/core/mmap_file.hpp
 * @brief RAII OS memory-mapped read-only file wrapper shared across text parsers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/sage_limits.hpp>

#include <cstddef>
#include <filesystem>
#include <string_view>

namespace lotm::core {

    /**
     * @brief RAII Memory Mapped File for zero-copy read-only file ingestion.
     *        Utilizes opaque pointers to prevent leaking <windows.h> into headers.
     */
    class MMapFile {
    public:
        explicit MMapFile(
            const std::filesystem::path& path,
            std::size_t max_file_size = MAX_TEXT_FILE_SIZE
        );
        ~MMapFile() noexcept;

        MMapFile(const MMapFile&) = delete;
        MMapFile& operator=(const MMapFile&) = delete;

        MMapFile(MMapFile&& other) noexcept;
        MMapFile& operator=(MMapFile&& other) noexcept;

        [[nodiscard]] std::string_view view() const noexcept {
            return { data_ ? data_ : "", size_ };
        }

        [[nodiscard]] std::size_t size() const noexcept { return size_; }
        [[nodiscard]] bool empty() const noexcept { return size_ == 0; }

    private:
        void release() noexcept;

        std::size_t size_{ 0 };
        const char* data_{ nullptr };
        void* file_handle_{ nullptr };
        void* map_handle_{ nullptr };
    };

} // namespace lotm::core
