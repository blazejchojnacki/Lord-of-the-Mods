/**
 * @file tests/cpp/ini/test_encoding.cpp
 * @brief Unit tests for UTF-8 BOM stripping, UTF-16LE/BE detection, Windows-1252 fallback, and binary spans in lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>
#include <core/path_utils.hpp>
#include "ini/parser.hpp"
#include "test_utils.hpp"
#include <filesystem>
#include <span>
#include <string>
#include <string_view>

using namespace lotm::ini;
using namespace lotm::ini::testing;
namespace fs = std::filesystem;

namespace {

    [[nodiscard]] std::string make_utf16_ini(std::string_view ascii_text, bool big_endian) {
        std::string out;
        out.reserve(2 + ascii_text.size() * 2);
        out.push_back(static_cast<char>(big_endian ? 0xFE : 0xFF));
        out.push_back(static_cast<char>(big_endian ? 0xFF : 0xFE));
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

TEST_CASE("UTF-8 BOM stripping, UTF-16LE/BE, Windows-1252 fallback, and binary span constructor", "[ini][encoding]") {
    TempDirFixture temp;

    SECTION("Strips UTF-8 BOM and detects source_encoding in .ini and .inc files from memory and disk") {
        const std::string bom_ini = "\xEF\xBB\xBFWeapon GondorSword\n    Damage = 40\nEnd\n";
        const fs::path ini_path = temp.write_file("bom_weapon.ini", bom_ini);

        ConstructFile cf_disk{ lotm::core::to_utf8(ini_path), true };
        REQUIRE(cf_disk.size() == 1);
        CHECK(cf_disk.source_encoding == "utf-8-sig");
        CHECK(std::get<ConstructLevel>(cf_disk[0]).delimiter == "Weapon");

        ConstructFile cf_mem{ "bom_mem.ini", true, bom_ini };
        REQUIRE(cf_mem.size() == 1);
        CHECK(cf_mem.source_encoding == "utf-8-sig");

        const fs::path le_path = temp.write_file("le_weapon.ini", make_utf16_ini("Weapon Sword\n    Damage = 25\nEnd\n", false));
        ConstructFile cf_le{ lotm::core::to_utf8(le_path), true };
        REQUIRE(cf_le.size() == 1);
        CHECK(cf_le.source_encoding == "utf-16-le");
        CHECK(cf_le.find_block("Weapon", { "Sword" })->get_value("Damage") == "25");

        const fs::path be_path = temp.write_file("be_weapon.ini", make_utf16_ini("Weapon Bow\n    Damage = 35\nEnd\n", true));
        ConstructFile cf_be{ lotm::core::to_utf8(be_path), true };
        REQUIRE(cf_be.size() == 1);
        CHECK(cf_be.source_encoding == "utf-16-be");
        CHECK(cf_be.find_block("Weapon", { "Bow" })->get_value("Damage") == "35");
    }

    SECTION("ConstructFile std::span<const uint8_t> constructor handles valid UTF-8, Windows-1252, UTF-16, and empty buffers") {
        // 1. Valid multi-byte UTF-8 (2-byte é, 3-byte €, 4-byte 🗡️)
        const std::string valid_utf8 =
            "Weapon EowynSword ; \xC3\xA9 \xE2\x82\xAC \xF0\x9F\x97\xA1\n"
            "    Damage = 50\n"
            "End\n";
        const std::span<const std::uint8_t> utf8_span(
            reinterpret_cast<const std::uint8_t*>(valid_utf8.data()),
            valid_utf8.size()
        );
        ConstructFile cf_utf8{ "utf8.ini", true, utf8_span };
        REQUIRE(cf_utf8.size() == 1);
        CHECK(cf_utf8.source_encoding == "utf-8");
        CHECK(cf_utf8.print().find("\xC3\xA9 \xE2\x82\xAC \xF0\x9F\x97\xA1") != std::string::npos);

        // 2. Windows-1252 bytes: 0x80 (€, 3-byte UTF-8), 0x81 (C1 2-byte UTF-8),
        //    0x93/0x94 (“”, 3-byte UTF-8), 0xE9 (é, >= 0xA0 2-byte UTF-8)
        const std::string cp1252_ini =
            "Weapon HeroSword\n"
            "    DisplayName = \"\x93H\xE9ro\x94 \x80\x81\"\n"
            "End\n";
        const std::span<const std::uint8_t> cp1252_span(
            reinterpret_cast<const std::uint8_t*>(cp1252_ini.data()),
            cp1252_ini.size()
        );
        ConstructFile cf_cp1252{ "cp1252.ini", true, cp1252_span };
        REQUIRE(cf_cp1252.size() == 1);
        CHECK(cf_cp1252.source_encoding == "cp1252");
        const std::string printed = cf_cp1252.print();
        CHECK(printed.find("\xE2\x80\x9C" "H\xC3\xA9ro" "\xE2\x80\x9D \xE2\x82\xAC\xC2\x81") != std::string::npos);

        // 3. Empty buffer span (unnamed, named valid extension, and invalid extension)
        const std::span<const std::uint8_t> empty_span{};
        ConstructFile cf_empty_span{ "", false, empty_span };
        CHECK(cf_empty_span.empty());
        CHECK(cf_empty_span.source_encoding == "utf-8");

        ConstructFile cf_empty_named{ "virtual_empty.ini", true, empty_span };
        CHECK(cf_empty_named.empty());
        CHECK(cf_empty_named.errors.empty());
        CHECK(cf_empty_named.source_encoding == "utf-8");

        CHECK_THROWS_AS(ConstructFile("unsupported.ext", true, empty_span), IniParseError);
        CHECK_THROWS_AS(ConstructFile("moved.str", true, empty_span), IniParseError);
    }

    SECTION("UTF-8 validator rejects malformed, overlong, surrogate, and truncated sequences via CP1252 fallback") {
        const std::vector<std::string> invalid_utf8_samples = {
            "Weapon W ; \xC2",                 // Truncated 2-byte sequence
            "Weapon W ; \xC2\x20",             // Invalid 2-byte continuation
            "Weapon W ; \xE0\xA0",             // Truncated 3-byte sequence
            "Weapon W ; \xE0\x80\x80",         // Overlong 3-byte sequence
            "Weapon W ; \xED\xA0\x80",         // UTF-16 surrogate half (U+D800)
            "Weapon W ; \xE1\x20\x80",         // Invalid 3-byte continuation
            "Weapon W ; \xF0\x90\x80",         // Truncated 4-byte sequence
            "Weapon W ; \xF0\x80\x80\x80",     // Overlong 4-byte sequence
            "Weapon W ; \xF4\x90\x80\x80",     // Above U+10FFFF 4-byte sequence
            "Weapon W ; \xF1\x20\x80\x80"      // Invalid 4-byte continuation
        };

        for (const auto& sample : invalid_utf8_samples) {
            const std::string payload = sample + "\nEnd\n";
            ConstructFile cf{ "fallback.ini", true, payload };
            REQUIRE(cf.size() == 1);
            CHECK(cf.source_encoding == "cp1252");
        }

        const fs::path cp1252_txt = temp.write_file("legacy.txt", "Price: \x80 100 - Cr\xE9" "dits");
        const auto [txt_out, txt_delims] = load_file(lotm::core::to_utf8(cp1252_txt));
        CHECK(txt_out == "Price: \xE2\x82\xAC 100 - Cr\xC3\xA9" "dits");
        CHECK(txt_delims.empty());
    }

    SECTION("ConstructFile tracks source_line_ending, has_bom, preserve_trailing_newline, and to_bytes()") {
        const std::string crlf_bom = "\xEF\xBB\xBFWeapon GondorSword\r\n    Damage = 40\r\nEnd";
        ConstructFile cf{ "sword.ini", true, crlf_bom };
        CHECK(cf.source_encoding == "utf-8-sig");
        CHECK(cf.source_line_ending == lotm::core::LineEnding::CrLf);
        CHECK(cf.has_bom);
        CHECK_FALSE(cf.has_trailing_newline);

        // clone() preserves encoding and line-ending metadata
        const ConstructFile cloned = cf.clone();
        CHECK(cloned.source_line_ending == lotm::core::LineEnding::CrLf);
        CHECK(cloned.has_bom);
        CHECK_FALSE(cloned.has_trailing_newline);

        // Default print() remains backwards-compatible (End\n\n)
        CHECK(cf.print().ends_with("End\n\n"));

        // preserve_trailing_newline=true matches original EOF newline absence
        IniFormatOptions preserve_opts{};
        preserve_opts.preserve_trailing_newline = true;
        CHECK(cf.print(preserve_opts).ends_with("End"));
        CHECK_FALSE(cf.print(preserve_opts).ends_with("End\n"));

        // to_bytes() preserves BOM, CRLF, and absent trailing newline by default
        const auto encoded = cf.to_bytes();
        CHECK(encoded.encoding == "utf-8-sig");
        CHECK(encoded.data == "\xEF\xBB\xBFWeapon GondorSword\r\n    Damage = 40\r\nEnd");

        // Explicitly targeting utf-8 suppresses BOM and LF overrides CRLF
        const auto utf8_lf = cf.to_bytes(std::nullopt, "utf-8", lotm::core::LineEnding::Lf);
        CHECK(utf8_lf.encoding == "utf-8");
        CHECK(utf8_lf.data == "Weapon GondorSword\n    Damage = 40\nEnd");

        // File with single trailing newline keeps single trailing newline under preserve_trailing_newline=true
        ConstructFile cf_nl{ "sword_nl.ini", true, "Weapon A\nEnd\n\nWeapon B\nEnd\n" };
        CHECK(cf_nl.has_trailing_newline);
        const auto nl_bytes = cf_nl.to_bytes();
        CHECK(nl_bytes.data == "Weapon A\nEnd\n\nWeapon B\nEnd\n");
    }
}
