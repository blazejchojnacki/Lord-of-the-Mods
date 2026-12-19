/**
 * @file tests/cpp/big/test_big_packer.cpp
 * @brief Unit tests for the BigPacker serialization implementation.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "test_utils.hpp"

#include <big/big_archive.hpp>
#include <big/big_packer.hpp>
#include <big/exceptions.hpp>
#include <core/endian.hpp>
#include <core/path_utils.hpp>

#include <filesystem>
#include <fstream>
#include <vector>
#include <string>
#include <string_view>
#include <cstdio>
#include <cstring>

// Windows specific. Change for POSIX
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <winioctl.h>

using namespace lotm::big;

namespace {

    // Windows specific. Change for POSIX
    void create_sparse_file(const std::filesystem::path& path, std::uint64_t size) {
        HANDLE handle = CreateFileW(
            path.c_str(),
            GENERIC_WRITE,
            0,
            nullptr,
            CREATE_ALWAYS,
            FILE_ATTRIBUTE_NORMAL,
            nullptr
        );
        REQUIRE(handle != INVALID_HANDLE_VALUE);

        DWORD bytes_returned = 0;
        const BOOL sparse_ok = DeviceIoControl(
            handle,
            FSCTL_SET_SPARSE,
            nullptr,
            0,
            nullptr,
            0,
            &bytes_returned,
            nullptr
        );
        REQUIRE(sparse_ok != 0);

        LARGE_INTEGER target_size{};
        target_size.QuadPart = static_cast<LONGLONG>(size);
        const BOOL seek_ok = SetFilePointerEx(handle, target_size, nullptr, FILE_BEGIN);
        const BOOL eof_ok = (seek_ok != 0) ? SetEndOfFile(handle) : FALSE;
        CloseHandle(handle);
        REQUIRE(seek_ok != 0);
        REQUIRE(eof_ok != 0);
    }

} // namespace

// RAII Helper to create temporary environments and files
class ScopedPackEnv {
public:
    std::filesystem::path root_dir;
    std::filesystem::path src_dir;
    std::filesystem::path out_file;

    ScopedPackEnv() {
        root_dir = std::filesystem::temp_directory_path() / "lotm_pack_test";
        std::filesystem::remove_all(root_dir);
        src_dir = root_dir / "src";
        out_file = root_dir / "output.big";

        std::filesystem::create_directories(src_dir);
    }

    ~ScopedPackEnv() {
        std::filesystem::remove_all(root_dir);
    }

    void create_dummy_file(const std::filesystem::path& rel_path, std::string_view content) {
        std::filesystem::path full_path = src_dir / rel_path;
        std::filesystem::create_directories(full_path.parent_path());
        std::ofstream out(full_path, std::ios::binary);
        out.write(content.data(), static_cast<std::streamsize>(content.size()));
    }
};

// Helper to read null-terminated string from binary stream
static std::string read_null_terminated(std::ifstream& stream) {
    std::string res;
    std::getline(stream, res, '\0');
    return res;
}

TEST_CASE("BigPacker Input Validation and Exceptions", "[big_pack][error]") {
    ScopedPackEnv env;

    SECTION("Negative scenario: Source directory does not exist") {
        std::filesystem::remove_all(env.src_dir);
        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, env.out_file), std::invalid_argument);
    }

    SECTION("Negative scenario: Source directory is actually a file") {
        std::filesystem::path fake_dir = env.root_dir / "fake_dir";
        std::ofstream(fake_dir) << "file data";
        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(fake_dir, env.out_file), std::invalid_argument);
    }

    SECTION("Negative scenario: Output file path is invalid") {
        std::filesystem::path bad_out = env.root_dir / "non_existent_folder" / "out.big";
        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, bad_out), std::invalid_argument);
    }

    SECTION("Negative scenario: Output file resides inside source directory (self-inclusion)") {
        env.create_dummy_file("unit.ini", "Health=100");
        std::filesystem::path nested_out = env.src_dir / "nested_output.big";
        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, nested_out), std::invalid_argument);
    }
}

TEST_CASE("BigPacker Empty Directory Serialization", "[big_pack][empty]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Packing an empty directory yields a valid header-only archive") {
        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file));
        REQUIRE(std::filesystem::exists(env.out_file));

        std::ifstream in(env.out_file, std::ios::binary);
        char magic[5] = { 0 };
        in.read(magic, 4);
        REQUIRE(std::string_view(magic) == "BIG4");

        uint32_t total_size, num_files, header_size;
        in.read(reinterpret_cast<char*>(&total_size), 4);
        in.read(reinterpret_cast<char*>(&num_files), 4);
        in.read(reinterpret_cast<char*>(&header_size), 4);

        REQUIRE(lotm::core::from_little_endian(total_size) == 24); // 16 bytes base + 8 bytes padding
        REQUIRE(lotm::core::from_big_endian(num_files) == 0);
        REQUIRE(lotm::core::from_big_endian(header_size) == 24);

        // Verify EA padding tag L219\0\0\0\0 is present
        char padding[8] = { 0 };
        in.read(padding, 8);
        REQUIRE(std::string_view(padding, 8) == std::string_view("L219\0\0\0\0", 8));
    }
}

TEST_CASE("BigPacker Sorting and Path Normalization", "[big_pack][index]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Index is sorted alphabetically and slashes are normalized") {
        // Create files out of alphabetical order, including nested paths
        env.create_dummy_file("z_file.txt", "data");
        env.create_dummy_file("A_file.txt", "data");
        env.create_dummy_file("sub/folder/file.txt", "data");

        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file));

        std::ifstream in(env.out_file, std::ios::binary);
        in.seekg(8, std::ios::beg); // Skip magic and total_size

        uint32_t num_files, header_size;
        in.read(reinterpret_cast<char*>(&num_files), 4);
        in.read(reinterpret_cast<char*>(&header_size), 4);

        num_files = lotm::core::from_big_endian(num_files);
        REQUIRE(num_files == 3);

        // Read strings to verify alphabetical sorting
        std::vector<std::string> names;
        for (uint32_t i = 0; i < num_files; ++i) {
            in.seekg(8, std::ios::cur); // Skip offset and size
            names.push_back(read_null_terminated(in));
        }

        // Expected sorted order based on ASCII (A < s < z)
        // Also verify that forward slashes became backslashes
        REQUIRE(names[0] == "A_file.txt");
        REQUIRE(names[1] == "sub\\folder\\file.txt");
        REQUIRE(names[2] == "z_file.txt");
    }
}

TEST_CASE("BigPacker Payload Fidelity and Offset Alignment", "[big_pack][payload]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Payload bytes are packed accurately at their designated offsets") {
        std::string payload1 = "Hello World";
        std::string payload2(1500000, 'B'); // 1.5 MB payload spanning multiple 1 MB chunks

        env.create_dummy_file("file1.txt", payload1);
        env.create_dummy_file("file2.txt", payload2);

        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file));

        std::ifstream in(env.out_file, std::ios::binary);
        in.seekg(8, std::ios::beg);

        uint32_t num_files;
        in.read(reinterpret_cast<char*>(&num_files), 4);
        num_files = lotm::core::from_big_endian(num_files);
        in.seekg(4, std::ios::cur); // Skip header size

        struct ExpectedFile {
            uint32_t offset;
            uint32_t size;
            std::string name;
        };
        std::vector<ExpectedFile> index;

        for (uint32_t i = 0; i < num_files; ++i) {
            ExpectedFile f;
            in.read(reinterpret_cast<char*>(&f.offset), 4);
            in.read(reinterpret_cast<char*>(&f.size), 4);
            f.offset = lotm::core::from_big_endian(f.offset);
            f.size = lotm::core::from_big_endian(f.size);
            f.name = read_null_terminated(in);
            index.push_back(f);
        }

        // Verify payload 1 (file1.txt is alphabetically first)
        REQUIRE(index[0].name == "file1.txt");
        REQUIRE(index[0].size == payload1.size());
        in.seekg(index[0].offset, std::ios::beg);
        std::vector<char> buf1(index[0].size);
        in.read(buf1.data(), static_cast<std::streamsize>(buf1.size()));
        REQUIRE(std::string(buf1.begin(), buf1.end()) == payload1);

        // Verify payload 2 (file2.txt)
        REQUIRE(index[1].name == "file2.txt");
        REQUIRE(index[1].size == payload2.size());
        in.seekg(index[1].offset, std::ios::beg);
        std::vector<char> buf2(index[1].size);
        in.read(buf2.data(), static_cast<std::streamsize>(buf2.size()));
        REQUIRE(std::string(buf2.begin(), buf2.end()) == payload2);
    }
}

TEST_CASE("BigPacker Output Path Handling and Boundary Limits", "[big_pack][limits]") {
    ScopedPackEnv env;

    SECTION("Negative scenario: Archive payload exceeding 4GB format limits throws BigFormatError") {
        std::filesystem::path huge_file = env.src_dir / "large_payload.dat";

        // Allocate a true NTFS sparse 4.1 GB file (~0 bytes on disk) to trigger 32-bit format limit validation
        create_sparse_file(huge_file, 4402341478ULL);

        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, env.out_file), BigFormatError);
    }
}

TEST_CASE("BigPacker Progress Callback Integration", "[big_pack][callback]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Callback is invoked for each file packed") {
        env.create_dummy_file("fileA.txt", "data");
        env.create_dummy_file("sub/fileB.txt", "");

        std::vector<std::string> reported_files;
        auto cb = [&](const ProgressReport& report) -> bool {
            reported_files.emplace_back(report.entry_name);
            REQUIRE(report.bytes_transferred == report.file_size);
            REQUIRE(report.total_archive_size == 4);
            return true;
            };

        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file, cb));

        REQUIRE(reported_files.size() == 2);
        // SAGE sorting puts fileA before sub\fileB
        REQUIRE(reported_files[0] == "fileA.txt");
        REQUIRE(reported_files[1] == "sub\\fileB.txt");
    }

    SECTION("Negative scenario: Returning false from callback cancels packing and cleans up temp file") {
        env.create_dummy_file("fileA.txt", "data");
        auto cancel_cb = [](const ProgressReport&) -> bool {
            return false;
            };

        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, env.out_file, cancel_cb), BigCancelledError);
        REQUIRE_FALSE(std::filesystem::exists(env.out_file));

        std::filesystem::remove(env.src_dir / "fileA.txt");
        env.create_dummy_file("empty.txt", "");
        REQUIRE_THROWS_AS(BigPacker::pack_from_directory(env.src_dir, env.out_file, cancel_cb), BigCancelledError);
        REQUIRE_FALSE(std::filesystem::exists(env.out_file));
    }
}

TEST_CASE("BigPacker Case-Insensitive Deduplication", "[big_pack][dedup]") {
    SECTION("Negative scenario: Duplicate paths differing only by case throw std::invalid_argument") {
        std::vector<lotm::big::detail::PackSourceRecord> entries = {
            { "fake/path/unit.ini", "data\\unit.ini", 100, 0 },
            { "fake/path/UNIT.INI", "data\\UNIT.INI", 100, 0 }
        };

        REQUIRE_THROWS_AS(
            lotm::big::detail::sort_and_validate_entries(entries),
            std::invalid_argument
        );
    }

    SECTION("Positive scenario: Case-distinct unique paths pass validation") {
        std::vector<lotm::big::detail::PackSourceRecord> entries = {
            { "fake/path/armor.ini", "data\\armor.ini", 100, 0 },
            { "fake/path/weapon.ini", "data\\weapon.ini", 100, 0 }
        };

        REQUIRE_NOTHROW(lotm::big::detail::sort_and_validate_entries(entries));
    }
}

TEST_CASE("BigPacker Cumulative Limits and RAII Cleanup", "[big_pack][limits][raii]") {
    ScopedPackEnv env;

    SECTION("Negative scenario: Target output is an existing directory") {
        std::filesystem::create_directories(env.out_file);

        REQUIRE_THROWS_AS(
            BigPacker::pack_from_directory(env.src_dir, env.out_file),
            std::invalid_argument
        );
    }

    SECTION("Negative scenario: Exception in progress callback triggers RAII cleanup") {
        env.create_dummy_file("file.txt", "data");

        auto throwing_cb = [](const ProgressReport&) -> bool {
            throw std::runtime_error("Simulated interrupt");
            };

        REQUIRE_THROWS_AS(
            BigPacker::pack_from_directory(env.src_dir, env.out_file, throwing_cb),
            std::runtime_error
        );

        // Verify the partial archive was deleted by the RAII guard during stack unwind
        REQUIRE_FALSE(std::filesystem::exists(env.out_file));
    }

    SECTION("Negative scenario: Cumulative archive size exceeds 4GB format limit") {
        std::filesystem::path huge1 = env.src_dir / "huge1.dat";
        std::filesystem::path huge2 = env.src_dir / "huge2.dat";

        // Allocate true NTFS sparse ~2.1 GB files (~0 bytes on disk).
        // Individually they pass the single-file 32-bit limit, but their sum overflows 4GB.
        create_sparse_file(huge1, 2200000000ULL);
        create_sparse_file(huge2, 2200000000ULL);

        REQUIRE_THROWS_AS(
            BigPacker::pack_from_directory(env.src_dir, env.out_file),
            BigFormatError
        );
    }
}


TEST_CASE("BigPacker File I/O Error Handling", "[big_pack][io]") {
    ScopedPackEnv env;

    SECTION("Negative scenario: Target output file cannot be created") {
        env.create_dummy_file("test.txt", "data");

        // Create target file as a regular file first
        {
            std::ofstream pre(env.out_file, std::ios::binary);
            pre << "lock placeholder";
        }

        // Lock output file exclusively (_SH_DENYRW)
        // Passes is_directory() but causes std::ofstream to fail opening with BigArchiveError
        {
            lotm::big::testing::ScopedExclusiveFileLock locked_out(env.out_file);
            REQUIRE(locked_out.is_locked());
            REQUIRE_THROWS_AS(
                BigPacker::pack_from_directory(env.src_dir, env.out_file),
                BigArchiveError
            );
        }
        REQUIRE(std::filesystem::exists(env.out_file));
    }

    SECTION("Negative scenario: Source file cannot be read during packing") {
        env.create_dummy_file("locked.txt", "data");

        // Lock the file exclusively using Windows _wfsopen(_SH_DENYRW).
        // This guarantees std::ifstream inside BigPacker will fail to open it.
        {
            lotm::big::testing::ScopedExclusiveFileLock locked_file(env.src_dir / "locked.txt");
            REQUIRE(locked_file.is_locked());
            REQUIRE_THROWS_AS(
                BigPacker::pack_from_directory(env.src_dir, env.out_file),
                BigArchiveError
            );
        }
    }
}

TEST_CASE("BigPacker Golden Master Binary Invariants", "[big_pack][golden]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Serialized header matches authentic SAGE binary layout byte-for-byte") {
        // Controlled single-file payload: 'a.txt' containing 'XYZ' (3 bytes)
        // Header calculations:
        //   Base header: 16 bytes
        //   Entry: 4 (offset) + 4 (size) + 6 ('a.txt\0') = 14 bytes
        //   Padding: 8 bytes ('L219\0\0\0\0')
        //   Header size: 16 + 14 + 8 = 38 bytes (0x00000026)
        //   Total size: 38 + 3 = 41 bytes (0x00000029)
        env.create_dummy_file("a.txt", "XYZ");

        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file));

        std::ifstream in(env.out_file, std::ios::binary);
        REQUIRE(in.is_open());

        std::vector<uint8_t> actual_file((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());

        // Ground-truth Golden Master byte array:
        const std::vector<uint8_t> expected_golden = {
            // 0x00 - Magic "BIG4"
            'B', 'I', 'G', '4',
            // 0x04 - Total size: 41 (0x29) Little-Endian
            0x29, 0x00, 0x00, 0x00,
            // 0x08 - File count: 1 Big-Endian
            0x00, 0x00, 0x00, 0x01,
            // 0x0C - Header size: 38 (0x26) Big-Endian
            0x00, 0x00, 0x00, 0x26,
            // 0x10 - Entry 1 offset: 38 (0x26) Big-Endian
            0x00, 0x00, 0x00, 0x26,
            // 0x14 - Entry 1 size: 3 Big-Endian
            0x00, 0x00, 0x00, 0x03,
            // 0x18 - Entry 1 name: "a.txt\0"
            'a', '.', 't', 'x', 't', 0x00,
            // 0x1E - EA padding: 'L', '2', '1', '9', 0x00, 0x00, 0x00, 0x00
            0x4C, 0x32, 0x31, 0x39, 0x00, 0x00, 0x00, 0x00,
            // 0x26 - Payload: "XYZ"
            'X', 'Y', 'Z'
        };

        REQUIRE(actual_file == expected_golden);
    }
}

TEST_CASE("BigPacker In-Memory Serialization", "[big_pack][memory]") {
    ScopedPackEnv env;

    // Ground-truth Golden Master byte array for 'a.txt' -> 'XYZ':
    const std::vector<uint8_t> expected_golden = {
        'B', 'I', 'G', '4',
        0x29, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x01,
        0x00, 0x00, 0x00, 0x26,
        0x00, 0x00, 0x00, 0x26,
        0x00, 0x00, 0x00, 0x03,
        'a', '.', 't', 'x', 't', 0x00,
        0x4C, 0x32, 0x31, 0x39, 0x00, 0x00, 0x00, 0x00,
        'X', 'Y', 'Z'
    };

    SECTION("Positive scenario: pack_to_memory from directory matches Golden Master and invokes callback") {
        env.create_dummy_file("a.txt", "XYZ");

        std::vector<std::string> reported;
        auto cb = [&](const ProgressReport& report) -> bool {
            reported.emplace_back(report.entry_name);
            return true;
            };

        auto buf = BigPacker::pack_to_memory(env.src_dir, cb);
        REQUIRE(buf == expected_golden);
        REQUIRE(reported.size() == 1);
        REQUIRE(reported[0] == "a.txt");

        // Test BufferAllocator overload
        uint8_t* external_buf = nullptr;
        std::size_t alloc_size = 0;
        BigPacker::pack_to_memory(env.src_dir, [&](std::size_t size) {
            alloc_size = size;
            external_buf = new uint8_t[size];
            return external_buf;
            });
        REQUIRE(alloc_size == expected_golden.size());
        REQUIRE(std::memcmp(external_buf, expected_golden.data(), alloc_size) == 0);
        delete[] external_buf;

        auto cancel_cb = [](const ProgressReport&) -> bool {
            return false;
            };
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(env.src_dir, cancel_cb), BigCancelledError);
    }

    SECTION("Positive scenario: pack_to_memory from directory handles nested paths and zero-byte files") {
        env.create_dummy_file("sub/empty.txt", "");
        auto buf = BigPacker::pack_to_memory(env.src_dir);
        REQUIRE(buf.size() == 16 + 8 + 14 + 8);
    }

    SECTION("Positive scenario: pack_to_memory from memory buffers sorts entries and matches Golden Master") {
        std::vector<std::pair<std::string, std::vector<uint8_t>>> files = {
            { "a.txt",{ 'X', 'Y', 'Z' } }
        };

        std::vector<std::string> reported;
        auto cb = [&](const ProgressReport& report) -> bool {
            reported.emplace_back(report.entry_name);
            return true;
            };

        auto buf = BigPacker::pack_to_memory(files, cb);
        REQUIRE(buf == expected_golden);
        REQUIRE(reported.size() == 1);
        REQUIRE(reported[0] == "a.txt");

        auto cancel_cb = [](const ProgressReport&) -> bool {
            return false;
            };
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(files, cancel_cb), BigCancelledError);
    }

    SECTION("Positive scenario: pack_to_memory from memory buffers normalizes slashes and handles empty payloads") {
        std::vector<std::pair<std::string, std::vector<uint8_t>>> files = {
            { "z/empty.txt",{} },
            { "a/first.txt",{ '1' } }
        };

        std::vector<std::string> reported;
        auto buf = BigPacker::pack_to_memory(files, [&](const ProgressReport& report) -> bool {
            reported.emplace_back(report.entry_name);
            return true;
            });

        REQUIRE(!buf.empty());
        REQUIRE(reported.size() == 2);
        REQUIRE(reported[0] == "a\\first.txt");
        REQUIRE(reported[1] == "z\\empty.txt");
    }

    SECTION("Negative scenario: pack_to_memory rejects empty, duplicate, or malicious entry paths") {
        std::vector<std::pair<std::string, std::vector<uint8_t>>> empty_path_files = {
            { "",{ 'A' } }
        };
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(empty_path_files), std::invalid_argument);

        std::vector<std::pair<std::string, std::vector<uint8_t>>> dup_files = {
            { "data/unit.ini",{ 'A' } },
            { "DATA\\UNIT.INI",{ 'B' } }
        };
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(dup_files), std::invalid_argument);

        std::vector<std::string> malicious_paths = {
            std::string("valid.ini\0injected.ini", 22),
            "../escaped.ini",
            "data\\..\\escaped.ini",
            "\\rooted.ini",
            "data\\trailing\\",
            "data\\\\empty_seg.ini",
            "C:drive_rel.ini",
            "data\\CON .ini",
            "data\\COM1.ini",
            "data\\COM\xC2\xB9.ini",
            "data\\COM\xB2.ini",
            "data\\CLOCK$.ini",
            "data\\bad<char>.ini",
            "data\\trailing_dot."
        };
        for (const auto& bad_path : malicious_paths) {
            std::vector<std::pair<std::string, std::vector<uint8_t>>> bad_files = {
                { bad_path,{ 'A' } }
            };
            REQUIRE_THROWS_AS(BigPacker::pack_to_memory(bad_files), std::invalid_argument);
        }
    }

    SECTION("Negative scenario: pack_to_memory from directory validates missing directory, 4GB limits, and locked files") {
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(env.root_dir / "non_existent"), std::invalid_argument);

        // Locked file check
        env.create_dummy_file("locked.txt", "data");
        {
            lotm::big::testing::ScopedExclusiveFileLock locked_file(env.src_dir / "locked.txt");
            REQUIRE(locked_file.is_locked());
            REQUIRE_THROWS_AS(BigPacker::pack_to_memory(env.src_dir), BigArchiveError);
        }
        std::filesystem::remove(env.src_dir / "locked.txt");

        // Single-file 4GB overflow check
        std::filesystem::path huge_file = env.src_dir / "huge.dat";
        create_sparse_file(huge_file, 4402341478ULL);
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(env.src_dir), BigFormatError);
        std::filesystem::remove(huge_file);

        // Cumulative 4GB overflow check inside finalize_archive_layout
        std::filesystem::path huge1 = env.src_dir / "huge1.dat";
        std::filesystem::path huge2 = env.src_dir / "huge2.dat";
        create_sparse_file(huge1, 2200000000ULL);
        create_sparse_file(huge2, 2200000000ULL);
        REQUIRE_THROWS_AS(BigPacker::pack_to_memory(env.src_dir), BigFormatError);
    }

    SECTION("Negative scenario: BufferAllocator failure throws std::bad_alloc") {
        env.create_dummy_file("test.txt", "data");
        auto failing_allocator = [](std::size_t) -> uint8_t* {
            return nullptr;
            };

        REQUIRE_THROWS_AS(
            BigPacker::pack_to_memory(env.src_dir, failing_allocator),
            std::bad_alloc
        );
    }
}

TEST_CASE("BigPacker Atomic Overwrite Commit", "[big_pack][atomic]") {
    ScopedPackEnv env;

    SECTION("Positive scenario: Overwriting an existing .big archive replaces it atomically with no temp artifacts") {
        {
            std::ofstream pre(env.out_file, std::ios::binary);
            pre << "STALE_ARCHIVE_BYTES";
        }
        env.create_dummy_file("unit.ini", "Health=250");

        REQUIRE_NOTHROW(BigPacker::pack_from_directory(env.src_dir, env.out_file));
        REQUIRE(std::filesystem::exists(env.out_file));

        std::ifstream in(env.out_file, std::ios::binary);
        char magic[5] = { 0 };
        in.read(magic, 4);
        REQUIRE(std::string_view(magic) == "BIG4");

        std::size_t temp_count = 0;
        for (const auto& entry : std::filesystem::directory_iterator(env.root_dir)) {
            if (lotm::core::to_utf8(entry.path().filename()).ends_with(".lotm_tmp")) {
                ++temp_count;
            }
        }
        REQUIRE(temp_count == 0);
    }
}

TEST_CASE("BigPacker Multi-Source Streaming Repack (pack_from_sources)", "[big_pack][sources]") {
    ScopedPackEnv env;

    auto make_archive = [&](const std::string& filename, const std::vector<std::pair<std::string, std::string>>& entries) {
        std::vector<std::pair<std::string, std::vector<uint8_t>>> mem;
        mem.reserve(entries.size());
        for (const auto& [name, body] : entries) {
            mem.emplace_back(name, std::vector<uint8_t>(body.begin(), body.end()));
        }
        auto raw = BigPacker::pack_to_memory(mem);
        const auto dest = env.root_dir / filename;
        std::ofstream out(dest, std::ios::binary);
        out.write(reinterpret_cast<const char*>(raw.data()), static_cast<std::streamsize>(raw.size()));
        return dest;
        };

    const std::string large_slice_payload(1200000, 'S');
    const std::string large_mem_payload(1200000, 'M');

    const auto src1 = make_archive("src1.big", {
        { "data/keep_large.bin", large_slice_payload },
        { "data/empty_slice.txt", "" }
        });
    const auto src2 = make_archive("src2.big", {
        { "art/icon.dds", "DDS_FROM_SRC2" }
        });

    BigArchive arc1(src1);
    BigArchive arc2(src2);
    const auto& large_entry = arc1.resolve("data/keep_large.bin");
    const auto& empty_entry = arc1.resolve("data/empty_slice.txt");
    const auto& icon_entry = arc2.resolve("art/icon.dds");

    SECTION("Positive scenario: Streams mixed archive slices and memory spans with ASCII sorting and L219 padding") {
        std::vector<uint8_t> mem_large(large_mem_payload.begin(), large_mem_payload.end());
        std::vector<uint8_t> mem_empty;

        std::vector<PackSourceItem> items = {
            PackSourceItem::from_memory("z/mem_large.bin", mem_large),
            PackSourceItem::from_memory("z/mem_empty.txt", mem_empty),
            PackSourceItem::from_archive_slice("data/keep_large.bin", src1, large_entry.offset, large_entry.size),
            PackSourceItem::from_archive_slice("data/empty_slice.txt", src1, empty_entry.offset, empty_entry.size),
            PackSourceItem::from_archive_slice("art/icon.dds", src2, icon_entry.offset, icon_entry.size)
        };

        std::vector<std::string> reported;
        REQUIRE_NOTHROW(BigPacker::pack_from_sources(items, env.out_file, [&](const ProgressReport& report) -> bool {
            reported.push_back(report.entry_name);
            return true;
            }));

        REQUIRE(reported.size() >= 7);
        REQUIRE(reported.front() == "art\\icon.dds");

        BigArchive repacked(env.out_file);
        const auto entries = repacked.get_entries();
        REQUIRE(entries.size() == 5);
        REQUIRE(entries[0].name == "art\\icon.dds");
        REQUIRE(entries[1].name == "data\\empty_slice.txt");
        REQUIRE(entries[2].name == "data\\keep_large.bin");
        REQUIRE(entries[3].name == "z\\mem_empty.txt");
        REQUIRE(entries[4].name == "z\\mem_large.bin");

        auto got_icon = repacked.read_entry("art/icon.dds");
        REQUIRE(std::string(got_icon.begin(), got_icon.end()) == "DDS_FROM_SRC2");
        auto got_slice = repacked.read_entry("data/keep_large.bin");
        REQUIRE(std::string(got_slice.begin(), got_slice.end()) == large_slice_payload);
        auto got_mem = repacked.read_entry("z/mem_large.bin");
        REQUIRE(std::string(got_mem.begin(), got_mem.end()) == large_mem_payload);
        REQUIRE(repacked.read_entry("data/empty_slice.txt").empty());
        REQUIRE(repacked.read_entry("z/mem_empty.txt").empty());
    }

    SECTION("Negative scenarios: Validation, self-overwrite, bounds, missing/locked source, and cancellation") {
        std::vector<uint8_t> one_byte = { 'X' };

        // Empty entry name
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources({ PackSourceItem::from_memory("", one_byte) }, env.out_file),
            std::invalid_argument
        );

        // Empty archive path
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources({ PackSourceItem::from_archive_slice("a.txt", {}, 0, 1) }, env.out_file),
            std::invalid_argument
        );

        // Self-overwrite rejection
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("art/icon.dds", src2, icon_entry.offset, icon_entry.size) },
                src2
            ),
            std::invalid_argument
        );

        // Missing source archive
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("a.txt", env.root_dir / "missing.big", 0, 1) },
                env.out_file
            ),
            BigArchiveError
        );

        // Out-of-bounds archive slice and 32-bit offset+size wrap-around
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("art/icon.dds", src2, 999999u, 10u) },
                env.out_file
            ),
            BigFormatError
        );
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("art/icon.dds", src2, 0xFFFFFFF0u, 0x20u) },
                env.out_file
            ),
            BigFormatError
        );

        // Cumulative >4 GiB overflow across slices from a sparse archive file
        const std::filesystem::path sparse_src = env.root_dir / "sparse_src.big";
        create_sparse_file(sparse_src, 2200000000ULL);
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                {
                    PackSourceItem::from_archive_slice("a.bin", sparse_src, 0u, 2200000000u),
                    PackSourceItem::from_archive_slice("b.bin", sparse_src, 0u, 2200000000u)
                },
                env.out_file
            ),
            BigFormatError
        );

        // Locked source archive
        {
            lotm::big::testing::ScopedExclusiveFileLock locked_src(src2);
            REQUIRE(locked_src.is_locked());
            REQUIRE_THROWS_AS(
                BigPacker::pack_from_sources(
                    { PackSourceItem::from_archive_slice("art/icon.dds", src2, icon_entry.offset, icon_entry.size) },
                    env.out_file
                ),
                BigArchiveError
            );
        }

        // Cancellation across slice, zero-byte slice, memory, and zero-byte memory items
        auto cancel_cb = [](const ProgressReport&) -> bool { return false; };
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("art/icon.dds", src2, icon_entry.offset, icon_entry.size) },
                env.out_file,
                cancel_cb
            ),
            BigCancelledError
        );
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_archive_slice("data/empty_slice.txt", src1, empty_entry.offset, 0) },
                env.out_file,
                cancel_cb
            ),
            BigCancelledError
        );
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_memory("m.txt", one_byte) },
                env.out_file,
                cancel_cb
            ),
            BigCancelledError
        );
        std::vector<uint8_t> empty_vec;
        REQUIRE_THROWS_AS(
            BigPacker::pack_from_sources(
                { PackSourceItem::from_memory("empty.txt", empty_vec) },
                env.out_file,
                cancel_cb
            ),
            BigCancelledError
        );
        REQUIRE_FALSE(std::filesystem::exists(env.out_file));
    }
}
