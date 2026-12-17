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

        // Runtime coverage of public constexpr is_valid_utf8()
        const std::vector<std::string> valid_rt = {
            "", "ASCII 123", "\xC3\xA9", "\xE2\x82\xAC", "\xF0\x9F\x97\xA1"
        };
        for (const std::string& sample : valid_rt) {
            CHECK(is_valid_utf8(sample));
        }
        const std::vector<std::string> invalid_rt = {
            "\x80", "\xC2", "\xC2\x20", "\xE0\xA0", "\xE0\x80\x80",
            "\xED\xA0\x80", "\xE1\x20\x80", "\xF0\x90\x80", "\xF0\x80\x80\x80",
            "\xF4\x90\x80\x80", "\xF1\x20\x80\x80", "\xFF"
        };
        for (const std::string& sample : invalid_rt) {
            CHECK_FALSE(is_valid_utf8(sample));
        }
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

    SECTION("parse_encoding_name and parse_line_ending handle aliases, whitespace, and invalid inputs") {
        CHECK(parse_encoding_name("utf-8") == TextEncoding::Utf8);
        CHECK(parse_encoding_name("  UTF_8 \t") == TextEncoding::Utf8);
        CHECK(parse_encoding_name("utf8") == TextEncoding::Utf8);
        CHECK(parse_encoding_name("utf-8-sig") == TextEncoding::Utf8Sig);
        CHECK(parse_encoding_name("UTF8_SIG") == TextEncoding::Utf8Sig);
        CHECK(parse_encoding_name("cp1252") == TextEncoding::Cp1252);
        CHECK(parse_encoding_name("Windows-1252") == TextEncoding::Cp1252);
        CHECK(parse_encoding_name("utf-16-le") == TextEncoding::Utf16Le);
        CHECK(parse_encoding_name("UTF16LE") == TextEncoding::Utf16Le);
        CHECK(parse_encoding_name("utf-16-be") == TextEncoding::Utf16Be);
        CHECK(parse_encoding_name("UTF16_BE") == TextEncoding::Utf16Be);

        CHECK_FALSE(parse_encoding_name("").has_value());
        CHECK_FALSE(parse_encoding_name("   ").has_value());
        CHECK_FALSE(parse_encoding_name("u t f - 8").has_value());
        CHECK_FALSE(parse_encoding_name("latin-1").has_value());
        CHECK_FALSE(parse_encoding_name("utf-32-little-endian").has_value());

        STATIC_REQUIRE(parse_line_ending("\n") == LineEnding::Lf);
        STATIC_REQUIRE(parse_line_ending("\r\n") == LineEnding::CrLf);
        STATIC_REQUIRE_FALSE(parse_line_ending("\r").has_value());
        STATIC_REQUIRE_FALSE(parse_line_ending("crlf").has_value());
        STATIC_REQUIRE(line_ending_str(LineEnding::Lf) == "\n");
        STATIC_REQUIRE(line_ending_str(LineEnding::CrLf) == "\r\n");
    }

    SECTION("prepare_utf8_view detects line endings, BOM, and trailing newlines in a single pass") {
        std::string scratch;
        SourceTextMetadata meta{};

        // Empty input defaults to Lf, no BOM, no trailing newline
        CHECK(prepare_utf8_view("", scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta).empty());
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf8, LineEnding::Lf, false, false });

        // Dominant CRLF vs LF, ties, and missing trailing newline
        (void)prepare_utf8_view("a\r\nb\r\nc", scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf8, LineEnding::CrLf, false, false });

        (void)prepare_utf8_view("a\nb\nc\r\n", scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf8, LineEnding::Lf, false, true });

        (void)prepare_utf8_view("a\r\nb\n", scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf8, LineEnding::CrLf, false, true });

        // UTF-8 BOM + valid UTF-8 stays zero-copy and sets has_bom=true
        const std::string utf8_bom_crlf = "\xEF\xBB\xBF\xC3\xA9\r\n\xE2\x82\xAC\r\n\xF0\x9F\x97\xA1\r\n";
        scratch.clear();
        const std::string_view bom_view = prepare_utf8_view(utf8_bom_crlf, scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(scratch.empty());
        CHECK(bom_view.data() == utf8_bom_crlf.data() + 3);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf8Sig, LineEnding::CrLf, true, true });

        // UTF-8 BOM + invalid UTF-8 falls back to CP1252 while preserving has_bom=true
        const std::string bom_cp1252 = "\xEF\xBB\xBF\x93Test\x94\r\nLine2\n";
        (void)prepare_utf8_view(bom_cp1252, scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Cp1252, LineEnding::CrLf, true, true });

        // UTF-16LE with CRLF, surrogate pair, unpaired surrogates, and odd trailing byte
        std::string utf16_le = "\xFF\xFE";
        utf16_le.append("A\0\r\0\n\0", 6);
        utf16_le.append("\x3D\xD8\xE1\xDD", 4); // U+1F5E1 (🗡)
        utf16_le.append("\x00\xD8\x41\x00", 4); // Unpaired high surrogate + 'A'
        utf16_le.append("\x00\xDC", 2);         // Unpaired low surrogate
        utf16_le.push_back('\x42');             // Trailing odd byte -> U+FFFD
        const std::string_view le_view = prepare_utf8_view(utf16_le, scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf16Le, LineEnding::CrLf, true, false });
        CHECK(le_view.find("\xF0\x9F\x97\xA1") != std::string_view::npos);
        CHECK(le_view.find("\xEF\xBF\xBD") != std::string_view::npos);

        // UTF-16BE with LF
        std::string utf16_be = "\xFE\xFF";
        utf16_be.append("\0A\0\n\0B\0\n", 8);
        const std::string_view be_view = prepare_utf8_view(utf16_be, scratch, MAX_TEXT_FILE_SIZE, nullptr, &meta);
        CHECK(be_view == "A\nB\n");
        CHECK(meta == SourceTextMetadata{ TextEncoding::Utf16Be, LineEnding::Lf, true, true });
    }

    SECTION("encode_text covers all 5 codecs, BOM suppression, line endings, strict errors, and UTF-8 fallback") {
        // Preserve UTF-8-SIG BOM by default, suppress when explicitly targeting utf-8
        const SourceTextMetadata bom_crlf{ TextEncoding::Utf8Sig, LineEnding::CrLf, true, true };
        const EncodeResult preserved = encode_text("A\nB\n", bom_crlf);
        CHECK(preserved.encoding == "utf-8-sig");
        CHECK_FALSE(preserved.fell_back_to_utf8);
        CHECK_FALSE(preserved.warning.has_value());
        CHECK(preserved.data == "\xEF\xBB\xBF" "A\r\nB\r\n");

        const EncodeResult suppressed = encode_text("A\r\nB\n", bom_crlf, "utf-8", LineEnding::Lf);
        CHECK(suppressed.encoding == "utf-8");
        CHECK(suppressed.data == "A\nB\n");

        // SourceTextMetadata(Utf8, has_bom=true) promotes to utf-8-sig when encoding override is omitted
        const SourceTextMetadata promoted_meta{ TextEncoding::Utf8, LineEnding::Lf, true, true };
        const EncodeResult promoted = encode_text("Hi\n", promoted_meta);
        CHECK(promoted.encoding == "utf-8-sig");
        CHECK(promoted.data == "\xEF\xBB\xBF" "Hi\n");

        // normalize_newlines=false preserves mixed CRLF/LF verbatim
        const EncodeResult verbatim = encode_text("A\r\nB\n", SourceTextMetadata{}, "utf-8", std::nullopt, true, "", false);
        CHECK(verbatim.data == "A\r\nB\n");

        // Already-CRLF input is not doubled when targeting CrLf
        const EncodeResult no_double = encode_text("A\r\nB\n", SourceTextMetadata{}, "utf-8", LineEnding::CrLf);
        CHECK(no_double.data == "A\r\nB\r\n");

        // CP1252 valid roundtrip including 0x80..0x9F (€, “”, —, Ÿ) and 0xA0..0xFF (é)
        const std::string cp1252_text = "\xE2\x80\x9C" "H\xC3\xA9ro\xE2\x80\x9D \xE2\x82\xAC\xC5\xB8\n";
        const EncodeResult cp_ok = encode_text(cp1252_text, SourceTextMetadata{}, "cp1252", LineEnding::Lf);
        CHECK(cp_ok.encoding == "cp1252");
        CHECK(cp_ok.data == "\x93H\xE9ro\x94 \x80\x9F\n");

        // CP1252 rejects undefined C1 code points (U+0081) and non-CP1252 Unicode (U+0142 ł)
        CHECK_THROWS_AS(encode_text("\xC2\x81", SourceTextMetadata{}, "cp1252", LineEnding::Lf, true, "c1.ini"), EncodingError);
        CHECK_THROWS_AS(encode_text("\xC5\x82", SourceTextMetadata{}, "cp1252", LineEnding::Lf, true, "pl.ini"), EncodingError);
        CHECK_THROWS_AS(encode_text("\xC5\x82", SourceTextMetadata{}, "cp1252", LineEnding::Lf, true, "pl.ini"), CoreError);

        // Non-strict CP1252 falls back to UTF-8 with warning
        const EncodeResult cp_fb = encode_text("Krak\xC3\xB3w \xC5\x81\xC3\xB3" "d\xC5\xBA\n", SourceTextMetadata{}, "cp1252", LineEnding::Lf, false, "city.str");
        CHECK(cp_fb.fell_back_to_utf8);
        CHECK(cp_fb.encoding == "utf-8");
        REQUIRE(cp_fb.warning.has_value());
        CHECK(cp_fb.warning->find("city.str") != std::string::npos);
        CHECK(cp_fb.warning->find("U+0141") != std::string::npos);
        CHECK(cp_fb.data == "Krak\xC3\xB3w \xC5\x81\xC3\xB3" "d\xC5\xBA\n");

        // UTF-16LE and UTF-16BE with BMP + surrogate pair (U+1F5E1)
        const std::string emoji_text = "A\xC3\xA9\xF0\x9F\x97\xA1\n";
        const EncodeResult u16le = encode_text(emoji_text, SourceTextMetadata{}, "utf-16-le", LineEnding::Lf);
        CHECK(u16le.encoding == "utf-16-le");
        REQUIRE(u16le.data.size() >= 2);
        CHECK(static_cast<unsigned char>(u16le.data[0]) == 0xFF);
        CHECK(static_cast<unsigned char>(u16le.data[1]) == 0xFE);
        std::string scratch_roundtrip;
        CHECK(prepare_utf8_view(u16le.data, scratch_roundtrip) == emoji_text);

        const EncodeResult u16be = encode_text(emoji_text, SourceTextMetadata{}, "utf-16-be", LineEnding::CrLf);
        CHECK(u16be.encoding == "utf-16-be");
        REQUIRE(u16be.data.size() >= 2);
        CHECK(static_cast<unsigned char>(u16be.data[0]) == 0xFE);
        CHECK(static_cast<unsigned char>(u16be.data[1]) == 0xFF);
        CHECK(prepare_utf8_view(u16be.data, scratch_roundtrip) == "A\xC3\xA9\xF0\x9F\x97\xA1\r\n");

        // Unsupported encoding always throws EncodingError even when strict_encoding=false
        CHECK_THROWS_AS(encode_text("abc", SourceTextMetadata{}, "shift_jis", std::nullopt, false), EncodingError);

        // Invalid UTF-8 input rejected across all codecs
        const std::string bad_utf8 = "ok\xFF";
        CHECK_THROWS_AS(encode_text(bad_utf8, SourceTextMetadata{}, "utf-8"), EncodingError);
        CHECK_THROWS_AS(encode_text(bad_utf8, SourceTextMetadata{}, "utf-8-sig"), EncodingError);
        CHECK_THROWS_AS(encode_text(bad_utf8, SourceTextMetadata{}, "cp1252", LineEnding::Lf, false), EncodingError);
        CHECK_THROWS_AS(encode_text(bad_utf8, SourceTextMetadata{}, "utf-16-le"), EncodingError);
        CHECK_THROWS_AS(encode_text(bad_utf8, SourceTextMetadata{}, "utf-16-be"), EncodingError);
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
