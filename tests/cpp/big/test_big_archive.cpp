/**
 * @file tests/cpp/big/test_big_archive.cpp
 * @brief Unit tests for the BigArchive unpacking implementation.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <big/big_archive.hpp>
#include <big/exceptions.hpp>
#include <core/endian.hpp>

#include <filesystem>
#include <fstream>
#include <vector>
#include <string>
#include <cstdio>

using namespace lotm::big;

// RAII Helper to create temporary binary files and directories for testing
class ScopedTempEnv {
public:
    std::filesystem::path root_dir;
    std::filesystem::path test_file;
    std::filesystem::path out_dir;

    ScopedTempEnv() {
        root_dir = std::filesystem::temp_directory_path() / "lotm_unpack_test";
        std::filesystem::remove_all(root_dir);
        std::filesystem::create_directories(root_dir);
        test_file = root_dir / "test.big";
        out_dir = root_dir / "out";
    }

    ~ScopedTempEnv() {
        std::filesystem::remove_all(root_dir);
    }

    // Helper to generate a valid BIG4 file dynamically
    void write_big_file(const char* magic, const std::vector<std::pair<std::string, std::string>>& entries) {
        std::ofstream out(test_file, std::ios::binary);

        out.write(magic, 4);

        // Placeholder for total size
        uint32_t dummy_total = 0;
        out.write(reinterpret_cast<const char*>(&dummy_total), 4);

        uint32_t num_files = lotm::core::to_big_endian(static_cast<uint32_t>(entries.size()));
        out.write(reinterpret_cast<const char*>(&num_files), 4);

        // Calculate Header Size: 16 bytes base + size of all index entries
        uint32_t header_size = 16;
        for (const auto& entry : entries) {
            header_size += 8 + static_cast<uint32_t>(entry.first.size()) + 1;
        }

        uint32_t be_header_size = lotm::core::to_big_endian(header_size);
        out.write(reinterpret_cast<const char*>(&be_header_size), 4);

        // Write Index
        uint32_t current_offset = header_size;
        for (const auto& entry : entries) {
            uint32_t be_offset = lotm::core::to_big_endian(current_offset);
            uint32_t be_size = lotm::core::to_big_endian(static_cast<uint32_t>(entry.second.size()));

            out.write(reinterpret_cast<const char*>(&be_offset), 4);
            out.write(reinterpret_cast<const char*>(&be_size), 4);
            out.write(entry.first.c_str(), static_cast<std::streamsize>(entry.first.size() + 1)); // include null terminator

            current_offset += static_cast<uint32_t>(entry.second.size());
        }

        // Write Payloads
        for (const auto& entry : entries) {
            out.write(entry.second.c_str(), static_cast<std::streamsize>(entry.second.size()));
        }

        // Fix up total size (Little Endian)
        uint32_t total_size = current_offset;
        out.seekp(4, std::ios::beg);
        uint32_t le_total_size = lotm::core::to_little_endian(total_size);
        out.write(reinterpret_cast<const char*>(&le_total_size), 4);
    }
};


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

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, cancel_cb), BigArchiveError);
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "fileA.txt"));
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "fileB.txt"));

        // Cancellation on zero-byte file
        std::filesystem::remove(env.test_file);
        env.write_big_file("BIG4", { { "empty.txt", "" } });
        BigArchive empty_arc(env.test_file);
        REQUIRE_THROWS_AS(empty_arc.extract_all(env.out_dir, cancel_cb), BigArchiveError);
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
        REQUIRE_THROWS_AS(archive.read_entry("missing.txt"), BigArchiveError);
        REQUIRE_THROWS_AS(archive.read_entry("fileB.txt"), BigArchiveError);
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

        // Exclusive lock (_SH_DENYRW = 0x10) allows file_size() metadata check but blocks ifstream::open()
        std::FILE* locked_file = _fsopen(env.test_file.string().c_str(), "rb", 0x10);
        if (locked_file) {
            REQUIRE_THROWS_AS(archive.read_entry(entry), BigArchiveError);
            std::fclose(locked_file);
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

    REQUIRE_THROWS_AS(archive.resolve("data/ini/missing.ini"), BigArchiveError);

    archive.close();
    REQUIRE_THROWS_AS(archive.resolve("data/ini/weapon.ini"), BigArchiveError);
}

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
            const auto name = entry.path().filename().string();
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

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, cancel_on_second, "", true, true), BigArchiveError);
        REQUIRE(read_file_str(env.out_dir / "a_first.txt") == "ORIGINAL_FIRST");
        REQUIRE_FALSE(std::filesystem::exists(env.out_dir / "b_second.txt"));
        REQUIRE(count_staging_dirs(env.out_dir) == 0);

        // Case 2: Newly created nested output_dir is removed completely on cancellation
        std::filesystem::path nested_out = env.root_dir / "brand_new_parent" / "brand_new_out";
        calls = 0;
        REQUIRE_THROWS_AS(archive.extract_all(nested_out, cancel_on_second, "", true, true), BigArchiveError);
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
        const std::string locked_path = (env.out_dir / "c_locked.txt").string();
        std::FILE* locked_file = _fsopen(locked_path.c_str(), "rb", 0x10);
        REQUIRE(locked_file != nullptr);

        REQUIRE_THROWS_AS(archive.extract_all(env.out_dir, {}, "", true, true), BigArchiveError);
        std::fclose(locked_file);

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
