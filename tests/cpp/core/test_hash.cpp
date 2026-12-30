/**
 * @file tests/cpp/core/test_hash.cpp
 * @brief Unit tests for lotm::core XXH3-64 buffer, streaming file, and incremental hashing utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/exceptions.hpp>
#include <core/hash.hpp>
#include <core/path_utils.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <span>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

// Windows specific. Change for POSIX
#include <share.h>
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>

using namespace lotm::core;

namespace {

    class ScopedHashTempDir {
    public:
        ScopedHashTempDir() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name =
                "lotm_hash_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_ = std::filesystem::temp_directory_path() / dir_name;
            std::filesystem::create_directories(root_);
        }

        ~ScopedHashTempDir() {
            std::error_code ec;
            std::filesystem::remove_all(std::filesystem::path(L"\\\\?\\" + root_.native()), ec);
            std::filesystem::remove_all(root_, ec);
        }

        ScopedHashTempDir(const ScopedHashTempDir&) = delete;
        ScopedHashTempDir& operator=(const ScopedHashTempDir&) = delete;

        [[nodiscard]] const std::filesystem::path& root() const noexcept { return root_; }

        [[nodiscard]] std::filesystem::path write_bytes(
            std::string_view rel_utf8,
            std::span<const std::byte> bytes
        ) const {
            std::filesystem::path full_path = root_ / utf8_to_path(rel_utf8);
            full_path.make_preferred();
            const std::filesystem::path ext_parent(L"\\\\?\\" + full_path.parent_path().native());
            std::filesystem::create_directories(ext_parent);
            const std::filesystem::path ext_file(L"\\\\?\\" + full_path.native());
            std::ofstream out(ext_file, std::ios::binary);
            REQUIRE(out.is_open());
            if (!bytes.empty()) {
                out.write(
                    reinterpret_cast<const char*>(bytes.data()),
                    static_cast<std::streamsize>(bytes.size())
                );
            }
            out.close();
            REQUIRE(out.good());
            return full_path;
        }

    private:
        std::filesystem::path root_;
    };

    class ScopedHashFileLock {
    public:
        explicit ScopedHashFileLock(const std::filesystem::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedHashFileLock() {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedHashFileLock(const ScopedHashFileLock&) = delete;
        ScopedHashFileLock& operator=(const ScopedHashFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

    [[nodiscard]] std::vector<std::byte> make_pattern_bytes(std::size_t length) {
        std::vector<std::byte> out(length);
        for (std::size_t i = 0u; i < length; ++i) {
            out[i] = static_cast<std::byte>((i * 131u + 17u) & 0xFFu);
        }
        return out;
    }

    [[nodiscard]] std::span<const std::byte> as_byte_span(std::string_view sv) noexcept {
        return std::as_bytes(std::span<const char>(sv.data(), sv.size()));
    }

} // namespace

TEST_CASE("lotm::core XXH3-64 known vectors and hex formatting", "[core][hash]") {
    SECTION("Reference vectors for empty and short ASCII inputs") {
        constexpr std::uint64_t kEmptyDigest = 0x2d06800538d394c2ULL;
        constexpr std::uint64_t kHelloWorldDigest = 0xd447b1ea40e6988bULL;

        const std::span<const std::byte> empty_span{};
        CHECK(xxh3_64(empty_span) == kEmptyDigest);
        CHECK(format_xxh3_64(kEmptyDigest) == "2d06800538d394c2");

        const auto hw_digest = xxh3_64(as_byte_span("hello world"));
        CHECK(hw_digest == kHelloWorldDigest);
        CHECK(format_xxh3_64(hw_digest) == "d447b1ea40e6988b");
    }

    SECTION("format_xxh3_64 emits zero-padded 16-char lowercase hex") {
        CHECK(format_xxh3_64(0ULL) == "0000000000000000");
        CHECK(format_xxh3_64(0x00000000000000abULL) == "00000000000000ab");
        CHECK(format_xxh3_64(0x0123456789abcdefULL) == "0123456789abcdef");
        CHECK(format_xxh3_64(0xffffffffffffffffULL) == "ffffffffffffffff");
    }
}

TEST_CASE("lotm::core Xxh3_64Hasher incremental state, copy, move, and reset", "[core][hash]") {
    SECTION("Matches one-shot xxh3_64 across all XXH3 length tiers") {
        const std::vector<std::size_t> lengths = {
            0u, 1u, 3u, 4u, 8u, 9u, 16u, 17u, 64u, 128u, 129u, 240u, 241u, 1024u, 65536u
        };
        for (const std::size_t len : lengths) {
            const auto payload = make_pattern_bytes(len);
            const std::uint64_t expected = xxh3_64(payload);

            Xxh3_64Hasher hasher;
            std::size_t offset = 0u;
            std::size_t step = 7u;
            while (offset < payload.size()) {
                const std::size_t chunk = (std::min)(step, payload.size() - offset);
                hasher.update(std::span<const std::byte>(payload.data() + offset, chunk));
                offset += chunk;
                step = (step * 3u) % 509u + 1u;
            }
            CHECK(hasher.digest() == expected);
            CHECK(hasher.hexdigest() == format_xxh3_64(expected));
        }
    }

    SECTION("Non-destructive digest, copy independence, reset, and move semantics") {
        Xxh3_64Hasher base;
        CHECK(base.hexdigest() == "2d06800538d394c2");

        base.update({});
        base.update(as_byte_span("hello"));
        const std::uint64_t mid_digest = base.digest();
        CHECK(mid_digest == xxh3_64(as_byte_span("hello")));

        Xxh3_64Hasher cloned = base.copy();
        base.update(as_byte_span(" world"));
        CHECK(base.hexdigest() == "d447b1ea40e6988b");
        CHECK(cloned.digest() == mid_digest);

        cloned.update(as_byte_span(" there"));
        CHECK(cloned.digest() == xxh3_64(as_byte_span("hello there")));

        Xxh3_64Hasher copy_ctor(base);
        CHECK(copy_ctor.digest() == base.digest());

        Xxh3_64Hasher copy_assign;
        copy_assign = base;
        CHECK(copy_assign.digest() == base.digest());

        Xxh3_64Hasher moved_ctor(std::move(copy_ctor));
        CHECK(moved_ctor.digest() == base.digest());
        // Moved-from state remains safe to inspect, update, reset, and re-assign
        CHECK(copy_ctor.hexdigest() == "2d06800538d394c2");
        copy_ctor.update(as_byte_span("ignored"));
        copy_ctor.reset();
        Xxh3_64Hasher from_moved(copy_ctor);
        CHECK(from_moved.hexdigest() == "2d06800538d394c2");
        copy_assign = copy_ctor;
        CHECK(copy_assign.hexdigest() == "2d06800538d394c2");
        copy_ctor = base;
        CHECK(copy_ctor.digest() == base.digest());

        Xxh3_64Hasher move_assign;
        move_assign = std::move(moved_ctor);
        CHECK(move_assign.digest() == base.digest());

        move_assign.reset();
        CHECK(move_assign.hexdigest() == "2d06800538d394c2");
    }
}

TEST_CASE("lotm::core xxh3_64_file streaming, progress, cancellation, and Win32 error handling", "[core][hash][io]") {
    ScopedHashTempDir temp;

    SECTION("Hashes empty, multi-chunk, UTF-8, already-prefixed, and >MAX_PATH files identically to xxh3_64") {
        const auto empty_path = temp.write_bytes("empty.bin", {});
        std::vector<std::pair<std::uint64_t, std::uint64_t>> empty_events;
        const auto empty_digest = xxh3_64_file(
            empty_path,
            kDefaultHashChunkSize,
            [&](std::uint64_t read_now, std::uint64_t total) {
                empty_events.emplace_back(read_now, total);
            }
        );
        CHECK(format_xxh3_64(empty_digest) == "2d06800538d394c2");
        REQUIRE(empty_events.size() == 1u);
        CHECK(empty_events[0] == std::pair<std::uint64_t, std::uint64_t>{ 0u, 0u });

        const auto payload = make_pattern_bytes(4099u);
        const auto unicode_path = temp.write_bytes("gda\xC5\x84sk/\xC5\xBC\xC3\xB3\xC5\x82\xC4\x87.bin", payload);
        std::vector<std::pair<std::uint64_t, std::uint64_t>> progress_events;
        const auto streamed_digest = xxh3_64_file(
            unicode_path,
            512u,
            [&](std::uint64_t read_now, std::uint64_t total) {
                progress_events.emplace_back(read_now, total);
            }
        );
        CHECK(streamed_digest == xxh3_64(payload));
        REQUIRE(progress_events.size() == 9u);
        CHECK(progress_events.front() == std::pair<std::uint64_t, std::uint64_t>{ 512u, 4099u });
        CHECK(progress_events.back() == std::pair<std::uint64_t, std::uint64_t>{ 4099u, 4099u });

        // Already-prefixed extended path avoids double prefixing
        const std::filesystem::path prefixed_path(L"\\\\?\\" + unicode_path.native());
        CHECK(xxh3_64_file(prefixed_path) == streamed_digest);

        // Path exceeding MAX_PATH (260 chars) succeeds via automatic \\?\ normalization
        const std::string long_rel =
            std::string(70u, 'a') + "/" +
            std::string(70u, 'b') + "/" +
            std::string(70u, 'c') + "/" +
            std::string(70u, 'd') + "/payload.bin";
        const auto long_path = temp.write_bytes(long_rel, payload);
        REQUIRE(long_path.native().size() > 260u);
        CHECK(xxh3_64_file(long_path, 1024u) == streamed_digest);
    }

    SECTION("Validates chunk_size, empty/NUL paths, directories, missing files, and Win32 sharing violations") {
        const auto sample = temp.write_bytes("sample.bin", as_byte_span("hello world"));

        CHECK_THROWS_AS((void)xxh3_64_file(sample, 0u), std::invalid_argument);
        CHECK_THROWS_AS((void)xxh3_64_file(sample, kMaxHashChunkSize + 1u), std::invalid_argument);
        CHECK_THROWS_AS((void)xxh3_64_file(std::filesystem::path{}), std::invalid_argument);
        CHECK_THROWS_AS(
            (void)xxh3_64_file(std::filesystem::path(std::wstring(L"bad\0name", 8u))),
            std::invalid_argument
        );

        try {
            (void)xxh3_64_file(temp.root());
            FAIL("Expected IoError for directory path");
        }
        catch (const IoError& err) {
            CHECK(err.is_directory());
            CHECK(err.win32_error() == 0u);
        }

        // Extended verbatim prefix disables slash normalization, so Win32 fails to resolve '/'
        std::wstring fwd_prefixed = L"\\\\?\\" + sample.native();
        std::replace(fwd_prefixed.begin() + 4, fwd_prefixed.end(), L'\\', L'/');
        try {
            (void)xxh3_64_file(std::filesystem::path(fwd_prefixed));
            FAIL("Expected IoError for \\\\?\\ path with forward slashes");
        }
        catch (const IoError& err) {
            CHECK_FALSE(err.is_directory());
            CHECK((err.win32_error() == ERROR_FILE_NOT_FOUND ||
                err.win32_error() == ERROR_PATH_NOT_FOUND ||
                err.win32_error() == ERROR_INVALID_NAME));
        }

        // File symlink pointing at a directory resolves target attributes (when symlinks are permitted)
        const std::filesystem::path target_dir = temp.root() / "real_dir";
        std::filesystem::create_directories(target_dir);
        const std::filesystem::path link_path = temp.root() / "dir_file_link";
        // Windows specific. Change for POSIX
        const BOOLEAN symlink_ok = CreateSymbolicLinkW(
            link_path.c_str(),
            target_dir.c_str(),
            0x2u /* SYMBOLIC_LINK_FLAG_ALLOW_UNPRIVILEGED_CREATE */
        );
        if (symlink_ok != 0) {
            try {
                (void)xxh3_64_file(link_path);
                FAIL("Expected IoError with is_directory for file symlink to directory");
            }
            catch (const IoError& err) {
                CHECK(err.is_directory());
                CHECK(err.win32_error() == 0u);
            }
            DeleteFileW(link_path.c_str());
        }

        try {
            (void)xxh3_64_file(temp.root() / "does_not_exist.bin");
            FAIL("Expected IoError for missing file");
        }
        catch (const IoError& err) {
            CHECK_FALSE(err.is_directory());
            CHECK(err.win32_error() == ERROR_FILE_NOT_FOUND);
        }

        const auto locked_path = temp.write_bytes("locked.bin", as_byte_span("locked data"));
        ScopedHashFileLock lock{ locked_path };
        REQUIRE(lock.is_locked());
        try {
            (void)xxh3_64_file(locked_path);
            FAIL("Expected IoError with ERROR_SHARING_VIOLATION");
        }
        catch (const IoError& err) {
            CHECK_FALSE(err.is_directory());
            CHECK(err.win32_error() == ERROR_SHARING_VIOLATION);
        }
    }

    SECTION("Cancellation and callback exceptions unwind cleanly without leaking handles") {
        const auto payload = make_pattern_bytes(4096u);
        const auto file_path = temp.write_bytes("cancel.bin", payload);
        const auto empty_path = temp.write_bytes("empty_cancel.bin", {});

        // Pre-open cancellation fires even for missing path
        CHECK_THROWS_AS(
            (void)xxh3_64_file(
                temp.root() / "never_opened.bin",
                kDefaultHashChunkSize,
                {},
                []() { return true; }
            ),
            HashCancelledError
        );

        // Empty-file post-open cancellation fires before on_progress
        int empty_checks = 0;
        bool empty_progress_called = false;
        CHECK_THROWS_AS(
            (void)xxh3_64_file(
                empty_path,
                kDefaultHashChunkSize,
                [&](std::uint64_t, std::uint64_t) { empty_progress_called = true; },
                [&]() { return ++empty_checks >= 2; }
            ),
            HashCancelledError
        );
        CHECK_FALSE(empty_progress_called);

        // Mid-stream cancellation after first chunk
        int chunk_checks = 0;
        CHECK_THROWS_AS(
            (void)xxh3_64_file(
                file_path,
                512u,
                {},
                [&]() { return ++chunk_checks >= 3; }
            ),
            HashCancelledError
        );

        // Arbitrary callback exception unwinds cleanly
        CHECK_THROWS_AS(
            (void)xxh3_64_file(
                file_path,
                512u,
                [](std::uint64_t, std::uint64_t) { throw std::runtime_error("callback boom"); }
            ),
            std::runtime_error
        );

        // Verify no OS handles leaked (files can be removed immediately on Windows)
        std::error_code ec;
        CHECK(std::filesystem::remove(file_path, ec));
        CHECK_FALSE(ec);
        CHECK(std::filesystem::remove(empty_path, ec));
        CHECK_FALSE(ec);
    }
}
