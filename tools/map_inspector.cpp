/**
 * @file tools/map_inspector.cpp
 * @brief Phase 0 empirical corpus inspector for EA SAGE .map files (loose files, directories, or .big archives).
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <big/big_archive.hpp>
#include <core/path_utils.hpp>
#include <core/string_utils.hpp>
#include <map/chunk.hpp>
#include <map/exceptions.hpp>

#include <algorithm>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <span>
#include <string>
#include <string_view>
#include <system_error>
#include <utility>
#include <variant>
#include <vector>

namespace fs = std::filesystem;

namespace {

    struct ChunkStats {
        std::size_t count{ 0 };
        std::uint32_t min_size{ UINT32_MAX };
        std::uint32_t max_size{ 0 };
        bool has_children{ false };
    };

    void print_usage() {
        std::cerr
            << "Usage: lotm_map_inspector <map-file|directory|big-archive> "
            << "[--tree] [--toc] [--world-info] [--objects] [--all-objects] "
            << "[--hex <name1,name2|*> ...] [--hex-limit <bytes>] [--hex-max-matches <count>] "
            << "[--filter <glob>] [--dump-uncompressed <out.map>]\n";
    }

    [[nodiscard]] bool parse_size_arg(std::string_view arg, std::size_t& out) noexcept {
        if (arg.empty()) {
            return false;
        }
        std::size_t value = 0;
        const auto [ptr, ec] = std::from_chars(arg.data(), arg.data() + arg.size(), value);
        if (ec != std::errc{} || ptr != arg.data() + arg.size()) {
            return false;
        }
        out = value;
        return true;
    }

    void append_csv_names(std::string_view csv, std::vector<std::string>& out) {
        std::size_t pos = 0;
        while (pos <= csv.size()) {
            const std::size_t comma = csv.find(',', pos);
            const std::string_view token = (comma == std::string_view::npos)
                ? csv.substr(pos)
                : csv.substr(pos, comma - pos);
            if (!token.empty()) {
                out.emplace_back(token);
            }
            if (comma == std::string_view::npos) {
                break;
            }
            pos = comma + 1;
        }
    }

    [[nodiscard]] std::string format_dict_value(const lotm::map::MapDictEntry& entry) {
        return std::visit([](const auto& v) -> std::string {
            using T = std::decay_t<decltype(v)>;
            if constexpr (std::is_same_v<T, bool>) {
                return v ? "true" : "false";
            }
            else if constexpr (std::is_same_v<T, std::int32_t>) {
                return std::to_string(v);
            }
            else if constexpr (std::is_same_v<T, float>) {
                return std::to_string(v);
            }
            else {
                return "\"" + v + "\"";
            }
            }, entry.value);
    }

    void print_hex_slice(std::span<const std::uint8_t> slice, std::size_t base_offset) {
        const auto saved_flags = std::cout.flags();
        const char saved_fill = std::cout.fill();

        for (std::size_t row = 0; row < slice.size(); row += 16u) {
            std::cout << "  " << std::hex << std::setfill('0') << std::setw(8)
                << (base_offset + row) << ": ";

            for (std::size_t col = 0; col < 16u; ++col) {
                if (row + col < slice.size()) {
                    std::cout << std::setw(2) << static_cast<unsigned int>(slice[row + col]) << ' ';
                }
                else {
                    std::cout << "   ";
                }
                if (col == 7u) {
                    std::cout << ' ';
                }
            }

            std::cout << " |";
            for (std::size_t col = 0; col < 16u && row + col < slice.size(); ++col) {
                const std::uint8_t byte = slice[row + col];
                std::cout << ((byte >= 0x20u && byte <= 0x7Eu) ? static_cast<char>(byte) : '.');
            }
            std::cout << "|\n";
        }

        std::cout.flags(saved_flags);
        std::cout.fill(saved_fill);
    }

    void collect_chunk_stats(
        const std::vector<lotm::map::MapChunk>& chunks,
        std::map<std::pair<std::string, std::uint16_t>, ChunkStats>& corpus_stats
    ) {
        struct Frame {
            const std::vector<lotm::map::MapChunk>* list{ nullptr };
        };
        std::vector<Frame> stack;
        stack.push_back(Frame{ &chunks });

        while (!stack.empty()) {
            const Frame frame = stack.back();
            stack.pop_back();
            for (const auto& chunk : *frame.list) {
                auto& st = corpus_stats[{ chunk.name, chunk.version }];
                ++st.count;
                st.min_size = (std::min)(st.min_size, chunk.data_size);
                st.max_size = (std::max)(st.max_size, chunk.data_size);
                if (!chunk.children.empty()) {
                    st.has_children = true;
                    stack.push_back(Frame{ &chunk.children });
                }
            }
        }
    }

    void print_chunk_tree(const std::vector<lotm::map::MapChunk>& chunks) {
        struct PrintFrame {
            const lotm::map::MapChunk* chunk{ nullptr };
            std::size_t depth{ 0 };
        };
        std::vector<PrintFrame> stack;
        for (std::size_t i = chunks.size(); i > 0; --i) {
            stack.push_back(PrintFrame{ &chunks[i - 1], 0 });
        }

        while (!stack.empty()) {
            const PrintFrame frame = stack.back();
            stack.pop_back();

            const auto& c = *frame.chunk;
            for (std::size_t d = 0; d < frame.depth; ++d) {
                std::cout << "  ";
            }
            std::cout << "- " << c.name << " v" << c.version
                << " (" << c.data_size << " B, offset 0x" << std::hex << c.offset << std::dec << ")";
            if (!c.children.empty()) {
                std::cout << " [" << c.children.size() << " children]";
            }
            std::cout << '\n';

            // Avoid flooding stdout on maps with thousands of Object chunks unless top-level or small
            if (!c.children.empty()) {
                const bool summarize_objects = (c.name == "ObjectsList" && c.children.size() > 20);
                if (summarize_objects) {
                    for (std::size_t d = 0; d <= frame.depth; ++d) {
                        std::cout << "  ";
                    }
                    std::cout << "... (" << c.children.size() << " Object chunks; use --objects to inspect)\n";
                }
                else {
                    for (std::size_t i = c.children.size(); i > 0; --i) {
                        stack.push_back(PrintFrame{ &c.children[i - 1], frame.depth + 1 });
                    }
                }
            }
        }
    }

    struct InspectOptions {
        bool show_tree{ false };
        bool show_toc{ false };
        bool show_world_info{ false };
        bool show_objects{ false };
        bool show_all_objects{ false };
        std::vector<std::string> hex_chunks{};
        std::size_t hex_limit{ 512u };
        std::size_t hex_max_matches{ 2u };
        fs::path dump_path{};
    };

    [[nodiscard]] bool matches_hex_filter(
        std::string_view chunk_name,
        const std::vector<std::string>& hex_chunks
    ) noexcept {
        for (const auto& pattern : hex_chunks) {
            if (pattern == "*" || pattern == chunk_name) {
                return true;
            }
        }
        return false;
    }

    void dump_matching_chunks_hex(
        const std::vector<lotm::map::MapChunk>& chunks,
        const InspectOptions& opts
    ) {
        if (opts.hex_chunks.empty()) {
            return;
        }

        std::map<std::pair<std::string, std::uint16_t>, std::size_t> shown_counts;
        std::vector<const lotm::map::MapChunk*> stack;
        for (std::size_t i = chunks.size(); i > 0; --i) {
            stack.push_back(&chunks[i - 1]);
        }

        while (!stack.empty()) {
            const auto* c = stack.back();
            stack.pop_back();

            if (matches_hex_filter(c->name, opts.hex_chunks)) {
                auto& shown = shown_counts[{ c->name, c->version }];
                if (opts.hex_max_matches == 0u || shown < opts.hex_max_matches) {
                    ++shown;
                    std::cout << "\n[HEX #" << shown << "] " << c->name << " v" << c->version
                        << " (" << c->data.size() << " B, offset 0x"
                        << std::hex << c->offset << std::dec << ")\n";

                    const std::span<const std::uint8_t> data(c->data);
                    const bool dump_full = (opts.hex_limit == 0u) ||
                        (opts.hex_limit >= (data.size() + 1u) / 2u);

                    if (dump_full) {
                        print_hex_slice(data, 0u);
                    }
                    else {
                        print_hex_slice(data.subspan(0u, opts.hex_limit), 0u);
                        const std::size_t tail_offset = data.size() - opts.hex_limit;
                        std::cout << "  ... (" << (tail_offset - opts.hex_limit) << " B omitted) ...\n";
                        print_hex_slice(data.subspan(tail_offset, opts.hex_limit), tail_offset);
                    }
                }
            }

            for (std::size_t i = c->children.size(); i > 0; --i) {
                stack.push_back(&c->children[i - 1]);
            }
        }
    }

    void inspect_loaded_map(
        std::string_view label,
        const lotm::map::MapFile& map_file,
        const InspectOptions& opts,
        std::map<std::pair<std::string, std::uint16_t>, ChunkStats>& corpus_stats
    ) {
        collect_chunk_stats(map_file.chunks(), corpus_stats);

        std::cout << "\n=== " << label << " ===\n";
        std::cout << "Format: " << (map_file.was_compressed() ? "EAR\\0 RefPack -> CkMp" : "CkMp (uncompressed)")
            << " | Raw: " << map_file.compressed_size() << " B"
            << " | Uncompressed: " << map_file.uncompressed_size() << " B"
            << " | TOC: " << map_file.toc().size()
            << " | Top Chunks: " << map_file.chunks().size() << '\n';

        if (const auto* hm_chunk = map_file.find_chunk("HeightMapData")) {
            if (const auto hm = lotm::map::decode_heightmap_preview(*hm_chunk)) {
                const double bpc = (hm->elevation_count > 0)
                    ? static_cast<double>(hm->remaining_bytes) / static_cast<double>(hm->elevation_count)
                    : 0.0;
                std::cout << "HeightMapData v" << hm_chunk->version
                    << ": " << hm->width << "x" << hm->height
                    << " (border=" << hm->border_size
                    << ", elevations=" << hm->elevation_count
                    << ", tail=" << hm->remaining_bytes << " B, ~"
                    << std::fixed << std::setprecision(2) << bpc << " B/cell)\n";
            }
        }

        if (opts.show_toc) {
            std::cout << "TOC Symbols:\n";
            for (const auto& entry : map_file.toc()) {
                std::cout << "  [" << entry.id << "] " << entry.name << '\n';
            }
        }

        if (opts.show_tree) {
            std::cout << "Chunk Tree:\n";
            print_chunk_tree(map_file.chunks());
        }

        if (opts.show_world_info) {
            if (const auto* wi = map_file.find_chunk("WorldInfo")) {
                std::size_t consumed = 0;
                const auto dict = lotm::map::decode_dict(wi->data, map_file.toc_map(), 0, &consumed);
                if (dict.has_value()) {
                    std::cout << "WorldInfo v" << wi->version << " (" << dict->size()
                        << " entries, " << consumed << "/" << wi->data_size << " B):\n";
                    for (const auto& item : *dict) {
                        std::cout << "  " << item.key_name << " = " << format_dict_value(item) << '\n';
                    }
                }
                else {
                    std::cout << "WorldInfo v" << wi->version << ": failed Dict decode (" << wi->data_size << " B)\n";
                }
            }
        }

        if (opts.show_objects) {
            if (const auto* objs = map_file.find_chunk("ObjectsList")) {
                std::map<std::string, std::size_t> counts;
                std::size_t decoded = 0;
                for (const auto& child : objs->children) {
                    if (child.name != "Object") {
                        continue;
                    }
                    if (const auto preview = lotm::map::decode_object_preview(child, map_file.toc_map())) {
                        ++counts[preview->type_name];
                        ++decoded;
                    }
                }
                std::cout << "ObjectsList v" << objs->version << ": "
                    << decoded << "/" << objs->children.size() << " decoded, "
                    << counts.size() << " unique template(s)\n";

                std::vector<std::pair<std::string, std::size_t>> ranked(counts.begin(), counts.end());
                std::ranges::sort(ranked, [](const auto& a, const auto& b) {
                    if (a.second != b.second) {
                        return a.second > b.second;
                    }
                    return a.first < b.first;
                    });

                const std::size_t limit = opts.show_all_objects ? ranked.size() : (std::min<std::size_t>)(ranked.size(), 20);
                for (std::size_t i = 0; i < limit; ++i) {
                    std::cout << "  " << std::setw(5) << ranked[i].second << "  " << ranked[i].first << '\n';
                }
                if (ranked.size() > limit) {
                    std::cout << "  ... (" << (ranked.size() - limit) << " more; pass --all-objects)\n";
                }
            }
        }

        if (!opts.hex_chunks.empty()) {
            dump_matching_chunks_hex(map_file.chunks(), opts);
        }

        if (!opts.dump_path.empty()) {
            std::ofstream out(opts.dump_path, std::ios::binary);
            if (!out.is_open()) {
                throw lotm::map::MapIoError("Cannot open dump file: " + lotm::core::to_utf8(opts.dump_path));
            }
            const auto bytes = map_file.raw_ckmp_bytes();
            out.write(reinterpret_cast<const char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
            if (!out) {
                throw lotm::map::MapIoError("Failed writing dump file: " + lotm::core::to_utf8(opts.dump_path));
            }
            std::cout << "Dumped uncompressed CkMp (" << bytes.size() << " B) to: "
                << lotm::core::to_utf8(opts.dump_path) << '\n';
        }
    }

} // namespace

int main(int argc, char* argv[]) {
    if (argc < 2) {
        print_usage();
        return EXIT_FAILURE;
    }

    const fs::path target = lotm::core::utf8_to_path(argv[1]);
    InspectOptions opts;
    std::string filter_pattern = "*.map";

    for (int i = 2; i < argc; ++i) {
        const std::string_view arg{ argv[i] };
        if (arg == "--tree") {
            opts.show_tree = true;
        }
        else if (arg == "--toc") {
            opts.show_toc = true;
        }
        else if (arg == "--world-info") {
            opts.show_world_info = true;
        }
        else if (arg == "--objects") {
            opts.show_objects = true;
        }
        else if (arg == "--all-objects") {
            opts.show_objects = true;
            opts.show_all_objects = true;
        }
        else if (arg == "--hex") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --hex requires a comma-separated chunk name list or '*'.\n";
                return EXIT_FAILURE;
            }
            append_csv_names(argv[++i], opts.hex_chunks);
        }
        else if (arg == "--hex-limit") {
            if (i + 1 >= argc || !parse_size_arg(argv[++i], opts.hex_limit)) {
                std::cerr << "Error: --hex-limit requires a non-negative integer.\n";
                return EXIT_FAILURE;
            }
        }
        else if (arg == "--hex-max-matches") {
            if (i + 1 >= argc || !parse_size_arg(argv[++i], opts.hex_max_matches)) {
                std::cerr << "Error: --hex-max-matches requires a non-negative integer.\n";
                return EXIT_FAILURE;
            }
        }
        else if (arg == "--filter") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --filter requires a glob pattern.\n";
                return EXIT_FAILURE;
            }
            filter_pattern = argv[++i];
        }
        else if (arg == "--dump-uncompressed") {
            if (i + 1 >= argc) {
                std::cerr << "Error: --dump-uncompressed requires an output path.\n";
                return EXIT_FAILURE;
            }
            opts.dump_path = lotm::core::utf8_to_path(argv[++i]);
        }
        else {
            std::cerr << "Error: Unknown argument: " << arg << '\n';
            print_usage();
            return EXIT_FAILURE;
        }
    }

    if (!fs::exists(target)) {
        std::cerr << "Error: Target path does not exist: " << lotm::core::to_utf8(target) << '\n';
        return EXIT_FAILURE;
    }

    std::size_t scanned = 0;
    std::size_t compressed_count = 0;
    std::size_t failed = 0;
    std::map<std::pair<std::string, std::uint16_t>, ChunkStats> corpus_stats;

    const std::string ext = lotm::core::to_utf8(target.extension());
    try {
        if (fs::is_regular_file(target) && lotm::core::iequals_ascii(ext, ".big")) {
            const lotm::big::BigArchive archive(target);
            const auto entries = archive.get_entries(filter_pattern);
            if (!opts.dump_path.empty() && entries.size() != 1) {
                std::cerr << "Warning: --dump-uncompressed ignored for multi-map archive ("
                    << entries.size() << " matching entries).\n";
                opts.dump_path.clear();
            }
            for (const auto& entry : entries) {
                ++scanned;
                try {
                    const auto payload = archive.read_entry(entry);
                    const auto map_file = lotm::map::MapFile::from_bytes(payload);
                    if (map_file.was_compressed()) {
                        ++compressed_count;
                    }
                    inspect_loaded_map(entry.name, map_file, opts, corpus_stats);
                }
                catch (const std::exception& ex) {
                    ++failed;
                    std::cerr << "[ERROR] " << entry.name << ": " << ex.what() << '\n';
                }
            }
        }
        else if (fs::is_regular_file(target)) {
            ++scanned;
            const auto map_file = lotm::map::MapFile::from_file(target);
            if (map_file.was_compressed()) {
                ++compressed_count;
            }
            inspect_loaded_map(lotm::core::to_utf8(target), map_file, opts, corpus_stats);
        }
        else {
            std::vector<fs::path> map_files;
            std::error_code ec;
            for (const auto& entry : fs::recursive_directory_iterator(
                target, fs::directory_options::skip_permission_denied, ec
            )) {
                if (entry.is_regular_file(ec) &&
                    lotm::core::ends_with_ci(lotm::core::to_utf8(entry.path()), ".map")) {
                    map_files.push_back(entry.path());
                }
            }
            std::ranges::sort(map_files);

            if (!opts.dump_path.empty() && map_files.size() != 1) {
                std::cerr << "Warning: --dump-uncompressed ignored for directory scan ("
                    << map_files.size() << " maps).\n";
                opts.dump_path.clear();
            }

            for (const auto& path : map_files) {
                ++scanned;
                const std::string label = lotm::core::to_utf8(path);
                try {
                    const auto map_file = lotm::map::MapFile::from_file(path);
                    if (map_file.was_compressed()) {
                        ++compressed_count;
                    }
                    inspect_loaded_map(label, map_file, opts, corpus_stats);
                }
                catch (const std::exception& ex) {
                    ++failed;
                    std::cerr << "[ERROR] " << label << ": " << ex.what() << '\n';
                }
            }
        }
    }
    catch (const std::exception& ex) {
        std::cerr << "[FATAL] " << ex.what() << '\n';
        return EXIT_FAILURE;
    }

    std::cout << "\n================ MAP CORPUS SUMMARY ================\n"
        << "Maps Scanned:     " << scanned << '\n'
        << "Compressed (EAR): " << compressed_count << '\n'
        << "Uncompressed:     " << (scanned - failed - compressed_count) << '\n'
        << "Failed:           " << failed << '\n';

    if (!corpus_stats.empty()) {
        std::cout << "\nObserved (Chunk, Version) Inventory:\n";
        for (const auto& [key, st] : corpus_stats) {
            std::cout << "  " << std::left << std::setw(32) << key.first
                << " v" << std::setw(4) << key.second
                << " count=" << std::setw(7) << st.count
                << " size=[" << st.min_size << ".." << st.max_size << "] B"
                << (st.has_children ? " [container]" : "") << '\n';
        }
    }
    std::cout << "====================================================\n";

    return (failed == 0) ? EXIT_SUCCESS : EXIT_FAILURE;
}
