/**
 * @file tests/cpp/core/test_path_utils.cpp
 * @brief Unit tests for lotm::core UTF-8 path conversion, glob/wildcard matching, encoding detection, StableVector, and NTFS security helpers.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/encoding.hpp>
#include <core/exceptions.hpp>
#include <core/path_utils.hpp>
#include <core/stable_vector.hpp>
#include <core/string_utils.hpp>

#include <filesystem>
#include <string>
#include <string_view>
#include <vector>

using namespace lotm::core;

TEST_CASE("ASCII character classification, case conversion, trimming, and comparisons", "[core][string_utils]") {
    SECTION("Compile-time constexpr character and string_view helpers") {
        STATIC_REQUIRE(is_ascii_space(' '));
        STATIC_REQUIRE(is_ascii_space('\t'));
        STATIC_REQUIRE(is_ascii_space('\r'));
        STATIC_REQUIRE(is_ascii_space('\n'));
        STATIC_REQUIRE(is_ascii_space('\v'));
        STATIC_REQUIRE(is_ascii_space('\f'));
        STATIC_REQUIRE_FALSE(is_ascii_space('A'));

        STATIC_REQUIRE(is_ascii_alpha('A'));
        STATIC_REQUIRE(is_ascii_alpha('Z'));
        STATIC_REQUIRE(is_ascii_alpha('a'));
        STATIC_REQUIRE(is_ascii_alpha('z'));
        STATIC_REQUIRE_FALSE(is_ascii_alpha('0'));
        STATIC_REQUIRE_FALSE(is_ascii_alpha('_'));

        STATIC_REQUIRE(is_ascii_digit('0'));
        STATIC_REQUIRE(is_ascii_digit('9'));
        STATIC_REQUIRE_FALSE(is_ascii_digit('a'));
        STATIC_REQUIRE_FALSE(is_ascii_digit('_'));

        STATIC_REQUIRE(to_lower_ascii_char('A') == 'a');
        STATIC_REQUIRE(to_lower_ascii_char('Z') == 'z');
        STATIC_REQUIRE(to_lower_ascii_char('a') == 'a');
        STATIC_REQUIRE(to_lower_ascii_char('5') == '5');

        STATIC_REQUIRE(to_upper_ascii_char('a') == 'A');
        STATIC_REQUIRE(to_upper_ascii_char('z') == 'Z');
        STATIC_REQUIRE(to_upper_ascii_char('A') == 'A');
        STATIC_REQUIRE(to_upper_ascii_char('5') == '5');

        STATIC_REQUIRE(lstrip_view(" \t\r\nHello ") == "Hello ");
        STATIC_REQUIRE(rstrip_view(" Hello \t\r\n") == " Hello");
        STATIC_REQUIRE(trim_view(" \t\r\nHello World\v\f ") == "Hello World");
        STATIC_REQUIRE(trim_view("   \t\r\n ") == "");

        STATIC_REQUIRE(iequals_ascii("GondorFighter", "gondorfighter"));
        STATIC_REQUIRE_FALSE(iequals_ascii("Gondor", "GondorFighter"));
        STATIC_REQUIRE_FALSE(iequals_ascii("Gondor", "Mordor"));

        STATIC_REQUIRE(ends_with_ci("data/ini/weapon.INI", ".ini"));
        STATIC_REQUIRE(ends_with_ci("lotr.str", ".STR"));
        STATIC_REQUIRE_FALSE(ends_with_ci(".in", ".ini"));
        STATIC_REQUIRE_FALSE(ends_with_ci("weapon.inc", ".ini"));

        STATIC_REQUIRE(matches_wildcard_ci("ModuleTag_01", "moduletag_*"));
        STATIC_REQUIRE(matches_wildcard_ci("ModuleTag_01", "ModuleTag_??"));
        STATIC_REQUIRE(matches_wildcard_ci("GondorHero", "*hero**"));
        STATIC_REQUIRE(matches_wildcard_ci("", "*"));
        STATIC_REQUIRE_FALSE(matches_wildcard_ci("ModuleTag_01", "ModuleTag_?"));
        STATIC_REQUIRE_FALSE(matches_wildcard_ci("Gondor/Hero", "Gondor\\Hero"));
    }

    SECTION("Runtime to_lower_ascii and matches_wildcard_ci checks") {
        REQUIRE(to_lower_ascii("Data\\INI\\Weapon_01.INI") == "data\\ini\\weapon_01.ini");
        REQUIRE(to_lower_ascii("") == "");
        REQUIRE(matches_wildcard_ci("W3DScriptedModelDraw", "w3d*draw"));
        REQUIRE_FALSE(matches_wildcard_ci("W3DScriptedModelDraw", "w3d*body"));
    }
}

TEST_CASE("TextEncoding detection, UTF-16LE/BE decoding, and size limits", "[core][encoding]") {
    SECTION("encoding_name maps every TextEncoding enumerator") {
        STATIC_REQUIRE(encoding_name(TextEncoding::Utf8) == "utf-8");
        STATIC_REQUIRE(encoding_name(TextEncoding::Utf8Sig) == "utf-8-sig");
        STATIC_REQUIRE(encoding_name(TextEncoding::Cp1252) == "cp1252");
        STATIC_REQUIRE(encoding_name(TextEncoding::Utf16Le) == "utf-16-le");
        STATIC_REQUIRE(encoding_name(TextEncoding::Utf16Be) == "utf-16-be");

        CHECK(encoding_name(TextEncoding::Utf8) == "utf-8");
        CHECK(encoding_name(TextEncoding::Utf8Sig) == "utf-8-sig");
        CHECK(encoding_name(TextEncoding::Cp1252) == "cp1252");
        CHECK(encoding_name(TextEncoding::Utf16Le) == "utf-16-le");
        CHECK(encoding_name(TextEncoding::Utf16Be) == "utf-16-be");
    }

    SECTION("prepare_utf8_view detects UTF-8, UTF-8-SIG, CP1252, UTF-16LE, and UTF-16BE") {
        std::string storage;
        TextEncoding enc = TextEncoding::Utf8;

        const std::string_view plain = prepare_utf8_view("Plain ASCII", storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(plain == "Plain ASCII");
        CHECK(enc == TextEncoding::Utf8);

        storage.clear();
        const std::string_view bom_utf8 = prepare_utf8_view("\xEF\xBB\xBF" "H\xC3\xA9ro", storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(bom_utf8 == "H\xC3\xA9ro");
        CHECK(enc == TextEncoding::Utf8Sig);

        storage.clear();
        const std::string_view bom_cp1252 = prepare_utf8_view("\xEF\xBB\xBF\x93H\xE9ro\x94", storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(bom_cp1252 == "\xE2\x80\x9C" "H\xC3\xA9ro" "\xE2\x80\x9D");
        CHECK(enc == TextEncoding::Cp1252);

        storage.clear();
        const std::string_view raw_cp1252 = prepare_utf8_view("Price \x80 10", storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(raw_cp1252 == "Price \xE2\x82\xAC 10");
        CHECK(enc == TextEncoding::Cp1252);

        // UTF-16LE BOM + ASCII 'A', U+00E9 (é), U+20AC (€), U+1F5E1 (surrogate pair)
        const std::string utf16le_bytes(
            "\xFF\xFE"
            "A\x00"
            "\xE9\x00"
            "\xAC\x20"
            "\x3D\xD8\xE1\xDD",
            12
        );
        storage.clear();
        const std::string_view from_le = prepare_utf8_view(utf16le_bytes, storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(enc == TextEncoding::Utf16Le);
        CHECK(from_le == "A\xC3\xA9\xE2\x82\xAC\xF0\x9F\x97\xA1");

        // UTF-16BE BOM + ASCII 'A', U+00E9 (é), U+20AC (€), U+1F5E1 (surrogate pair)
        const std::string utf16be_bytes(
            "\xFE\xFF"
            "\x00" "A"
            "\x00\xE9"
            "\x20\xAC"
            "\xD8\x3D\xDD\xE1",
            12
        );
        storage.clear();
        const std::string_view from_be = prepare_utf8_view(utf16be_bytes, storage, MAX_TEXT_FILE_SIZE, &enc);
        CHECK(enc == TextEncoding::Utf16Be);
        CHECK(from_be == "A\xC3\xA9\xE2\x82\xAC\xF0\x9F\x97\xA1");

        CHECK_THROWS_AS(prepare_utf8_view("oversized", storage, 4, &enc), FileSizeLimitError);
    }

    SECTION("utf16_to_utf8 replaces lone surrogates and trailing odd bytes with U+FFFD") {
        // Lone high surrogate followed by 'A', lone low surrogate, trailing lone high surrogate + odd byte
        const std::string malformed_le(
            "\x3D\xD8" "A\x00"
            "\xE1\xDD"
            "\x3D\xD8"
            "Z",
            9
        );
        const std::string decoded = utf16_to_utf8(malformed_le, false);
        CHECK(decoded == "\xEF\xBF\xBD" "A" "\xEF\xBF\xBD\xEF\xBF\xBD\xEF\xBF\xBD");
    }
}

TEST_CASE("StableVector positional mutations preserve element addresses and retire safely", "[core][stable_vector]") {
    StableVector<std::string> vec;
    vec.push_back("A");
    vec.push_back("B");
    vec.push_back("C");

    const std::string* ptr_a = &vec[0];
    const std::string* ptr_b = &vec[1];
    const std::string* ptr_c = &vec[2];

    // insert_at at front, middle, and clamped past end without invalidating existing pointers
    vec.insert_at(0, "Start");
    vec.insert_at(2, "Mid");
    vec.insert_at(999, "End");
    REQUIRE(vec.size() == 6);
    CHECK(vec[0] == "Start");
    CHECK(vec[1] == "A");
    CHECK(vec[2] == "Mid");
    CHECK(vec[3] == "B");
    CHECK(vec[4] == "C");
    CHECK(vec[5] == "End");
    CHECK(&vec[1] == ptr_a);
    CHECK(&vec[3] == ptr_b);
    CHECK(&vec[4] == ptr_c);

    // move_element preserves exact pointer identity across no-op, forward, and backward moves
    vec.move_element(1, 1);
    CHECK(&vec[1] == ptr_a);

    vec.move_element(1, 4);
    CHECK(vec[4] == "A");
    CHECK(&vec[4] == ptr_a);
    CHECK(&vec[2] == ptr_b);
    CHECK(&vec[3] == ptr_c);

    vec.move_element(4, 0);
    CHECK(vec[0] == "A");
    CHECK(&vec[0] == ptr_a);

    // pop_at returns a detached copy while keeping the retired slot safely readable
    const std::string popped = vec.pop_at(0);
    CHECK(popped == "A");
    CHECK(vec.size() == 5);
    CHECK(*ptr_a == "A");

    vec.clear();
    CHECK(vec.empty());
    CHECK(*ptr_b == "B");
    CHECK(*ptr_c == "C");
}

TEST_CASE("UTF-8 path conversion roundtrip preserves non-ASCII characters", "[core][path_utils]") {
    const std::string utf8_input = "gda\xC5\x84sk/\xC5\xBC\xC3\xB3\xC5\x82\xC4\x87/weapon.ini";
    const std::filesystem::path fs_path = utf8_to_path(utf8_input);
    const std::string roundtrip = to_utf8(fs_path.generic_u8string());

    REQUIRE(roundtrip == utf8_input);
}

TEST_CASE("Virtual path normalization and glob matching", "[core][path_utils][glob]") {
    SECTION("normalize_virtual_path lowercases ASCII and unifies slashes") {
        const char sep = static_cast<char>(std::filesystem::path::preferred_separator);
        const std::string expected = std::string("data") + sep + "ini" + sep + "weapon.ini";
        REQUIRE(normalize_virtual_path("DATA/INI\\Weapon.INI") == expected);
    }

    SECTION("matches_glob handles wildcards, single-char masks, and separator normalization") {
        REQUIRE(matches_glob("data\\ini\\weapon.ini", ""));
        REQUIRE(matches_glob("data\\ini\\weapon.ini", "*"));
        REQUIRE(matches_glob("data\\ini\\weapon.ini", "DATA/ini/*.INI"));
        REQUIRE(matches_glob("art\\textures\\hero01.dds", "art/textures/hero0?.dds"));
        REQUIRE(matches_glob("readme.txt", "readme.txt**"));
        REQUIRE_FALSE(matches_glob("data\\ini\\weapon.ini", "data/ini/*.inc"));
        REQUIRE_FALSE(matches_glob("short.ini", "short.ini.bak"));
    }
}

TEST_CASE("Win32 namespace prefix and drive-relative path detection", "[core][path_utils][security]") {
    SECTION("Win32 and NT namespace prefixes") {
        REQUIRE(has_win32_namespace_prefix("\\\\?\\C:\\file.txt"));
        REQUIRE(has_win32_namespace_prefix("\\\\.\\PhysicalDrive0"));
        REQUIRE(has_win32_namespace_prefix("\\??\\C:\\file.txt"));
        REQUIRE_FALSE(has_win32_namespace_prefix("data\\ini\\weapon.ini"));
        REQUIRE_FALSE(has_win32_namespace_prefix(""));
    }

    SECTION("Drive-relative paths") {
        REQUIRE(is_drive_relative_path("C:file.txt"));
        REQUIRE(is_drive_relative_path("D:..\\escaped.ini"));
        REQUIRE(is_drive_relative_path("C:"));
        REQUIRE_FALSE(is_drive_relative_path("C:\\absolute\\path.txt"));
        REQUIRE_FALSE(is_drive_relative_path("data\\weapon.ini"));
        REQUIRE_FALSE(is_drive_relative_path("a"));
    }
}

TEST_CASE("NTFS component and reserved DOS device validation", "[core][path_utils][security]") {
    SECTION("Rejects empty, dot, trailing space/dot, control chars, and reserved characters") {
        REQUIRE(is_unsafe_ntfs_component(""));
        REQUIRE(is_unsafe_ntfs_component("."));
        REQUIRE(is_unsafe_ntfs_component(".."));
        REQUIRE(is_unsafe_ntfs_component("folder "));
        REQUIRE(is_unsafe_ntfs_component("folder."));
        REQUIRE(is_unsafe_ntfs_component("stream:ads"));
        REQUIRE(is_unsafe_ntfs_component("bad<char>.ini"));
        REQUIRE(is_unsafe_ntfs_component(std::string("ctrl\x07.ini")));
    }

    SECTION("Rejects DOS device names including extensions and superscript digits") {
        REQUIRE(is_unsafe_ntfs_component("CON"));
        REQUIRE(is_unsafe_ntfs_component("con.txt"));
        REQUIRE(is_unsafe_ntfs_component("NUL .ini"));
        REQUIRE(is_unsafe_ntfs_component("CLOCK$.ini"));
        REQUIRE(is_unsafe_ntfs_component("COM1.txt"));
        REQUIRE(is_unsafe_ntfs_component("LPT9"));
        REQUIRE(is_unsafe_ntfs_component("COM\xB2.ini"));
        REQUIRE(is_unsafe_ntfs_component("LPT\xC2\xB3.ini"));
    }

    SECTION("Accepts safe path components") {
        REQUIRE_FALSE(is_unsafe_ntfs_component("weapon.ini"));
        REQUIRE_FALSE(is_unsafe_ntfs_component("COMMON_MACROS.INC"));
        REQUIRE_FALSE(is_unsafe_ntfs_component("COM10.ini"));
    }
}
