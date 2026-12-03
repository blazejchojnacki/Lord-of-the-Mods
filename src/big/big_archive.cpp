/**
 * @file src/big/big_archive.cpp
 * @brief Implementation of BIG unpacking object
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_archive.hpp>
#include <big/exceptions.hpp>
#include <big/types.hpp>
#include <core/endian.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <functional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_set>
#include <utility>
#include <vector>

 // Windows specific. Change for POSIX
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

namespace lotm::big {

    namespace {
        constexpr std::size_t MAX_ENTRY_PATH_LENGTH = 4096;
        constexpr std::size_t EXTRACT_CHUNK_SIZE = 1024 * 1024;
        constexpr uintmax_t MAX_AMPLIFICATION_RATIO = 20;
        constexpr std::string_view STAGING_DIR_PREFIX = ".lotm_stg_";

        using lotm::core::to_utf8;
        using lotm::core::to_lower_ascii;
        using lotm::core::matches_glob;
        using lotm::core::normalize_virtual_path;
        using lotm::core::has_win32_namespace_prefix;
        using lotm::core::is_drive_relative_path;

        inline std::filesystem::path from_utf8(std::string_view sv) {
            try {
                return lotm::core::utf8_to_path(sv);
            }
            catch (const std::exception&) {
                throw BigSecurityError("Invalid UTF-8 or unmappable characters in entry path: " + std::string(sv));
            }
        }

        // Internal helper for reading strings until null-terminator within a byte budget
        static std::string read_null_terminated_string(std::ifstream& stream, std::size_t max_bytes) {
            std::string result;
            char ch = '\0';
            for (std::size_t i = 0; i < max_bytes; ++i) {
                if (!stream.get(ch)) {
                    return result;
                }
                if (ch == '\0') {
                    return result;
                }
                result.push_back(ch);
            }
            stream.setstate(std::ios::failbit);
            return result;
        }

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

        // Shared security and containment validator for entry paths under canonical_output_dir
        [[nodiscard]] std::filesystem::path validate_and_resolve_entry_path(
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

        // Streams a single entry payload to target_path with progress reporting and cancellation cleanup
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
                            out_file.close();
                            std::error_code rm_ec;
                            std::filesystem::remove(target_path, rm_ec);
                            throw BigArchiveError("Operation cancelled by progress callback.");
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
                    out_file.close();
                    std::error_code rm_ec;
                    std::filesystem::remove(target_path, rm_ec);
                    throw BigArchiveError("Operation cancelled by progress callback.");
                }
            }
        }

        // RAII guard managing the hidden same-volume staging directory and rollback cleanup
        class StagingScope {
        public:
            StagingScope(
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

            ~StagingScope() noexcept {
                if (!committed_) {
                    cleanup_staging();
                    cleanup_created_ancestors();
                }
            }

            StagingScope(const StagingScope&) = delete;
            StagingScope& operator=(const StagingScope&) = delete;

            [[nodiscard]] const std::filesystem::path& payload_dir() const noexcept { return payload_dir_; }
            [[nodiscard]] const std::filesystem::path& backup_dir() const noexcept { return backup_dir_; }

            void commit_and_cleanup() noexcept {
                committed_ = true;
                cleanup_staging();
            }

        private:
            void cleanup_staging() noexcept {
                if (!staging_dir_.empty()) {
                    std::error_code ec;
                    std::filesystem::remove_all(staging_dir_, ec);
                }
            }

            void cleanup_created_ancestors() noexcept {
                for (auto it = created_output_ancestors_.rbegin(); it != created_output_ancestors_.rend(); ++it) {
                    std::error_code ec;
                    std::filesystem::remove(*it, ec);
                }
            }

            std::filesystem::path staging_dir_{};
            std::filesystem::path payload_dir_{};
            std::filesystem::path backup_dir_{};
            std::vector<std::filesystem::path> created_output_ancestors_{};
            bool committed_{ false };
        };

        // Creates output_dir (and any missing ancestors) while recording newly created directories
        [[nodiscard]] std::vector<std::filesystem::path> create_output_dir_tracked(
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
    } // namespace

    BigArchive::BigArchive(std::filesystem::path file_path)
        : file_path_(std::move(file_path)) {

        std::ifstream file(file_path_, std::ios::binary);
        if (!file.is_open()) {
            throw BigArchiveError("Cannot open file: " + to_utf8(file_path_));
        }

        // Header reading
        char magic[4] = { 0 };
        file.read(magic, 4);
        if (!file || std::string_view(magic, 4) != BIG4_MAGIC) {
            std::string safe_magic;
            safe_magic.reserve(4);
            for (unsigned char c : magic) {
                safe_magic.push_back((c >= 32 && c < 127) ? static_cast<char>(c) : '?');
            }
            throw BigFormatError("Not a valid BIG4 file! Found: " + safe_magic);
        }

        // Total size (Little Endian - '<I')
        file.read(reinterpret_cast<char*>(&total_size_), sizeof(total_size_));
        total_size_ = lotm::core::from_little_endian(total_size_);

        // Number of files and header size (Big Endian - hence swapping)
        uint32_t num_files = 0;
        file.read(reinterpret_cast<char*>(&num_files), sizeof(num_files));
        file.read(reinterpret_cast<char*>(&header_size_), sizeof(header_size_));

        if (!file) {
            throw BigFormatError("Truncated BIG4 header metadata.");
        }

        num_files = lotm::core::from_big_endian(num_files);
        header_size_ = lotm::core::from_big_endian(header_size_);

        // Prevent memory exhaustion from malicious/corrupted num_files claims
        std::error_code ec;
        physical_size_ = std::filesystem::file_size(file_path_, ec);
        if (ec) {
            throw BigArchiveError("Cannot read physical file size: " + to_utf8(file_path_));
        }

        if (header_size_ < HEADER_BASE_SIZE ||
            header_size_ > physical_size_ ||
            total_size_ < header_size_ ||
            static_cast<uintmax_t>(num_files) * 8 > header_size_ - HEADER_BASE_SIZE) {
            throw BigFormatError("Corrupted BIG4 index: Claims more files than physically possible.");
        }

        entries_.reserve(num_files);

        // Index reading
        for (uint32_t i = 0; i < num_files; ++i) {
            BigEntry entry;

            file.read(reinterpret_cast<char*>(&entry.offset), sizeof(entry.offset));
            file.read(reinterpret_cast<char*>(&entry.size), sizeof(entry.size));

            if (!file) {
                throw BigFormatError("Truncated BIG4 file index.");
            }

            entry.offset = lotm::core::from_big_endian(entry.offset);
            entry.size = lotm::core::from_big_endian(entry.size);

            auto current_pos = file.tellg();
            if (current_pos < 0 || static_cast<uintmax_t>(current_pos) >= header_size_) {
                throw BigFormatError("Truncated BIG4 string table.");
            }

            std::size_t remaining_header = static_cast<std::size_t>(
                std::min<uintmax_t>(header_size_ - static_cast<uintmax_t>(current_pos), MAX_ENTRY_PATH_LENGTH));

            // Read non-empty file name until null byte
            entry.name = read_null_terminated_string(file, remaining_header);

            if (!file || entry.name.empty()) {
                throw BigFormatError("Truncated BIG4 string table.");
            }

            // Replace backslashes and forward slashes with native directory separators
            for (char& c : entry.name) {
                if (c == '\\' || c == '/') {
                    c = static_cast<char>(std::filesystem::path::preferred_separator);
                }
            }

            std::string lower_name = normalize_virtual_path(entry.name);

            entries_.push_back(std::move(entry));
            index_map_.emplace(std::move(lower_name), entries_.size() - 1);
        }
    }

    const std::filesystem::path& BigArchive::file_path() const noexcept {
        return file_path_;
    }

    void BigArchive::close() noexcept {
        is_closed_ = true;
        entries_.clear();
        entries_.shrink_to_fit();
        index_map_.clear();
    }

    bool BigArchive::is_closed() const noexcept {
        return is_closed_;
    }

    std::vector<BigEntry> BigArchive::get_entries(std::string_view filter_pattern) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot access entries of a closed archive.");
        }
        if (filter_pattern.empty()) {
            return entries_;
        }

        std::vector<BigEntry> filtered;
        for (const auto& entry : entries_) {
            if (matches_glob(entry.name, filter_pattern)) {
                filtered.push_back(entry);
            }
        }
        return filtered;
    }

    const BigEntry& BigArchive::resolve(std::string_view entry_name) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot resolve on a closed archive.");
        }

        // Match normalized path case-insensitively to mirror SAGE engine lookup semantics
        const std::string key = normalize_virtual_path(entry_name);
        auto it = index_map_.find(key);
        if (it == index_map_.end()) {
            throw BigArchiveError("Entry not found in archive: " + std::string(entry_name));
        }

        return entries_[it->second];
    }

    std::vector<uint8_t> BigArchive::read_entry(std::string_view entry_name) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }

        return read_entry(resolve(entry_name));
    }

    std::vector<uint8_t> BigArchive::read_entry(const BigEntry& entry) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }

        std::error_code ec;
        const auto physical_size = std::filesystem::file_size(file_path_, ec);
        if (ec) {
            throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));
        }

        // Validate payload bounds before allocating memory
        if (static_cast<uintmax_t>(entry.offset) + entry.size > physical_size) {
            throw BigFormatError("Extraction bounds exceeded for file: " + entry.name);
        }

        std::ifstream file(file_path_, std::ios::binary);
        if (!file.is_open()) {
            throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));
        }

        std::vector<uint8_t> buffer(entry.size);
        if (entry.size > 0) {
            file.seekg(entry.offset, std::ios::beg);
            if (!file) {
                throw BigArchiveError("Failed to seek to offset for file: " + entry.name);
            }

            file.read(reinterpret_cast<char*>(buffer.data()), static_cast<std::streamsize>(entry.size));
            if (!file || file.gcount() != static_cast<std::streamsize>(entry.size)) {
                throw BigArchiveError("Failed to read payload for file: " + entry.name);
            }
        }

        return buffer;
    }

    void BigArchive::stream_entry(std::string_view entry_name, ChunkCallback chunk_cb) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }
        if (!chunk_cb) return;

        stream_entry(resolve(entry_name), std::move(chunk_cb));
    }

    void BigArchive::stream_entry(const BigEntry& entry, ChunkCallback chunk_cb) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }
        if (!chunk_cb) return;

        std::error_code ec;
        const auto physical_size = std::filesystem::file_size(file_path_, ec);
        if (ec) {
            throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));
        }

        if (static_cast<uintmax_t>(entry.offset) + entry.size > physical_size) {
            throw BigFormatError("Extraction bounds exceeded for file: " + entry.name);
        }

        std::ifstream file(file_path_, std::ios::binary);
        if (!file.is_open()) throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));

        if (entry.size > 0) {
            file.seekg(entry.offset, std::ios::beg);
            if (!file) throw BigArchiveError("Failed to seek to offset for file: " + entry.name);

            std::vector<uint8_t> buffer(EXTRACT_CHUNK_SIZE);
            uint32_t remaining = entry.size;
            while (remaining > 0) {
                const auto chunk_size = static_cast<std::streamsize>(
                    std::min<std::size_t>(remaining, buffer.size()));
                file.read(reinterpret_cast<char*>(buffer.data()), chunk_size);
                if (!file || file.gcount() != chunk_size) {
                    throw BigArchiveError("Failed to read payload for file: " + entry.name);
                }
                if (!chunk_cb(std::span<const uint8_t>(buffer.data(), static_cast<std::size_t>(chunk_size)))) {
                    break;
                }
                remaining -= static_cast<uint32_t>(chunk_size);
            }
        }
        else {
            chunk_cb(std::span<const uint8_t>());
        }
    }

    uintmax_t BigArchive::validate_extraction_quota(std::string_view filter_pattern) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot access closed archive.");
        }
        const uintmax_t max_extraction_quota = physical_size_ * MAX_AMPLIFICATION_RATIO;

        // Upfront quota evaluation across all entries to prevent amplification / zip-bomb attacks
        uintmax_t total_extracted_bytes = 0;
        for (const auto& entry : entries_) {
            if (!matches_glob(entry.name, filter_pattern)) {
                continue;
            }
            if (max_extraction_quota - total_extracted_bytes < entry.size) {
                throw BigSecurityError("Archive amplification (Zip Bomb) threshold exceeded.");
            }
            total_extracted_bytes += entry.size;
        }

        return physical_size_;
    }

    std::vector<BigOverwriteEntry> BigArchive::find_overwrites(
        const std::filesystem::path& output_dir,
        std::string_view filter_pattern
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot scan overwrites on a closed archive.");
        }

        std::error_code out_ec;
        const auto out_status = std::filesystem::status(output_dir, out_ec);
        const bool out_exists = !out_ec && std::filesystem::exists(out_status);
        if (out_exists && !std::filesystem::is_directory(out_status)) {
            throw std::invalid_argument(
                "Target output path exists and is not a directory: " + to_utf8(output_dir)
            );
        }

        const std::filesystem::path canonical_output_dir = std::filesystem::weakly_canonical(output_dir);
        std::vector<BigOverwriteEntry> overwrites;

        for (const auto& entry : entries_) {
            if (!matches_glob(entry.name, filter_pattern)) {
                continue;
            }

            const std::filesystem::path entry_rel_path = validate_and_resolve_entry_path(
                entry, canonical_output_dir, false
            );

            if (!out_exists) {
                continue;
            }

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
                overwrites.push_back(BigOverwriteEntry{
                    entry,
                    dest_path,
                    existing_size,
                    is_dir
                    });
            }
        }

        return overwrites;
    }

    void BigArchive::extract_all(
        const std::filesystem::path& output_dir,
        ProgressCallback progress_callback,
        std::string_view filter_pattern,
        bool create_directories,
        bool safe_mode
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed archive.");
        }

        const bool output_dir_exists = std::filesystem::exists(output_dir);
        if (output_dir_exists && !std::filesystem::is_directory(output_dir)) {
            throw std::invalid_argument(
                "Target output path exists and is not a directory: " + to_utf8(output_dir)
            );
        }

        if (!output_dir_exists && !create_directories) {
            throw std::invalid_argument("Target output directory does not exist: " + to_utf8(output_dir));
        }

        if (!safe_mode && !output_dir_exists) {
            std::filesystem::create_directories(output_dir);
        }

        const uintmax_t physical_size = validate_extraction_quota(filter_pattern);
        const std::filesystem::path canonical_output_dir = std::filesystem::weakly_canonical(output_dir);
        uint64_t total_archive_size = 0;

        struct ResolvedEntry {
            const BigEntry* entry{ nullptr };
            std::filesystem::path rel_path{};
        };
        std::vector<ResolvedEntry> planned_entries;
        planned_entries.reserve(entries_.size());

        // Pre-flight security and bounds validation pass
        // PRE-FLIGHT VALIDATION LOOP
        for (const auto& entry : entries_) {
            if (!matches_glob(entry.name, filter_pattern)) {
                continue;
            }

            // Check for malicious or corrupted bounds
            if (static_cast<uintmax_t>(entry.offset) + entry.size > physical_size) {
                throw BigFormatError("Extraction bounds exceeded for file: " + entry.name);
            }

            std::filesystem::path entry_rel_path = validate_and_resolve_entry_path(
                entry, canonical_output_dir, safe_mode
            );

            total_archive_size += entry.size;
            planned_entries.push_back(ResolvedEntry{ &entry, std::move(entry_rel_path) });
        }

        std::ifstream file(file_path_, std::ios::binary);
        if (!file.is_open()) {
            throw BigArchiveError("Cannot open file for extraction.");
        }

        std::vector<char> buffer(EXTRACT_CHUNK_SIZE);
        uint64_t total_bytes_transferred = 0;

        if (!safe_mode) {
            // SAFE EXTRACTION LOOP
            for (const auto& item : planned_entries) {
                const std::filesystem::path target_path = canonical_output_dir / item.rel_path;
                extract_entry_to_path(
                    file,
                    *item.entry,
                    target_path,
                    buffer,
                    total_bytes_transferred,
                    total_archive_size,
                    progress_callback
                );
            }
            return;
        }

        std::vector<std::filesystem::path> created_output_ancestors;
        if (!output_dir_exists) {
            created_output_ancestors = create_output_dir_tracked(output_dir);
        }

        if (planned_entries.empty()) {
            return;
        }

        const std::filesystem::path committed_output_dir = std::filesystem::weakly_canonical(output_dir);
        StagingScope staging(committed_output_dir, std::move(created_output_ancestors));

        // Phase 1: Stage all matching entries into the hidden same-volume directory
        std::vector<std::filesystem::path> unique_rel_paths;
        unique_rel_paths.reserve(planned_entries.size());
        std::unordered_set<std::string> seen_rel_keys;
        seen_rel_keys.reserve(planned_entries.size());

        for (const auto& item : planned_entries) {
            const std::filesystem::path staged_path = staging.payload_dir() / item.rel_path;
            extract_entry_to_path(
                file,
                *item.entry,
                staged_path,
                buffer,
                total_bytes_transferred,
                total_archive_size,
                progress_callback
            );
            if (seen_rel_keys.insert(normalize_virtual_path(item.entry->name)).second) {
                unique_rel_paths.push_back(item.rel_path);
            }
        }
        file.close();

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
            const std::filesystem::path staged_path = staging.payload_dir() / rel_path;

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

                backup_path = staging.backup_dir() / rel_path;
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

        staging.commit_and_cleanup();
    }

} // namespace lotm::big
