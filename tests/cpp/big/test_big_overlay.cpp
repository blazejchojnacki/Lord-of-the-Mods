/**
 * @file tests/cpp/big/test_big_overlay.cpp
 * @brief Unit tests for the BigOverlay SAGE load-order emulation engine.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "test_utils.hpp"

#include <big/big_overlay.hpp>
#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <core/endian.hpp>

#include <cstdint>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using namespace lotm::big;

class ScopedOverlayEnv {
public:
    std::filesystem::path root_dir;

    ScopedOverlayEnv() {
        root_dir = std::filesystem::temp_directory_path() / "lotm_overlay_test";
        std::filesystem::create_directories(root_dir);
    }

    ~ScopedOverlayEnv() {
        std::filesystem::remove_all(root_dir);
    }

    std::filesystem::path create_archive(
        const std::string& filename,
        const std::vector<std::pair<std::string, std::string>>& entries
    ) const {
        std::vector<std::pair<std::string, std::vector<uint8_t>>> mem_files;
        mem_files.reserve(entries.size());
        for (const auto& [name, content] : entries) {
            mem_files.emplace_back(
                name,
                std::vector<uint8_t>(content.begin(), content.end())
            );
        }
        auto raw_bytes = BigPacker::pack_to_memory(mem_files);
        std::filesystem::path dest = root_dir / filename;
        std::ofstream out(dest, std::ios::binary);
        out.write(reinterpret_cast<const char*>(raw_bytes.data()), static_cast<std::streamsize>(raw_bytes.size()));
        return dest;
    }

    std::filesystem::path create_raw_archive(
        const std::string& filename,
        const std::vector<std::pair<std::string, std::string>>& entries
    ) const {
        std::filesystem::path dest = root_dir / filename;
        std::ofstream out(dest, std::ios::binary);
        out.write("BIG4", 4);

        uint32_t dummy_total = 0;
        out.write(reinterpret_cast<const char*>(&dummy_total), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(entries.size()));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = 16;
        for (const auto& entry : entries) {
            header_size += 8 + static_cast<uint32_t>(entry.first.size()) + 1;
        }

        uint32_t be_header_size = lotm::core::to_big_endian(header_size);
        out.write(reinterpret_cast<const char*>(&be_header_size), 4);

        uint32_t current_offset = header_size;
        for (const auto& entry : entries) {
            uint32_t be_offset = lotm::core::to_big_endian(current_offset);
            uint32_t be_size = lotm::core::to_big_endian(static_cast<uint32_t>(entry.second.size()));
            out.write(reinterpret_cast<const char*>(&be_offset), 4);
            out.write(reinterpret_cast<const char*>(&be_size), 4);
            out.write(entry.first.c_str(), static_cast<std::streamsize>(entry.first.size() + 1));
            current_offset += static_cast<uint32_t>(entry.second.size());
        }

        for (const auto& entry : entries) {
            out.write(entry.second.c_str(), static_cast<std::streamsize>(entry.second.size()));
        }

        out.seekp(4, std::ios::beg);
        uint32_t le_total_size = lotm::core::to_little_endian(current_offset);
        out.write(reinterpret_cast<const char*>(&le_total_size), 4);
        return dest;
    }
};

TEST_CASE("BigOverlay Load-Order Resolution and Override Semantics", "[big_overlay][resolve]") {
    ScopedOverlayEnv env;

    // Create three archives that sort alphabetically as:
    // 1. 01_base.big
    // 2. 02_patch.big
    // 3. 03_mod.BIG
    auto arc1 = env.create_archive("01_base.big", {
        { "data/ini/weapon.ini", "Damage=10" },
        { "data/ini/armor.ini", "Armor=Base" },
        { "readme.txt", "BaseReadme" }
        });

    auto arc2 = env.create_archive("02_patch.big", {
        { "DATA\\INI\\WEAPON.INI", "Damage=20" },
        { "data/ini/armor.ini", "Armor=Patch" }
        });

    auto arc3 = env.create_archive("03_mod.BIG", {
        { "data/ini/weapon.ini", "Damage=30" },
        { "art/hero.dds", "DDS_MOD" }
        });

    // Add non-archive noise (a directory and a .txt file) to verify directory filtering
    std::filesystem::create_directories(env.root_dir / "subfolder");
    std::ofstream(env.root_dir / "notes.txt") << "ignore me";

    SECTION("Positive scenario: from_directory mounts .big files alphabetically and resolves overrides") {
        auto overlay = BigOverlay::from_directory(env.root_dir);

        const auto mounted = overlay.get_mounted_archives();
        REQUIRE(mounted.size() == 3);
        REQUIRE(mounted[0] == arc1);
        REQUIRE(mounted[1] == arc2);
        REQUIRE(mounted[2] == arc3);

        // Verify all 4 unique files are present and sorted alphabetically
        const auto all_entries = overlay.get_entries();
        REQUIRE(all_entries.size() == 4);
        REQUIRE(all_entries[0].entry.name == "art\\hero.dds");
        REQUIRE(all_entries[1].entry.name == "data\\ini\\armor.ini");
        REQUIRE(all_entries[2].entry.name == "data\\ini\\weapon.ini");
        REQUIRE(all_entries[3].entry.name == "readme.txt");

        // Verify glob filtering on overlay entries
        const auto ini_entries = overlay.get_entries("*.ini");
        REQUIRE(ini_entries.size() == 2);

        // Verify resolve() and override counts
        auto weapon_res = overlay.resolve("DATA/ini/weapon.ini");
        REQUIRE(weapon_res.source_archive == arc3);
        REQUIRE(weapon_res.override_count == 2);

        auto armor_res = overlay.resolve("data\\ini\\armor.ini");
        REQUIRE(armor_res.source_archive == arc2);
        REQUIRE(armor_res.override_count == 1);

        auto readme_res = overlay.resolve("readme.txt");
        REQUIRE(readme_res.source_archive == arc1);
        REQUIRE(readme_res.override_count == 0);

        // Verify read_entry() returns the winning payload
        auto weapon_bytes = overlay.read_entry("data/ini/weapon.ini");
        REQUIRE(std::string(weapon_bytes.begin(), weapon_bytes.end()) == "Damage=30");
    }

    SECTION("Positive scenario: from_archives respects explicit custom mount order") {
        // Mount in reverse order: arc3 first, then arc1 overrides it
        auto overlay = BigOverlay::from_archives({ arc3, arc1 });

        REQUIRE_FALSE(overlay.is_closed());
        REQUIRE(overlay.get_mounted_archives().size() == 2);

        auto weapon_bytes = overlay.read_entry("data/ini/weapon.ini");
        REQUIRE(std::string(weapon_bytes.begin(), weapon_bytes.end()) == "Damage=10");
        REQUIRE(overlay.resolve("data/ini/weapon.ini").source_archive == arc1);

        overlay.close();
        REQUIRE(overlay.is_closed());
        REQUIRE_THROWS_AS(overlay.resolve("data/ini/weapon.ini"), BigArchiveError);
    }

    SECTION("Positive scenario: get_entries deduplicates intra-archive case-insensitive duplicates") {
        auto dup_arc = env.create_raw_archive("dup.big", {
            { "data\\weapon.ini", "Damage=10" },
            { "DATA\\WEAPON.INI", "Damage=20" }
            });

        auto overlay = BigOverlay::from_archives({ dup_arc });
        const auto entries = overlay.get_entries();
        REQUIRE(entries.size() == 1);
        REQUIRE(entries[0].override_count == 1);
    }

    SECTION("Negative scenarios: Missing directory or unresolvable entry throws appropriate exception") {
        REQUIRE_THROWS_AS(BigOverlay::from_directory(env.root_dir / "non_existent"), std::invalid_argument);

        auto overlay = BigOverlay::from_archives({ arc1 });
        REQUIRE_THROWS_AS(overlay.resolve("missing/file.ini"), BigEntryNotFoundError);
        REQUIRE_THROWS_AS(overlay.resolve_all("missing/file.ini"), BigEntryNotFoundError);
        REQUIRE_THROWS_AS(overlay.read_entry("missing/file.ini"), BigEntryNotFoundError);
    }

    SECTION("Negative scenario: Mounting to a closed overlay throws BigArchiveError") {
        auto overlay = BigOverlay::from_archives({ arc1 });
        overlay.close();
        REQUIRE_THROWS_AS(overlay.mount(arc2), BigArchiveError);
    }
}

TEST_CASE("BigOverlay Chunk Streaming", "[big_overlay][stream]") {
    ScopedOverlayEnv env;

    const std::string base_payload(1500000, 'A');
    const std::string winning_payload(1500000, 'B');

    auto arc1 = env.create_archive("01_base.big", {
        { "data/large.bin", base_payload },
        { "data/empty.bin", "" }
        });

    auto arc2 = env.create_archive("02_override.big", {
        { "data/large.bin", winning_payload }
        });

    auto overlay = BigOverlay::from_archives({ arc1, arc2 });

    SECTION("Positive scenario: Streams winning overridden payload across multiple chunks and handles empty entries") {
        std::string collected;
        std::size_t chunk_count = 0;

        overlay.stream_entry("DATA\\LARGE.BIN", [&](std::span<const uint8_t> chunk) -> bool {
            collected.append(reinterpret_cast<const char*>(chunk.data()), chunk.size());
            ++chunk_count;
            return true;
            });

        REQUIRE(chunk_count >= 2);
        REQUIRE(collected == winning_payload);

        std::size_t empty_calls = 0;
        overlay.stream_entry("data/empty.bin", [&](std::span<const uint8_t> chunk) -> bool {
            REQUIRE(chunk.empty());
            ++empty_calls;
            return true;
            });
        REQUIRE(empty_calls == 1);
    }

    SECTION("Positive scenario: Returning false from chunk callback stops streaming early") {
        std::size_t chunk_count = 0;
        overlay.stream_entry("data/large.bin", [&](std::span<const uint8_t>) -> bool {
            ++chunk_count;
            return false;
            });

        REQUIRE(chunk_count == 1);
    }

    SECTION("Negative scenarios: Missing entry or closed overlay throws appropriate exception") {
        REQUIRE_THROWS_AS(
            overlay.stream_entry("data/missing.bin", [](std::span<const uint8_t>) { return true; }),
            BigEntryNotFoundError
        );

        overlay.close();
        REQUIRE_THROWS_AS(
            overlay.stream_entry("data/large.bin", [](std::span<const uint8_t>) { return true; }),
            BigArchiveError
        );
    }
}

TEST_CASE("BigOverlay Override History, Overwrites, Extraction, and Bounded Reads", "[big_overlay][extract][overwrites][bounded]") {
    ScopedOverlayEnv env;

    auto arc1 = env.create_archive("01_base.big", {
        { "data/ini/weapon.ini", "Damage=10_BASE" },
        { "data/ini/armor.ini", "Armor=Base" },
        { "readme.txt", "BaseReadme" }
        });
    auto arc2 = env.create_archive("02_patch.big", {
        { "DATA\\INI\\WEAPON.INI", "Damage=20_PATCH" },
        { "art/hero.dds", "DDS_PATCH" }
        });
    auto arc3 = env.create_archive("03_mod.big", {
        { "data/ini/weapon.ini", "Damage=30_MOD" }
        });

    auto overlay = BigOverlay::from_archives({ arc1, arc2, arc3 });

    auto read_file_str = [](const std::filesystem::path& p) -> std::string {
        std::ifstream in(p, std::ios::binary);
        return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        };

    SECTION("Positive scenario: resolve_all returns full load-order chain from base to winner") {
        const auto chain = overlay.resolve_all("DATA/ini/weapon.ini");
        REQUIRE(chain.size() == 3);
        REQUIRE(chain[0].source_archive == arc1);
        REQUIRE(chain[0].override_count == 0);
        REQUIRE(chain[1].source_archive == arc2);
        REQUIRE(chain[1].override_count == 1);
        REQUIRE(chain[2].source_archive == arc3);
        REQUIRE(chain[2].override_count == 2);
        REQUIRE(chain.back() == overlay.resolve("data/ini/weapon.ini"));

        const auto single_chain = overlay.resolve_all("readme.txt");
        REQUIRE(single_chain.size() == 1);
        REQUIRE(single_chain[0].source_archive == arc1);
        REQUIRE(single_chain[0].override_count == 0);
    }

    SECTION("Positive scenario: Bounded read_entry and read_entry_into on BigOverlay") {
        const auto prefix = overlay.read_entry("data/ini/weapon.ini", 9);
        REQUIRE(std::string(prefix.begin(), prefix.end()) == "Damage=30");

        const auto full = overlay.read_entry("data/ini/weapon.ini", 999);
        REQUIRE(std::string(full.begin(), full.end()) == "Damage=30_MOD");

        const auto zero = overlay.read_entry("data/ini/weapon.ini", 0);
        REQUIRE(zero.empty());

        std::vector<uint8_t> into_buf;
        overlay.read_entry_into(
            "art/hero.dds",
            [&into_buf](std::size_t sz) {
                into_buf.resize(sz);
                return into_buf.data();
            },
            3
        );
        REQUIRE(std::string(into_buf.begin(), into_buf.end()) == "DDS");
    }

    SECTION("Positive and negative scenarios: get_entries_exact and find_overwrites") {
        std::vector<std::string> empty_list;
        REQUIRE(overlay.get_entries_exact(empty_list).empty());
        REQUIRE(overlay.find_overwrites_exact(env.root_dir / "nonexistent_out", empty_list).empty());

        const auto out_dir = env.root_dir / "ow_dest";
        REQUIRE(overlay.find_overwrites(out_dir).empty());

        std::filesystem::create_directories(out_dir / "data" / "ini");
        std::filesystem::create_directories(out_dir / "art" / "hero.dds");
        std::ofstream(out_dir / "data" / "ini" / "weapon.ini", std::ios::binary) << "OldWeapon";

        const auto all_ow = overlay.find_overwrites(out_dir);
        REQUIRE(all_ow.size() == 2);

        const auto glob_ow = overlay.find_overwrites(out_dir, "*.ini");
        REQUIRE(glob_ow.size() == 1);
        REQUIRE(glob_ow[0].entry.name == "data\\ini\\weapon.ini");

        std::vector<std::string> wanted = { "DATA/INI/WEAPON.INI", "missing.txt" };
        const auto exact_entries = overlay.get_entries_exact(wanted);
        REQUIRE(exact_entries.size() == 1);
        const auto exact_ow = overlay.find_overwrites_exact(out_dir, wanted);
        REQUIRE(exact_ow.size() == 1);

        const auto file_as_dir = env.root_dir / "not_a_dir.txt";
        std::ofstream(file_as_dir) << "x";
        REQUIRE_THROWS_AS(overlay.find_overwrites(file_as_dir), std::invalid_argument);
    }

    SECTION("Positive and negative scenarios: extract_all and extract_entries across normal and safe_mode") {
        const auto out_normal = env.root_dir / "out_normal";
        std::vector<std::string> reported;
        overlay.extract_all(out_normal, [&](const ProgressReport& r) -> bool {
            reported.push_back(r.entry_name);
            return true;
            });
        REQUIRE(reported.size() == 4);
        REQUIRE(read_file_str(out_normal / "data" / "ini" / "weapon.ini") == "Damage=30_MOD");
        REQUIRE(read_file_str(out_normal / "data" / "ini" / "armor.ini") == "Armor=Base");
        REQUIRE(read_file_str(out_normal / "art" / "hero.dds") == "DDS_PATCH");
        REQUIRE(read_file_str(out_normal / "readme.txt") == "BaseReadme");

        // Exact extraction under safe_mode=true
        const auto out_exact = env.root_dir / "out_exact";
        std::vector<std::string> wanted = { "DATA/INI/WEAPON.INI", "README.TXT" };
        overlay.extract_entries(out_exact, wanted, {}, true, true);
        REQUIRE(read_file_str(out_exact / "data" / "ini" / "weapon.ini") == "Damage=30_MOD");
        REQUIRE(read_file_str(out_exact / "readme.txt") == "BaseReadme");
        REQUIRE_FALSE(std::filesystem::exists(out_exact / "art" / "hero.dds"));

        // Empty match under safe_mode succeeds cleanly
        REQUIRE_NOTHROW(overlay.extract_all(out_exact, {}, "*.nonexistent", true, true));

        // Cancellation under safe_mode throws BigCancelledError and rolls back
        const auto out_cancel = env.root_dir / "out_cancel";
        std::filesystem::create_directories(out_cancel / "data" / "ini");
        std::ofstream(out_cancel / "data" / "ini" / "weapon.ini", std::ios::binary) << "KEEP_ME";
        int calls = 0;
        REQUIRE_THROWS_AS(
            overlay.extract_all(out_cancel, [&](const ProgressReport&) -> bool { return ++calls < 2; }, "", true, true),
            BigCancelledError
        );
        REQUIRE(read_file_str(out_cancel / "data" / "ini" / "weapon.ini") == "KEEP_ME");

        // Mid-commit directory collision rolls back cleanly
        const auto out_rollback = env.root_dir / "out_rollback";
        std::filesystem::create_directories(out_rollback / "art");
        std::ofstream(out_rollback / "art" / "hero.dds", std::ios::binary) << "ORIG_DDS";
        std::filesystem::create_directories(out_rollback / "readme.txt");
        REQUIRE_THROWS_AS(overlay.extract_all(out_rollback, {}, "", true, true), BigArchiveError);
        REQUIRE(read_file_str(out_rollback / "art" / "hero.dds") == "ORIG_DDS");
        REQUIRE_FALSE(std::filesystem::exists(out_rollback / "data" / "ini" / "weapon.ini"));

        // Invalid output paths and strict create_directories=false
        const auto file_target = env.root_dir / "occupied.txt";
        std::ofstream(file_target) << "x";
        REQUIRE_THROWS_AS(overlay.extract_all(file_target), std::invalid_argument);
        REQUIRE_THROWS_AS(overlay.extract_all(env.root_dir / "missing_strict", {}, "", false, false), std::invalid_argument);
    }

    SECTION("Negative scenarios: Overlay Zip-Bomb, out-of-bounds, and closed-overlay guards") {
        // Zip-Bomb archive mounted in overlay
        const auto bomb_path = env.root_dir / "bomb.big";
        {
            std::ofstream out(bomb_path, std::ios::binary);
            out.write("BIG4", 4);
            constexpr uint32_t file_count = 30;
            constexpr uint32_t payload_size = 1024;
            uint32_t header_size = 16 + file_count * 15;
            uint32_t total_size = header_size + payload_size;
            uint32_t le_total = lotm::core::to_little_endian(total_size);
            uint32_t be_count = lotm::core::to_big_endian(file_count);
            uint32_t be_header = lotm::core::to_big_endian(header_size);
            out.write(reinterpret_cast<const char*>(&le_total), 4);
            out.write(reinterpret_cast<const char*>(&be_count), 4);
            out.write(reinterpret_cast<const char*>(&be_header), 4);
            uint32_t be_offset = lotm::core::to_big_endian(header_size);
            uint32_t be_size = lotm::core::to_big_endian(payload_size);
            for (uint32_t i = 0; i < file_count; ++i) {
                out.write(reinterpret_cast<const char*>(&be_offset), 4);
                out.write(reinterpret_cast<const char*>(&be_size), 4);
                char name[7];
                std::snprintf(name, sizeof(name), "f%02u.in", i);
                out.write(name, 7);
            }
            std::vector<char> payload(payload_size, 'Z');
            out.write(payload.data(), static_cast<std::streamsize>(payload.size()));
        }
        auto bomb_overlay = BigOverlay::from_archives({ bomb_path });
        REQUIRE_THROWS_AS(bomb_overlay.extract_all(env.root_dir / "bomb_out"), BigSecurityError);

        // Truncated archive triggers BigFormatError on extract_all
        const auto trunc_path = env.create_archive("trunc.big", { { "a.txt", "123456" } });
        auto trunc_overlay = BigOverlay::from_archives({ trunc_path });
        std::filesystem::resize_file(trunc_path, std::filesystem::file_size(trunc_path) - 3);
        REQUIRE_THROWS_AS(trunc_overlay.extract_all(env.root_dir / "trunc_out"), BigFormatError);

        // Closed overlay guards on all Track 6 methods
        overlay.close();
        std::vector<std::string> wanted = { "readme.txt" };
        REQUIRE_THROWS_AS(overlay.get_entries_exact(wanted), BigArchiveError);
        REQUIRE_THROWS_AS(overlay.resolve_all("readme.txt"), BigArchiveError);
        REQUIRE_THROWS_AS(overlay.find_overwrites(env.root_dir / "x"), BigArchiveError);
        REQUIRE_THROWS_AS(overlay.find_overwrites_exact(env.root_dir / "x", wanted), BigArchiveError);
        REQUIRE_THROWS_AS(overlay.extract_all(env.root_dir / "x"), BigArchiveError);
        REQUIRE_THROWS_AS(overlay.extract_entries(env.root_dir / "x", wanted), BigArchiveError);
    }
}

TEST_CASE("BigOverlay Offset-Based Bounded Reads", "[big_overlay][bounded][offset]") {
    ScopedOverlayEnv env;

    const std::string base_payload = "base_payload_that_should_be_overridden";
    const std::string winning_payload = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";

    auto arc1 = env.create_archive("01_base.big", {
        { "data/chunked.bin", base_payload },
        { "data/empty.bin", "" }
        });
    auto arc2 = env.create_archive("02_override.big", {
        { "DATA\\CHUNKED.BIN", winning_payload }
        });

    auto overlay = BigOverlay::from_archives({ arc1, arc2 });

    SECTION("Positive scenario: offset=0 full read, bounded read, clamping, and pagination") {
        const auto full = overlay.read_entry("data/chunked.bin", std::nullopt, 0);
        REQUIRE(std::string(full.begin(), full.end()) == winning_payload);

        const auto head = overlay.read_entry("data/chunked.bin", 10, 0);
        REQUIRE(std::string(head.begin(), head.end()) == winning_payload.substr(0, 10));

        const auto clamped = overlay.read_entry("data/chunked.bin", 1000, winning_payload.size() - 6);
        REQUIRE(std::string(clamped.begin(), clamped.end()) == winning_payload.substr(winning_payload.size() - 6));

        const auto at_eof = overlay.read_entry("data/chunked.bin", 8, winning_payload.size());
        REQUIRE(at_eof.empty());

        constexpr std::size_t chunk_size = 9;
        std::string reconstructed;
        std::size_t offset = 0;
        while (offset < winning_payload.size()) {
            const auto chunk = overlay.read_entry("data/chunked.bin", chunk_size, offset);
            REQUIRE_FALSE(chunk.empty());
            reconstructed.append(reinterpret_cast<const char*>(chunk.data()), chunk.size());
            offset += chunk.size();
        }
        REQUIRE(reconstructed == winning_payload);
        REQUIRE(overlay.read_entry("data/chunked.bin", chunk_size, offset).empty());

        std::string into_reconstructed;
        offset = 0;
        while (offset < winning_payload.size()) {
            std::vector<uint8_t> buf;
            overlay.read_entry_into(
                "DATA/CHUNKED.BIN",
                [&buf](std::size_t sz) -> uint8_t* {
                    buf.resize(sz);
                    return buf.data();
                },
                13,
                offset
            );
            REQUIRE_FALSE(buf.empty());
            into_reconstructed.append(reinterpret_cast<const char*>(buf.data()), buf.size());
            offset += buf.size();
        }
        REQUIRE(into_reconstructed == winning_payload);
    }

    SECTION("Negative scenarios: Out-of-range offset, missing entry, truncated winning archive, and closed overlay") {
        REQUIRE_THROWS_AS(overlay.read_entry("data/chunked.bin", 4, winning_payload.size() + 1), std::invalid_argument);
        REQUIRE_THROWS_AS(overlay.read_entry("data/empty.bin", 1, 1), std::invalid_argument);
        REQUIRE_THROWS_AS(overlay.read_entry("data/missing.bin", 4, 0), BigEntryNotFoundError);

        std::filesystem::resize_file(arc2, std::filesystem::file_size(arc2) - 10);
        REQUIRE_THROWS_AS(overlay.read_entry("data/chunked.bin", 4, 2), BigFormatError);

        overlay.close();
        REQUIRE_THROWS_AS(overlay.read_entry("data/chunked.bin", 4, 0), BigArchiveError);
        REQUIRE_THROWS_AS(
            overlay.read_entry_into(
                "data/chunked.bin",
                [](std::size_t) -> uint8_t* { return nullptr; },
                4,
                0
            ),
            BigArchiveError
        );
    }
}

TEST_CASE("BigOverlay Single-Entry Extraction to File", "[big_overlay][extract_file]") {
    ScopedOverlayEnv env;

    std::string base_large(1500000, 'A');
    std::string winner_large(2 * 1024 * 1024 + 65536, '\0');
    for (std::size_t i = 0; i < winner_large.size(); ++i) {
        winner_large[i] = static_cast<char>('a' + (i % 26));
    }

    auto arc1 = env.create_archive("01_base.big", {
        { "data/weapon.ini", "Damage=10_BASE" },
        { "data/large.bin", base_large },
        { "data/empty.txt", "" }
        });
    auto arc2 = env.create_archive("02_mod.big", {
        { "DATA\\WEAPON.INI", "Damage=99_WIN" },
        { "data/large.bin", winner_large }
        });

    auto overlay = BigOverlay::from_archives({ arc1, arc2 });
    const auto out_dir = env.root_dir / "single_out";
    std::filesystem::create_directories(out_dir);

    auto read_file_str = [](const std::filesystem::path& p) -> std::string {
        std::ifstream in(p, std::ios::binary);
        return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        };

    auto count_lotm_tmp = [](const std::filesystem::path& dir) -> std::size_t {
        std::size_t count = 0;
        for (const auto& item : std::filesystem::directory_iterator(dir)) {
            if (item.path().extension() == ".lotm_tmp") {
                ++count;
            }
        }
        return count;
        };

    SECTION("Positive scenario: Extracts winning layer atomically and non-atomically across normal, multi-chunk, and 0-byte") {
        for (bool atomic : { true, false }) {
            const auto sub = out_dir / (atomic ? "atomic" : "direct");
            std::filesystem::create_directories(sub);

            const auto ini_dest = sub / "weapon.ini";
            REQUIRE(overlay.extract_entry_to_file("data/weapon.ini", ini_dest, {}, atomic) == 13);
            REQUIRE(read_file_str(ini_dest) == "Damage=99_WIN");

            // Overwrite existing file
            std::ofstream(ini_dest, std::ios::binary) << "OLD_DATA";
            REQUIRE(overlay.extract_entry_to_file("DATA/WEAPON.INI", ini_dest, {}, atomic) == 13);
            REQUIRE(read_file_str(ini_dest) == "Damage=99_WIN");

            const auto large_dest = sub / "large.bin";
            REQUIRE(overlay.extract_entry_to_file("data/large.bin", large_dest, {}, atomic) == winner_large.size());
            REQUIRE(read_file_str(large_dest) == winner_large);

            const auto empty_dest = sub / "empty.txt";
            REQUIRE(overlay.extract_entry_to_file("data/empty.txt", empty_dest, {}, atomic) == 0);
            REQUIRE(std::filesystem::exists(empty_dest));
            REQUIRE(std::filesystem::file_size(empty_dest) == 0);

            REQUIRE(count_lotm_tmp(sub) == 0);
        }
    }

    SECTION("Positive and negative scenarios: Progress telemetry and cooperative cancellation") {
        std::vector<ProgressReport> reports;
        const auto large_dest = out_dir / "telemetry.bin";
        const uint64_t written = overlay.extract_entry_to_file(
            "data/large.bin",
            large_dest,
            [&reports](const ProgressReport& report) -> bool {
                reports.push_back(report);
                return true;
            },
            true
        );
        REQUIRE(written == winner_large.size());
        REQUIRE(reports.size() >= 3);
        REQUIRE(reports.back().bytes_transferred == winner_large.size());
        REQUIRE(reports.back().total_archive_size == winner_large.size());

        // Atomic cancel preserves existing destination
        const auto cancel_atomic = out_dir / "cancel_atomic.bin";
        std::ofstream(cancel_atomic, std::ios::binary) << "KEEP_ATOMIC";
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file(
                "data/large.bin",
                cancel_atomic,
                [](const ProgressReport&) -> bool { return false; },
                true
            ),
            BigCancelledError
        );
        REQUIRE(read_file_str(cancel_atomic) == "KEEP_ATOMIC");
        REQUIRE(count_lotm_tmp(out_dir) == 0);

        // Non-atomic cancel removes partial file
        const auto cancel_direct = out_dir / "cancel_direct.bin";
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file(
                "data/large.bin",
                cancel_direct,
                [](const ProgressReport&) -> bool { return false; },
                false
            ),
            BigCancelledError
        );
        REQUIRE_FALSE(std::filesystem::exists(cancel_direct));
    }

    SECTION("Negative scenarios: Self-overwrite (winning and non-winning archives), validation, lock, symlink, bounds, and closed") {
        // Missing entry
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/missing.ini", out_dir / "out.ini"),
            BigEntryNotFoundError
        );

        // Self-overwrite against winning archive AND non-winning mounted archive must both fail
        const auto arc1_size_before = std::filesystem::file_size(arc1);
        const auto arc2_size_before = std::filesystem::file_size(arc2);
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", arc2, {}, true),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", arc1, {}, true),
            std::invalid_argument
        );
        REQUIRE(std::filesystem::file_size(arc1) == arc1_size_before);
        REQUIRE(std::filesystem::file_size(arc2) == arc2_size_before);

        // Invalid destination paths
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", std::filesystem::path{}),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", out_dir / "."),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", out_dir),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", out_dir / "missing_dir" / "out.ini"),
            std::invalid_argument
        );

        // Symlink destination rejection (when privileges allow)
        const auto real_target = out_dir / "target.txt";
        std::ofstream(real_target, std::ios::binary) << "TARGET";
        const auto link_dest = out_dir / "link_dest.txt";
        std::error_code sym_ec;
        std::filesystem::create_symlink(real_target, link_dest, sym_ec);
        if (!sym_ec) {
            REQUIRE_THROWS_AS(
                overlay.extract_entry_to_file("data/weapon.ini", link_dest, {}, true),
                BigSecurityError
            );
        }

        // Exclusive lock on destination during atomic commit triggers BigArchiveError and cleans up temp file
        const auto locked_dest = out_dir / "locked_overlay.ini";
        std::ofstream(locked_dest, std::ios::binary) << "LOCKED_OVERLAY";
        {
            lotm::big::testing::ScopedExclusiveFileLock lock(locked_dest);
            REQUIRE(lock.is_locked());
            REQUIRE_THROWS_AS(
                overlay.extract_entry_to_file("data/weapon.ini", locked_dest, {}, true),
                BigArchiveError
            );
        }
        REQUIRE(read_file_str(locked_dest) == "LOCKED_OVERLAY");
        REQUIRE(count_lotm_tmp(out_dir) == 0);

        // Truncated winning archive triggers BigFormatError
        std::filesystem::resize_file(arc2, std::filesystem::file_size(arc2) - 512);
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/large.bin", out_dir / "trunc.bin"),
            BigFormatError
        );

        // Closed overlay guard
        overlay.close();
        REQUIRE_THROWS_AS(
            overlay.extract_entry_to_file("data/weapon.ini", out_dir / "closed.ini"),
            BigArchiveError
        );
    }
}
