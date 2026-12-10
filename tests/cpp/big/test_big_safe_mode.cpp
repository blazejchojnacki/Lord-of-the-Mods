/**
 * @file tests/cpp/big/test_big_safe_mode.cpp
 * @brief Unit tests for BigArchive overwrite scanning and transactional safe_mode extraction.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "test_utils.hpp"

#include <big/big_archive.hpp>
#include <big/exceptions.hpp>
#include <core/path_utils.hpp>

#include <cstdio>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iterator>
#include <memory>
#include <stdexcept>
#include <string>

// Windows specific. Change for POSIX
#include <share.h>

using namespace lotm::big;
using lotm::big::testing::ScopedTempEnv;

TEST_CASE("BigArchive Overwrite Scanner (find_overwrites)", "[big_unpack][overwrites]") {
    ScopedTempEnv env;

    env.write_big_file("BIG4", {
        { "data\\ini\\weapon.ini", "Damage=100" },
        { "art\\hero.dds", "DDS_NEW_DATA" },
        { "readme.txt", "Readme" }
        });

    BigArchive archive(env.test_file);

    SECTION("Positive scenario: Returns empty list when output_dir does not yet exist") {
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir));
        const auto overwrites = archive.find_overwrites(env.out_dir);
        REQUIRE(overwrites.empty());
    }

    SECTION("Positive scenario: Reports file and directory collisions with accurate metadata and value semantics") {
        std::filesystem::create_directories(env.out_dir / "data" / "ini");
        std::filesystem::create_directories(env.out_dir / "art" / "hero.dds");
        {
            std::ofstream existing(env.out_dir / "data" / "ini" / "weapon.ini", std::ios::binary);
            existing << "Damage=50";
        }

        const auto overwrites = archive.find_overwrites(env.out_dir);
        REQUIRE(overwrites.size() == 2);

        REQUIRE(overwrites[0].entry.name == "data\\ini\\weapon.ini");
        REQUIRE(overwrites[0].existing_size == 9);
        REQUIRE_FALSE(overwrites[0].is_directory);
        REQUIRE(overwrites[0].target_path == std::filesystem::weakly_canonical(env.out_dir) / "data" / "ini" / "weapon.ini");

        REQUIRE(overwrites[1].entry.name == "art\\hero.dds");
        REQUIRE(overwrites[1].existing_size == 0);
        REQUIRE(overwrites[1].is_directory);

        // Value semantics (equality, ordering, and std::hash)
        REQUIRE(overwrites[0] == overwrites[0]);
        REQUIRE_FALSE(overwrites[0] == overwrites[1]);
        REQUIRE((overwrites[0] < overwrites[1] || overwrites[1] < overwrites[0]));
        REQUIRE(std::hash<BigOverwriteEntry>{}(overwrites[0]) == std::hash<BigOverwriteEntry>{}(overwrites[0]));

        // Filter pattern scopes overwrite scan
        const auto filtered = archive.find_overwrites(env.out_dir, "*.ini");
        REQUIRE(filtered.size() == 1);
        REQUIRE(filtered[0].entry.name == "data\\ini\\weapon.ini");
    }

    SECTION("Negative scenarios: Non-directory output path, closed archive, and security evasions") {
        std::filesystem::path file_target = env.root_dir / "not_a_dir.txt";
        std::ofstream(file_target) << "occupied";
        REQUIRE_THROWS_AS(archive.find_overwrites(file_target), std::invalid_argument);

        // Security validation runs even when output_dir does not exist
        env.write_big_file("BIG4", { { "..\\escaped.txt", "evil" } });
        BigArchive malicious(env.test_file);
        REQUIRE_THROWS_AS(malicious.find_overwrites(env.out_dir), BigSecurityError);

        archive.close();
        REQUIRE_THROWS_AS(archive.find_overwrites(env.out_dir), BigArchiveError);
    }
}

TEST_CASE("BigArchive Transactional Safe Mode Extraction", "[big_unpack][safe_mode]") {
    ScopedTempEnv env;

    auto count_staging_dirs = [](const std::filesystem::path& dir) -> std::size_t {
        if (!std::filesystem::exists(dir)) {
            return 0;
        }
        std::size_t count = 0;
        for (const auto& entry : std::filesystem::directory_iterator(dir)) {
            const auto name = lotm::core::to_utf8(entry.path().filename());
            if (name.starts_with(".lotm_stg_")) {
                ++count;
            }
        }
        return count;
        };

    auto read_file_str = [](const std::filesystem::path& p) -> std::string {
        std::ifstream in(p, std::ios::binary);
        return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        };

    SECTION("Positive scenario: Extracts new and overwritten files cleanly and removes staging directory") {
        env.write_big_file("BIG4", {
            { "a_existing.txt", "NEW_A" },
            { "sub\\b_nested.txt", "NEW_B" },
            { "empty.txt", "" }
            });

        std::filesystem::create_directories(env.out_dir);
        std::ofstream(env.out_dir / "a_existing.txt", std::ios::binary) << "OLD_A";

        BigArchive archive(env.test_file);
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir, {}, "", true, true));

        REQUIRE(read_file_str(env.out_dir / "a_existing.txt") == "NEW_A");
        REQUIRE(read_file_str(env.out_dir / "sub" / "b_nested.txt") == "NEW_B");
        REQUIRE(std::filesystem::exists(env.out_dir / "empty.txt"));
        REQUIRE(std::filesystem::file_size(env.out_dir / "empty.txt") == 0);
        REQUIRE(count_staging_dirs(env.out_dir) == 0);

        // Non-matching filter with safe_mode=true succeeds cleanly without staging artifacts
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir, {}, "*.nonexistent", true, true));
        REQUIRE(count_staging_dirs(env.out_dir) == 0);
    }

    SECTION("Positive scenario: Handles case-insensitive duplicate archive entries in safe_mode") {
        env.write_big_file("BIG4", {
            { "dup.txt", "VERSION_1" },
            { "DUP.TXT", "VERSION_2" }
            });

        BigArchive archive(env.test_file);
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir, {}, "", true, true));
        REQUIRE(read_file_str(env.out_dir / "dup.txt") == "VERSION_2");
        REQUIRE(count_staging_dirs(env.out_dir) == 0);
    }

    SECTION("Negative scenario: Cancellation mid-staging preserves pre-existing files and cleans up new output_dir") {
        env.write_big_file("BIG4", {
            { "a_first.txt", "NEW_FIRST" },
            { "b_second.txt", "NEW_SECOND" }
            });

        BigArchive archive(env.test_file);

        // Case 1: Pre-existing output_dir with colliding file stays untouched
        std::filesystem::create_directories(env.out_dir);
        std::ofstream(env.out_dir / "a_first.txt", std::ios::binary) << "ORIGINAL_FIRST";

        int calls = 0;
        auto cancel_on_second = [&](const ProgressReport&) -> bool {
            return ++calls < 2;
            };

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, cancel_on_second, "", true, true), BigCancelledError);
        REQUIRE(read_file_str(env.out_dir / "a_first.txt") == "ORIGINAL_FIRST");
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "b_second.txt"));
        REQUIRE(count_staging_dirs(env.out_dir) == 0);

        // Case 2: Newly created nested output_dir is removed completely on cancellation
        std::filesystem::path nested_out = env.root_dir / "brand_new_parent" / "brand_new_out";
        calls = 0;
        REQUIRE_THROWS_AS(archive.extract_all(nested_out, cancel_on_second, "", true, true), BigCancelledError);
        REQUIRE_FALSE(std::filesystem::exists(nested_out));
        REQUIRE_FALSE(std::filesystem::exists(env.root_dir / "brand_new_parent"));
    }

    SECTION("Negative scenario: Mid-commit rollback on Windows file lock restores overwritten and removes new files") {
        env.write_big_file("BIG4", {
            { "a_existing.txt", "NEW_EXISTING_DATA" },
            { "sub\\b_new.txt", "NEW_NESTED_DATA" },
            { "c_locked.txt", "NEW_LOCKED_DATA" }
            });

        std::filesystem::create_directories(env.out_dir);
        std::ofstream(env.out_dir / "a_existing.txt", std::ios::binary) << "OLD_EXISTING_DATA";
        std::ofstream(env.out_dir / "c_locked.txt", std::ios::binary) << "LOCKED_ORIGINAL";

        BigArchive archive(env.test_file);
        const std::filesystem::path locked_path = env.out_dir / "c_locked.txt";
        // Windows specific. Change for POSIX
        std::unique_ptr<std::FILE, decltype(&std::fclose)> locked_file(
            _wfsopen(locked_path.c_str(), L"rb", _SH_DENYRW),
            &std::fclose
        );
        REQUIRE(locked_file != nullptr);

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, {}, "", true, true), BigArchiveError);
        locked_file.reset();

        // First committed file must be restored from backup; newly created file and subdir must be removed
        REQUIRE(read_file_str(env.out_dir / "a_existing.txt") == "OLD_EXISTING_DATA");
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "sub" / "b_new.txt"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "sub"));
        REQUIRE(read_file_str(env.out_dir / "c_locked.txt") == "LOCKED_ORIGINAL");
        REQUIRE(count_staging_dirs(env.out_dir) == 0);
    }

    SECTION("Negative scenario: Mid-commit rollback on directory collision restores prior commits cleanly") {
        env.write_big_file("BIG4", {
            { "a_existing.txt", "NEW_EXISTING" },
            { "sub\\b_new.txt", "NEW_NESTED" },
            { "c_dir_conflict.txt", "PAYLOAD" }
            });

        std::filesystem::create_directories(env.out_dir);
        std::ofstream(env.out_dir / "a_existing.txt", std::ios::binary) << "OLD_EXISTING";
        std::filesystem::create_directories(env.out_dir / "c_dir_conflict.txt");

        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, {}, "", true, true), BigArchiveError);

        REQUIRE(read_file_str(env.out_dir / "a_existing.txt") == "OLD_EXISTING");
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "sub" / "b_new.txt"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "sub"));
        REQUIRE(std::filesystem::is_directory(env.out_dir / "c_dir_conflict.txt"));
        REQUIRE(count_staging_dirs(env.out_dir) == 0);
    }

    SECTION("Negative scenarios: Reserved staging prefix, file-as-output-dir, and strict missing dir") {
        env.write_big_file("BIG4", { { ".lotm_stg_evil\\payload.txt", "data" } });
        BigArchive evil_arc(env.test_file);
        REQUIRE_THROWS_AS(evil_arc.extract_all(env.out_dir, {}, "", true, true), BigSecurityError);

        env.write_big_file("BIG4", { { "ok.txt", "data" } });
        BigArchive ok_arc(env.test_file);

        std::filesystem::path file_target = env.root_dir / "file_as_dir.txt";
        std::ofstream(file_target) << "occupied";
        REQUIRE_THROWS_AS(ok_arc.extract_all(file_target, {}, "", true, true), std::invalid_argument);
        REQUIRE_THROWS_AS(ok_arc.extract_all(env.root_dir / "missing_strict", {}, "", false, true), std::invalid_argument);
    }
}
