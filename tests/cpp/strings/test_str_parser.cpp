/**
 * @file tests/cpp/strings/test_str_parser.cpp
 * @brief Unit tests for flexible <Category>:<Identifier> StrParser, encoding detection/fallback, I/O errors, and error recovery.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/path_utils.hpp>
#include <strings/exceptions.hpp>
#include <strings/str_parser.hpp>

#include <atomic>
#include <chrono>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <span>
#include <string>
#include <string_view>

 // Windows specific. Change for POSIX
#include <share.h>

using namespace lotm::strings;
namespace fs = std::filesystem;

namespace {

    class ScopedStrTempDir {
    public:
        ScopedStrTempDir() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name = "lotm_str_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_ = fs::temp_directory_path() / dir_name;
            fs::create_directories(root_);
        }

        ~ScopedStrTempDir() {
            std::error_code ec;
            fs::remove_all(root_, ec);
        }

        ScopedStrTempDir(const ScopedStrTempDir&) = delete;
        ScopedStrTempDir& operator=(const ScopedStrTempDir&) = delete;

        [[nodiscard]] const fs::path& root() const noexcept { return root_; }

        [[nodiscard]] fs::path write_file(std::string_view rel_utf8, std::string_view content) const {
            const fs::path full_path = root_ / lotm::core::utf8_to_path(rel_utf8);
            fs::create_directories(full_path.parent_path());
            std::ofstream out(full_path, std::ios::binary);
            out.write(content.data(), static_cast<std::streamsize>(content.size()));
            out.close();
            return full_path;
        }

    private:
        fs::path root_;
    };

    class ScopedStrFileLock {
    public:
        explicit ScopedStrFileLock(const fs::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedStrFileLock() {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedStrFileLock(const ScopedStrFileLock&) = delete;
        ScopedStrFileLock& operator=(const ScopedStrFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

    [[nodiscard]] std::string make_utf16_bytes(std::string_view ascii_text, bool big_endian) {
        std::string out;
        out.reserve(2 + ascii_text.size() * 2);
        if (big_endian) {
            out.push_back(static_cast<char>(0xFE));
            out.push_back(static_cast<char>(0xFF));
        }
        else {
            out.push_back(static_cast<char>(0xFF));
            out.push_back(static_cast<char>(0xFE));
        }
        for (const char c : ascii_text) {
            if (big_endian) {
                out.push_back('\0');
                out.push_back(c);
            }
            else {
                out.push_back(c);
                out.push_back('\0');
            }
        }
        return out;
    }

} // namespace

TEST_CASE("StrParser parses arbitrary <Category>:<Identifier> entries, comments, and encodings", "[strings][parser]") {
    ScopedStrTempDir temp;

    SECTION("Parses standard and custom mod categories from disk with comments in all positions") {
        const std::string content =
            "; file header line 1\n"
            "; file header line 2\n"
            "\n"
            "; entry lead comment\n"
            "OBJECT:GondorFighter ; hdr cmt\n"
            "    ; inner block comment\n"
            "    \n"
            "    ; pre-text comment\n"
            "    \"Gondor \\\"Soldiers ; Elite\\\"\" ; text cmt\n"
            "    ; trailing inside entry\n"
            "ENd ; end cmt\n"
            "_Custom_Mod_2 : HeroAbility\n"
            "    \"Custom Category Works\"\n"
            "    Note: inline prose with spaces stays statement\n"
            "    URL:http://example.com\n"
            "    Key:Val = 1\n"
            "End\n"
            "; trailing file comment\n";
        const fs::path str_path = temp.write_file("gda\xC5\x84sk/lotr.str", content);
        const std::string utf8_path = lotm::core::to_utf8(str_path);

        const StrDocument doc = StrParser::parse_file(utf8_path, true);
        CHECK(doc.errors.empty());
        CHECK(doc.source_encoding == "utf-8");
        REQUIRE(doc.entries.size() == 4);
        CHECK(std::holds_alternative<CommentNode>(doc.entries[0]));
        CHECK(std::holds_alternative<StrEntry>(doc.entries[1]));
        CHECK(std::holds_alternative<StrEntry>(doc.entries[2]));
        CHECK(std::holds_alternative<CommentNode>(doc.entries[3]));

        const StrEntry& first = std::get<StrEntry>(doc.entries[1]);
        CHECK(first.category == "OBJECT");
        CHECK(first.identifier == "GondorFighter");
        CHECK(first.comment == "; entry lead comment");
        CHECK(first.header_comment == "; hdr cmt");
        CHECK(first.end_token == "ENd");
        CHECK(first.end_comment == "; end cmt");
        REQUIRE(first.items.size() == 4);

        const StrEntry& custom = std::get<StrEntry>(doc.entries[2]);
        CHECK(custom.category == "_Custom_Mod_2");
        CHECK(custom.identifier == "HeroAbility");
        REQUIRE(custom.items.size() == 4);
    }

    SECTION("parse_buffer detects UTF-8-SIG, Windows-1252, UTF-16LE, UTF-16BE, and empty buffers") {
        const std::string bom_utf8 =
            "\xEF\xBB\xBFOBJECT:Hero\n"
            "    \"H\xC3\xA9ro\"\n"
            "End\n";
        const std::span<const std::uint8_t> bom_utf8_span(
            reinterpret_cast<const std::uint8_t*>(bom_utf8.data()),
            bom_utf8.size()
        );
        const StrDocument doc_utf8_sig = StrParser::parse_buffer("utf8sig.str", bom_utf8_span, true);
        CHECK(doc_utf8_sig.source_encoding == "utf-8-sig");
        CHECK(doc_utf8_sig.get_text("OBJECT:Hero") == "H\xC3\xA9ro");

        const std::string bom_cp1252 =
            "\xEF\xBB\xBFOBJECT:Hero\n"
            "    \"\x93H\xE9ro\x94 \x80\"\n"
            "End\n";
        const std::span<const std::uint8_t> raw_span(
            reinterpret_cast<const std::uint8_t*>(bom_cp1252.data()),
            bom_cp1252.size()
        );
        const StrDocument doc = StrParser::parse_buffer("cp1252.str", raw_span, true);
        CHECK(doc.errors.empty());
        CHECK(doc.source_encoding == "cp1252");
        REQUIRE(doc.entries.size() == 1);
        CHECK(doc.get_text("OBJECT:Hero") == "\xE2\x80\x9C" "H\xC3\xA9ro" "\xE2\x80\x9D \xE2\x82\xAC");

        const std::string utf16le_payload = make_utf16_bytes("OBJECT:Unit\n    \"Sword\"\nEnd\n", false);
        const std::span<const std::uint8_t> le_span(
            reinterpret_cast<const std::uint8_t*>(utf16le_payload.data()),
            utf16le_payload.size()
        );
        const StrDocument doc_le = StrParser::parse_buffer("le.str", le_span, true);
        CHECK(doc_le.source_encoding == "utf-16-le");
        CHECK(doc_le.get_text("OBJECT:Unit") == "Sword");

        const std::string utf16be_payload = make_utf16_bytes("OBJECT:Unit\n    \"Shield\"\nEnd\n", true);
        const std::span<const std::uint8_t> be_span(
            reinterpret_cast<const std::uint8_t*>(utf16be_payload.data()),
            utf16be_payload.size()
        );
        const StrDocument doc_be = StrParser::parse_buffer("be.str", be_span, true);
        CHECK(doc_be.source_encoding == "utf-16-be");
        CHECK(doc_be.get_text("OBJECT:Unit") == "Shield");

        const StrDocument empty_doc = StrParser::parse_buffer("empty.str", {}, true);
        CHECK(empty_doc.empty());
        CHECK(empty_doc.errors.empty());
        CHECK(empty_doc.source_encoding == "utf-8");
    }
}

TEST_CASE("StrParser error diagnostics, panic-mode recovery, I/O errors, and security limits", "[strings][errors]") {
    ScopedStrTempDir temp;

    SECTION("Rejects invalid extension, missing file, locked file, oversized file, and overlong headers") {
        CHECK_THROWS_AS(StrParser::parse_file("bad.ini", false, "OBJECT:Foo\nEnd\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file(lotm::core::to_utf8(temp.root() / "missing.str"), false), StrIoError);

        const fs::path locked = temp.write_file("locked.str", "OBJECT:Unit\n    \"Unit\"\nEnd\n");
        ScopedStrFileLock lock{ locked };
        REQUIRE(lock.is_locked());
        CHECK_THROWS_AS(StrParser::parse_file(lotm::core::to_utf8(locked), false), StrIoError);

        const fs::path oversized = temp.write_file("huge.str", "OBJECT:Unit\nEnd\n");
        fs::resize_file(oversized, MAX_STR_FILE_SIZE + 1);
        CHECK_THROWS_AS(StrParser::parse_file(lotm::core::to_utf8(oversized), false), StrSecurityError);

        const std::string overlong_ident(SAGE_MAX_IDENTIFIER_LEN + 1, 'X');
        CHECK_THROWS_AS(
            StrParser::parse_file("bounds.str", true, "OBJECT:" + overlong_ident + "\nEnd\n"),
            StrSecurityError
        );
    }

    SECTION("Detects missing identifier, unclosed entries, stray End, URLs, and coalesced orphan spans") {
        const std::string malformed =
            "OrphanedLine = 1\n"
            "End\n"
            "URL://not.a.header\n"
            "    \"Still orphaned\"\n"
            "End\n"
            "OBJECT:UnclosedOne\n"
            "    \"Text 1\"\n"
            "GUI:\n"
            "    \"Missing identifier\"\n"
            "TOOLTIP:UnclosedEOF\n"
            "    \"Text 3\"\n"
            "    ; trailing comment inside unclosed\n";

        const StrDocument doc = StrParser::parse_file("broken.str", false, malformed);
        REQUIRE(doc.errors.size() == 7);
        CHECK(doc.errors[0].find("Unexpected statement outside entry") != std::string::npos);
        CHECK(doc.errors[1].find("Unexpected closing keyword 'End'") != std::string::npos);
        CHECK(doc.errors[2].find("broken.str:3-5 (starting with: URL://not.a.header)") != std::string::npos);
        CHECK(doc.errors[3].find("Unclosed entry 'OBJECT:UnclosedOne'") != std::string::npos);
        CHECK(doc.errors[4].find("missing identifier after ':'") != std::string::npos);
        CHECK(doc.errors[5].find("Unclosed entry 'GUI'") != std::string::npos);
        CHECK(doc.errors[6].find("unclosed entry 'TOOLTIP:UnclosedEOF'") != std::string::npos);

        CHECK_THROWS_AS(StrParser::parse_file("broken.str", true, "OrphanedLine\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file("broken.str", true, "End\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file("broken.str", true, "OBJECT:\n    \"Empty\"\nEnd\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file("broken.str", true, "OBJECT:A\nOBJECT:B\nEnd\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file("broken.str", true, "GUI:Unclosed\n\"Unclosed\"\n"), StrParseError);
        CHECK_THROWS_AS(StrParser::parse_file("bare.str", true, "GUI\n    \"Bare\"\nEnd\n"), StrParseError);

        // Leniently parsed unclosed .str entries keep end_token empty and do not fabricate 'End' on print()
        const StrDocument unclosed_doc = StrParser::parse_file(
            "unclosed.str", false, "OBJECT:OpenEntry\n    \"Text\"\n"
        );
        REQUIRE(unclosed_doc.entries.size() == 1);
        const auto& open_entry = std::get<StrEntry>(unclosed_doc.entries[0]);
        CHECK(open_entry.end_token.empty());
        CHECK(open_entry.print() == "OBJECT:OpenEntry\n    \"Text\"\n");
    }

    SECTION("scan_str_for_errors reports clean files, structural errors, and fatal exceptions") {
        const fs::path clean = temp.write_file("clean.str", "OBJECT:Unit\n    \"Unit\"\nEnd\n");
        CHECK(scan_str_for_errors(lotm::core::to_utf8(clean)).empty());

        const fs::path broken = temp.write_file("broken.str", "End\n");
        const auto errs = scan_str_for_errors(lotm::core::to_utf8(broken));
        REQUIRE(errs.size() == 1);
        CHECK(errs[0].find("Unexpected closing keyword") != std::string::npos);

        const auto fatal = scan_str_for_errors(lotm::core::to_utf8(temp.root() / "missing.str"));
        REQUIRE(fatal.size() == 1);
        CHECK(fatal[0].find("Fatal error while processing") != std::string::npos);
    }

    SECTION("StrDocument tracks source_line_ending, has_bom, preserve_trailing_newline, and to_bytes()") {
        const std::string crlf_str =
            "OBJECT:A\r\n"
            "    \"Alpha\"\r\n"
            "End\r\n\r\n"
            "OBJECT:B\r\n"
            "    \"Beta\"\r\n"
            "End";
        const StrDocument doc = StrParser::parse_file("lotr.str", true, crlf_str);
        CHECK(doc.source_encoding == "utf-8");
        CHECK(doc.source_line_ending == lotm::core::LineEnding::CrLf);
        CHECK_FALSE(doc.has_bom);
        CHECK_FALSE(doc.has_trailing_newline);

        // Default print() keeps legacy End\n\n
        CHECK(doc.print().ends_with("End\n\n"));

        // preserve_trailing_newline=true matches original EOF (no trailing newline)
        StrFormatOptions preserve_opts{};
        preserve_opts.preserve_trailing_newline = true;
        CHECK(doc.print(preserve_opts) == "OBJECT:A\n    \"Alpha\"\nEnd\n\nOBJECT:B\n    \"Beta\"\nEnd");

        // to_bytes() preserves CRLF and absent trailing newline
        const auto encoded = doc.to_bytes();
        CHECK(encoded.encoding == "utf-8");
        CHECK(encoded.data == "OBJECT:A\r\n    \"Alpha\"\r\nEnd\r\n\r\nOBJECT:B\r\n    \"Beta\"\r\nEnd");

        // Single trailing newline stays single trailing newline (no End\n\n drift)
        const StrDocument doc_nl = StrParser::parse_file("nl.str", true, "\xEF\xBB\xBFOBJECT:A\n    \"Hi\"\nEnd\n");
        CHECK(doc_nl.has_bom);
        CHECK(doc_nl.has_trailing_newline);
        CHECK(doc_nl.to_bytes().data == "\xEF\xBB\xBFOBJECT:A\n    \"Hi\"\nEnd\n");
        CHECK(doc_nl.to_bytes(std::nullopt, "utf-8").data == "OBJECT:A\n    \"Hi\"\nEnd\n");
    }
}
