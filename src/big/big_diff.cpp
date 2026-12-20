/**
 * @file src/big/big_diff.cpp
 * @brief Implementation of BIG archive comparison engine
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_diff.hpp>
#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <big/types.hpp>
#include <core/endian.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_map>
#include <utility>
#include <vector>

namespace lotm::big {

    namespace {
        constexpr std::size_t DIFF_CHUNK_SIZE = 1024 * 1024;
        constexpr uintmax_t MAX_AMPLIFICATION_RATIO = 20;
        constexpr std::size_t MAX_CACHED_DIFF_STREAMS = 16;

        using lotm::core::to_utf8;
        using lotm::core::to_lower_ascii;
        using lotm::core::normalize_virtual_path;

        struct DiffEntry {
            std::string lower_name;
            BigEntry entry;
            std::filesystem::path source_archive;
            uintmax_t archive_physical_size{ 0 };
        };

        struct StreamCache {
            struct Slot {
                std::string path_key;
                std::ifstream stream;
            };
            std::vector<Slot> slots;

            std::ifstream& get(const std::filesystem::path& path, const char* open_error) {
                const std::string key = to_utf8(path);
                for (auto& slot : slots) {
                    if (slot.path_key == key) {
                        slot.stream.clear();
                        return slot.stream;
                    }
                }
                std::ifstream opened(path, std::ios::binary);
                if (!opened.is_open()) {
                    throw BigArchiveError(open_error);
                }
                if (slots.size() >= MAX_CACHED_DIFF_STREAMS) {
                    slots.front().stream.close();
                    slots.erase(slots.begin());
                }
                slots.push_back(Slot{ key, std::move(opened) });
                return slots.back().stream;
            }
        };

        std::vector<DiffEntry> collect_diff_entries(
            const BigArchive& archive,
            std::string_view filter_pattern
        ) {
            const auto entries = archive.get_entries(filter_pattern);
            const uintmax_t physical_size = archive.validate_extraction_quota(filter_pattern);

            std::vector<DiffEntry> indexed;
            indexed.reserve(entries.size());
            for (const auto& e : entries) {
                indexed.push_back(DiffEntry{
                    normalize_virtual_path(e.name),
                    e,
                    archive.file_path(),
                    physical_size
                    });
            }
            std::sort(indexed.begin(), indexed.end(),
                [](const DiffEntry& a, const DiffEntry& b) {
                    return a.lower_name < b.lower_name;
                });
            return indexed;
        }

        std::vector<DiffEntry> collect_diff_entries_exact(
            const BigArchive& archive,
            std::span<const std::string> exact_entries
        ) {
            const auto entries = archive.get_entries_exact(exact_entries);
            const uintmax_t physical_size = archive.validate_extraction_quota_exact(exact_entries);

            std::vector<DiffEntry> indexed;
            indexed.reserve(entries.size());
            for (const auto& e : entries) {
                indexed.push_back(DiffEntry{
                    normalize_virtual_path(e.name),
                    e,
                    archive.file_path(),
                    physical_size
                    });
            }
            std::sort(indexed.begin(), indexed.end(),
                [](const DiffEntry& a, const DiffEntry& b) {
                    return a.lower_name < b.lower_name;
                });
            return indexed;
        }

        std::vector<DiffEntry> finalize_overlay_diff_entries(
            const std::vector<BigOverlayEntry>& entries
        ) {
            std::unordered_map<std::string, uintmax_t> phys_size_by_archive;
            std::unordered_map<std::string, uintmax_t> extracted_by_archive;

            std::vector<DiffEntry> indexed;
            indexed.reserve(entries.size());

            for (const auto& item : entries) {
                const std::string arc_key = to_utf8(item.source_archive);
                auto [it, inserted] = phys_size_by_archive.emplace(arc_key, 0);
                if (inserted) {
                    std::error_code ec;
                    const uintmax_t sz = std::filesystem::file_size(item.source_archive, ec);
                    if (ec) {
                        throw BigArchiveError("Cannot read physical file size: " + arc_key);
                    }
                    it->second = sz;
                }

                const uintmax_t phys_size = it->second;
                const uintmax_t max_quota = phys_size * MAX_AMPLIFICATION_RATIO;
                uintmax_t& used = extracted_by_archive[arc_key];
                if (max_quota - used < item.entry.size) {
                    throw BigSecurityError("Archive amplification (Zip Bomb) threshold exceeded.");
                }
                used += item.entry.size;

                indexed.push_back(DiffEntry{
                    normalize_virtual_path(item.entry.name),
                    item.entry,
                    item.source_archive,
                    phys_size
                    });
            }

            std::sort(indexed.begin(), indexed.end(),
                [](const DiffEntry& a, const DiffEntry& b) {
                    return a.lower_name < b.lower_name;
                });
            return indexed;
        }

        std::vector<DiffEntry> collect_diff_entries(
            const BigOverlay& overlay,
            std::string_view filter_pattern
        ) {
            return finalize_overlay_diff_entries(overlay.get_entries(filter_pattern));
        }

        std::vector<DiffEntry> collect_diff_entries_exact(
            const BigOverlay& overlay,
            std::span<const std::string> exact_entries
        ) {
            return finalize_overlay_diff_entries(overlay.get_entries_exact(exact_entries));
        }

        void report_compare_progress(
            const ProgressCallback& progress_callback,
            const std::string& entry_name,
            uint64_t bytes_transferred,
            uint64_t file_size,
            uint64_t total_bytes_transferred,
            uint64_t total_compare_size
        ) {
            if (!progress_callback) {
                return;
            }
            const ProgressReport report{
                entry_name,
                bytes_transferred,
                file_size,
                total_bytes_transferred,
                total_compare_size
            };
            if (!progress_callback(report)) {
                throw BigCancelledError("Operation cancelled by progress callback.");
            }
        }

        struct DetailedDiffResult {
            BigDiffResult result;
            std::vector<DiffEntry> patch_targets;
        };

        DetailedDiffResult compare_entries_impl(
            const std::vector<DiffEntry>& base_sorted,
            const std::vector<DiffEntry>& target_sorted,
            const ProgressCallback& progress_callback,
            bool collect_patch_targets
        ) {
            uint64_t total_compare_size = 0;
            if (progress_callback) {
                std::size_t pi = 0;
                std::size_t pj = 0;
                while (pi < base_sorted.size() && pj < target_sorted.size()) {
                    if (base_sorted[pi].lower_name < target_sorted[pj].lower_name) {
                        ++pi;
                    }
                    else if (target_sorted[pj].lower_name < base_sorted[pi].lower_name) {
                        ++pj;
                    }
                    else {
                        if (base_sorted[pi].entry.size == target_sorted[pj].entry.size &&
                            base_sorted[pi].entry.size > 0) {
                            total_compare_size += base_sorted[pi].entry.size;
                        }
                        ++pi;
                        ++pj;
                    }
                }
            }

            DetailedDiffResult detailed;
            auto& result = detailed.result;
            std::size_t i = 0;
            std::size_t j = 0;

            StreamCache base_streams;
            StreamCache target_streams;
            std::vector<char> base_buf;
            std::vector<char> target_buf;
            uint64_t total_bytes_compared = 0;

            while (i < base_sorted.size() && j < target_sorted.size()) {
                if (base_sorted[i].lower_name < target_sorted[j].lower_name) {
                    result.removed.push_back(base_sorted[i].entry);
                    report_compare_progress(
                        progress_callback,
                        base_sorted[i].entry.name,
                        0,
                        0,
                        total_bytes_compared,
                        total_compare_size
                    );
                    ++i;
                }
                else if (target_sorted[j].lower_name < base_sorted[i].lower_name) {
                    result.added.push_back(target_sorted[j].entry);
                    if (collect_patch_targets) {
                        detailed.patch_targets.push_back(target_sorted[j]);
                    }
                    report_compare_progress(
                        progress_callback,
                        target_sorted[j].entry.name,
                        0,
                        0,
                        total_bytes_compared,
                        total_compare_size
                    );
                    ++j;
                }
                else {
                    const auto& base_item = base_sorted[i];
                    const auto& target_item = target_sorted[j];
                    const auto& base_entry = base_item.entry;
                    const auto& target_entry = target_item.entry;
                    const int64_t delta =
                        static_cast<int64_t>(target_entry.size) - static_cast<int64_t>(base_entry.size);

                    if (base_entry.size != target_entry.size) {
                        result.modified.push_back(BigDiffModifiedEntry{ base_entry, target_entry, delta });
                        if (collect_patch_targets) {
                            detailed.patch_targets.push_back(target_item);
                        }
                        report_compare_progress(
                            progress_callback,
                            target_entry.name,
                            0,
                            0,
                            total_bytes_compared,
                            total_compare_size
                        );
                    }
                    else if (base_entry.size == 0) {
                        result.unchanged.push_back(target_entry);
                        report_compare_progress(
                            progress_callback,
                            target_entry.name,
                            0,
                            0,
                            total_bytes_compared,
                            total_compare_size
                        );
                    }
                    else {
                        if (static_cast<uintmax_t>(base_entry.offset) + base_entry.size > base_item.archive_physical_size ||
                            static_cast<uintmax_t>(target_entry.offset) + target_entry.size > target_item.archive_physical_size) {
                            throw BigFormatError("Extraction bounds exceeded for file: " + target_entry.name);
                        }

                        if (base_buf.empty()) {
                            base_buf.resize(DIFF_CHUNK_SIZE);
                            target_buf.resize(DIFF_CHUNK_SIZE);
                        }

                        std::ifstream& base_stream = base_streams.get(
                            base_item.source_archive,
                            "Cannot open file for reading during diff comparison."
                        );
                        std::ifstream& target_stream = target_streams.get(
                            target_item.source_archive,
                            "Cannot open file for reading during diff comparison."
                        );

                        base_stream.seekg(base_entry.offset, std::ios::beg);
                        target_stream.seekg(target_entry.offset, std::ios::beg);

                        uint32_t remaining = base_entry.size;
                        uint64_t file_bytes_compared = 0;
                        bool is_identical = true;
                        while (remaining > 0) {
                            const auto chunk_size = static_cast<std::streamsize>(
                                std::min<std::size_t>(remaining, base_buf.size()));
                            base_stream.read(base_buf.data(), chunk_size);
                            target_stream.read(target_buf.data(), chunk_size);
                            if (!base_stream || !target_stream ||
                                base_stream.gcount() != chunk_size || target_stream.gcount() != chunk_size) {
                                throw BigArchiveError("Failed to read payload for file: " + target_entry.name);
                            }

                            remaining -= static_cast<uint32_t>(chunk_size);
                            file_bytes_compared += static_cast<uint64_t>(chunk_size);
                            total_bytes_compared += static_cast<uint64_t>(chunk_size);

                            const bool chunk_differs =
                                std::memcmp(base_buf.data(), target_buf.data(), static_cast<std::size_t>(chunk_size)) != 0;

                            report_compare_progress(
                                progress_callback,
                                target_entry.name,
                                file_bytes_compared,
                                target_entry.size,
                                total_bytes_compared,
                                total_compare_size
                            );

                            if (chunk_differs) {
                                is_identical = false;
                                break;
                            }
                        }

                        if (is_identical) {
                            result.unchanged.push_back(target_entry);
                        }
                        else {
                            result.modified.push_back(BigDiffModifiedEntry{ base_entry, target_entry, 0 });
                            if (collect_patch_targets) {
                                detailed.patch_targets.push_back(target_item);
                            }
                        }
                    }

                    ++i;
                    ++j;
                }
            }

            while (i < base_sorted.size()) {
                result.removed.push_back(base_sorted[i].entry);
                report_compare_progress(
                    progress_callback,
                    base_sorted[i].entry.name,
                    0,
                    0,
                    total_bytes_compared,
                    total_compare_size
                );
                ++i;
            }

            while (j < target_sorted.size()) {
                result.added.push_back(target_sorted[j].entry);
                if (collect_patch_targets) {
                    detailed.patch_targets.push_back(target_sorted[j]);
                }
                report_compare_progress(
                    progress_callback,
                    target_sorted[j].entry.name,
                    0,
                    0,
                    total_bytes_compared,
                    total_compare_size
                );
                ++j;
            }

            return detailed;
        }

        void create_patch_to_memory_impl(
            const std::vector<DiffEntry>& base_sorted,
            const std::vector<DiffEntry>& target_sorted,
            const BufferAllocator& allocator,
            const ProgressCallback& progress_callback
        ) {
            const DetailedDiffResult detailed = compare_entries_impl(
                base_sorted, target_sorted, progress_callback, true
            );
            const auto& source_entries = detailed.patch_targets;

            std::vector<detail::PackSourceRecord> file_list;
            file_list.reserve(source_entries.size());
            uintmax_t total_payload_size = 0;

            for (std::size_t i = 0; i < source_entries.size(); ++i) {
                detail::PackSourceRecord rec;
                rec.rel_path = source_entries[i].entry.name;
                for (char& c : rec.rel_path) {
                    if (c == '/') c = '\\';
                }
                if (static_cast<uintmax_t>(source_entries[i].entry.offset) + source_entries[i].entry.size >
                    source_entries[i].archive_physical_size) {
                    throw BigFormatError("Extraction bounds exceeded for file: " + rec.rel_path);
                }
                rec.size = source_entries[i].entry.size;
                rec.offset = static_cast<uint32_t>(i);
                total_payload_size += rec.size;
                file_list.push_back(std::move(rec));
            }

            std::vector<std::size_t> sorted_indices;
            const detail::ArchiveLayout layout = detail::finalize_archive_layout(
                file_list, total_payload_size, &sorted_indices
            );
            uint8_t* buffer = detail::allocate_and_write_header(file_list, layout, allocator);

            if (file_list.empty()) {
                return;
            }

            StreamCache target_streams;
            uint64_t total_bytes_transferred = 0;

            for (std::size_t i = 0; i < file_list.size(); ++i) {
                const auto& f = file_list[i];
                const auto& src_item = source_entries[sorted_indices[i]];
                if (f.size > 0) {
                    const std::string err_msg = "Cannot open file for reading: " + to_utf8(src_item.source_archive);
                    std::ifstream& src = target_streams.get(src_item.source_archive, err_msg.c_str());
                    src.seekg(src_item.entry.offset, std::ios::beg);
                    if (!src) {
                        throw BigArchiveError("Failed to seek to offset for file: " + f.rel_path);
                    }

                    uint32_t remaining = f.size;
                    uint64_t file_bytes_transferred = 0;
                    while (remaining > 0) {
                        const auto chunk_size = static_cast<std::streamsize>(
                            std::min<std::size_t>(remaining, DIFF_CHUNK_SIZE));
                        char* dest_ptr = reinterpret_cast<char*>(buffer + f.offset + file_bytes_transferred);
                        src.read(dest_ptr, chunk_size);
                        if (!src || src.gcount() != chunk_size) {
                            throw BigArchiveError("Failed to read payload for file: " + f.rel_path);
                        }

                        remaining -= static_cast<uint32_t>(chunk_size);
                        file_bytes_transferred += static_cast<uint64_t>(chunk_size);
                        total_bytes_transferred += static_cast<uint64_t>(chunk_size);

                        if (progress_callback) {
                            const ProgressReport report{
                                f.rel_path,
                                file_bytes_transferred,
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

        void collect_forbidden_paths(
            const BigArchive& archive,
            std::vector<std::filesystem::path>& out
        ) {
            out.push_back(archive.file_path());
        }

        void collect_forbidden_paths(
            const BigOverlay& overlay,
            std::vector<std::filesystem::path>& out
        ) {
            for (const auto& p : overlay.get_mounted_archives()) {
                out.push_back(p);
            }
        }

        void create_patch_impl(
            const std::vector<DiffEntry>& base_sorted,
            const std::vector<DiffEntry>& target_sorted,
            const std::vector<std::filesystem::path>& forbidden_paths,
            const std::filesystem::path& output_file,
            ProgressCallback progress_callback
        ) {
            detail::validate_output_file_target(output_file);

            const auto canonical_out = std::filesystem::weakly_canonical(output_file);
            for (const auto& forbidden : forbidden_paths) {
                if (canonical_out == std::filesystem::weakly_canonical(forbidden)) {
                    throw std::invalid_argument(
                        "Target output path cannot overwrite an input archive: " + to_utf8(output_file)
                    );
                }
            }

            detail::probe_output_file_writable(output_file);

            const DetailedDiffResult detailed = compare_entries_impl(
                base_sorted, target_sorted, progress_callback, true
            );
            std::vector<PackSourceItem> items;
            items.reserve(detailed.patch_targets.size());
            for (const auto& item : detailed.patch_targets) {
                items.push_back(PackSourceItem::from_archive_slice(
                    item.entry.name,
                    item.source_archive,
                    item.entry.offset,
                    item.entry.size
                ));
            }

            BigPacker::pack_from_sources(
                std::span<const PackSourceItem>(items),
                output_file,
                std::move(progress_callback)
            );
        }
    } // namespace

    BigDiffResult BigDiff::compare(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare(
        const std::filesystem::path& base_path,
        const std::filesystem::path& target_path,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        const BigArchive base_archive(base_path);
        const BigArchive target_archive(target_path);
        return compare(base_archive, target_archive, filter_pattern, std::move(progress_callback));
    }

    BigDiffResult BigDiff::compare_exact(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare_exact(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare_exact(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            progress_callback,
            false
        ).result;
    }

    BigDiffResult BigDiff::compare_exact(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        return compare_entries_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            progress_callback,
            false
        ).result;
    }

    std::vector<uint8_t> BigDiff::create_patch_to_memory(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        create_patch_to_memory(base_archive, target_archive, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, filter_pattern, std::move(progress_callback));
        return result;
    }

    void BigDiff::create_patch_to_memory(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        const BufferAllocator& allocator,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            allocator,
            progress_callback
        );
    }

    std::vector<uint8_t> BigDiff::create_patch_to_memory(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        create_patch_to_memory(base_overlay, target_overlay, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, filter_pattern, std::move(progress_callback));
        return result;
    }

    void BigDiff::create_patch_to_memory(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        const BufferAllocator& allocator,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            allocator,
            progress_callback
        );
    }

    std::vector<uint8_t> BigDiff::create_patch_to_memory(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        create_patch_to_memory(base_archive, target_overlay, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, filter_pattern, std::move(progress_callback));
        return result;
    }

    void BigDiff::create_patch_to_memory(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        const BufferAllocator& allocator,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            allocator,
            progress_callback
        );
    }

    std::vector<uint8_t> BigDiff::create_patch_to_memory(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        create_patch_to_memory(base_overlay, target_archive, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, filter_pattern, std::move(progress_callback));
        return result;
    }

    void BigDiff::create_patch_to_memory(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        const BufferAllocator& allocator,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            allocator,
            progress_callback
        );
    }

    std::vector<uint8_t> BigDiff::create_patch_to_memory(
        const std::filesystem::path& base_path,
        const std::filesystem::path& target_path,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<uint8_t> result;
        create_patch_to_memory(base_path, target_path, [&](std::size_t size) {
            result.resize(size);
            return result.data();
            }, filter_pattern, std::move(progress_callback));
        return result;
    }

    void BigDiff::create_patch_to_memory(
        const std::filesystem::path& base_path,
        const std::filesystem::path& target_path,
        const BufferAllocator& allocator,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        const BigArchive base_archive(base_path);
        const BigArchive target_archive(target_path);
        create_patch_to_memory(base_archive, target_archive, allocator, filter_pattern, std::move(progress_callback));
    }

    void BigDiff::create_patch_to_memory_exact(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        const BufferAllocator& allocator,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            allocator,
            progress_callback
        );
    }

    void BigDiff::create_patch_to_memory_exact(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        const BufferAllocator& allocator,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            allocator,
            progress_callback
        );
    }

    void BigDiff::create_patch_to_memory_exact(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        const BufferAllocator& allocator,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            allocator,
            progress_callback
        );
    }

    void BigDiff::create_patch_to_memory_exact(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        const BufferAllocator& allocator,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        create_patch_to_memory_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            allocator,
            progress_callback
        );
    }

    void BigDiff::create_patch(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        const std::filesystem::path& output_file,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_archive, forbidden);
        collect_forbidden_paths(target_archive, forbidden);
        create_patch_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        const std::filesystem::path& output_file,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_overlay, forbidden);
        collect_forbidden_paths(target_overlay, forbidden);
        create_patch_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        const std::filesystem::path& output_file,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_archive, forbidden);
        collect_forbidden_paths(target_overlay, forbidden);
        create_patch_impl(
            collect_diff_entries(base_archive, filter_pattern),
            collect_diff_entries(target_overlay, filter_pattern),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        const std::filesystem::path& output_file,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_overlay, forbidden);
        collect_forbidden_paths(target_archive, forbidden);
        create_patch_impl(
            collect_diff_entries(base_overlay, filter_pattern),
            collect_diff_entries(target_archive, filter_pattern),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch(
        const std::filesystem::path& base_path,
        const std::filesystem::path& target_path,
        const std::filesystem::path& output_file,
        std::string_view filter_pattern,
        ProgressCallback progress_callback
    ) {
        const BigArchive base_archive(base_path);
        const BigArchive target_archive(target_path);
        create_patch(base_archive, target_archive, output_file, filter_pattern, std::move(progress_callback));
    }

    void BigDiff::create_patch_exact(
        const BigArchive& base_archive,
        const BigArchive& target_archive,
        const std::filesystem::path& output_file,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_archive, forbidden);
        collect_forbidden_paths(target_archive, forbidden);
        create_patch_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch_exact(
        const BigOverlay& base_overlay,
        const BigOverlay& target_overlay,
        const std::filesystem::path& output_file,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_overlay, forbidden);
        collect_forbidden_paths(target_overlay, forbidden);
        create_patch_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch_exact(
        const BigArchive& base_archive,
        const BigOverlay& target_overlay,
        const std::filesystem::path& output_file,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_archive, forbidden);
        collect_forbidden_paths(target_overlay, forbidden);
        create_patch_impl(
            collect_diff_entries_exact(base_archive, exact_entries),
            collect_diff_entries_exact(target_overlay, exact_entries),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

    void BigDiff::create_patch_exact(
        const BigOverlay& base_overlay,
        const BigArchive& target_archive,
        const std::filesystem::path& output_file,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback
    ) {
        std::vector<std::filesystem::path> forbidden;
        collect_forbidden_paths(base_overlay, forbidden);
        collect_forbidden_paths(target_archive, forbidden);
        create_patch_impl(
            collect_diff_entries_exact(base_overlay, exact_entries),
            collect_diff_entries_exact(target_archive, exact_entries),
            forbidden,
            output_file,
            std::move(progress_callback)
        );
    }

} // namespace lotm::big
