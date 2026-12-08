/**
 * @file tests/cpp/core/test_core_io.cpp
 * @brief Unit tests for lotm::core encoding, MMapFile, SAGE bounds, and StableVector utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/mmap_file.hpp>
#include <core/path_utils.hpp>
#include <core/sage_limits.hpp>
#include <core/stable_vector.hpp>

#include <atomic>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

 // Windows specific. Change for POSIX
#include <share.h>

using namespace lotm::core;

namespace {

    class ScopedCoreTempDir {
    public:
        ScopedCoreTempDir() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name = "lotm_core_io_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_ = std::filesystem::temp_directory_path() / dir_name;
            std::filesystem::create_directories(root_);
        }

        ~ScopedCoreTempDir() {
            std::error_code ec;
            std::filesystem::remove_all(root_, ec);
        }

        ScopedCoreTempDir(const ScopedCoreTempDir&) = delete;
        ScopedCoreTempDir& operator=(const ScopedCoreTempDir&) = delete;

        [[nodiscard]] const std::filesystem::path& root() const noexcept { return root_; }

        [[nodiscard]] std::filesystem::path write_bytes(std::string_view rel_utf8, std::string_view bytes) const {
            const std::filesystem::path full_path = root_ / utf8_to_path(rel_utf8);
            std::filesystem::create_directories(full_path.parent_path());
            std::ofstream out(full_path, std::ios::binary);
            out.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
            out.close();
            return full_path;
        }

    private:
        std::filesystem::path root_;
    };

    class ScopedCoreFileLock {
    public:
        explicit ScopedCoreFileLock(const std::filesystem::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedCoreFileLock() {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedCoreFileLock(const ScopedCoreFileLock&) = delete;
        ScopedCoreFileLock& operator=(const ScopedCoreFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

    struct ItemsHolder : SequenceMixin<ItemsHolder, int> {
        StableVector<int> items{};
    };

    struct EntriesHolder : SequenceMixin<EntriesHolder, std::string> {
        StableVector<std::string> entries{};
    };

} // namespace

TEST_CASE("lotm::core UTF-8 BOM stripping, validation, and CP1252 transcoding", "[core][encoding]") {
    SECTION("Compile-time constexpr BOM stripping and UTF-8 validation") {
        STATIC_REQUIRE(strip_utf8_bom("\xEF\xBB\xBFHello") == "Hello");
        STATIC_REQUIRE(strip_utf8_bom("Hello") == "Hello");
        STATIC_REQUIRE(strip_utf8_bom("\xEF\xBB") == "\xEF\xBB");

        STATIC_REQUIRE(is_valid_utf8(""));
        STATIC_REQUIRE(is_valid_utf8("ASCII 123"));
        STATIC_REQUIRE(is_valid_utf8("\xC3\xA9"));          // 2-byte é
        STATIC_REQUIRE(is_valid_utf8("\xE2\x82\xAC"));      // 3-byte €
        STATIC_REQUIRE(is_valid_utf8("\xF0\x9F\x97\xA1"));  // 4-byte 🗡

        STATIC_REQUIRE_FALSE(is_valid_utf8("\x80"));                // Unexpected continuation
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xC2"));                // Truncated 2-byte
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xC2\x20"));            // Bad 2-byte continuation
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xE0\xA0"));            // Truncated 3-byte
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xE0\x80\x80"));        // Overlong 3-byte
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xED\xA0\x80"));        // UTF-16 surrogate
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xE1\x20\x80"));        // Bad 3-byte continuation
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xF0\x90\x80"));        // Truncated 4-byte
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xF0\x80\x80\x80"));    // Overlong 4-byte
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xF4\x90\x80\x80"));    // > U+10FFFF
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xF1\x20\x80\x80"));    // Bad 4-byte continuation
        STATIC_REQUIRE_FALSE(is_valid_utf8("\xFF"));                // Invalid lead byte
    }

    SECTION("prepare_utf8_view returns zero-copy slice for valid UTF-8 and transcodes CP1252") {
        const std::string valid_bom = "\xEF\xBB\xBFGondor \xC3\xA9 \xE2\x82\xAC";
        std::string scratch;
        const std::string_view zero_copy = prepare_utf8_view(valid_bom, scratch);
        CHECK(scratch.empty());
        CHECK(zero_copy == "Gondor \xC3\xA9 \xE2\x82\xAC");
        CHECK(zero_copy.data() == valid_bom.data() + 3);

        // Windows-1252: 0x93/0x94 smart quotes (3-byte UTF-8), 0x80 Euro (3-byte), 0x81 C1 (2-byte), 0xE9 é (>= 0xA0)
        const std::string legacy = "\x93H\xE9ro\x94 \x80\x81";
        const std::string_view transcoded = prepare_utf8_view(legacy, scratch);
        CHECK_FALSE(scratch.empty());
        CHECK(transcoded == "\xE2\x80\x9C" "H\xC3\xA9ro" "\xE2\x80\x9D \xE2\x82\xAC\xC2\x81");
        CHECK(cp1252_to_utf8("plain") == "plain");
    }

    SECTION("prepare_utf8_view enforces max_file_size with FileSizeLimitError") {
        std::string scratch;
        CHECK_THROWS_AS(prepare_utf8_view("12345", scratch, 4), FileSizeLimitError);
        CHECK_THROWS_AS(prepare_utf8_view("12345", scratch, 4), CoreError);
        CHECK_NOTHROW(prepare_utf8_view("1234", scratch, 4));
    }
}

TEST_CASE("lotm::core MMapFile lifecycle, UTF-8 paths, and error guards", "[core][mmap]") {
    ScopedCoreTempDir temp;

    SECTION("Maps non-empty, empty, and UTF-8 paths cleanly and supports move semantics") {
        const auto file_a = temp.write_bytes("gda\xC5\x84sk/\xC5\xBC\xC3\xB3\xC5\x82\xC4\x87.txt", "Hello MMap");
        const auto file_b = temp.write_bytes("second.txt", "Second Payload");
        const auto empty_file = temp.write_bytes("empty.txt", "");

        MMapFile mapped_a{ file_a };
        CHECK(mapped_a.size() == 10);
        CHECK_FALSE(mapped_a.empty());
        CHECK(mapped_a.view() == "Hello MMap");

        MMapFile moved_ctor{ std::move(mapped_a) };
        CHECK(mapped_a.empty());
        CHECK(mapped_a.view().empty());
        CHECK(moved_ctor.view() == "Hello MMap");

        MMapFile mapped_b{ file_b };
        CHECK(mapped_b.view() == "Second Payload");
        mapped_b = std::move(moved_ctor);
        CHECK(moved_ctor.empty());
        CHECK(mapped_b.view() == "Hello MMap");

        MMapFile mapped_empty{ empty_file };
        CHECK(mapped_empty.empty());
        CHECK(mapped_empty.size() == 0);
        CHECK(mapped_empty.view().empty());
    }

    SECTION("Throws IoError for missing or locked files and FileSizeLimitError when oversized") {
        CHECK_THROWS_AS(MMapFile(temp.root() / "missing.txt"), IoError);
        CHECK_THROWS_AS(MMapFile(temp.root()), IoError);

        const auto big_file = temp.write_bytes("oversized.txt", "0123456789");
        CHECK_THROWS_AS(MMapFile(big_file, 5), FileSizeLimitError);
        CHECK_NOTHROW(MMapFile(big_file, 10));

        const auto locked_file = temp.write_bytes("locked.txt", "locked payload");
        ScopedCoreFileLock lock{ locked_file };
        REQUIRE(lock.is_locked());
        CHECK_THROWS_AS(MMapFile(locked_file), IoError);
    }
}

TEST_CASE("lotm::core validate_sage_bounds enforces legacy 32-bit limits", "[core][bounds]") {
    const std::string max_name(SAGE_MAX_BLOCK_NAME_LEN, 'N');
    const std::string over_name(SAGE_MAX_BLOCK_NAME_LEN + 1, 'N');
    const std::string max_ident(SAGE_MAX_IDENTIFIER_LEN, 'I');
    const std::string over_ident(SAGE_MAX_IDENTIFIER_LEN + 1, 'I');

    CHECK_NOTHROW(validate_sage_bounds(max_name, max_ident, max_name + " ="));
    CHECK_THROWS_AS(validate_sage_bounds("Name", "", over_name), BoundsError);
    CHECK_THROWS_AS(validate_sage_bounds(over_name, "", "Object"), BoundsError);
    CHECK_THROWS_AS(validate_sage_bounds("Name", over_ident, "Object"), BoundsError);
    CHECK_THROWS_AS(validate_sage_bounds(over_name), CoreError);
}

TEST_CASE("lotm::core StableVector and SequenceMixin address stability and container semantics", "[core][stable_vector]") {
    SECTION("Preserves element pointers across reallocations, replacements, erasures, and moves") {
        StableVector<std::string> vec{ "first", "second" };
        const std::string* first_ptr = &vec.front();
        const std::string* second_ptr = &vec[1];

        for (int i = 0; i < 256; ++i) {
            vec.emplace_back("item_" + std::to_string(i));
        }
        CHECK(&vec.front() == first_ptr);
        CHECK(&vec[1] == second_ptr);
        CHECK(vec.back() == "item_255");

        // Replace and erase keep retired addresses alive while container lives
        vec.replace_at(0, "replaced_first");
        CHECK(*first_ptr == "first");
        CHECK(vec[0] == "replaced_first");

        vec.erase_at(1);
        CHECK(*second_ptr == "second");
        CHECK(vec.size() == 257);

        // Copy, move, assign_from, clear, and equality
        StableVector<std::string> copy_ctor{ vec };
        CHECK(copy_ctor == vec);

        StableVector<std::string> copy_assign;
        copy_assign.push_back("old");
        copy_assign = vec;
        CHECK(copy_assign == vec);

        StableVector<std::string> move_assign;
        move_assign.push_back("temp");
        move_assign = std::move(copy_assign);
        CHECK(move_assign == vec);

        StableVector<std::string> diff_elem{ "alpha", "beta" };
        StableVector<std::string> diff_elem_2{ "alpha", "gamma" };
        CHECK_FALSE(diff_elem == diff_elem_2);
        CHECK_FALSE(diff_elem == vec);

        std::vector<std::string> replacement = { "x", "y", "z" };
        diff_elem.assign_from(replacement);
        REQUIRE(diff_elem.size() == 3);
        CHECK(diff_elem[2] == "z");

        diff_elem.clear();
        CHECK(diff_elem.empty());
    }

    SECTION("extract_ptr_at and insert_ptr_at transfer ownership without retiring and preserve exact addresses") {
        StableVector<std::string> source{ "alpha", "beta", "gamma" };
        StableVector<std::string> dest{ "first", "last" };

        const std::string* beta_ptr = &source[1];
        const std::string* gamma_ptr = &source[2];

        CHECK_THROWS_AS((void)source.extract_ptr_at(3), std::out_of_range);
        CHECK_THROWS_AS((void)source.extract_ptr_at(99), std::out_of_range);

        auto extracted = source.extract_ptr_at(1);
        REQUIRE(extracted != nullptr);
        CHECK(extracted.get() == beta_ptr);
        CHECK(*extracted == "beta");
        REQUIRE(source.size() == 2);
        CHECK(&source[1] == gamma_ptr);

        CHECK_THROWS_AS(dest.insert_ptr_at(0, std::unique_ptr<std::string>{}), std::invalid_argument);

        dest.insert_ptr_at(1, std::move(extracted));
        REQUIRE(dest.size() == 3);
        CHECK(&dest[1] == beta_ptr);
        CHECK(dest[1] == "beta");

        // Clamps out-of-range insert index to size()
        auto extracted_tail = source.extract_ptr_at(1);
        CHECK(extracted_tail.get() == gamma_ptr);
        dest.insert_ptr_at(100, std::move(extracted_tail));
        REQUIRE(dest.size() == 4);
        CHECK(&dest.back() == gamma_ptr);
        CHECK(dest.back() == "gamma");

        // Extracting from empty vector throws std::out_of_range
        StableVector<std::string> empty_vec;
        CHECK_THROWS_AS((void)empty_vec.extract_ptr_at(0), std::out_of_range);

        // move_element handles self-move, forward move, and backward move without changing addresses
        const std::string* first_ptr = &dest[0];
        const std::string* last_ptr = &dest[2];
        dest.move_element(1, 1);
        CHECK(&dest[1] == beta_ptr);
        dest.move_element(0, 2);
        CHECK(&dest[2] == first_ptr);
        CHECK(&dest[0] == beta_ptr);
        CHECK(&dest[1] == last_ptr);
        dest.move_element(2, 0);
        CHECK(&dest[0] == first_ptr);
        CHECK(&dest[1] == beta_ptr);
        CHECK(&dest[2] == last_ptr);

        // Construct from std::vector<T>, reserve, insert_at clamping, and pop_at
        StableVector<std::string> from_vec{ std::vector<std::string>{ "x", "y" } };
        from_vec.reserve(8);
        from_vec.insert_at(50, "z");
        REQUIRE(from_vec.size() == 3);
        CHECK(from_vec[2] == "z");
        const std::string* y_ptr = &from_vec[1];
        const std::string popped = from_vec.pop_at(1);
        CHECK(popped == "y");
        CHECK(*y_ptr == "y");
        REQUIRE(from_vec.size() == 2);
    }

    SECTION("Random-access iterators, reverse iterators, and SequenceMixin over items and entries") {
        ItemsHolder holder;
        holder.append(10);
        holder.append(20);
        holder.append(30);

        const ItemsHolder& const_holder = holder;
        CHECK(const_holder.size() == 3);
        CHECK_FALSE(const_holder.empty());
        CHECK(const_holder[1] == 20);

        auto it = holder.begin();
        auto cit = const_holder.cbegin();
        CHECK((holder.end() - it) == 3);
        CHECK(*(it + 2) == 30);
        CHECK(*(2 + it) == 30);
        CHECK(it[1] == 20);
        it += 2;
        it -= 1;
        CHECK(*it == 20);
        CHECK(*(--it) == 10);
        CHECK(*(it++) == 10);
        CHECK(*it == 20);
        CHECK(*(it--) == 20);
        CHECK(*it == 10);
        CHECK(cit == const_holder.begin());
        CHECK(cit < const_holder.cend());

        std::vector<int> reversed(holder.items.rbegin(), holder.items.rend());
        CHECK(reversed == std::vector<int>{ 30, 20, 10 });
        std::vector<int> creversed(const_holder.items.crbegin(), const_holder.items.crend());
        CHECK(creversed == std::vector<int>{ 30, 20, 10 });

        EntriesHolder eh;
        eh.append("one");
        eh.append("two");
        const EntriesHolder& ceh = eh;
        CHECK(ceh.size() == 2);
        CHECK(ceh[0] == "one");
        CHECK(ceh.entries.front() == "one");
        CHECK(ceh.entries.back() == "two");
    }
}
