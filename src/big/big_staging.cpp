/**
 * @file src/big/big_staging.cpp
 * @brief Implementation of shared BIG extraction validation, overwrite probing, and safe_mode staging helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include "big_staging.hpp"

#include <big/exceptions.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <exception>
#include <filesystem>
#include <fstream>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <vector>

// Windows specific. Change for POSIX
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

namespace lotm::big::detail {

    namespace {
        using lotm::core::to_utf8;
        using lotm::core::to_lower_ascii;
        using lotm::core::has_win32_namespace_prefix;
        using lotm::core::is_drive_relative_path;

        [[nodiscard]] unsigned long current_process_id() noexcept {
            // Windows specific. Change for POSIX
            return static_cast<unsigned long>(GetCurrentProcessId());
        }

        [[nodiscard]] uint64_t next_staging_seq() noexcept {
            static std::atomic<uint64_t> counter{ 0 };
            return ++counter;
        }

        void hide_directory(const std::filesystem::path& dir) noexcept {
            // Windows specific. Change for POSIX
            const DWORD attrs = GetFileAttributesW(dir.c_str());
            if (attrs != INVALID_FILE_ATTRIBUTES) {
                SetFileAttributesW(dir.c_str(), attrs | FILE_ATTRIBUTE_HIDDEN);
            }
        }

        void move_file_replace(
            const std::filesystem::path& src,
            const std::filesystem::path& dst,
            std::error_code& ec
        ) noexcept {
            // Windows specific. Change for POSIX
            if (MoveFileExW(src.c_str(), dst.c_str(), MOVEFILE_REPLACE_EXISTING) != 0) {
                ec.clear();
            }
            else {
                ec = std::error_code(static_cast<int>(GetLastError()), std::system_category());
            }
        }

        void stream_entry_payload_to_stream(
            std::ifstream& file,
            const BigEntry& entry,
            std::ofstream& out_file,
            const std::filesystem::path& target_path,
            std::vector<char>& buffer,
            uint64_t& total_bytes_transferred,
            uint64_t total_archive_size,
            const ProgressCallback& progress_callback,
            bool remove_on_cancel
        ) {
            if (entry.size > 0) {
                file.seekg(entry.offset, std::ios::beg);
                if (!file) {
                    throw BigArchiveError("Failed to seek to offset for file: " + entry.name);
                }

                // Stream payload through reusable chunk buffer
                uint32_t remaining = entry.size;
                uint64_t file_bytes_transferred = 0;
                while (remaining > 0) {
                    const auto chunk_size = static_cast<std::streamsize>(
                        std::min<std::size_t>(remaining, buffer.size()));
                    file.read(buffer.data(), chunk_size);

                    if (!file || file.gcount() != chunk_size) {
                        throw BigArchiveError("Failed to read payload for file: " + entry.name);
                    }

                    out_file.write(buffer.data(), chunk_size);
                    if (!out_file) {
                        throw BigArchiveError("Failed to write extracted file: " + to_utf8(target_path));
                    }

                    remaining -= static_cast<uint32_t>(chunk_size);
                    file_bytes_transferred += static_cast<uint64_t>(chunk_size);
                    total_bytes_transferred += static_cast<uint64_t>(chunk_size);

                    if (progress_callback) {
                        const ProgressReport report{
                            entry.name,
                            file_bytes_transferred,
                            entry.size,
                            total_bytes_transferred,
                            total_archive_size
                        };
                        if (!progress_callback(report)) {
                            if (remove_on_cancel) {
                                out_file.close();
                                std::error_code rm_ec;
                                std::filesystem::remove(target_path, rm_ec);
                            }
                            throw BigCancelledError("Operation cancelled by progress callback.");
                        }
                    }
                }
            }

            out_file.flush();
            if (!out_file) {
                throw BigArchiveError("Failed to flush extracted file: " + to_utf8(target_path));
            }

            if (entry.size == 0 && progress_callback) {
                const ProgressReport report{
                    entry.name,
                    0,
                    0,
                    total_bytes_transferred,
                    total_archive_size
                };
                if (!progress_callback(report)) {
                    if (remove_on_cancel) {
                        out_file.close();
                        std::error_code rm_ec;
                        std::filesystem::remove(target_path, rm_ec);
                    }
                    throw BigCancelledError("Operation cancelled by progress callback.");
                }
            }
        }
    } // namespace

    std::filesystem::path from_utf8(std::string_view sv) {
        try {
            return lotm::core::utf8_to_path(sv);
        }
        catch (const std::exception&) {
            throw BigSecurityError("Invalid UTF-8 or unmappable characters in entry path: " + std::string(sv));
        }
    }

    std::filesystem::path validate_and_resolve_entry_path(
        const BigEntry& entry,
        const std::filesystem::path& canonical_output_dir,
        bool reject_staging_prefix
    ) {
        if (has_win32_namespace_prefix(entry.name)) {
            throw BigSecurityError("Extended Win32 namespace prefix detected in entry: " + entry.name);
        }

        if (is_drive_relative_path(entry.name)) {
            throw BigSecurityError("Directory traversal via Windows drive-relative path detected in entry: " + entry.name);
        }

        std::filesystem::path entry_rel_path = from_utf8(entry.name);
        if (entry_rel_path.empty() ||
            entry_rel_path.is_absolute() ||
            entry_rel_path.has_root_name() ||
            entry_rel_path.has_root_directory()) {
            throw BigSecurityError("Unsafe or rooted path in archive entry: " + entry.name);
        }

        // Verify path components against device names, alternate streams, and existing symlinks
        std::filesystem::path current_check = canonical_output_dir;
        bool checked_first_component = false;
        for (const auto& part : entry_rel_path) {
            if (part.empty() || part == ".") continue;
            if (part == "..") {
                throw BigSecurityError("Directory traversal (..) detected in entry: " + entry.name);
            }

            const std::string part_utf8 = to_utf8(part);
            if (lotm::core::is_unsafe_ntfs_component(part_utf8)) {
                throw BigSecurityError("Unsafe Windows device name or ADS stream in path: " + entry.name);
            }

            if (reject_staging_prefix && !checked_first_component) {
                checked_first_component = true;
                if (to_lower_ascii(part_utf8).starts_with(STAGING_DIR_PREFIX)) {
                    throw BigSecurityError(
                        "Archive entry collides with reserved staging directory prefix: " + entry.name
                    );
                }
            }

            current_check /= part;
            std::error_code check_ec;
            auto st = std::filesystem::symlink_status(current_check, check_ec);
            if (!check_ec && std::filesystem::is_symlink(st)) {
                throw BigSecurityError("Symlink detected in path (strict abort policy): " + entry.name);
            }
        }

        std::filesystem::path target_path = std::filesystem::weakly_canonical(canonical_output_dir / entry_rel_path);
        auto mismatch_pair = std::mismatch(
            canonical_output_dir.begin(), canonical_output_dir.end(),
            target_path.begin(), target_path.end());

        if (mismatch_pair.first != canonical_output_dir.end() || target_path == canonical_output_dir) {
            throw BigSecurityError("Path traversal attempt detected for file: " + entry.name);
        }

        return entry_rel_path;
    }

    std::optional<BigOverwriteEntry> probe_overwrite_collision(
        const BigEntry& entry,
        const std::filesystem::path& canonical_output_dir,
        const std::filesystem::path& entry_rel_path
    ) {
        const std::filesystem::path dest_path = canonical_output_dir / entry_rel_path;
        std::error_code st_ec;
        const auto st = std::filesystem::symlink_status(dest_path, st_ec);
        if (!st_ec && std::filesystem::exists(st)) {
            const bool is_dir = std::filesystem::is_directory(st);
            uint64_t existing_size = 0;
            if (!is_dir) {
                std::error_code sz_ec;
                const auto sz = std::filesystem::file_size(dest_path, sz_ec);
                if (!sz_ec) {
                    existing_size = static_cast<uint64_t>(sz);
                }
            }
            return BigOverwriteEntry{
                entry,
                dest_path,
                existing_size,
                is_dir
            };
        }
        return std::nullopt;
    }

    void extract_entry_to_path(
        std::ifstream& file,
        const BigEntry& entry,
        const std::filesystem::path& target_path,
        std::vector<char>& buffer,
        uint64_t& total_bytes_transferred,
        uint64_t total_archive_size,
        const ProgressCallback& progress_callback
    ) {
        std::filesystem::path target_subdir = target_path.parent_path();
        if (!target_subdir.empty() && !std::filesystem::exists(target_subdir)) {
            std::filesystem::create_directories(target_subdir);
        }

        std::ofstream out_file(target_path, std::ios::binary);
        if (!out_file.is_open()) {
            throw BigArchiveError("Cannot create output file: " + to_utf8(target_path));
        }

        stream_entry_payload_to_stream(
            file,
            entry,
            out_file,
            target_path,
            buffer,
            total_bytes_transferred,
            total_archive_size,
            progress_callback,
            true
        );
    }

    uint64_t extract_single_entry_to_file(
        std::ifstream& file,
        const BigEntry& entry,
        const std::filesystem::path& destination_file,
        const ProgressCallback& progress_callback,
        bool atomic
    ) {
        if (destination_file.empty()) {
            throw std::invalid_argument("Destination file path cannot be empty.");
        }

        const std::filesystem::path filename = destination_file.filename();
        if (filename.empty() || filename == "." || filename == "..") {
            throw std::invalid_argument(
                "Target output path must include a file name: " + to_utf8(destination_file)
            );
        }

        std::error_code st_ec;
        const auto dest_st = std::filesystem::symlink_status(destination_file, st_ec);
        if (!st_ec && std::filesystem::exists(dest_st)) {
            if (std::filesystem::is_symlink(dest_st)) {
                throw BigSecurityError(
                    "Cannot overwrite symlink destination: " + to_utf8(destination_file)
                );
            }
            if (std::filesystem::is_directory(dest_st)) {
                throw std::invalid_argument(
                    "Target output path cannot be a directory: " + to_utf8(destination_file)
                );
            }
        }

        const std::filesystem::path parent_dir = destination_file.parent_path();
        if (!parent_dir.empty()) {
            std::error_code parent_ec;
            const auto parent_st = std::filesystem::status(parent_dir, parent_ec);
            if (parent_ec || !std::filesystem::exists(parent_st)) {
                throw std::invalid_argument(
                    "Target output directory does not exist: " + to_utf8(parent_dir)
                );
            }
            if (!std::filesystem::is_directory(parent_st)) {
                throw std::invalid_argument(
                    "Target output directory is not a directory: " + to_utf8(parent_dir)
                );
            }
        }

        std::vector<char> buffer(std::min<std::size_t>(entry.size, EXTRACT_CHUNK_SIZE));
        uint64_t total_bytes_transferred = 0;
        const uint64_t total_size = static_cast<uint64_t>(entry.size);

        if (!atomic) {
            std::ofstream out_file(destination_file, std::ios::binary);
            if (!out_file.is_open()) {
                throw BigArchiveError("Cannot create output file: " + to_utf8(destination_file));
            }
            stream_entry_payload_to_stream(
                file,
                entry,
                out_file,
                destination_file,
                buffer,
                total_bytes_transferred,
                total_size,
                progress_callback,
                true
            );
            out_file.close();
            if (!out_file) {
                throw BigArchiveError("Failed to close extracted file: " + to_utf8(destination_file));
            }
            return total_size;
        }

        struct TempFileGuard {
            std::filesystem::path path;
            bool committed{ false };

            ~TempFileGuard() noexcept {
                if (!committed && !path.empty()) {
                    std::error_code rm_ec;
                    std::filesystem::remove(path, rm_ec);
                }
            }
        };

        const std::string base_name = to_utf8(filename);
        const std::string tmp_name = "." + base_name + "." +
            std::to_string(current_process_id()) + "." +
            std::to_string(next_staging_seq()) + ".lotm_tmp";
        TempFileGuard temp_guard{ parent_dir / lotm::core::utf8_to_path(tmp_name), false };

        {
            std::ofstream out_file(temp_guard.path, std::ios::binary);
            if (!out_file.is_open()) {
                throw BigArchiveError("Cannot create output file: " + to_utf8(destination_file));
            }
            stream_entry_payload_to_stream(
                file,
                entry,
                out_file,
                destination_file,
                buffer,
                total_bytes_transferred,
                total_size,
                progress_callback,
                false
            );
            out_file.close();
            if (!out_file) {
                throw BigArchiveError("Failed to close extracted file: " + to_utf8(destination_file));
            }
        }

        std::error_code mv_ec;
        move_file_replace(temp_guard.path, destination_file, mv_ec);
        if (mv_ec) {
            throw BigArchiveError("Cannot commit extracted file: " + to_utf8(destination_file));
        }

        temp_guard.committed = true;
        return total_size;
    }

    std::vector<std::filesystem::path> create_output_dir_tracked(
        const std::filesystem::path& output_dir
    ) {
        const std::filesystem::path target = std::filesystem::weakly_canonical(output_dir);
        std::vector<std::filesystem::path> missing_chain;
        std::filesystem::path cur = target;
        while (!cur.empty() && !std::filesystem::exists(cur)) {
            missing_chain.push_back(cur);
            const std::filesystem::path parent = cur.parent_path();
            if (parent == cur) {
                break;
            }
            cur = parent;
        }

        std::vector<std::filesystem::path> created;
        created.reserve(missing_chain.size());
        for (auto it = missing_chain.rbegin(); it != missing_chain.rend(); ++it) {
            std::error_code ec;
            if (std::filesystem::create_directory(*it, ec)) {
                created.push_back(*it);
            }
            else if (ec) {
                for (auto rb = created.rbegin(); rb != created.rend(); ++rb) {
                    std::error_code rm_ec;
                    std::filesystem::remove(*rb, rm_ec);
                }
                throw BigArchiveError("Cannot create output directory: " + to_utf8(*it));
            }
        }
        return created;
    }

    StagingScope::StagingScope(
        const std::filesystem::path& output_dir,
        std::vector<std::filesystem::path> created_output_ancestors
    )
        : created_output_ancestors_(std::move(created_output_ancestors)) {
        const unsigned long pid = current_process_id();
        for (int attempt = 0; attempt < 1024; ++attempt) {
            const uint64_t seq = next_staging_seq();
            std::filesystem::path candidate = output_dir /
                (std::string(STAGING_DIR_PREFIX) + std::to_string(pid) + "_" + std::to_string(seq));
            std::error_code ec;
            if (std::filesystem::create_directory(candidate, ec) && !ec) {
                staging_dir_ = std::move(candidate);
                payload_dir_ = staging_dir_ / "p";
                backup_dir_ = staging_dir_ / "b";
                hide_directory(staging_dir_);

                std::filesystem::create_directory(payload_dir_, ec);
                if (ec) {
                    cleanup_staging();
                    cleanup_created_ancestors();
                    throw BigArchiveError(
                        "Cannot create staging payload directory: " + to_utf8(payload_dir_)
                    );
                }
                return;
            }
        }
        cleanup_created_ancestors();
        throw BigArchiveError("Cannot create unique staging directory in: " + to_utf8(output_dir));
    }

    StagingScope::~StagingScope() noexcept {
        if (!committed_) {
            cleanup_staging();
            cleanup_created_ancestors();
        }
    }

    void StagingScope::commit_staged_entries(
        const std::filesystem::path& committed_output_dir,
        const std::vector<std::filesystem::path>& unique_rel_paths
    ) {
        // Phase 2: Atomic same-volume commit with backup-and-rollback on mid-commit I/O faults
        struct CommittedAction {
            std::filesystem::path dest_path;
            std::filesystem::path backup_path;
            bool had_backup{ false };
        };

        std::vector<CommittedAction> committed_actions;
        committed_actions.reserve(unique_rel_paths.size());
        std::vector<std::filesystem::path> created_dirs;

        auto rollback = [&]() noexcept {
            for (auto it = committed_actions.rbegin(); it != committed_actions.rend(); ++it) {
                std::error_code rb_ec;
                if (it->had_backup) {
                    move_file_replace(it->backup_path, it->dest_path, rb_ec);
                }
                else {
                    std::filesystem::remove(it->dest_path, rb_ec);
                }
            }
            for (auto it = created_dirs.rbegin(); it != created_dirs.rend(); ++it) {
                std::error_code rb_ec;
                std::filesystem::remove(*it, rb_ec);
            }
            };

        auto ensure_parent_dirs = [&](const std::filesystem::path& target_parent, bool& symlink_detected) -> std::error_code {
            symlink_detected = false;
            std::vector<std::filesystem::path> missing_chain;
            std::filesystem::path cur = target_parent;
            while (!cur.empty() && cur != committed_output_dir) {
                std::error_code st_ec;
                const auto st = std::filesystem::symlink_status(cur, st_ec);
                if (!st_ec && std::filesystem::exists(st)) {
                    if (std::filesystem::is_symlink(st)) {
                        symlink_detected = true;
                        return std::make_error_code(std::errc::permission_denied);
                    }
                    if (!std::filesystem::is_directory(st)) {
                        return std::make_error_code(std::errc::file_exists);
                    }
                    break;
                }
                missing_chain.push_back(cur);
                const std::filesystem::path parent = cur.parent_path();
                if (parent == cur) {
                    break;
                }
                cur = parent;
            }
            for (auto it = missing_chain.rbegin(); it != missing_chain.rend(); ++it) {
                std::error_code mk_ec;
                if (std::filesystem::create_directory(*it, mk_ec)) {
                    created_dirs.push_back(*it);
                }
                else if (mk_ec) {
                    return mk_ec;
                }
            }
            return {};
            };

        for (const auto& rel_path : unique_rel_paths) {
            const std::filesystem::path dest_path = committed_output_dir / rel_path;
            const std::filesystem::path staged_path = payload_dir_ / rel_path;

            bool parent_is_symlink = false;
            if (const std::error_code dir_ec = ensure_parent_dirs(dest_path.parent_path(), parent_is_symlink); dir_ec) {
                rollback();
                if (parent_is_symlink) {
                    throw BigSecurityError(
                        "Symlink detected in path during commit (strict abort policy): " + to_utf8(rel_path)
                    );
                }
                throw BigArchiveError(
                    "Cannot create destination directory during transactional commit: " + to_utf8(dest_path.parent_path())
                );
            }

            std::error_code st_ec;
            const auto dest_status = std::filesystem::symlink_status(dest_path, st_ec);
            bool had_backup = false;
            std::filesystem::path backup_path;

            if (!st_ec && std::filesystem::exists(dest_status)) {
                if (std::filesystem::is_symlink(dest_status)) {
                    rollback();
                    throw BigSecurityError(
                        "Symlink detected in path during commit (strict abort policy): " + to_utf8(rel_path)
                    );
                }
                if (std::filesystem::is_directory(dest_status)) {
                    rollback();
                    throw BigArchiveError(
                        "Cannot overwrite existing directory during transactional commit: " + to_utf8(dest_path)
                    );
                }

                backup_path = backup_dir_ / rel_path;
                std::error_code bk_dir_ec;
                std::filesystem::create_directories(backup_path.parent_path(), bk_dir_ec);
                if (bk_dir_ec) {
                    rollback();
                    throw BigArchiveError(
                        "Cannot create backup directory during transactional commit: " + to_utf8(backup_path.parent_path())
                    );
                }

                std::error_code bk_mv_ec;
                move_file_replace(dest_path, backup_path, bk_mv_ec);
                if (bk_mv_ec) {
                    rollback();
                    throw BigArchiveError(
                        "Cannot back up existing file during transactional commit: " + to_utf8(dest_path)
                    );
                }
                had_backup = true;
            }

            std::error_code commit_mv_ec;
            move_file_replace(staged_path, dest_path, commit_mv_ec);
            if (commit_mv_ec) {
                if (had_backup) {
                    std::error_code restore_ec;
                    move_file_replace(backup_path, dest_path, restore_ec);
                }
                rollback();
                throw BigArchiveError(
                    "Cannot commit extracted file during transactional commit: " + to_utf8(dest_path)
                );
            }

            committed_actions.push_back(CommittedAction{
                dest_path,
                std::move(backup_path),
                had_backup
                });
        }

        commit_and_cleanup();
    }

    void StagingScope::commit_and_cleanup() noexcept {
        committed_ = true;
        cleanup_staging();
    }

    void StagingScope::cleanup_staging() noexcept {
        if (!staging_dir_.empty()) {
            std::error_code ec;
            std::filesystem::remove_all(staging_dir_, ec);
        }
    }

    void StagingScope::cleanup_created_ancestors() noexcept {
        for (auto it = created_output_ancestors_.rbegin(); it != created_output_ancestors_.rend(); ++it) {
            std::error_code ec;
            std::filesystem::remove(*it, ec);
        }
    }

} // namespace lotm::big::detail

