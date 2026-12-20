/**
 * @file include/big/big_archive.hpp
 * @brief Declaration of BIG unpacking object
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <big/types.hpp>
#include <compare>
#include <filesystem>
#include <functional>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>
#include <cstdint>

namespace lotm::big {

    struct BigOverwriteEntry {
        BigEntry entry;
        std::filesystem::path target_path;
        uint64_t existing_size{ 0 };
        bool is_directory{ false };

        bool operator==(const BigOverwriteEntry&) const = default;
        auto operator<=>(const BigOverwriteEntry&) const = default;
    };

    class BigArchive {
    public:
        // Parses the header and file index immediately upon construction
        explicit BigArchive(std::filesystem::path file_path);

        // Extracts all files to the output directory
        void extract_all(
            const std::filesystem::path& output_dir,
            ProgressCallback progress_callback = {},
            std::string_view filter_pattern = {},
            bool create_directories = true,
            bool safe_mode = false
        ) const;

        // Extracts an explicit case-insensitive list of archive entries to the output directory
        void extract_entries(
            const std::filesystem::path& output_dir,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {},
            bool create_directories = true,
            bool safe_mode = false
        ) const;

        // Scans output_dir for existing files or directories that would be overwritten by extraction
        [[nodiscard]] std::vector<BigOverwriteEntry> find_overwrites(
            const std::filesystem::path& output_dir,
            std::string_view filter_pattern = {}
        ) const;

        // Scans output_dir for collisions across an explicit case-insensitive list of archive entries
        [[nodiscard]] std::vector<BigOverwriteEntry> find_overwrites_exact(
            const std::filesystem::path& output_dir,
            std::span<const std::string> exact_entries
        ) const;

        // Resolves the metadata record for a single archive entry by its internal path in O(1)
        [[nodiscard]] const BigEntry& resolve(std::string_view entry_name) const;

        // Reads a single archive entry into memory by its internal path
        [[nodiscard]] std::vector<uint8_t> read_entry(
            std::string_view entry_name,
            std::optional<std::size_t> max_bytes = std::nullopt,
            std::size_t offset = 0
        ) const;

        // Reads a single archive entry into memory using its metadata record
        [[nodiscard]] std::vector<uint8_t> read_entry(
            const BigEntry& entry,
            std::optional<std::size_t> max_bytes = std::nullopt,
            std::size_t offset = 0
        ) const;

        // Reads a single archive entry into a caller-allocated buffer (optionally bounded to max_bytes from offset)
        void read_entry_into(
            const BigEntry& entry,
            const BufferAllocator& allocator,
            std::optional<std::size_t> max_bytes = std::nullopt,
            std::size_t offset = 0
        ) const;

        // Extracts a single archive entry by internal path to destination_file and returns bytes written
        uint64_t extract_entry_to_file(
            std::string_view entry_name,
            const std::filesystem::path& destination_file,
            ProgressCallback progress_callback = {},
            bool atomic = true
        ) const;

        // Extracts a single archive entry record to destination_file and returns bytes written
        uint64_t extract_entry_to_file(
            const BigEntry& entry,
            const std::filesystem::path& destination_file,
            ProgressCallback progress_callback = {},
            bool atomic = true
        ) const;

        // Streams an entry's payload in chunks to the provided callback
        void stream_entry(std::string_view entry_name, ChunkCallback chunk_cb) const;

        // Streams an entry's payload in chunks to the provided callback using its metadata record
        void stream_entry(const BigEntry& entry, ChunkCallback chunk_cb) const;

        // Validates that the cumulative size of matching entries does not exceed the amplification ratio
        uintmax_t validate_extraction_quota(std::string_view filter_pattern = {}) const;

        // Validates that the cumulative size of explicitly listed entries does not exceed the amplification ratio
        uintmax_t validate_extraction_quota_exact(std::span<const std::string> exact_entries) const;

        // Returns the underlying archive file path
        [[nodiscard]] const std::filesystem::path& file_path() const noexcept;

        // Releases the in-memory index and marks the archive as closed
        void close() noexcept;

        [[nodiscard]] bool is_closed() const noexcept;

        [[nodiscard]] std::vector<BigEntry> get_entries(std::string_view filter_pattern = {}) const;

        [[nodiscard]] std::vector<BigEntry> get_entries_exact(std::span<const std::string> exact_entries) const;

    private:
        std::filesystem::path file_path_;
        std::vector<BigEntry> entries_;
        std::unordered_map<std::string, std::size_t> index_map_;
        uintmax_t physical_size_{ 0 };
        uint32_t total_size_{ 0 };
        uint32_t header_size_{ 0 };
        bool is_closed_{ false };
    };

} // namespace lotm::big

template <>
struct std::hash<lotm::big::BigEntry> {
    std::size_t operator()(const lotm::big::BigEntry& e) const noexcept {
        std::size_t h1 = std::hash<uint32_t>{}(e.offset);
        std::size_t h2 = std::hash<uint32_t>{}(e.size);
        std::size_t h3 = std::hash<std::string>{}(e.name);
        return h1 ^ (h2 << 1) ^ (h3 << 2);
    }
};

template <>
struct std::hash<lotm::big::BigOverwriteEntry> {
    std::size_t operator()(const lotm::big::BigOverwriteEntry& e) const noexcept {
        std::size_t h1 = std::hash<lotm::big::BigEntry>{}(e.entry);
        std::size_t h2 = std::filesystem::hash_value(e.target_path);
        std::size_t h3 = std::hash<uint64_t>{}(e.existing_size);
        std::size_t h4 = std::hash<bool>{}(e.is_directory);
        return h1 ^ (h2 << 1) ^ (h3 << 2) ^ (h4 << 3);
    }
};
