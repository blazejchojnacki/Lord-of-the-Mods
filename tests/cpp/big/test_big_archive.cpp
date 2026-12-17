/**
 * @file tests/cpp/big/test_big_archive.cpp
 * @brief Unit tests for the BigArchive unpacking implementation.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "test_utils.hpp"

#include <big/big_archive.hpp>
#include <big/exceptions.hpp>
#include <core/endian.hpp>

#include <filesystem>
#include <fstream>
#include <vector>
#include <string>
#include <cstdio>

using namespace lotm::big;
using lotm::big::testing::ScopedTempEnv;


TEST_CASE("BIG4 Type and Constant Invariants", "[big][types][constexpr]") {
    // Validate constant size contracts required by the BIG4 specification
    STATIC_REQUIRE(lotm::big::BIG4_MAGIC.size() == 4);
    STATIC_REQUIRE(lotm::big::EA_PADDING_TAG.size() == 8);
    STATIC_REQUIRE(lotm::big::HEADER_BASE_SIZE == 16);
    STATIC_REQUIRE(lotm::big::EA_PADDING_SIZE == 8);

    // Ensure BigEntry remains cheap to move and standard-conforming
    STATIC_REQUIRE(std::is_nothrow_move_constructible_v<lotm::big::BigEntry>);
    STATIC_REQUIRE(std::is_nothrow_move_assignable_v<lotm::big::BigEntry>);
}


TEST_CASE("BigArchive Initialization and Basic Error Handling", "[big_unpack][error]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: File does not exist") {
        REQUIRE_THROWS_AS(BigArchive(env.root_dir / "non_existent.big"), BigArchiveError);
    }

    SECTION("Negative scenario: Invalid magic string") {
        env.write_big_file("BOGUS", {});
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Non-printable binary magic bytes") {
        env.write_big_file("\x80\xFF\x00\x7F", {});
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }
}

TEST_CASE("BigArchive Header Parsing", "[big_unpack][header]") {
    ScopedTempEnv env;

    SECTION("Positive scenario: Valid BIG4 file with zero entries") {
        env.write_big_file("BIG4", {});
        REQUIRE_NOTHROW(BigArchive(env.test_file));
        BigArchive archive(env.test_file);
        REQUIRE(archive.get_entries().empty());
        REQUIRE(archive.file_path() == env.test_file);
    }

    SECTION("Positive scenario: Valid BIG4 file with multiple entries") {
        env.write_big_file("BIG4", {
            { "file1.txt", "Hello World" },
            { "data/file2.ini", "ConfigData=1" }
            });

        BigArchive archive(env.test_file);

        const auto& entries = archive.get_entries();
        REQUIRE(entries.size() == 2);

        // Validate first entry
        REQUIRE(entries[0].name == "file1.txt");
        REQUIRE(entries[0].size == 11);

        // Validate second entry
        char expected_sep = static_cast<char>(std::filesystem::path::preferred_separator);
        std::string expected_nested = std::string("data") + expected_sep + "file2.ini";
        REQUIRE(entries[1].name == expected_nested);
        REQUIRE(entries[1].size == 12);

        // Ensure sequential offsets without overlap
        REQUIRE(entries[0].offset < entries[1].offset);
    }

    SECTION("Positive scenario: Path separator normalization") {
        // Windows uses backslashes, BIG4 uses backslashes or forward slashes.
        env.write_big_file("BIG4", {
            { "art\\textures\\image.dds", "DDS_PAYLOAD" }
            });

        BigArchive archive(env.test_file);

        char expected_sep = static_cast<char>(std::filesystem::path::preferred_separator);
        std::string expected_name = std::string("art") + expected_sep + "textures" + expected_sep + "image.dds";

        REQUIRE(archive.get_entries()[0].name == expected_name);
    }
}

TEST_CASE("BigArchive Extraction", "[big_unpack][extraction]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: Missing file during extraction") {
        env.write_big_file("BIG4", { { "test.txt", "data" } });
        BigArchive archive(env.test_file);

        // Delete file underneath the object before extracting
        std::filesystem::remove(env.test_file);

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigArchiveError);
    }

    SECTION("Positive scenario: Extract all files preserves data and creates directories") {
        std::string large_payload(1500000, 'X'); // 1.5 MB payload spanning multiple chunks
        env.write_big_file("BIG4", {
            { "root.txt", "Root Data" },
            { "nested/deep/file.txt", large_payload }
            });

        BigArchive archive(env.test_file);
        archive.extract_all(env.out_dir);

        // Verify root file
        std::filesystem::path p1 = env.out_dir / "root.txt";
        REQUIRE(std::filesystem::exists(p1));

        std::ifstream in1(p1, std::ios::binary);
        std::string content1((std::istreambuf_iterator<char>(in1)), std::istreambuf_iterator<char>());
        REQUIRE(content1 == "Root Data");

        // Verify nested file and directory creation
        std::filesystem::path p2 = env.out_dir / "nested" / "deep" / "file.txt";
        REQUIRE(std::filesystem::exists(p2));

        std::ifstream in2(p2, std::ios::binary);
        std::string content2((std::istreambuf_iterator<char>(in2)), std::istreambuf_iterator<char>());
        REQUIRE(content2 == large_payload);
    }

    SECTION("Positive scenario: UTF-8 entry names extract and read cleanly without CP_ACP errors") {
        env.write_big_file("BIG4", {
            { "data/\xC5\xBC\xC3\xB3\xC5\x82\xC4\x87.ini", "Damage=100" }
            });

        BigArchive archive(env.test_file);
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir));

        auto expected_path = env.out_dir / std::filesystem::path(u8"data/\u017C\u00F3\u0142\u0107.ini");
        REQUIRE(std::filesystem::exists(expected_path));

        auto buf = archive.read_entry("data/\xC5\xBC\xC3\xB3\xC5\x82\xC4\x87.ini");
        REQUIRE(std::string(buf.begin(), buf.end()) == "Damage=100");
    }
}

TEST_CASE("BigArchive Malformed and Edge-Case Archives", "[big_unpack][edge_cases]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: 0-byte .big file completely empty") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Truncated header (file too small for metadata)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t dummy = 0;
        out.write(reinterpret_cast<const char*>(&dummy), 4);
        // File ends at 8 bytes, missing num_files and header_size
        out.close();

        // Expect the implementation to check stream state and throw upon construction
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Truncated index (EOF before reading all claimed files)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t dummy = 0;
        out.write(reinterpret_cast<const char*>(&dummy), 4);

        // Claim 10,000 files exist
        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(10000));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(16));
        out.write(reinterpret_cast<const char*>(&header_size), 4);
        out.close();

        // Must throw instead of allocating a massive vector of garbage
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Header size is smaller than HEADER_BASE_SIZE (16)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(16));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(0));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        // Header size claimed is 12 (invalid, must be >= 16)
        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(12));
        out.write(reinterpret_cast<const char*>(&header_size), 4);
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Header reserve OOM DoS (small header_size inside larger physical file)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(1024));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        // Claim 100 files, which fits in physical_size (1024 >= 800) but not in header_size (16)
        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(100));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(16));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        std::vector<char> padding(1008, 'A');
        out.write(padding.data(), static_cast<std::streamsize>(padding.size()));
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Empty entry name in index table throws BigFormatError") {
        env.write_big_file("BIG4", { { "", "payload" } });
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Unterminated string in index table throws BigFormatError") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total_size = 32;
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(1));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(28));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        uint32_t offset = lotm::core::to_big_endian(static_cast<uint32_t>(28));
        uint32_t size = lotm::core::to_big_endian(static_cast<uint32_t>(4));
        out.write(reinterpret_cast<const char*>(&offset), 4);
        out.write(reinterpret_cast<const char*>(&size), 4);

        // Write 4 non-null characters up to header_size (28) + 4 payload bytes without any '\0'
        out.write("ABCDDATA", 8);
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Payload offset out of physical file bounds") {
        env.write_big_file("BIG4", { { "test.txt", "data" } });

        // Corrupt the offset in the binary file to point past EOF
        std::fstream file(env.test_file, std::ios::in | std::ios::out | std::ios::binary);
        file.seekp(16, std::ios::beg); // Seek to offset of first entry
        uint32_t bad_offset = lotm::core::to_big_endian(static_cast<uint32_t>(999999));
        file.write(reinterpret_cast<const char*>(&bad_offset), 4);
        file.close();

        BigArchive archive(env.test_file);

        // Extraction should fail upon detecting bad offset limits
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigFormatError);
    }

    SECTION("Negative scenario: 32-bit addition wrap-around in extraction bounds check") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);

        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(38));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(1));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(38));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        // offset + size = 0xFFFFFFF0 + 0x20 = 0x100000010.
        // Cast to uint32_t = 0x10. If the engine didn't safely upcast to uintmax_t,
        // 0x10 < 38, so it would pass bounds checking maliciously.
        uint32_t offset = lotm::core::to_big_endian(static_cast<uint32_t>(0xFFFFFFF0));
        uint32_t size = lotm::core::to_big_endian(static_cast<uint32_t>(0x20));
        out.write(reinterpret_cast<const char*>(&offset), 4);
        out.write(reinterpret_cast<const char*>(&size), 4);

        out.write("A.txt", 5);
        out.write("\0", 1);
        out.write("L219\0\0\0\0", 8);
        out.close();

        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigFormatError);
    }

    SECTION("Positive scenario: Zero-byte file extraction succeeds safely") {
        env.write_big_file("BIG4", { { "empty.txt", "" } });

        BigArchive archive(env.test_file);
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir));

        std::filesystem::path empty_path = env.out_dir / "empty.txt";
        REQUIRE(std::filesystem::exists(empty_path));
        REQUIRE(std::filesystem::file_size(empty_path) == 0);
    }

    SECTION("Positive scenario: Extraction into pre-existing directory succeeds") {
        env.write_big_file("BIG4", { { "file.txt", "data" } });

        // Manually create the output directory before extraction
        std::filesystem::create_directories(env.out_dir);

        BigArchive archive(env.test_file);
        REQUIRE_NOTHROW(archive.extract_all(env.out_dir));
        REQUIRE(std::filesystem::exists(env.out_dir / "file.txt"));
    }

    SECTION("Negative scenario: Header total_size smaller than header_size throws BigFormatError") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(12));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(0));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(24));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        out.write("L219\0\0\0\0", 8);
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }
}

TEST_CASE("BigArchive Windows Path Security and NTFS Evasions", "[big_unpack][security]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: Zip-Slip relative path traversal is blocked") {
        env.write_big_file("BIG4", { { "..\\escaped.txt", "malicious_payload" } });
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
        REQUIRE_FALSE(std::filesystem::exists(env.root_dir / "escaped.txt"));

        // Output directory is created proactively before validation occurs
        REQUIRE(std::filesystem::exists(env.out_dir));
    }

    SECTION("Negative scenario: Rooted paths in entry are blocked") {
        env.write_big_file("BIG4", { { "\\rooted_evil.txt", "malicious_payload" } });
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Strict abort on symlink in extraction path") {
        // Create a symlink in the output directory
        std::filesystem::create_directories(env.out_dir);
        std::filesystem::path safe_target = env.root_dir / "safe_folder";
        std::filesystem::create_directories(safe_target);

        std::filesystem::path link_path = env.out_dir / "link_dir";
        std::error_code ec;
        std::filesystem::create_directory_symlink(safe_target, link_path, ec);

        // Only run test if OS privileges allow symlink creation
        if (!ec) {
            env.write_big_file("BIG4", { { "link_dir\\payload.txt", "malicious_payload" } });
            BigArchive archive(env.test_file);

            // Extraction must strictly abort because a component is a symlink
            REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
        }
    }

    SECTION("Negative scenario: Windows DOS device name evasion") {
        // Test names that evade simple base == "CON" checks due to spaces or extensions
        env.write_big_file("BIG4", { { "data\\CON .txt", "payload" } });
        BigArchive archive1(env.test_file);
        REQUIRE_THROWS_AS(archive1.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "data\\COM1.ini", "payload" } });
        BigArchive archive2(env.test_file);
        REQUIRE_THROWS_AS(archive2.extract_all(env.out_dir), BigSecurityError);

        // Superscript UTF-8 COM¹ and CLOCK$ device names
        env.write_big_file("BIG4", { { "data\\COM\xC2\xB9.ini", "payload" } });
        BigArchive archive3(env.test_file);
        REQUIRE_THROWS_AS(archive3.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "data\\COM\xC2\xB2.ini", "payload" } });
        BigArchive archive4(env.test_file);
        REQUIRE_THROWS_AS(archive4.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "data\\CLOCK$.ini", "payload" } });
        BigArchive archive5(env.test_file);
        REQUIRE_THROWS_AS(archive5.extract_all(env.out_dir), BigSecurityError);

        // Malformed/raw non-UTF-8 bytes in entry path are caught as security errors
        env.write_big_file("BIG4", { { "data\\raw_\xB2.ini", "payload" } });
        BigArchive archive6(env.test_file);
        REQUIRE_THROWS_AS(archive6.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Zip-Bomb Amplification Threshold Exceeded") {
        // Create an archive where entries heavily overlap to claim massive extracted size
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);

        constexpr uint32_t file_count = 50;
        constexpr std::string_view entry_name = "A.txt"; // 5 chars + 1 null = 6 bytes
        constexpr uint32_t entry_record_size = 4 + 4 + static_cast<uint32_t>(entry_name.size() + 1); // 14 bytes
        constexpr uint32_t header_size = 16 + (file_count * entry_record_size);
        constexpr uint32_t payload_size = 1024 * 1024;
        constexpr uint32_t total_size = header_size + payload_size;

        uint32_t le_total_size = lotm::core::to_little_endian(total_size);
        out.write(reinterpret_cast<const char*>(&le_total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(file_count);
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t be_header_size = lotm::core::to_big_endian(header_size);
        out.write(reinterpret_cast<const char*>(&be_header_size), 4);

        // 50 files all pointing to the exact same 1MB byte range
        uint32_t be_offset = lotm::core::to_big_endian(header_size);
        uint32_t be_size = lotm::core::to_big_endian(payload_size);

        for (uint32_t i = 0; i < file_count; ++i) {
            out.write(reinterpret_cast<const char*>(&be_offset), 4);
            out.write(reinterpret_cast<const char*>(&be_size), 4);
            out.write(entry_name.data(), static_cast<std::streamsize>(entry_name.size() + 1));
        }

        // Write 1MB of actual payload
        std::vector<char> test_payload(payload_size, 'X');
        out.write(test_payload.data(), static_cast<std::streamsize>(test_payload.size()));
        out.close();

        // Total physical size is ~1MB. Claimed extracted size is 50MB.
        // If MAX_AMPLIFICATION_RATIO is 20, this exceeds it (50 > 20).
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Extended Win32 namespace prefixes are blocked") {
        env.write_big_file("BIG4", { { "\\\\?\\C:\\Windows\\system32.dll", "payload" } });
        BigArchive archive1(env.test_file);
        REQUIRE_THROWS_AS(archive1.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "\\??\\malicious.exe", "payload" } });
        BigArchive archive2(env.test_file);
        REQUIRE_THROWS_AS(archive2.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Windows drive-relative directory traversals are blocked") {
        env.write_big_file("BIG4", { { "C:../escaped.txt", "payload" } });
        BigArchive archive1(env.test_file);
        REQUIRE_THROWS_AS(archive1.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "D:file.txt", "payload" } });
        BigArchive archive2(env.test_file);
        REQUIRE_THROWS_AS(archive2.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: NTFS reserved characters are blocked") {
        env.write_big_file("BIG4", { { "data\\file<name>.txt", "payload" } });
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Trailing spaces and dots on path components are blocked") {
        env.write_big_file("BIG4", { { "hidden_folder .\\file.txt", "payload" } });
        BigArchive archive1(env.test_file);
        REQUIRE_THROWS_AS(archive1.extract_all(env.out_dir), BigSecurityError);

        env.write_big_file("BIG4", { { "data\\...\\file.txt", "payload" } });
        BigArchive archive2(env.test_file);
        REQUIRE_THROWS_AS(archive2.extract_all(env.out_dir), BigSecurityError);
    }
}

TEST_CASE("BigArchive Progress Callback Integration", "[big_unpack][callback]") {
    ScopedTempEnv env;

    SECTION("Positive scenario: Callback is invoked for each extracted file") {
        env.write_big_file("BIG4", {
            { "fileA.txt", "data" },
            { "fileB.txt", "" }
            });

        BigArchive archive(env.test_file);
        std::vector<std::string> reported_files;
        auto cb = [&](const ProgressReport& report) -> bool {
            reported_files.emplace_back(report.entry_name);
            REQUIRE(report.bytes_transferred == report.file_size);
            REQUIRE(report.total_archive_size == 4);
            return true;
            };

        REQUIRE_NOTHROW(archive.extract_all(env.out_dir, cb));

        REQUIRE(reported_files.size() == 2);
        REQUIRE(reported_files[0] == "fileA.txt");
        REQUIRE(reported_files[1] == "fileB.txt");
    }

    SECTION("Negative scenario: Returning false from callback cancels extraction and removes partial file") {
        env.write_big_file("BIG4", {
            { "fileA.txt", "data" },
            { "fileB.txt", "more_data" }
            });

        BigArchive archive(env.test_file);
        auto cancel_cb = [](const ProgressReport&) -> bool {
            return false;
            };

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, cancel_cb), BigCancelledError);
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "fileA.txt"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "fileB.txt"));

        // Cancellation on zero-byte file
        std::filesystem::remove(env.test_file);
        env.write_big_file("BIG4", { { "empty.txt", "" } });
        BigArchive empty_arc(env.test_file);
        REQUIRE_THROWS_AS(empty_arc.extract_all(env.out_dir, cancel_cb), BigCancelledError);
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "empty.txt"));
    }
}

TEST_CASE("BigArchive File I/O Error Handling", "[big_unpack][io]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: Extraction fails if target output cannot be created") {
        env.write_big_file("BIG4", { { "conflict.txt", "data" } });

        // Force a collision by creating a DIRECTORY with the exact same name 
        // as the target file. std::ofstream will fail to open a directory for writing.
        std::filesystem::create_directories(env.out_dir / "conflict.txt");

        BigArchive archive(env.test_file);

        // This exercises !out_file.is_open() and covers the throw BigArchiveError block
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigArchiveError);
    }
}

TEST_CASE("BigArchive Coverage Padding Edge Cases", "[big_unpack][coverage]") {
    ScopedTempEnv env;

    SECTION("Path contains reserved colon") {
        env.write_big_file("BIG4", { { "C:\\Windows\\system32.dll", "data" } });
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Truncated index (EOF during offset/size read)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total = lotm::core::to_little_endian(24u); out.write(reinterpret_cast<char*>(&total), 4);
        uint32_t num = lotm::core::to_big_endian(1u); out.write(reinterpret_cast<char*>(&num), 4);
        uint32_t head = lotm::core::to_big_endian(24u); out.write(reinterpret_cast<char*>(&head), 4);
        out.write("\0\0\0", 3); // 3 bytes out of 8 required for offset+size
        out.close();
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Truncated string table (EOF before null terminator)") {
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);
        uint32_t total = lotm::core::to_little_endian(25u); out.write(reinterpret_cast<char*>(&total), 4);
        uint32_t num = lotm::core::to_big_endian(1u); out.write(reinterpret_cast<char*>(&num), 4);
        uint32_t head = lotm::core::to_big_endian(25u); out.write(reinterpret_cast<char*>(&head), 4);
        uint32_t offset = lotm::core::to_big_endian(25u); out.write(reinterpret_cast<char*>(&offset), 4);
        uint32_t size = lotm::core::to_big_endian(0u); out.write(reinterpret_cast<char*>(&size), 4);
        out.write("A", 1); // No null terminator
        out.close();
        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }
}

TEST_CASE("BigArchive Fast-Fail Logic Paths", "[big_unpack][malformed]") {
    ScopedTempEnv env;

    SECTION("Negative scenario: Alternate Data Stream (ADS) evasion detected") {
        // Triggers the ':' check in is_unsafe_filename
        env.write_big_file("BIG4", { { "data\\stream.txt:hidden", "payload" } });
        BigArchive archive(env.test_file);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigSecurityError);
    }

    SECTION("Negative scenario: Truncated BIG4 file index") {
        // Triggers the !file check inside the index reading loop
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);

        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(32));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        // Claim 2 files exist
        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(2));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(32));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        // Write only ONE entry's offset and size, then abruptly end the file
        uint32_t offset = lotm::core::to_big_endian(static_cast<uint32_t>(32));
        uint32_t size = lotm::core::to_big_endian(static_cast<uint32_t>(100));
        out.write(reinterpret_cast<const char*>(&offset), 4);
        out.write(reinterpret_cast<const char*>(&size), 4);
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }

    SECTION("Negative scenario: Truncated BIG4 string table") {
        // Triggers the string table bounds check (current_pos >= header_size_)
        std::ofstream out(env.test_file, std::ios::binary);
        out.write("BIG4", 4);

        uint32_t total_size = lotm::core::to_little_endian(static_cast<uint32_t>(32));
        out.write(reinterpret_cast<const char*>(&total_size), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(1));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        // Set header size exactly to where the offset/size fields end (24 bytes total)
        uint32_t header_size = lotm::core::to_big_endian(static_cast<uint32_t>(24));
        out.write(reinterpret_cast<const char*>(&header_size), 4);

        uint32_t offset = lotm::core::to_big_endian(static_cast<uint32_t>(32));
        uint32_t size = lotm::core::to_big_endian(static_cast<uint32_t>(100));
        out.write(reinterpret_cast<const char*>(&offset), 4);
        out.write(reinterpret_cast<const char*>(&size), 4);
        // End the file immediately. There is no string and no null terminator.
        out.close();

        REQUIRE_THROWS_AS(BigArchive(env.test_file), BigFormatError);
    }
}

TEST_CASE("BigArchive In-Memory Single-File Extraction and Lifecycle", "[big_unpack][memory][lifecycle]") {
    ScopedTempEnv env;

    SECTION("Positive scenario: Read single entry by name and by BigEntry record") {
        env.write_big_file("BIG4", {
            { "root.txt", "RootPayload" },
            { "data\\nested/weapon.ini", "Damage=50" }
            });

        BigArchive archive(env.test_file);

        // Read using normalized forward-slash and case-insensitive path
        auto buf_by_name = archive.read_entry("DATA/nested\\WEAPON.INI");
        std::string str_by_name(reinterpret_cast<const char*>(buf_by_name.data()), buf_by_name.size());
        REQUIRE(str_by_name == "Damage=50");

        // Read directly using BigEntry struct
        const auto entries = archive.get_entries();
        REQUIRE(entries.size() == 2);
        auto buf_by_entry = archive.read_entry(entries[0]);
        std::string str_by_entry(reinterpret_cast<const char*>(buf_by_entry.data()), buf_by_entry.size());
        REQUIRE(str_by_entry == "RootPayload");
    }

    SECTION("Positive scenario: Read zero-byte entry returns empty buffer safely") {
        env.write_big_file("BIG4", { { "empty.txt", "" } });

        BigArchive archive(env.test_file);
        auto buf = archive.read_entry("empty.txt");
        REQUIRE(buf.empty());
    }

    SECTION("Negative scenario: Reading non-existent entry throws BigArchiveError") {
        env.write_big_file("BIG4", { { "fileA.txt", "data" } });

        BigArchive archive(env.test_file);
        // Different length mismatch and identical length mismatch
        REQUIRE_THROWS_AS(archive.read_entry("missing.txt"), BigEntryNotFoundError);
        REQUIRE_THROWS_AS(archive.read_entry("fileB.txt"), BigEntryNotFoundError);
        REQUIRE_THROWS_AS(archive.resolve("missing.txt"), BigEntryNotFoundError);
        REQUIRE_THROWS_AS(
            archive.stream_entry("missing.txt", [](std::span<const uint8_t>) { return true; }),
            BigEntryNotFoundError
        );
    }

    SECTION("Positive scenario: Stream entry reads payload safely without massive allocation") {
        env.write_big_file("BIG4", { { "fileA.txt", "ABCDEFGH" } });
        BigArchive archive(env.test_file);

        std::string collected;
        archive.stream_entry("fileA.txt", [&](std::span<const uint8_t> chunk) -> bool {
            collected.append(reinterpret_cast<const char*>(chunk.data()), chunk.size());
            return true;
            });

        REQUIRE(collected == "ABCDEFGH");
    }

    SECTION("Negative scenario: Entry bounds exceeding physical file size throws BigFormatError") {
        env.write_big_file("BIG4", { { "test.txt", "data" } });

        BigArchive archive(env.test_file);
        BigEntry out_of_bounds_entry{ 999999u, 10u, "test.txt" };
        REQUIRE_THROWS_AS(archive.read_entry(out_of_bounds_entry), BigFormatError);
        REQUIRE_THROWS_AS(
            archive.stream_entry(out_of_bounds_entry, [](std::span<const uint8_t>) { return true; }),
            BigFormatError
        );

        // Truncate payload after construction (35 bytes keeps header intact while cutting off "test.txt" data)
        std::filesystem::resize_file(env.test_file, 35);
        REQUIRE_THROWS_AS(
            archive.stream_entry("test.txt", [](std::span<const uint8_t>) { return true; }),
            BigFormatError
        );
    }

    SECTION("Negative scenario: Missing or locked archive file during read_entry throws BigArchiveError") {
        env.write_big_file("BIG4", { { "test.txt", "data" } });
        BigArchive archive(env.test_file);
        const auto entry = archive.get_entries().front();

        // Exclusive lock (_SH_DENYRW) allows file_size() metadata check but blocks ifstream::open()
        {
            lotm::big::testing::ScopedExclusiveFileLock locked_file(env.test_file);
            REQUIRE(locked_file.is_locked());
            REQUIRE_THROWS_AS(archive.read_entry(entry), BigArchiveError);
        }

        // Removing the file triggers the file_size(ec) error branch
        std::filesystem::remove(env.test_file);
        REQUIRE_THROWS_AS(archive.read_entry(entry), BigArchiveError);
    }

    SECTION("Positive and negative scenarios: Archive close() lifecycle state and post-close guards") {
        env.write_big_file("BIG4", { { "test.txt", "data" } });

        BigArchive archive(env.test_file);
        const auto entry = archive.get_entries().front();
        REQUIRE_FALSE(archive.is_closed());

        archive.close();
        REQUIRE(archive.is_closed());

        // All operations on a closed archive must throw BigArchiveError
        REQUIRE_THROWS_AS(archive.get_entries(), BigArchiveError);
        REQUIRE_THROWS_AS(archive.read_entry("test.txt"), BigArchiveError);
        REQUIRE_THROWS_AS(archive.read_entry(entry), BigArchiveError);
        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir), BigArchiveError);
    }
}

TEST_CASE("BigArchive Selective Glob Extraction", "[big_unpack][filter]") {
    ScopedTempEnv env;

    env.write_big_file("BIG4", {
        { "readme.txt", "ReadmeData" },
        { "data\\ini\\weapon.ini", "WeaponData" },
        { "data\\ini\\armor.ini", "ArmorData" },
        { "art\\textures\\hero01.dds", "DDS1" },
        { "art\\textures\\hero02.dds", "DDS2" }
        });

    BigArchive archive(env.test_file);

    SECTION("Positive scenario: get_entries filters with '*', '?', trailing '*', and slash/case normalization") {
        // Universal wildcard
        REQUIRE(archive.get_entries("*").size() == 5);

        // $O(1) hash map validation
        REQUIRE_NOTHROW(archive.read_entry("DATA/ini/WeApON.ini"));

        // Multi-segment star backtracking and forward-slash normalization
        auto ini_entries = archive.get_entries("DATA/ini/*.INI");
        REQUIRE(ini_entries.size() == 2);

        // Single-character '?' wildcard matching
        auto dds_entries = archive.get_entries("art\\textures\\hero0?.dds");
        REQUIRE(dds_entries.size() == 2);

        // Trailing star after full match
        auto readme_entries = archive.get_entries("readme.txt**");
        REQUIRE(readme_entries.size() == 1);

        // Non-matching pattern returns empty vector
        REQUIRE(archive.get_entries("music/*.mp3").empty());
    }

    SECTION("Positive scenario: extract_all with filter_pattern extracts only matching entries") {
        std::vector<std::string> extracted;
        archive.extract_all(env.out_dir, [&](const ProgressReport& report) -> bool {
            extracted.emplace_back(report.entry_name);
            return true;
            }, "data/ini/*.ini");

        REQUIRE(extracted.size() == 2);
        REQUIRE(std::filesystem::exists(env.out_dir / "data" / "ini" / "weapon.ini"));
        REQUIRE(std::filesystem::exists(env.out_dir / "data" / "ini" / "armor.ini"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "readme.txt"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "art" / "textures" / "hero01.dds"));
    }

    SECTION("Negative scenario: extract_all respects create_directories strict mode") {
        std::filesystem::path missing_out = env.root_dir / "missing_strict";
        REQUIRE_THROWS_AS(archive.extract_all(missing_out, {}, "", false), std::invalid_argument);
    }
}

TEST_CASE("BigArchive O(1) resolve metadata lookup", "[big_unpack][resolve]") {
    ScopedTempEnv env;

    env.write_big_file("BIG4", {
        { "data\\ini\\weapon.ini", "Damage=50" }
        });

    BigArchive archive(env.test_file);

    const auto& resolved = archive.resolve("DATA/INI/WEAPON.INI");
    REQUIRE(resolved.size == 9);
    REQUIRE(resolved.name == std::string("data") + static_cast<char>(std::filesystem::path::preferred_separator) + "ini" + static_cast<char>(std::filesystem::path::preferred_separator) + "weapon.ini");

    REQUIRE_THROWS_AS(archive.resolve("data/ini/missing.ini"), BigEntryNotFoundError);

    archive.close();
    REQUIRE_THROWS_AS(archive.resolve("data/ini/weapon.ini"), BigArchiveError);
}

TEST_CASE("BigArchive Bounded Prefix Reads and Exact Entry Filters", "[big_unpack][bounded][exact]") {
    ScopedTempEnv env;

    env.write_big_file("BIG4", {
        { "data\\ini\\weapon.ini", "Damage=50;Extra" },
        { "data\\ini\\armor.ini", "Armor=25" },
        { "readme.txt", "HelloWorld" },
        { "empty.txt", "" }
        });

    BigArchive archive(env.test_file);

    SECTION("Positive scenario: read_entry supports max_bytes prefix, oversized limit, and zero bytes") {
        const auto prefix = archive.read_entry("DATA/INI/WEAPON.INI", 6);
        REQUIRE(std::string(prefix.begin(), prefix.end()) == "Damage");

        const auto full = archive.read_entry("readme.txt", 1024);
        REQUIRE(std::string(full.begin(), full.end()) == "HelloWorld");

        const auto zero = archive.read_entry("readme.txt", 0);
        REQUIRE(zero.empty());

        const auto& weapon_meta = archive.resolve("data/ini/weapon.ini");
        const auto meta_prefix = archive.read_entry(weapon_meta, 9);
        REQUIRE(std::string(meta_prefix.begin(), meta_prefix.end()) == "Damage=50");

        const auto empty_zero = archive.read_entry("empty.txt", 0);
        REQUIRE(empty_zero.empty());
    }

    SECTION("Negative scenario: Bounded reads still enforce payload bounds and bad_alloc") {
        BigEntry oob{ 999999u, 10u, "oob.bin" };
        REQUIRE_THROWS_AS(archive.read_entry(oob, 0), BigFormatError);
        REQUIRE_THROWS_AS(archive.read_entry(oob, 4), BigFormatError);

        const auto& weapon_meta = archive.resolve("data/ini/weapon.ini");
        REQUIRE_THROWS_AS(
            archive.read_entry_into(weapon_meta, [](std::size_t) -> uint8_t* { return nullptr; }, 4),
            std::bad_alloc
        );
    }

    SECTION("Positive and negative scenarios: Exact-entry filter overloads across get_entries, find_overwrites, extract_entries, and quota") {
        std::vector<std::string> empty_list;
        REQUIRE(archive.get_entries_exact(empty_list).empty());
        REQUIRE(archive.find_overwrites_exact(env.out_dir, empty_list).empty());

        std::vector<std::string> wanted = { "DATA/INI/WEAPON.INI", "README.TXT", "nonexistent.ini" };
        const auto matched = archive.get_entries_exact(wanted);
        REQUIRE(matched.size() == 2);

        std::filesystem::create_directories(env.out_dir / "data" / "ini");
        std::ofstream(env.out_dir / "data" / "ini" / "weapon.ini", std::ios::binary) << "Old";
        std::ofstream(env.out_dir / "readme.txt", std::ios::binary) << "OldReadme";
        std::ofstream(env.out_dir / "data" / "ini" / "armor.ini", std::ios::binary) << "OldArmor";

        const auto overwrites = archive.find_overwrites_exact(env.out_dir, wanted);
        REQUIRE(overwrites.size() == 2);

        archive.extract_entries(env.out_dir, wanted, {}, true, true);
        std::ifstream in_wpn(env.out_dir / "data" / "ini" / "weapon.ini", std::ios::binary);
        std::string wpn_str((std::istreambuf_iterator<char>(in_wpn)), std::istreambuf_iterator<char>());
        REQUIRE(wpn_str == "Damage=50;Extra");
        std::ifstream in_arm(env.out_dir / "data" / "ini" / "armor.ini", std::ios::binary);
        std::string arm_str((std::istreambuf_iterator<char>(in_arm)), std::istreambuf_iterator<char>());
        REQUIRE(arm_str == "OldArmor");

        REQUIRE_NOTHROW(archive.validate_extraction_quota_exact(wanted));

        archive.close();
        REQUIRE_THROWS_AS(archive.get_entries_exact(wanted), BigArchiveError);
        REQUIRE_THROWS_AS(archive.find_overwrites_exact(env.out_dir, wanted), BigArchiveError);
        REQUIRE_THROWS_AS(archive.extract_entries(env.out_dir, wanted), BigArchiveError);
        REQUIRE_THROWS_AS(archive.validate_extraction_quota_exact(wanted), BigArchiveError);
    }

    SECTION("Negative scenario: validate_extraction_quota_exact enforces Zip-Bomb threshold") {
        std::ofstream out(env.test_file, std::ios::binary);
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
        std::vector<std::string> all_names;
        for (uint32_t i = 0; i < file_count; ++i) {
            out.write(reinterpret_cast<const char*>(&be_offset), 4);
            out.write(reinterpret_cast<const char*>(&be_size), 4);
            char name[7];
            std::snprintf(name, sizeof(name), "f%02u.in", i);
            out.write(name, 7);
            all_names.emplace_back(name);
        }
        std::vector<char> payload(payload_size, 'Z');
        out.write(payload.data(), static_cast<std::streamsize>(payload.size()));
        out.close();

        BigArchive bomb(env.test_file);
        REQUIRE_THROWS_AS(bomb.validate_extraction_quota_exact(all_names), BigSecurityError);
    }
}

TEST_CASE("BigArchive Offset-Based Bounded Reads", "[big_unpack][bounded][offset]") {
    ScopedTempEnv env;

    const std::string payload = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    env.write_big_file("BIG4", {
        { "data\\chunked.bin", payload },
        { "data\\empty.bin", "" }
        });

    BigArchive archive(env.test_file);
    const auto& entry = archive.resolve("DATA/CHUNKED.BIN");

    SECTION("Positive scenario: offset=0 full read, bounded read, and clamping") {
        const auto full_by_name = archive.read_entry("data/chunked.bin", std::nullopt, 0);
        REQUIRE(std::string(full_by_name.begin(), full_by_name.end()) == payload);

        const auto full_by_entry = archive.read_entry(entry, std::nullopt, 0);
        REQUIRE(std::string(full_by_entry.begin(), full_by_entry.end()) == payload);

        const auto bounded = archive.read_entry("data/chunked.bin", 10, 0);
        REQUIRE(std::string(bounded.begin(), bounded.end()) == payload.substr(0, 10));

        const auto mid_slice = archive.read_entry(entry, 8, 10);
        REQUIRE(std::string(mid_slice.begin(), mid_slice.end()) == payload.substr(10, 8));

        const auto clamped = archive.read_entry("data/chunked.bin", 500, payload.size() - 5);
        REQUIRE(std::string(clamped.begin(), clamped.end()) == payload.substr(payload.size() - 5));

        const auto at_eof = archive.read_entry(entry, 16, payload.size());
        REQUIRE(at_eof.empty());

        const auto at_eof_unbounded = archive.read_entry("data/chunked.bin", std::nullopt, payload.size());
        REQUIRE(at_eof_unbounded.empty());

        const auto zero_max = archive.read_entry(entry, 0, 12);
        REQUIRE(zero_max.empty());

        const auto empty_at_zero = archive.read_entry("data/empty.bin", 10, 0);
        REQUIRE(empty_at_zero.empty());
    }

    SECTION("Positive scenario: Pagination loop reconstructs full payload across fixed-size chunks") {
        constexpr std::size_t chunk_size = 7;
        std::string reconstructed;
        std::size_t offset = 0;

        while (offset < entry.size) {
            const auto chunk = archive.read_entry(entry, chunk_size, offset);
            REQUIRE_FALSE(chunk.empty());
            REQUIRE(chunk.size() <= chunk_size);
            reconstructed.append(reinterpret_cast<const char*>(chunk.data()), chunk.size());
            offset += chunk.size();
        }

        REQUIRE(offset == entry.size);
        REQUIRE(reconstructed == payload);
        REQUIRE(archive.read_entry(entry, chunk_size, offset).empty());

        std::string into_reconstructed;
        offset = 0;
        while (offset < entry.size) {
            std::vector<uint8_t> tmp;
            archive.read_entry_into(
                entry,
                [&tmp](std::size_t sz) -> uint8_t* {
                    tmp.resize(sz);
                    return tmp.data();
                },
                11,
                offset
            );
            REQUIRE_FALSE(tmp.empty());
            into_reconstructed.append(reinterpret_cast<const char*>(tmp.data()), tmp.size());
            offset += tmp.size();
        }

        REQUIRE(into_reconstructed == payload);
    }

    SECTION("Negative scenarios: Out-of-range offset, closed archive, bad_alloc, and truncated bounds") {
        REQUIRE_THROWS_AS(archive.read_entry("data/chunked.bin", 4, payload.size() + 1), std::invalid_argument);
        REQUIRE_THROWS_AS(archive.read_entry(entry, std::nullopt, payload.size() + 1), std::invalid_argument);
        REQUIRE_THROWS_AS(archive.read_entry("data/empty.bin", 1, 1), std::invalid_argument);
        REQUIRE_THROWS_AS(
            archive.read_entry_into(
                entry,
                [](std::size_t) -> uint8_t* { return nullptr; },
                4,
                5
            ),
            std::bad_alloc
        );

        // Truncate payload underneath the archive to verify bounds validation with non-zero offset
        const auto orig_size = std::filesystem::file_size(env.test_file);
        std::filesystem::resize_file(env.test_file, orig_size - 10);
        REQUIRE_THROWS_AS(archive.read_entry(entry, 4, 2), BigFormatError);

        archive.close();
        REQUIRE_THROWS_AS(archive.read_entry("data/chunked.bin", 4, 2), BigArchiveError);
        REQUIRE_THROWS_AS(archive.read_entry(entry, 4, 2), BigArchiveError);
        REQUIRE_THROWS_AS(
            archive.read_entry_into(
                entry,
                [](std::size_t) -> uint8_t* { return nullptr; },
                4,
                2
            ),
            BigArchiveError
        );
    }
}

TEST_CASE("BigArchive Single-Entry Extraction to File", "[big_unpack][extract_file]") {
    ScopedTempEnv env;

    std::string large_payload(2 * 1024 * 1024 + 131072, '\0');
    for (std::size_t i = 0; i < large_payload.size(); ++i) {
        large_payload[i] = static_cast<char>('A' + (i % 26));
    }

    env.write_big_file("BIG4", {
        { "data\\small.ini", "Damage=42" },
        { "data\\large.bin", large_payload },
        { "data\\empty.txt", "" }
        });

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

    BigArchive archive(env.test_file);
    const auto& large_entry = archive.resolve("data/large.bin");
    std::filesystem::create_directories(env.out_dir);

    SECTION("Positive scenario: atomic and non-atomic extraction for normal, multi-chunk, 0-byte, and overwrite") {
        for (bool atomic : { true, false }) {
            const auto sub = env.out_dir / (atomic ? "atomic" : "direct");
            std::filesystem::create_directories(sub);

            const auto small_dest = sub / "small.ini";
            REQUIRE(archive.extract_entry_to_file("DATA/SMALL.INI", small_dest, {}, atomic) == 9);
            REQUIRE(read_file_str(small_dest) == "Damage=42");

            // Overwrite existing file
            std::ofstream(small_dest, std::ios::binary) << "OLD_CONTENT_LONGER_THAN_NEW";
            REQUIRE(archive.extract_entry_to_file("data/small.ini", small_dest, {}, atomic) == 9);
            REQUIRE(read_file_str(small_dest) == "Damage=42");

            // Multi-chunk extraction via BigEntry overload
            const auto large_dest = sub / "large.bin";
            REQUIRE(
                archive.extract_entry_to_file(large_entry, large_dest, {}, atomic) ==
                large_payload.size()
            );
            REQUIRE(read_file_str(large_dest) == large_payload);

            // Zero-byte entry
            const auto empty_dest = sub / "empty.txt";
            REQUIRE(archive.extract_entry_to_file("data/empty.txt", empty_dest, {}, atomic) == 0);
            REQUIRE(std::filesystem::exists(empty_dest));
            REQUIRE(std::filesystem::file_size(empty_dest) == 0);

            REQUIRE(count_lotm_tmp(sub) == 0);
        }
    }

    SECTION("Positive scenario: Progress callback telemetry for multi-chunk and 0-byte entries") {
        std::vector<ProgressReport> reports;
        const auto large_dest = env.out_dir / "telemetry_large.bin";
        const uint64_t written = archive.extract_entry_to_file(
            "data/large.bin",
            large_dest,
            [&reports](const ProgressReport& report) -> bool {
                reports.push_back(report);
                return true;
            },
            true
        );

        REQUIRE(written == large_payload.size());
        REQUIRE(reports.size() >= 3);
        uint64_t prev_bytes = 0;
        for (const auto& r : reports) {
            REQUIRE(r.entry_name == large_entry.name);
            REQUIRE(r.file_size == large_payload.size());
            REQUIRE(r.total_archive_size == large_payload.size());
            REQUIRE(r.bytes_transferred == r.total_bytes_transferred);
            REQUIRE(r.bytes_transferred > prev_bytes);
            prev_bytes = r.bytes_transferred;
        }
        REQUIRE(reports.back().bytes_transferred == large_payload.size());

        std::vector<ProgressReport> empty_reports;
        const auto empty_dest = env.out_dir / "telemetry_empty.txt";
        REQUIRE(
            archive.extract_entry_to_file(
                "data/empty.txt",
                empty_dest,
                [&empty_reports](const ProgressReport& report) -> bool {
                    empty_reports.push_back(report);
                    return true;
                },
                true
            ) == 0
        );
        REQUIRE(empty_reports.size() == 1);
        REQUIRE(empty_reports[0].bytes_transferred == 0);
        REQUIRE(empty_reports[0].file_size == 0);
        REQUIRE(empty_reports[0].total_bytes_transferred == 0);
        REQUIRE(empty_reports[0].total_archive_size == 0);
        REQUIRE(count_lotm_tmp(env.out_dir) == 0);
    }

    SECTION("Negative scenario: Cooperative cancellation preserves atomic targets and removes non-atomic partials") {
        // Atomic cancellation on multi-chunk preserves pre-existing destination and removes temp file
        const auto atomic_dest = env.out_dir / "atomic_cancel.bin";
        std::ofstream(atomic_dest, std::ios::binary) << "KEEP_ORIGINAL";
        int calls = 0;
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(
                large_entry,
                atomic_dest,
                [&calls](const ProgressReport&) -> bool { return ++calls < 2; },
                true
            ),
            BigCancelledError
        );
        REQUIRE(read_file_str(atomic_dest) == "KEEP_ORIGINAL");
        REQUIRE(count_lotm_tmp(env.out_dir) == 0);

        // Atomic cancellation on 0-byte entry preserves pre-existing destination
        const auto atomic_empty = env.out_dir / "atomic_empty_cancel.txt";
        std::ofstream(atomic_empty, std::ios::binary) << "KEEP_EMPTY_TARGET";
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(
                "data/empty.txt",
                atomic_empty,
                [](const ProgressReport&) -> bool { return false; },
                true
            ),
            BigCancelledError
        );
        REQUIRE(read_file_str(atomic_empty) == "KEEP_EMPTY_TARGET");
        REQUIRE(count_lotm_tmp(env.out_dir) == 0);

        // Non-atomic cancellation removes partial file on multi-chunk and 0-byte entries
        const auto direct_dest = env.out_dir / "direct_cancel.bin";
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(
                large_entry,
                direct_dest,
                [](const ProgressReport&) -> bool { return false; },
                false
            ),
            BigCancelledError
        );
        REQUIRE_FALSE(std::filesystem::exists(direct_dest));

        const auto direct_empty = env.out_dir / "direct_empty_cancel.txt";
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(
                "data/empty.txt",
                direct_empty,
                [](const ProgressReport&) -> bool { return false; },
                false
            ),
            BigCancelledError
        );
        REQUIRE_FALSE(std::filesystem::exists(direct_empty));
    }

    SECTION("Negative scenarios: Validation, self-overwrite, symlink, lock, bounds, and closed guards") {
        // Missing entry
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/missing.ini", env.out_dir / "out.ini"),
            BigEntryNotFoundError
        );

        // Empty destination, trailing slash, '.', '..'
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", std::filesystem::path{}),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / ""),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / "."),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / ".."),
            std::invalid_argument
        );

        // Existing directory destination
        const auto existing_dir = env.out_dir / "existing_dir";
        std::filesystem::create_directories(existing_dir);
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", existing_dir),
            std::invalid_argument
        );

        // Missing parent directory and file-as-parent directory
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / "no_such_dir" / "out.ini"),
            std::invalid_argument
        );
        const auto file_parent = env.out_dir / "regular_file";
        std::ofstream(file_parent, std::ios::binary) << "not a dir";
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", file_parent / "out.ini"),
            std::invalid_argument
        );

        // Self-overwrite rejection preserves archive integrity
        const auto archive_size_before = std::filesystem::file_size(env.test_file);
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.test_file, {}, true),
            std::invalid_argument
        );
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.test_file, {}, false),
            std::invalid_argument
        );
        REQUIRE(std::filesystem::file_size(env.test_file) == archive_size_before);

        // Symlink destination rejection (when Windows privileges permit symlink creation)
        const auto symlink_target = env.out_dir / "real_target.txt";
        std::ofstream(symlink_target, std::ios::binary) << "REAL";
        const auto symlink_dest = env.out_dir / "dest_link.txt";
        std::error_code sym_ec;
        std::filesystem::create_symlink(symlink_target, symlink_dest, sym_ec);
        if (!sym_ec) {
            REQUIRE_THROWS_AS(
                archive.extract_entry_to_file("data/small.ini", symlink_dest, {}, true),
                BigSecurityError
            );
            REQUIRE(read_file_str(symlink_target) == "REAL");
        }

        // Exclusive Windows lock on existing destination triggers BigArchiveError and cleans up temp file
        const auto locked_dest = env.out_dir / "locked_dest.ini";
        std::ofstream(locked_dest, std::ios::binary) << "LOCKED_ORIGINAL";
        {
            lotm::big::testing::ScopedExclusiveFileLock dest_lock(locked_dest);
            REQUIRE(dest_lock.is_locked());
            REQUIRE_THROWS_AS(
                archive.extract_entry_to_file("data/small.ini", locked_dest, {}, true),
                BigArchiveError
            );
            REQUIRE_THROWS_AS(
                archive.extract_entry_to_file("data/small.ini", locked_dest, {}, false),
                BigArchiveError
            );
        }
        REQUIRE(read_file_str(locked_dest) == "LOCKED_ORIGINAL");
        REQUIRE(count_lotm_tmp(env.out_dir) == 0);

        // Locked source archive triggers BigArchiveError on ifstream open
        {
            lotm::big::testing::ScopedExclusiveFileLock src_lock(env.test_file);
            REQUIRE(src_lock.is_locked());
            REQUIRE_THROWS_AS(
                archive.extract_entry_to_file("data/small.ini", env.out_dir / "never.ini"),
                BigArchiveError
            );
        }

        // Truncated archive bounds trigger BigFormatError
        BigEntry oob_entry{ 99999999u, 16u, "oob.bin" };
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(oob_entry, env.out_dir / "oob.bin"),
            BigFormatError
        );
        std::filesystem::resize_file(env.test_file, archive_size_before - 1024);
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(large_entry, env.out_dir / "trunc.bin"),
            BigFormatError
        );

        // Deleted source archive triggers file_size error -> BigArchiveError
        std::filesystem::remove(env.test_file);
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / "deleted.ini"),
            BigArchiveError
        );

        // Closed archive guards
        archive.close();
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file("data/small.ini", env.out_dir / "closed1.ini"),
            BigArchiveError
        );
        REQUIRE_THROWS_AS(
            archive.extract_entry_to_file(large_entry, env.out_dir / "closed2.bin"),
            BigArchiveError
        );
    }
}
