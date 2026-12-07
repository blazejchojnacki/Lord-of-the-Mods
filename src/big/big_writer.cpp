/**
 * @file src/big/big_writer.cpp
 * @brief Implementation of shared BIG4 layout calculation and AtomicArchiveWriter helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <big/types.hpp>
#include <core/endian.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <new>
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

namespace lotm::big::detail {

    namespace {
        using lotm::core::to_utf8;
        using lotm::core::to_lower_ascii;

        [[nodiscard]] unsigned long current_process_id() noexcept {
            // Windows specific. Change for POSIX
            return static_cast<unsigned long>(GetCurrentProcessId());
        }

        [[nodiscard]] uint64_t next_temp_seq() noexcept {
            static std::atomic<uint64_t> counter{ 0 };
            return ++counter;
        }

        void validate_pack_rel_path(std::string_view rel_path) {
            if (rel_path.empty() ||
                rel_path.find('\0') != std::string_view::npos ||
                rel_path.front() == '\\' ||
                rel_path.front() == '/' ||
                rel_path.back() == '\\' ||
                rel_path.back() == '/') {
                throw std::invalid_argument("Invalid or unsafe archive entry path: " + std::string(rel_path));
            }

            std::size_t start = 0;
            while (start < rel_path.size()) {
                std::size_t end = rel_path.find_first_of("\\/", start);
                std::string_view segment = (end == std::string_view::npos)
                    ? rel_path.substr(start)
                    : rel_path.substr(start, end - start);

                if (lotm::core::is_unsafe_ntfs_component(segment)) {
                    throw std::invalid_argument("Invalid or unsafe archive entry path: " + std::string(rel_path));
                }

                if (end == std::string_view::npos) {
                    break;
                }
                start = end + 1;
            }
        }
    } // namespace

    void sort_and_validate_entries(std::vector<PackSourceRecord>& entries) {
        std::sort(entries.begin(), entries.end(), [](const PackSourceRecord& a, const PackSourceRecord& b) {
            return a.rel_path < b.rel_path;
            });

        std::unordered_set<std::string> seen_paths;
        for (const auto& f : entries) {
            validate_pack_rel_path(f.rel_path);

            std::string lower_path = to_lower_ascii(f.rel_path);

            if (!seen_paths.insert(lower_path).second) {
                throw std::invalid_argument("Duplicate case-insensitive path detected: " + f.rel_path);
            }
        }
    }

    void collect_directory_files(
        const std::filesystem::path& source_dir,
        std::vector<PackSourceRecord>& file_list,
        uintmax_t& total_payload_size
    ) {
        total_payload_size = 0;
        for (const auto& entry : std::filesystem::recursive_directory_iterator(source_dir)) {
            if (entry.is_regular_file()) {
                PackSourceRecord pack_entry;
                pack_entry.full_path = entry.path();

                auto rel_path = std::filesystem::relative(entry.path(), source_dir);
                pack_entry.rel_path = to_utf8(rel_path);
                for (char& c : pack_entry.rel_path) {
                    if (c == '/') c = '\\';
                }

                uintmax_t fsize = std::filesystem::file_size(entry.path());

                // Guard against individual files exceeding 32-bit limits
                if (fsize > std::numeric_limits<uint32_t>::max()) {
                    throw BigFormatError("File '" + pack_entry.rel_path + "' exceeds the 4GB format limit.");
                }

                pack_entry.size = static_cast<uint32_t>(fsize);
                total_payload_size += fsize;
                file_list.push_back(std::move(pack_entry));
            }
        }
    }

    ArchiveLayout finalize_archive_layout(
        std::vector<PackSourceRecord>& file_list,
        uintmax_t total_payload_size,
        std::vector<std::size_t>* out_original_indices
    ) {
        // Prevent case-insensitive overwrites in SAGE engine.
        sort_and_validate_entries(file_list);

        uint32_t num_files = static_cast<uint32_t>(file_list.size());
        uintmax_t header_size_calc = HEADER_BASE_SIZE;
        for (const auto& f : file_list) {
            header_size_calc += 4 + 4 + f.rel_path.length() + 1;
        }

        // + 8 for byte-for-byte alignment with the EA "L219" gap
        header_size_calc += EA_PADDING_SIZE;

        // Guard against total archive size exceeding 32-bit limits (4GB overflow)
        if (header_size_calc + total_payload_size > std::numeric_limits<uint32_t>::max()) {
            throw BigFormatError("Total archive size exceeds the 32-bit (4GB) BIG4 format limit.");
        }

        if (out_original_indices) {
            out_original_indices->reserve(file_list.size());
        }

        uint32_t header_size = static_cast<uint32_t>(header_size_calc);
        uint32_t current_offset = header_size;
        for (auto& f : file_list) {
            if (out_original_indices) {
                out_original_indices->push_back(static_cast<std::size_t>(f.offset));
            }
            f.offset = current_offset;
            current_offset += f.size;
        }

        return ArchiveLayout{ num_files, header_size, current_offset };
    }

    uint8_t* allocate_and_write_header(
        const std::vector<PackSourceRecord>& file_list,
        const ArchiveLayout& layout,
        const BufferAllocator& allocator
    ) {
        uint8_t* buffer = allocator(layout.total_size);
        if (!buffer) throw std::bad_alloc();

        std::size_t write_pos = 0;

        auto append_bytes = [buffer, &write_pos](const void* data, std::size_t len) {
            std::memcpy(buffer + write_pos, data, len);
            write_pos += len;
            };

        append_bytes(BIG4_MAGIC.data(), 4);

        uint32_t le_total_size = lotm::core::to_little_endian(layout.total_size);
        append_bytes(&le_total_size, sizeof(le_total_size));

        uint32_t be_num_files = lotm::core::to_big_endian(layout.num_files);
        append_bytes(&be_num_files, sizeof(be_num_files));

        uint32_t be_header_size = lotm::core::to_big_endian(layout.header_size);
        append_bytes(&be_header_size, sizeof(be_header_size));

        for (const auto& f : file_list) {
            uint32_t be_offset = lotm::core::to_big_endian(f.offset);
            append_bytes(&be_offset, sizeof(be_offset));

            uint32_t be_size = lotm::core::to_big_endian(f.size);
            append_bytes(&be_size, sizeof(be_size));

            append_bytes(f.rel_path.c_str(), f.rel_path.length() + 1);
        }

        // for byte-for-byte alignment with the EA "L219" gap
        append_bytes(EA_PADDING_TAG.data(), EA_PADDING_SIZE);

        return buffer;
    }

    void validate_output_file_target(const std::filesystem::path& output_file) {
        if (std::filesystem::is_directory(output_file)) {
            throw std::invalid_argument("Target output path cannot be a directory: " + to_utf8(output_file));
        }

        if (auto parent = output_file.parent_path(); !parent.empty() && !std::filesystem::exists(parent)) {
            throw std::invalid_argument("Target output directory does not exist: " + to_utf8(parent));
        }
    }

    void probe_output_file_writable(const std::filesystem::path& output_file) {
        if (std::filesystem::exists(output_file)) {
            std::fstream probe(output_file, std::ios::in | std::ios::out | std::ios::binary);
            if (!probe.is_open()) {
                throw BigArchiveError("Cannot create output file: " + to_utf8(output_file));
            }
        }
    }

    AtomicArchiveWriter::AtomicArchiveWriter(const std::filesystem::path& output_file)
        : output_file_(output_file) {
        const std::string base_name = to_utf8(output_file_.filename());
        const std::string tmp_name = "." + base_name + "." +
            std::to_string(current_process_id()) + "." +
            std::to_string(next_temp_seq()) + ".lotm_tmp";
        temp_file_ = output_file_.parent_path() / lotm::core::utf8_to_path(tmp_name);
        out_.open(temp_file_, std::ios::binary);
        if (!out_.is_open()) {
            throw BigArchiveError("Cannot create output file: " + to_utf8(output_file_));
        }
    }

    AtomicArchiveWriter::~AtomicArchiveWriter() noexcept {
        if (!committed_) {
            out_.close();
            std::error_code ec;
            std::filesystem::remove(temp_file_, ec);
        }
    }

    void AtomicArchiveWriter::write_header(
        const std::vector<PackSourceRecord>& file_list,
        const ArchiveLayout& layout
    ) {
        out_.write(BIG4_MAGIC.data(), 4);

        uint32_t le_total_size = lotm::core::to_little_endian(layout.total_size);
        out_.write(reinterpret_cast<const char*>(&le_total_size), sizeof(le_total_size));

        uint32_t be_num_files = lotm::core::to_big_endian(layout.num_files);
        out_.write(reinterpret_cast<const char*>(&be_num_files), sizeof(be_num_files));

        uint32_t be_header_size = lotm::core::to_big_endian(layout.header_size);
        out_.write(reinterpret_cast<const char*>(&be_header_size), sizeof(be_header_size));

        for (const auto& f : file_list) {
            uint32_t be_offset = lotm::core::to_big_endian(f.offset);
            out_.write(reinterpret_cast<const char*>(&be_offset), sizeof(be_offset));

            uint32_t be_size = lotm::core::to_big_endian(f.size);
            out_.write(reinterpret_cast<const char*>(&be_size), sizeof(be_size));

            out_.write(f.rel_path.c_str(), static_cast<std::streamsize>(f.rel_path.length()));
            out_.write("\0", 1);
        }

        // for byte-for-byte alignment with the EA "L219" gap
        out_.write(EA_PADDING_TAG.data(), EA_PADDING_SIZE);
    }

    void AtomicArchiveWriter::write_chunk(
        const char* data,
        std::streamsize size,
        std::string_view write_error_prefix
    ) {
        out_.write(data, size);
        if (!out_) {
            throw BigArchiveError(std::string(write_error_prefix) + to_utf8(output_file_));
        }
    }

    void AtomicArchiveWriter::commit(std::string_view write_error_prefix) {
        out_.flush();
        if (!out_.good()) {
            throw BigArchiveError(std::string(write_error_prefix) + to_utf8(output_file_));
        }
        out_.close();

        // Windows specific. Change for POSIX
        if (MoveFileExW(temp_file_.c_str(), output_file_.c_str(), MOVEFILE_REPLACE_EXISTING) == 0) {
            throw BigArchiveError("Cannot commit output file: " + to_utf8(output_file_));
        }

        committed_ = true;
    }

} // namespace lotm::big::detail

