/**
 * @file include/big/big_overlay.hpp
 * @brief Declaration of SAGE load-order archive overlay engine
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <big/big_archive.hpp>
#include <big/types.hpp>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <span>
#include <string>
#include <compare>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

namespace lotm::big {

    struct BigOverlayEntry {
        BigEntry entry;
        std::filesystem::path source_archive;
        uint32_t override_count{ 0 };

        bool operator==(const BigOverlayEntry&) const = default;
        auto operator<=>(const BigOverlayEntry&) const = default;
    };

    class BigOverlay {
    public:
        BigOverlay() = default;

        // Scans a directory for .big files, sorts them in SAGE alphabetical order, and mounts them
        [[nodiscard]] static BigOverlay from_directory(const std::filesystem::path& dir_path);

        // Mounts an explicit sequence of .big archive files in the provided order
        [[nodiscard]] static BigOverlay from_archives(const std::vector<std::filesystem::path>& archive_paths);

        // Mounts a single .big archive on top of the current overlay state
        void mount(const std::filesystem::path& archive_path);

        // Returns the list of mounted archive paths in load order
        [[nodiscard]] std::vector<std::filesystem::path> get_mounted_archives() const;

        // Returns all effective entries in the overlay (optionally filtered by a glob pattern)
        [[nodiscard]] std::vector<BigOverlayEntry> get_entries(std::string_view filter_pattern = {}) const;

        // Returns effective entries matching an explicit case-insensitive list of paths
        [[nodiscard]] std::vector<BigOverlayEntry> get_entries_exact(std::span<const std::string> exact_entries) const;

        // Resolves the winning entry and source archive for a specific internal file path
        [[nodiscard]] BigOverlayEntry resolve(std::string_view entry_name) const;

        // Resolves the full load-order override chain (oldest/base first, newest/winner last)
        [[nodiscard]] std::vector<BigOverlayEntry> resolve_all(std::string_view entry_name) const;

        // Scans output_dir for existing files or directories that would be overwritten by extraction
        [[nodiscard]] std::vector<BigOverwriteEntry> find_overwrites(
            const std::filesystem::path& output_dir,
            std::string_view filter_pattern = {}
        ) const;

        // Scans output_dir for collisions across an explicit case-insensitive list of paths
        [[nodiscard]] std::vector<BigOverwriteEntry> find_overwrites_exact(
            const std::filesystem::path& output_dir,
            std::span<const std::string> exact_entries
        ) const;

        // Extracts all effective winning entries to the output directory
        void extract_all(
            const std::filesystem::path& output_dir,
            ProgressCallback progress_callback = {},
            std::string_view filter_pattern = {},
            bool create_directories = true,
            bool safe_mode = false
        ) const;

        // Extracts an explicit case-insensitive list of effective winning entries to the output directory
        void extract_entries(
            const std::filesystem::path& output_dir,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {},
            bool create_directories = true,
            bool safe_mode = false
        ) const;

        // Reads the effective winning entry payload directly into memory
        [[nodiscard]] std::vector<uint8_t> read_entry(
            std::string_view entry_name,
            std::optional<std::size_t> max_bytes = std::nullopt,
            std::size_t offset = 0
        ) const;

        // Reads the effective winning entry payload into a caller-allocated buffer
        void read_entry_into(
            std::string_view entry_name,
            const BufferAllocator& allocator,
            std::optional<std::size_t> max_bytes = std::nullopt,
            std::size_t offset = 0
        ) const;

        // Extracts the effective winning entry payload directly to destination_file and returns bytes written
        uint64_t extract_entry_to_file(
            std::string_view entry_name,
            const std::filesystem::path& destination_file,
            ProgressCallback progress_callback = {},
            bool atomic = true
        ) const;

        // Streams the effective winning entry payload in chunks to the provided callback
        void stream_entry(std::string_view entry_name, ChunkCallback chunk_cb) const;

        // Releases the in-memory index and marks the overlay as closed
        void close() noexcept;

        [[nodiscard]] bool is_closed() const noexcept;

    private:
        bool is_closed_{ false };

        struct OverlayCandidate {
            BigEntry entry;
            std::size_t archive_index{ 0 };
        };

        struct OverlayRecord {
            std::vector<OverlayCandidate> history;

            [[nodiscard]] const OverlayCandidate& winner() const noexcept {
                return history.back();
            }

            [[nodiscard]] uint32_t override_count() const noexcept {
                return static_cast<uint32_t>(history.size() - 1);
            }
        };

        [[nodiscard]] const OverlayRecord& find_record(
            std::string_view entry_name,
            const char* closed_error_msg
        ) const;

        std::vector<std::pair<std::filesystem::path, BigArchive>> archives_;
        std::unordered_map<std::string, OverlayRecord> index_map_;
    };

} // namespace lotm::big

template <>
struct std::hash<lotm::big::BigOverlayEntry> {
    std::size_t operator()(const lotm::big::BigOverlayEntry& e) const noexcept {
        std::size_t h1 = std::hash<lotm::big::BigEntry>{}(e.entry);
        std::size_t h2 = std::filesystem::hash_value(e.source_archive);
        std::size_t h3 = std::hash<uint32_t>{}(e.override_count);
        return h1 ^ (h2 << 1) ^ (h3 << 2);
    }
};
