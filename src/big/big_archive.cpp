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

#include "big_staging.hpp"

#include <algorithm>
#include <cstddef>
#include <filesystem>
#include <fstream>
#include <functional>
#include <new>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_set>
#include <utility>
#include <vector>

namespace lotm::big {

    namespace {
        constexpr std::size_t MAX_ENTRY_PATH_LENGTH = 4096;
        constexpr uintmax_t MAX_AMPLIFICATION_RATIO = 20;

        using lotm::core::to_utf8;
        using lotm::core::matches_glob;
        using lotm::core::normalize_virtual_path;

        // Internal filter supporting either wildcard glob patterns or exact normalized path sets
        struct EntryFilter {
            std::string_view glob_pattern{};
            std::unordered_set<std::string> exact_keys{};
            bool use_exact{ false };

            static EntryFilter from_glob(std::string_view pattern) noexcept {
                return EntryFilter{ pattern, {}, false };
            }

            static EntryFilter from_exact(std::span<const std::string> entries) {
                EntryFilter filter;
                filter.use_exact = true;
                filter.exact_keys.reserve(entries.size());
                for (const auto& name : entries) {
                    filter.exact_keys.insert(normalize_virtual_path(name));
                }
                return filter;
            }

            [[nodiscard]] bool matches(std::string_view entry_name) const {
                if (use_exact) {
                    return exact_keys.contains(normalize_virtual_path(entry_name));
                }
                return glob_pattern.empty() || matches_glob(entry_name, glob_pattern);
            }
        };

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

        const auto filter = EntryFilter::from_glob(filter_pattern);
        std::vector<BigEntry> filtered;
        for (const auto& entry : entries_) {
            if (filter.matches(entry.name)) {
                filtered.push_back(entry);
            }
        }
        return filtered;
    }

