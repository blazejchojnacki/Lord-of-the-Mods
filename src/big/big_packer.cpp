/**
 * @file src/big/big_packer.cpp
 * @brief Implementation of BIG packing object
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <big/types.hpp>
#include <core/path_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <span>
#include <stdexcept>
#include <string>
#include <system_error>
#include <unordered_map>
#include <utility>
#include <vector>

namespace lotm::big {

    namespace {
        constexpr std::size_t PACK_CHUNK_SIZE = 1024 * 1024;
        constexpr std::size_t MAX_CACHED_SOURCE_STREAMS = 16;

        using lotm::core::to_utf8;
    } // namespace

    void BigPacker::pack_from_directory(
        const std::filesystem::path& source_dir,
        const std::filesystem::path& output_file,
        ProgressCallback progress_callback
    ) {
        if (!std::filesystem::exists(source_dir) || !std::filesystem::is_directory(source_dir)) {
            throw std::invalid_argument("Source directory does not exist or is not a directory.");
        }

        detail::validate_output_file_target(output_file);

        // Guard against output_file residing inside source_dir (self-inclusion)
        const std::filesystem::path canonical_source = std::filesystem::weakly_canonical(source_dir);
        const std::filesystem::path canonical_output = std::filesystem::weakly_canonical(output_file);
        auto mismatch_pair = std::mismatch(
            canonical_source.begin(), canonical_source.end(),
            canonical_output.begin(), canonical_output.end());
        if (mismatch_pair.first == canonical_source.end()) {
            throw std::invalid_argument(
                "Target output archive cannot reside inside the source directory: " + to_utf8(output_file));
        }

        detail::probe_output_file_writable(output_file);

        std::vector<detail::PackSourceRecord> file_list;
        uintmax_t total_payload_size = 0;
        detail::collect_directory_files(source_dir, file_list, total_payload_size);

        const detail::ArchiveLayout layout = detail::finalize_archive_layout(file_list, total_payload_size);

        detail::AtomicArchiveWriter writer(output_file);
        writer.write_header(file_list, layout);

        std::vector<char> chunk(1024 * 1024);
        uint64_t total_bytes_transferred = 0;

        for (const auto& f : file_list) {
            std::ifstream src(f.full_path, std::ios::binary);
            if (!src.is_open()) {
                throw BigArchiveError("Cannot read source file: " + to_utf8(f.full_path));
            }

            uintmax_t bytes_copied = 0;
            while (src) {
                src.read(chunk.data(), static_cast<std::streamsize>(chunk.size()));
                std::streamsize bytes_read = src.gcount();
                if (bytes_read > 0) {
                    writer.write_chunk(chunk.data(), bytes_read, "Failed writing data to archive: ");
                    bytes_copied += static_cast<uintmax_t>(bytes_read);
                    total_bytes_transferred += static_cast<uint64_t>(bytes_read);

                    if (progress_callback) {
                        const ProgressReport report{
                            f.rel_path,
                            static_cast<uint64_t>(bytes_copied),
                            f.size,
                            total_bytes_transferred,
                            static_cast<uint64_t>(total_payload_size)
                        };
                        if (!progress_callback(report)) {
                            throw BigCancelledError("Operation cancelled by progress callback.");
                        }
                    }
                }
            }

            if (src.bad() || bytes_copied != f.size) {
                throw BigArchiveError("Byte count mismatch while packing file: " + f.rel_path);
            }

            if (f.size == 0 && progress_callback) {
                const ProgressReport report{
                    f.rel_path,
                    0,
                    0,
                    total_bytes_transferred,
                    static_cast<uint64_t>(total_payload_size)
                };
                if (!progress_callback(report)) {
                    throw BigCancelledError("Operation cancelled by progress callback.");
                }
            }
        }

        writer.commit("Failed writing data to archive: ");
    }

    void BigPacker::pack_from_sources(
        std::span<const PackSourceItem> items,
        const std::filesystem::path& output_file,
        ProgressCallback progress_callback
    ) {
        detail::validate_output_file_target(output_file);

        const std::filesystem::path canonical_output = std::filesystem::weakly_canonical(output_file);

        struct ArchiveSourceInfo {
            std::filesystem::path path;
            uintmax_t physical_size{ 0 };
        };
        std::vector<ArchiveSourceInfo> unique_archives;
        std::unordered_map<std::string, std::size_t> archive_index_by_key;
        std::vector<std::size_t> item_archive_indices(items.size(), static_cast<std::size_t>(-1));

        std::vector<detail::PackSourceRecord> file_list;
        file_list.reserve(items.size());
        uintmax_t total_payload_size = 0;

        for (std::size_t i = 0; i < items.size(); ++i) {
            const auto& item = items[i];
            if (item.entry_name.empty()) {
                throw std::invalid_argument("Entry path cannot be empty.");
            }

            detail::PackSourceRecord pack_entry;
            pack_entry.rel_path = item.entry_name;
            for (char& c : pack_entry.rel_path) {
                if (c == '/') c = '\\';
            }

            if (item.is_archive_slice) {
                if (item.archive_path.empty()) {
                    throw std::invalid_argument("Source archive path cannot be empty.");
                }

                const std::string path_key = to_utf8(item.archive_path);
                auto [it, inserted] = archive_index_by_key.emplace(path_key, unique_archives.size());
                if (inserted) {
                    const std::filesystem::path canonical_src = std::filesystem::weakly_canonical(item.archive_path);
                    if (canonical_src == canonical_output) {
                        throw std::invalid_argument(
                            "Target output path cannot overwrite an input archive: " + to_utf8(output_file)
                        );
                    }

                    std::error_code ec;
                    const uintmax_t phys_size = std::filesystem::file_size(item.archive_path, ec);
                    if (ec) {
                        throw BigArchiveError("Cannot read source archive: " + to_utf8(item.archive_path));
                    }
                    unique_archives.push_back(ArchiveSourceInfo{ item.archive_path, phys_size });
                }

                const std::size_t archive_idx = it->second;
                const uintmax_t phys_size = unique_archives[archive_idx].physical_size;
                if (static_cast<uintmax_t>(item.source_offset) + item.size > phys_size) {
                    throw BigFormatError("Extraction bounds exceeded for file: " + pack_entry.rel_path);
                }

                item_archive_indices[i] = archive_idx;
                pack_entry.size = item.size;
                total_payload_size += item.size;
            }
            else {
                if (item.memory_data.size() > std::numeric_limits<uint32_t>::max()) {
                    throw BigFormatError("File '" + pack_entry.rel_path + "' exceeds the 4GB format limit.");
                }
                pack_entry.size = static_cast<uint32_t>(item.memory_data.size());
                total_payload_size += item.memory_data.size();
            }

            pack_entry.offset = static_cast<uint32_t>(i);
            file_list.push_back(std::move(pack_entry));
        }

        std::vector<std::size_t> sorted_indices;
        const detail::ArchiveLayout layout = detail::finalize_archive_layout(
            file_list, total_payload_size, &sorted_indices
        );

        detail::probe_output_file_writable(output_file);

        detail::AtomicArchiveWriter writer(output_file);
        writer.write_header(file_list, layout);

        std::vector<char> chunk(PACK_CHUNK_SIZE);
        uint64_t total_bytes_transferred = 0;

        struct CachedStream {
            std::size_t archive_idx{ static_cast<std::size_t>(-1) };
            std::ifstream stream;
        };
        std::vector<CachedStream> stream_cache;
        stream_cache.reserve(std::min<std::size_t>(unique_archives.size(), MAX_CACHED_SOURCE_STREAMS));

        auto get_archive_stream = [&](std::size_t archive_idx) -> std::ifstream& {
            for (auto& cached : stream_cache) {
                if (cached.archive_idx == archive_idx) {
                    return cached.stream;
                }
            }
            std::ifstream opened(unique_archives[archive_idx].path, std::ios::binary);
            if (!opened.is_open()) {
                throw BigArchiveError("Cannot open source archive: " + to_utf8(unique_archives[archive_idx].path));
            }
            if (stream_cache.size() >= MAX_CACHED_SOURCE_STREAMS) {
                stream_cache.front().stream.close();
                stream_cache.erase(stream_cache.begin());
            }
            stream_cache.push_back(CachedStream{ archive_idx, std::move(opened) });
            return stream_cache.back().stream;
            };

        for (std::size_t i = 0; i < file_list.size(); ++i) {
            const auto& f = file_list[i];
            const std::size_t orig_idx = sorted_indices[i];
            const auto& item = items[orig_idx];

            if (item.is_archive_slice) {
                if (f.size > 0) {
                    std::ifstream& src = get_archive_stream(item_archive_indices[orig_idx]);
                    src.clear();
                    src.seekg(item.source_offset, std::ios::beg);
                    if (!src) {
                        throw BigArchiveError("Failed to seek to offset for file: " + f.rel_path);
                    }

                    uint32_t remaining = f.size;
                    uint64_t bytes_copied = 0;
                    while (remaining > 0) {
                        const auto chunk_size = static_cast<std::streamsize>(
                            std::min<std::size_t>(remaining, chunk.size())
                        );
                        src.read(chunk.data(), chunk_size);
                        if (!src || src.gcount() != chunk_size) {
                            throw BigArchiveError("Failed to read payload for file: " + f.rel_path);
                        }

                        writer.write_chunk(chunk.data(), chunk_size, "Failed writing data to archive: ");
                        remaining -= static_cast<uint32_t>(chunk_size);
                        bytes_copied += static_cast<uint64_t>(chunk_size);
                        total_bytes_transferred += static_cast<uint64_t>(chunk_size);

                        if (progress_callback) {
                            const ProgressReport report{
                                f.rel_path,
                                bytes_copied,
                                f.size,
                                total_bytes_transferred,
                                static_cast<uint64_t>(total_payload_size)
                            };
                            if (!progress_callback(report)) {
                                throw BigCancelledError("Operation cancelled by progress callback.");
                            }
                        }
                    }
                }
                else if (progress_callback) {
                    const ProgressReport report{
                        f.rel_path,
                        0,
                        0,
                        total_bytes_transferred,
                        static_cast<uint64_t>(total_payload_size)
                    };
                    if (!progress_callback(report)) {
                        throw BigCancelledError("Operation cancelled by progress callback.");
                    }
                }
            }
            else {
                if (f.size > 0) {
                    std::size_t offset_in_span = 0;
                    uint64_t bytes_copied = 0;
                    while (offset_in_span < item.memory_data.size()) {
                        const std::size_t chunk_size = std::min<std::size_t>(
                            item.memory_data.size() - offset_in_span,
                            PACK_CHUNK_SIZE
                        );
                        writer.write_chunk(
                            reinterpret_cast<const char*>(item.memory_data.data() + offset_in_span),
                            static_cast<std::streamsize>(chunk_size),
                            "Failed writing data to archive: "
                        );
                        offset_in_span += chunk_size;
                        bytes_copied += static_cast<uint64_t>(chunk_size);
                        total_bytes_transferred += static_cast<uint64_t>(chunk_size);

                        if (progress_callback) {
                            const ProgressReport report{
                                f.rel_path,
                                bytes_copied,
                                f.size,
                                total_bytes_transferred,
                                static_cast<uint64_t>(total_payload_size)
                            };
                            if (!progress_callback(report)) {
                                throw BigCancelledError("Operation cancelled by progress callback.");
                            }
                        }
                    }
                }
                else if (progress_callback) {
                    const ProgressReport report{
                        f.rel_path,
                        0,
                        0,
                        total_bytes_transferred,
                        static_cast<uint64_t>(total_payload_size)
                    };
                    if (!progress_callback(report)) {
                        throw BigCancelledError("Operation cancelled by progress callback.");
                    }
                }
            }
        }

        for (auto& cached : stream_cache) {
            cached.stream.close();
        }
        stream_cache.clear();

        writer.commit("Failed writing data to archive: ");
    }

    void BigPacker::pack_from_sources(
        const std::vector<PackSourceItem>& items,
        const std::filesystem::path& output_file,
        ProgressCallback progress_callback
    ) {
        pack_from_sources(
            std::span<const PackSourceItem>(items),
            output_file,
            std::move(progress_callback)
        );
    }

    std::vector<uint8_t> BigPacker::pack_to_memory(
        const std::filesystem::path& source_dir,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        pack_to_memory(source_dir, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, std::move(progress_callback));
        return result;
    }

    void BigPacker::pack_to_memory(
        const std::filesystem::path& source_dir,
        const BufferAllocator& allocator,
        ProgressCallback progress_callback
    ) {
        if (!std::filesystem::exists(source_dir) || !std::filesystem::is_directory(source_dir)) {
            throw std::invalid_argument("Source directory does not exist or is not a directory.");
        }

        std::vector<detail::PackSourceRecord> file_list;
        uintmax_t total_payload_size = 0;
        detail::collect_directory_files(source_dir, file_list, total_payload_size);

        const detail::ArchiveLayout layout = detail::finalize_archive_layout(file_list, total_payload_size);
        uint8_t* buffer = detail::allocate_and_write_header(file_list, layout, allocator);
        uint64_t total_bytes_transferred = 0;

        for (const auto& f : file_list) {
            std::ifstream src(f.full_path, std::ios::binary);
            if (!src.is_open()) {
                throw BigArchiveError("Cannot read source file: " + to_utf8(f.full_path));
            }

            if (f.size > 0) {
                src.read(reinterpret_cast<char*>(buffer + f.offset), static_cast<std::streamsize>(f.size));
                if (src.bad() || static_cast<uint32_t>(src.gcount()) != f.size) {
                    throw BigArchiveError("Byte count mismatch while packing file: " + f.rel_path);
                }
            }

            total_bytes_transferred += f.size;

            if (progress_callback) {
                const ProgressReport report{
                    f.rel_path,
                    f.size,
                    f.size,
                    total_bytes_transferred,
                    static_cast<uint64_t>(total_payload_size)
                };
                if (!progress_callback(report)) {
                    throw BigCancelledError("Operation cancelled by progress callback.");
                }
            }
        }
    }

    std::vector<uint8_t> BigPacker::pack_to_memory(
        std::span<const std::pair<std::string, std::span<const uint8_t>>> files,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        pack_to_memory(files, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, std::move(progress_callback));
        return result;
    }

    void BigPacker::pack_to_memory(
        std::span<const std::pair<std::string, std::span<const uint8_t>>> files,
        const BufferAllocator& allocator,
        ProgressCallback progress_callback
    ) {
        std::vector<detail::PackSourceRecord> file_list;
        file_list.reserve(files.size());
        uintmax_t total_payload_size = 0;

        for (std::size_t i = 0; i < files.size(); ++i) {
            const auto& [raw_path, payload] = files[i];
            if (raw_path.empty()) {
                throw std::invalid_argument("Entry path cannot be empty.");
            }

            detail::PackSourceRecord pack_entry;
            pack_entry.rel_path = raw_path;
            for (char& c : pack_entry.rel_path) {
                if (c == '/') c = '\\';
            }

            if (payload.size() > std::numeric_limits<uint32_t>::max()) {
                throw BigFormatError("File '" + pack_entry.rel_path + "' exceeds the 4GB format limit.");
            }

            pack_entry.size = static_cast<uint32_t>(payload.size());
            // Store original index temporarily in offset prior to alphabetical sorting
            pack_entry.offset = static_cast<uint32_t>(i);
            total_payload_size += payload.size();
            file_list.push_back(std::move(pack_entry));
        }

        std::vector<std::size_t> sorted_indices;
        const detail::ArchiveLayout layout = detail::finalize_archive_layout(
            file_list, total_payload_size, &sorted_indices
        );
        uint8_t* buffer = detail::allocate_and_write_header(file_list, layout, allocator);
        uint64_t total_bytes_transferred = 0;

        for (std::size_t i = 0; i < file_list.size(); ++i) {
            const auto& f = file_list[i];
            const auto& payload = files[sorted_indices[i]].second;
            if (!payload.empty()) {
                std::memcpy(buffer + f.offset, payload.data(), payload.size());
            }

            total_bytes_transferred += f.size;

            if (progress_callback) {
                const ProgressReport report{
                    f.rel_path,
                    f.size,
                    f.size,
                    total_bytes_transferred,
                    static_cast<uint64_t>(total_payload_size)
                };
                if (!progress_callback(report)) {
                    throw BigCancelledError("Operation cancelled by progress callback.");
                }
            }
        }
    }

    std::vector<uint8_t> BigPacker::pack_to_memory(
        const std::vector<std::pair<std::string, std::vector<uint8_t>>>& files,
        ProgressCallback progress_callback
    ) {
        std::vector<std::pair<std::string, std::span<const uint8_t>>> span_files;
        span_files.reserve(files.size());
        for (const auto& [raw_path, payload] : files) {
            span_files.emplace_back(raw_path, std::span<const uint8_t>(payload.data(), payload.size()));
        }
        return pack_to_memory(
            std::span<const std::pair<std::string, std::span<const uint8_t>>>(span_files),
            std::move(progress_callback)
        );
    }

} // namespace lotm::big
