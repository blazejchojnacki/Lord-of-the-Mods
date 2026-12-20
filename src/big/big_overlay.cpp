/**
 * @file src/big/big_overlay.cpp
 * @brief Implementation of SAGE load-order archive overlay engine
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_overlay.hpp>
#include <big/exceptions.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>

#include "big_staging.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <optional>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace lotm::big {

    namespace {
        constexpr uintmax_t MAX_AMPLIFICATION_RATIO = 20;
        constexpr std::size_t MAX_CACHED_OVERLAY_STREAMS = 16;

        using lotm::core::to_utf8;
        using lotm::core::matches_glob;
        using lotm::core::normalize_virtual_path;
        using lotm::core::to_lower_ascii;
        using lotm::core::to_lower_ascii_char;

        struct OverlayEntryFilter {
            std::string_view glob_pattern{};
            std::unordered_set<std::string> exact_keys{};
            bool use_exact{ false };

            static OverlayEntryFilter from_glob(std::string_view pattern) noexcept {
                return OverlayEntryFilter{ pattern, {}, false };
            }

            static OverlayEntryFilter from_exact(std::span<const std::string> entries) {
                OverlayEntryFilter filter;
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

        [[nodiscard]] bool compare_overlay_names(std::string_view a, std::string_view b) noexcept {
            return std::lexicographical_compare(
                a.begin(), a.end(),
                b.begin(), b.end(),
                [](char c1, char c2) {
                    return to_lower_ascii_char(c1) < to_lower_ascii_char(c2);
                }
            );
        }
    } // namespace

    void BigOverlay::close() noexcept {
        is_closed_ = true;
        archives_.clear();
        index_map_.clear();
    }

    bool BigOverlay::is_closed() const noexcept {
        return is_closed_;
    }

    BigOverlay BigOverlay::from_directory(const std::filesystem::path& dir_path) {
        if (!std::filesystem::exists(dir_path) || !std::filesystem::is_directory(dir_path)) {
            throw std::invalid_argument("Overlay directory does not exist or is not a directory.");
        }

        std::vector<std::pair<std::string, std::filesystem::path>> discovered;
        for (const auto& item : std::filesystem::directory_iterator(dir_path)) {
            if (!item.is_regular_file()) {
                continue;
            }

            std::string ext = to_lower_ascii(to_utf8(item.path().extension()));
            if (ext != ".big") {
                continue;
            }

            std::string lower_filename = to_lower_ascii(to_utf8(item.path().filename()));
            discovered.emplace_back(std::move(lower_filename), item.path());
        }

        std::sort(discovered.begin(), discovered.end(),
            [](const auto& a, const auto& b) {
                return a.first < b.first;
            });

        BigOverlay overlay;
        for (const auto& [_, path] : discovered) {
            overlay.mount(path);
        }
        return overlay;
    }

    BigOverlay BigOverlay::from_archives(const std::vector<std::filesystem::path>& archive_paths) {
        BigOverlay overlay;
        for (const auto& path : archive_paths) {
            overlay.mount(path);
        }
        return overlay;
    }

    void BigOverlay::mount(const std::filesystem::path& archive_path) {
        if (is_closed_) throw BigArchiveError("Cannot mount to a closed overlay.");
        BigArchive archive(archive_path);
        const std::size_t current_idx = archives_.size();

        for (const auto& entry : archive.get_entries()) {
            std::string key = normalize_virtual_path(entry.name);
            auto it = index_map_.find(key);
            if (it != index_map_.end()) {
                it->second.history.push_back(OverlayCandidate{ entry, current_idx });
            }
            else {
                OverlayRecord rec;
                rec.history.push_back(OverlayCandidate{ entry, current_idx });
                index_map_.emplace(std::move(key), std::move(rec));
            }
        }

        archives_.emplace_back(archive_path, std::move(archive));
    }

    std::vector<std::filesystem::path> BigOverlay::get_mounted_archives() const {
        if (is_closed_) throw BigArchiveError("Cannot access closed overlay.");
        std::vector<std::filesystem::path> result;
        result.reserve(archives_.size());
        for (const auto& [path, _] : archives_) {
            result.push_back(path);
        }
        return result;
    }

    std::vector<BigOverlayEntry> BigOverlay::get_entries(std::string_view filter_pattern) const {
        if (is_closed_) throw BigArchiveError("Cannot access closed overlay.");
        const auto filter = OverlayEntryFilter::from_glob(filter_pattern);
        std::vector<BigOverlayEntry> result;
        result.reserve(index_map_.size());

        for (const auto& [_, rec] : index_map_) {
            const auto& win = rec.winner();
            if (filter.matches(win.entry.name)) {
                result.push_back(BigOverlayEntry{
                    win.entry,
                    archives_[win.archive_index].first,
                    rec.override_count()
                    });
            }
        }

        std::sort(result.begin(), result.end(),
            [](const BigOverlayEntry& a, const BigOverlayEntry& b) {
                return compare_overlay_names(a.entry.name, b.entry.name);
            });

        return result;
    }

    std::vector<BigOverlayEntry> BigOverlay::get_entries_exact(std::span<const std::string> exact_entries) const {
        if (is_closed_) throw BigArchiveError("Cannot access closed overlay.");
        if (exact_entries.empty()) {
            return {};
        }

        const auto filter = OverlayEntryFilter::from_exact(exact_entries);
        std::vector<BigOverlayEntry> result;
        result.reserve(exact_entries.size());

        for (const auto& [_, rec] : index_map_) {
            const auto& win = rec.winner();
            if (filter.matches(win.entry.name)) {
                result.push_back(BigOverlayEntry{
                    win.entry,
                    archives_[win.archive_index].first,
                    rec.override_count()
                    });
            }
        }

        std::sort(result.begin(), result.end(),
            [](const BigOverlayEntry& a, const BigOverlayEntry& b) {
                return compare_overlay_names(a.entry.name, b.entry.name);
            });

        return result;
    }

    const BigOverlay::OverlayRecord& BigOverlay::find_record(
        std::string_view entry_name,
        const char* closed_error_msg
    ) const {
        if (is_closed_) {
            throw BigArchiveError(closed_error_msg);
        }
        const std::string key = normalize_virtual_path(entry_name);
        auto it = index_map_.find(key);
        if (it == index_map_.end()) {
            throw BigEntryNotFoundError("Entry not found in overlay: " + std::string(entry_name));
        }
        return it->second;
    }

    BigOverlayEntry BigOverlay::resolve(std::string_view entry_name) const {
        const auto& rec = find_record(entry_name, "Cannot resolve on a closed overlay.");
        const auto& win = rec.winner();
        return BigOverlayEntry{
            win.entry,
            archives_[win.archive_index].first,
            rec.override_count()
        };
    }

    std::vector<BigOverlayEntry> BigOverlay::resolve_all(std::string_view entry_name) const {
        const auto& rec = find_record(entry_name, "Cannot resolve on a closed overlay.");
        std::vector<BigOverlayEntry> chain;
        chain.reserve(rec.history.size());
        for (std::size_t i = 0; i < rec.history.size(); ++i) {
            const auto& cand = rec.history[i];
            chain.push_back(BigOverlayEntry{
                cand.entry,
                archives_[cand.archive_index].first,
                static_cast<uint32_t>(i)
                });
        }
        return chain;
    }

    namespace {
        std::vector<BigOverwriteEntry> find_overlay_overwrites_impl(
            const std::vector<BigOverlayEntry>& entries,
            const std::filesystem::path& output_dir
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

            for (const auto& item : entries) {
                const std::filesystem::path entry_rel_path = detail::validate_and_resolve_entry_path(
                    item.entry, canonical_output_dir, false
                );

                if (!out_exists) {
                    continue;
                }

                if (auto collision = detail::probe_overwrite_collision(item.entry, canonical_output_dir, entry_rel_path)) {
                    overwrites.push_back(std::move(*collision));
                }
            }

            return overwrites;
        }
    } // namespace

    std::vector<BigOverwriteEntry> BigOverlay::find_overwrites(
        const std::filesystem::path& output_dir,
        std::string_view filter_pattern
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot scan overwrites on a closed overlay.");
        }
        return find_overlay_overwrites_impl(get_entries(filter_pattern), output_dir);
    }

    std::vector<BigOverwriteEntry> BigOverlay::find_overwrites_exact(
        const std::filesystem::path& output_dir,
        std::span<const std::string> exact_entries
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot scan overwrites on a closed overlay.");
        }
        return find_overlay_overwrites_impl(get_entries_exact(exact_entries), output_dir);
    }

    namespace {
        struct PlannedOverlayExtraction {
            const BigEntry* entry{ nullptr };
            std::size_t archive_index{ 0 };
            std::filesystem::path rel_path{};
        };

        void extract_overlay_impl(
            const std::vector<std::pair<std::filesystem::path, BigArchive>>& archives,
            std::vector<std::pair<const BigEntry*, std::size_t>> matched_winners,
            const std::filesystem::path& output_dir,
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

            std::sort(matched_winners.begin(), matched_winners.end(),
                [](const auto& a, const auto& b) {
                    return compare_overlay_names(a.first->name, b.first->name);
                });

            const std::filesystem::path canonical_output_dir = std::filesystem::weakly_canonical(output_dir);

            std::vector<uintmax_t> archive_physical_sizes(archives.size(), 0);
            std::vector<bool> archive_size_probed(archives.size(), false);
            std::vector<uintmax_t> archive_extracted_bytes(archives.size(), 0);

            uint64_t total_archive_size = 0;
            std::vector<PlannedOverlayExtraction> planned;
            planned.reserve(matched_winners.size());

            for (const auto& [entry_ptr, archive_idx] : matched_winners) {
                if (!archive_size_probed[archive_idx]) {
                    std::error_code sz_ec;
                    const uintmax_t phys = std::filesystem::file_size(archives[archive_idx].first, sz_ec);
                    if (sz_ec) {
                        throw BigArchiveError("Cannot open file for extraction.");
                    }
                    archive_physical_sizes[archive_idx] = phys;
                    archive_size_probed[archive_idx] = true;
                }

                const uintmax_t phys_size = archive_physical_sizes[archive_idx];
                const uintmax_t max_quota = phys_size * MAX_AMPLIFICATION_RATIO;
                if (max_quota - archive_extracted_bytes[archive_idx] < entry_ptr->size) {
                    throw BigSecurityError("Archive amplification (Zip Bomb) threshold exceeded.");
                }
                archive_extracted_bytes[archive_idx] += entry_ptr->size;

                if (static_cast<uintmax_t>(entry_ptr->offset) + entry_ptr->size > phys_size) {
                    throw BigFormatError("Extraction bounds exceeded for file: " + entry_ptr->name);
                }

                std::filesystem::path rel_path = detail::validate_and_resolve_entry_path(
                    *entry_ptr, canonical_output_dir, safe_mode
                );

                total_archive_size += entry_ptr->size;
                planned.push_back(PlannedOverlayExtraction{ entry_ptr, archive_idx, std::move(rel_path) });
            }

            struct CachedStream {
                std::size_t archive_idx{ static_cast<std::size_t>(-1) };
                std::ifstream stream;
            };
            std::vector<CachedStream> stream_cache;
            stream_cache.reserve(std::min<std::size_t>(archives.size(), MAX_CACHED_OVERLAY_STREAMS));

            auto get_stream = [&](std::size_t archive_idx) -> std::ifstream& {
                for (auto& cached : stream_cache) {
                    if (cached.archive_idx == archive_idx) {
                        cached.stream.clear();
                        return cached.stream;
                    }
                }
                std::ifstream opened(archives[archive_idx].first, std::ios::binary);
                if (!opened.is_open()) {
                    throw BigArchiveError("Cannot open file for extraction.");
                }
                if (stream_cache.size() >= MAX_CACHED_OVERLAY_STREAMS) {
                    stream_cache.front().stream.close();
                    stream_cache.erase(stream_cache.begin());
                }
                stream_cache.push_back(CachedStream{ archive_idx, std::move(opened) });
                return stream_cache.back().stream;
                };

            std::vector<char> buffer(detail::EXTRACT_CHUNK_SIZE);
            uint64_t total_bytes_transferred = 0;

            if (!safe_mode) {
                for (const auto& item : planned) {
                    std::ifstream& file = get_stream(item.archive_index);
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

            if (planned.empty()) {
                return;
            }

            const std::filesystem::path committed_output_dir = std::filesystem::weakly_canonical(output_dir);
            detail::StagingScope staging(committed_output_dir, std::move(created_output_ancestors));

            std::vector<std::filesystem::path> unique_rel_paths;
            unique_rel_paths.reserve(planned.size());
            std::unordered_set<std::string> seen_rel_keys;
            seen_rel_keys.reserve(planned.size());

            for (const auto& item : planned) {
                std::ifstream& file = get_stream(item.archive_index);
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

            for (auto& cached : stream_cache) {
                cached.stream.close();
            }
            stream_cache.clear();

            staging.commit_staged_entries(committed_output_dir, unique_rel_paths);
        }
    } // namespace

    void BigOverlay::extract_all(
        const std::filesystem::path& output_dir,
        ProgressCallback progress_callback,
        std::string_view filter_pattern,
        bool create_directories,
        bool safe_mode
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed overlay.");
        }
        const auto filter = OverlayEntryFilter::from_glob(filter_pattern);
        std::vector<std::pair<const BigEntry*, std::size_t>> matched;
        matched.reserve(index_map_.size());
        for (const auto& [_, rec] : index_map_) {
            const auto& win = rec.winner();
            if (filter.matches(win.entry.name)) {
                matched.emplace_back(&win.entry, win.archive_index);
            }
        }
        extract_overlay_impl(
            archives_,
            std::move(matched),
            output_dir,
            std::move(progress_callback),
            create_directories,
            safe_mode
        );
    }

    void BigOverlay::extract_entries(
        const std::filesystem::path& output_dir,
        std::span<const std::string> exact_entries,
        ProgressCallback progress_callback,
        bool create_directories,
        bool safe_mode
    ) const {
        if (is_closed_) {
            throw BigArchiveError("Cannot extract from a closed overlay.");
        }
        const auto filter = OverlayEntryFilter::from_exact(exact_entries);
        std::vector<std::pair<const BigEntry*, std::size_t>> matched;
        if (!exact_entries.empty()) {
            matched.reserve(exact_entries.size());
            for (const auto& [_, rec] : index_map_) {
                const auto& win = rec.winner();
                if (filter.matches(win.entry.name)) {
                    matched.emplace_back(&win.entry, win.archive_index);
                }
            }
        }
        extract_overlay_impl(
            archives_,
            std::move(matched),
            output_dir,
            std::move(progress_callback),
            create_directories,
            safe_mode
        );
    }

    std::vector<uint8_t> BigOverlay::read_entry(
        std::string_view entry_name,
        std::optional<std::size_t> max_bytes,
        std::size_t offset
    ) const {
        const auto& rec = find_record(entry_name, "Cannot read from a closed overlay.");
        const auto& win = rec.winner();
        return archives_[win.archive_index].second.read_entry(win.entry, max_bytes, offset);
    }

    void BigOverlay::read_entry_into(
        std::string_view entry_name,
        const BufferAllocator& allocator,
        std::optional<std::size_t> max_bytes,
        std::size_t offset
    ) const {
        const auto& rec = find_record(entry_name, "Cannot read from a closed overlay.");
        const auto& win = rec.winner();
        archives_[win.archive_index].second.read_entry_into(win.entry, allocator, max_bytes, offset);
    }

    uint64_t BigOverlay::extract_entry_to_file(
        std::string_view entry_name,
        const std::filesystem::path& destination_file,
        ProgressCallback progress_callback,
        bool atomic
    ) const {
        const auto& rec = find_record(entry_name, "Cannot extract from a closed overlay.");
        for (const auto& [mounted_path, _] : archives_) {
            std::error_code eq_ec;
            if (std::filesystem::equivalent(destination_file, mounted_path, eq_ec) && !eq_ec) {
                throw std::invalid_argument(
                    "Target output path cannot overwrite an open source archive: " +
                    to_utf8(destination_file)
                );
            }
        }
        const auto& win = rec.winner();
        return archives_[win.archive_index].second.extract_entry_to_file(
            win.entry,
            destination_file,
            std::move(progress_callback),
            atomic
        );
    }

    void BigOverlay::stream_entry(std::string_view entry_name, ChunkCallback chunk_cb) const {
        const auto& rec = find_record(entry_name, "Cannot read from a closed overlay.");
        const auto& win = rec.winner();
        archives_[win.archive_index].second.stream_entry(win.entry, std::move(chunk_cb));
    }

} // namespace lotm::big
