/**
 * @file include/big/big_diff.hpp
 * @brief Declaration of BIG archive comparison engine
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <big/big_archive.hpp>
#include <big/big_overlay.hpp>
#include <big/types.hpp>
#include <compare>
#include <cstdint>
#include <filesystem>
#include <functional>
#include <span>
#include <string>
#include <string_view>
#include <vector>

namespace lotm::big {

    struct BigDiffModifiedEntry {
        BigEntry base_entry;
        BigEntry target_entry;
        int64_t size_delta{ 0 };

        bool operator==(const BigDiffModifiedEntry&) const = default;
        auto operator<=>(const BigDiffModifiedEntry&) const = default;
    };

    struct BigDiffResult {
        std::vector<BigEntry> added;
        std::vector<BigEntry> removed;
        std::vector<BigDiffModifiedEntry> modified;
        std::vector<BigEntry> unchanged;

        [[nodiscard]] bool has_differences() const noexcept {
            return !added.empty() || !removed.empty() || !modified.empty();
        }
    };

    class BigDiff {
    public:
        // Compares two open BigArchive instances
        [[nodiscard]] static BigDiffResult compare(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Compares two open BigOverlay instances
        [[nodiscard]] static BigDiffResult compare(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Compares an open BigArchive against an open BigOverlay
        [[nodiscard]] static BigDiffResult compare(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Compares an open BigOverlay against an open BigArchive
        [[nodiscard]] static BigDiffResult compare(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Opens and compares two BIG4 archive files from disk
        [[nodiscard]] static BigDiffResult compare(
            const std::filesystem::path& base_path,
            const std::filesystem::path& target_path,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Exact case-insensitive entry-list comparison overloads
        [[nodiscard]] static BigDiffResult compare_exact(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static BigDiffResult compare_exact(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static BigDiffResult compare_exact(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static BigDiffResult compare_exact(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        // Packs only added and modified entries from target_archive into an in-memory BIG4 buffer
        [[nodiscard]] static std::vector<uint8_t> create_patch_to_memory(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            const BufferAllocator& allocator,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static std::vector<uint8_t> create_patch_to_memory(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            const BufferAllocator& allocator,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static std::vector<uint8_t> create_patch_to_memory(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            const BufferAllocator& allocator,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        [[nodiscard]] static std::vector<uint8_t> create_patch_to_memory(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            const BufferAllocator& allocator,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Opens two BIG4 archives from disk and packs only added and modified entries into memory
        [[nodiscard]] static std::vector<uint8_t> create_patch_to_memory(
            const std::filesystem::path& base_path,
            const std::filesystem::path& target_path,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory(
            const std::filesystem::path& base_path,
            const std::filesystem::path& target_path,
            const BufferAllocator& allocator,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Exact case-insensitive entry-list in-memory delta patch overloads
        static void create_patch_to_memory_exact(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            const BufferAllocator& allocator,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory_exact(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            const BufferAllocator& allocator,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory_exact(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            const BufferAllocator& allocator,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_to_memory_exact(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            const BufferAllocator& allocator,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        // Packs only added and modified entries from target_archive into a standalone patch archive on disk
        static void create_patch(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            const std::filesystem::path& output_file,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            const std::filesystem::path& output_file,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            const std::filesystem::path& output_file,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        static void create_patch(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            const std::filesystem::path& output_file,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Opens two BIG4 archives from disk and writes a standalone delta patch archive to output_file
        static void create_patch(
            const std::filesystem::path& base_path,
            const std::filesystem::path& target_path,
            const std::filesystem::path& output_file,
            std::string_view filter_pattern = {},
            ProgressCallback progress_callback = {}
        );

        // Exact case-insensitive entry-list on-disk delta patch overloads
        static void create_patch_exact(
            const BigArchive& base_archive,
            const BigArchive& target_archive,
            const std::filesystem::path& output_file,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_exact(
            const BigOverlay& base_overlay,
            const BigOverlay& target_overlay,
            const std::filesystem::path& output_file,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_exact(
            const BigArchive& base_archive,
            const BigOverlay& target_overlay,
            const std::filesystem::path& output_file,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );

        static void create_patch_exact(
            const BigOverlay& base_overlay,
            const BigArchive& target_archive,
            const std::filesystem::path& output_file,
            std::span<const std::string> exact_entries,
            ProgressCallback progress_callback = {}
        );
    };

} // namespace lotm::big

template <>
struct std::hash<lotm::big::BigDiffModifiedEntry> {
    std::size_t operator()(const lotm::big::BigDiffModifiedEntry& e) const noexcept {
        std::size_t h1 = std::hash<lotm::big::BigEntry>{}(e.base_entry);
        std::size_t h2 = std::hash<lotm::big::BigEntry>{}(e.target_entry);
        std::size_t h3 = std::hash<int64_t>{}(e.size_delta);
        return h1 ^ (h2 << 1) ^ (h3 << 2);
    }
};