    std::vector<BigEntry> BigArchive::get_entries_exact(std::span<const std::string> exact_entries) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot access entries of a closed archive.");
        }
        if (exact_entries.empty()) {
            return {};
        }

        const auto filter = EntryFilter::from_exact(exact_entries);
        std::vector<BigEntry> filtered;
        for (const auto& entry : entries_) {
            if (filter.matches(entry.name)) {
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
            throw BigEntryNotFoundError("Entry not found in archive: " + std::string(entry_name));
        }

        return entries_[it->second];
    }

    std::vector<uint8_t> BigArchive::read_entry(
        std::string_view entry_name,
        std::optional<std::size_t> max_bytes,
        std::size_t offset
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }

        return read_entry(resolve(entry_name), max_bytes, offset);
    }

    std::vector<uint8_t> BigArchive::read_entry(
        const BigEntry& entry,
        std::optional<std::size_t> max_bytes,
        std::size_t offset
    ) const {
        std::vector<uint8_t> buffer;
        read_entry_into(
            entry,
            [&buffer](std::size_t size) -> uint8_t* {
                buffer.resize(size);
                return buffer.data();
            },
            max_bytes,
            offset
        );
        return buffer;
    }

    void BigArchive::read_entry_into(
        const BigEntry& entry,
        const BufferAllocator& allocator,
        std::optional<std::size_t> max_bytes,
        std::size_t offset
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot read from a closed archive.");
        }

        if (offset > entry.size) {
            throw std::invalid_argument(
                "Read offset (" + std::to_string(offset) + ") exceeds entry size (" +
                std::to_string(entry.size) + ") for file: " + entry.name
            );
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

        const uintmax_t remaining = static_cast<uintmax_t>(entry.size) - offset;
        const std::size_t bytes_to_read = max_bytes.has_value()
            ? static_cast<std::size_t>(std::min<uintmax_t>(remaining, *max_bytes))
            : static_cast<std::size_t>(remaining);

        uint8_t* buffer = allocator(bytes_to_read);
        if (bytes_to_read > 0) {
            if (!buffer) {
                throw std::bad_alloc();
            }
            const auto seek_pos = static_cast<std::streamoff>(
                static_cast<uintmax_t>(entry.offset) + offset
            );
            file.seekg(seek_pos, std::ios::beg);
            if (!file) {
                throw BigArchiveError("Failed to seek to offset for file: " + entry.name);
            }

            file.read(reinterpret_cast<char*>(buffer), static_cast<std::streamsize>(bytes_to_read));
            if (!file || file.gcount() != static_cast<std::streamsize>(bytes_to_read)) {
                throw BigArchiveError("Failed to read payload for file: " + entry.name);
            }
        }
    }

    uint64_t BigArchive::extract_entry_to_file(
        std::string_view entry_name,
        const std::filesystem::path& destination_file,
        ProgressCallback progress_callback,
        bool atomic
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed archive.");
        }

        return extract_entry_to_file(
            resolve(entry_name),
            destination_file,
            std::move(progress_callback),
            atomic
        );
    }

    uint64_t BigArchive::extract_entry_to_file(
        const BigEntry& entry,
        const std::filesystem::path& destination_file,
        ProgressCallback progress_callback,
        bool atomic
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed archive.");
        }

        std::error_code eq_ec;
        if (std::filesystem::equivalent(destination_file, file_path_, eq_ec) && !eq_ec) {
            throw std::invalid_argument(
                "Target output path cannot overwrite an open source archive: " +
                to_utf8(destination_file)
            );
        }

        std::error_code ec;
        const auto current_physical_size = std::filesystem::file_size(file_path_, ec);
        if (ec) {
            throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));
        }

        if (static_cast<uintmax_t>(entry.offset) + entry.size > current_physical_size) {
            throw BigFormatError("Extraction bounds exceeded for file: " + entry.name);
        }

        std::ifstream file(file_path_, std::ios::binary);
        if (!file.is_open()) {
            throw BigArchiveError("Cannot open file for reading: " + to_utf8(file_path_));
        }

        return detail::extract_single_entry_to_file(
            file,
            entry,
            destination_file,
            progress_callback,
            atomic
        );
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

            std::vector<uint8_t> buffer(detail::EXTRACT_CHUNK_SIZE);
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
        const auto filter = EntryFilter::from_glob(filter_pattern);
        const uintmax_t max_extraction_quota = physical_size_ * MAX_AMPLIFICATION_RATIO;

        // Upfront quota evaluation across all entries to prevent amplification / zip-bomb attacks
        uintmax_t total_extracted_bytes = 0;
        for (const auto& entry : entries_) {
            if (!filter.matches(entry.name)) {
                continue;
            }
            if (max_extraction_quota - total_extracted_bytes < entry.size) {
                throw BigSecurityError("Archive amplification (Zip Bomb) threshold exceeded.");
            }
            total_extracted_bytes += entry.size;
        }

        return physical_size_;
    }

    uintmax_t BigArchive::validate_extraction_quota_exact(std::span<const std::string> exact_entries) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot access closed archive.");
        }
        const auto filter = EntryFilter::from_exact(exact_entries);
        const uintmax_t max_extraction_quota = physical_size_ * MAX_AMPLIFICATION_RATIO;

        uintmax_t total_extracted_bytes = 0;
        for (const auto& entry : entries_) {
            if (!filter.matches(entry.name)) {
                continue;
            }
            if (max_extraction_quota - total_extracted_bytes < entry.size) {
                throw BigSecurityError("Archive amplification (Zip Bomb) threshold exceeded.");
            }
            total_extracted_bytes += entry.size;
        }

        return physical_size_;
    }

    namespace {
        std::vector<BigOverwriteEntry> find_overwrites_impl(
            const std::vector<BigEntry>& entries,
            const std::filesystem::path& output_dir,
            const EntryFilter& filter
        ) {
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

            for (const auto& entry : entries) {
                if (!filter.matches(entry.name)) {
                    continue;
                }

                const std::filesystem::path entry_rel_path = detail::validate_and_resolve_entry_path(
                    entry, canonical_output_dir, false
                );

                if (!out_exists) {
                    continue;
                }

                if (auto collision = detail::probe_overwrite_collision(entry, canonical_output_dir, entry_rel_path)) {
                    overwrites.push_back(std::move(*collision));
                }
            }

            return overwrites;
        }

        void extract_all_impl(
            const std::filesystem::path& file_path,
            const std::vector<BigEntry>& entries,
            uintmax_t physical_size,
            const std::filesystem::path& output_dir,
            const EntryFilter& filter,
            ProgressCallback progress_callback,
            bool create_directories,
            bool safe_mode
        ) {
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

            const std::filesystem::path canonical_output_dir = std::filesystem::weakly_canonical(output_dir);
            uint64_t total_archive_size = 0;

            struct ResolvedEntry {
                const BigEntry* entry{ nullptr };
                std::filesystem::path rel_path{};
            };
            std::vector<ResolvedEntry> planned_entries;
            planned_entries.reserve(entries.size());

            // Pre-flight security and bounds validation pass
            // PRE-FLIGHT VALIDATION LOOP
            for (const auto& entry : entries) {
                if (!filter.matches(entry.name)) {
                    continue;
                }

                // Check for malicious or corrupted bounds
                if (static_cast<uintmax_t>(entry.offset) + entry.size > physical_size) {
                    throw BigFormatError("Extraction bounds exceeded for file: " + entry.name);
                }

                std::filesystem::path entry_rel_path = detail::validate_and_resolve_entry_path(
                    entry, canonical_output_dir, safe_mode
                );

                total_archive_size += entry.size;
                planned_entries.push_back(ResolvedEntry{ &entry, std::move(entry_rel_path) });
            }

            std::ifstream file(file_path, std::ios::binary);
            if (!file.is_open()) {
                throw BigArchiveError("Cannot open file for extraction.");
            }

            std::vector<char> buffer(detail::EXTRACT_CHUNK_SIZE);
            uint64_t total_bytes_transferred = 0;

            if (!safe_mode) {
                // SAFE EXTRACTION LOOP
                for (const auto& item : planned_entries) {
                    const std::filesystem::path target_path = canonical_output_dir / item.rel_path;
                    detail::extract_entry_to_path(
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
                created_output_ancestors = detail::create_output_dir_tracked(output_dir);
            }

            if (planned_entries.empty()) {
                return;
            }

            const std::filesystem::path committed_output_dir = std::filesystem::weakly_canonical(output_dir);
            detail::StagingScope staging(committed_output_dir, std::move(created_output_ancestors));

            // Phase 1: Stage all matching entries into the hidden same-volume directory
            std::vector<std::filesystem::path> unique_rel_paths;
            unique_rel_paths.reserve(planned_entries.size());
            std::unordered_set<std::string> seen_rel_keys;
            seen_rel_keys.reserve(planned_entries.size());

            for (const auto& item : planned_entries) {
                const std::filesystem::path staged_path = staging.payload_dir() / item.rel_path;
                detail::extract_entry_to_path(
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

            staging.commit_staged_entries(committed_output_dir, unique_rel_paths);
        }
    } // namespace

    std::vector<BigOverwriteEntry> BigArchive::find_overwrites(
        const std::filesystem::path& output_dir,
        std::string_view filter_pattern
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot scan overwrites on a closed archive.");
        }
        return find_overwrites_impl(entries_, output_dir, EntryFilter::from_glob(filter_pattern));
    }

    std::vector<BigOverwriteEntry> BigArchive::find_overwrites_exact(
        const std::filesystem::path& output_dir,
        std::span<const std::string> exact_entries
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot scan overwrites on a closed archive.");
        }
        return find_overwrites_impl(entries_, output_dir, EntryFilter::from_exact(exact_entries));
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
        const uintmax_t physical_size = validate_extraction_quota(filter_pattern);
        extract_all_impl(
            file_path_,
            entries_,
            physical_size,
            output_dir,
            EntryFilter::from_glob(filter_pattern),
            std::move(progress_callback),
            create_directories,
            safe_mode
        );
    }

    void BigArchive::extract_entries(
        const std::filesystem::path& output_dir,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback,
        bool create_directories,
        bool safe_mode
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed archive.");
        }
        const uintmax_t physical_size = validate_extraction_quota_exact(exact_entries);
        extract_all_impl(
            file_path_,
            entries_,
            physical_size,
            output_dir,
            EntryFilter::from_exact(exact_entries),
            std::move(progress_callback),
            create_directories,
            safe_mode
        );
    }

} // namespace lotm::big
