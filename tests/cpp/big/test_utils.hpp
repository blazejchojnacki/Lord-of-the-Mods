/**
 * @file tests/cpp/big/test_utils.hpp
 * @brief Common test fixtures and utilities for lotm::big Catch2 test suite.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <core/endian.hpp>

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <string>
#include <system_error>
#include <utility>
#include <vector>

// Windows specific. Change for POSIX
#include <share.h>

namespace lotm::big::testing {

    // RAII Helper to create temporary binary files and directories for testing
    class ScopedTempEnv {
    public:
        std::filesystem::path root_dir;
        std::filesystem::path test_file;
        std::filesystem::path out_dir;

        ScopedTempEnv() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name = "lotm_unpack_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_dir = std::filesystem::temp_directory_path() / dir_name;
            std::filesystem::create_directories(root_dir);
            test_file = root_dir / "test.big";
            out_dir = root_dir / "out";
        }

        ~ScopedTempEnv() {
            std::error_code ec;
            std::filesystem::remove_all(root_dir, ec);
        }

        ScopedTempEnv(const ScopedTempEnv&) = delete;
        ScopedTempEnv& operator=(const ScopedTempEnv&) = delete;

        // Helper to generate a valid BIG4 file dynamically
        void write_big_file(const char* magic, const std::vector<std::pair<std::string, std::string>>& entries) {
            std::ofstream out(test_file, std::ios::binary);

            out.write(magic, 4);

            // Placeholder for total size
            uint32_t dummy_total = 0;
            out.write(reinterpret_cast<const char*>(&dummy_total), 4);

            uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(entries.size()));
            out.write(reinterpret_cast<const char*>(&num_files), 4);

            // Calculate Header Size: 16 bytes base + size of all index entries
            uint32_t header_size = 16;
            for (const auto& entry : entries) {
                header_size += 8 + static_cast<uint32_t>(entry.first.size()) + 1;
            }

            uint32_t be_header_size = lotm::core::to_big_endian(header_size);
            out.write(reinterpret_cast<const char*>(&be_header_size), 4);

            // Write Index
            uint32_t current_offset = header_size;
            for (const auto& entry : entries) {
                uint32_t be_offset = lotm::core::to_big_endian(current_offset);
                uint32_t be_size = lotm::core::to_big_endian(static_cast<uint32_t>(entry.second.size()));

                out.write(reinterpret_cast<const char*>(&be_offset), 4);
                out.write(reinterpret_cast<const char*>(&be_size), 4);
                out.write(entry.first.c_str(), static_cast<std::streamsize>(entry.first.size() + 1)); // include null terminator

                current_offset += static_cast<uint32_t>(entry.second.size());
            }

            // Write Payloads
            for (const auto& entry : entries) {
                out.write(entry.second.c_str(), static_cast<std::streamsize>(entry.second.size()));
            }

            // Fix up total size (Little Endian)
            uint32_t total_size = current_offset;
            out.seekp(4, std::ios::beg);
            uint32_t le_total_size = lotm::core::to_little_endian(total_size);
            out.write(reinterpret_cast<const char*>(&le_total_size), 4);
        }
    };

    // RAII exclusive file lock using Windows _wfsopen(_SH_DENYRW) to force deterministic I/O failures
    class ScopedExclusiveFileLock {
    public:
        explicit ScopedExclusiveFileLock(const std::filesystem::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedExclusiveFileLock() noexcept {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedExclusiveFileLock(const ScopedExclusiveFileLock&) = delete;
        ScopedExclusiveFileLock& operator=(const ScopedExclusiveFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

} // namespace lotm::big::testing
