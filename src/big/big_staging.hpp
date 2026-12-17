/**
 * @file src/big/big_staging.hpp
 * @brief Internal extraction validation, overwrite probing, and transactional staging helpers for lotm_big.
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
#include <fstream>
#include <optional>
#include <string_view>
#include <vector>

namespace lotm::big::detail {

    inline constexpr std::size_t EXTRACT_CHUNK_SIZE = 1024 * 1024;
    inline constexpr std::string_view STAGING_DIR_PREFIX = ".lotm_stg_";

    [[nodiscard]] std::filesystem::path from_utf8(std::string_view sv);

    // Shared security and containment validator for entry paths under canonical_output_dir
    [[nodiscard]] std::filesystem::path validate_and_resolve_entry_path(
        const BigEntry& entry,
        const std::filesystem::path& canonical_output_dir,
        bool reject_staging_prefix
    );

    // Probes canonical_output_dir / entry_rel_path for an existing file or directory collision
    [[nodiscard]] std::optional<BigOverwriteEntry> probe_overwrite_collision(
        const BigEntry& entry,
        const std::filesystem::path& canonical_output_dir,
        const std::filesystem::path& entry_rel_path
    );

    // Streams a single entry payload to target_path with progress reporting and cancellation cleanup
    void extract_entry_to_path(
        std::ifstream& file,
        const BigEntry& entry,
        const std::filesystem::path& target_path,
        std::vector<char>& buffer,
        uint64_t& total_bytes_transferred,
        uint64_t total_archive_size,
        const ProgressCallback& progress_callback
    );

    // Streams a single entry payload directly to destination_file (atomically via sibling temp file when atomic=true)
    uint64_t extract_single_entry_to_file(
        std::ifstream& file,
        const BigEntry& entry,
        const std::filesystem::path& destination_file,
        const ProgressCallback& progress_callback,
        bool atomic
    );

    // Creates output_dir (and any missing ancestors) while recording newly created directories
    [[nodiscard]] std::vector<std::filesystem::path> create_output_dir_tracked(
        const std::filesystem::path& output_dir
    );

    // RAII guard managing the hidden same-volume staging directory and rollback cleanup
    class StagingScope {
    public:
        StagingScope(
            const std::filesystem::path& output_dir,
            std::vector<std::filesystem::path> created_output_ancestors
        );

        ~StagingScope() noexcept;

        StagingScope(const StagingScope&) = delete;
        StagingScope& operator=(const StagingScope&) = delete;

        [[nodiscard]] const std::filesystem::path& payload_dir() const noexcept { return payload_dir_; }
        [[nodiscard]] const std::filesystem::path& backup_dir() const noexcept { return backup_dir_; }

        // Phase 2: Atomic same-volume commit with backup-and-rollback on mid-commit I/O faults
        void commit_staged_entries(
            const std::filesystem::path& committed_output_dir,
            const std::vector<std::filesystem::path>& unique_rel_paths
        );

        void commit_and_cleanup() noexcept;

    private:
        void cleanup_staging() noexcept;
        void cleanup_created_ancestors() noexcept;

        std::filesystem::path staging_dir_{};
        std::filesystem::path payload_dir_{};
        std::filesystem::path backup_dir_{};
        std::vector<std::filesystem::path> created_output_ancestors_{};
        bool committed_{ false };
    };

} // namespace lotm::big::detail

