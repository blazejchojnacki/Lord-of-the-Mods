/**
 * @file tests/cpp/ini/test_recognize.cpp
 * @brief Unit tests for structure recognition across .ini, .inc, and .str files in lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "ini/parser.hpp"
#include "test_utils.hpp"

using namespace lotm::ini;
using namespace lotm::ini::testing;

TEST_CASE("Structure recognition across .ini, .inc, and .str files", "[ini][recognize]") {
    TempDirFixture temp;

    SECTION(".str structure recognition returns STR_DELIMITER_GROUP at level 0") {
        const auto [group, start_lvl] = recognize_structure("lotr.STR");
        REQUIRE(group.has_value());
        CHECK(group->is_static());
        CHECK(group->is_str_schema());
        REQUIRE(group->size() == STR_DELIMITER_GROUP.size());
        CHECK((*group)[0].size() == STR_DELIMITER_LEVEL.size());
        CHECK(start_lvl == 0);
    }

    SECTION(".ini recognition matches only level 0 and ignores level > 0 keywords including optional wrappers and StructuredValue rules") {
        const std::string content =
            "; comment\n"
            "\n"
            "ReplaceModule ModTag\n"
            "Size = FCurve\n"
            "AddEmotion = OVERRIDE\n"
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "Weapon GondorSword\n";
        const auto [group, start_lvl] = recognize_structure("weapon.ini", content);
        REQUIRE(group.has_value());
        CHECK(group->is_static());
        REQUIRE(group->size() == schema_tables::G24.size());
        CHECK((*group)[0][0].raw == "Weapon");
        CHECK(start_lvl == 0);

        const auto [empty_group, zero_lvl] = recognize_structure("unknown.ini", "RandomKey = 123\n");
        CHECK_FALSE(empty_group.has_value());
        CHECK(zero_lvl == 0);

        const auto [l2_only_group, l2_zero_lvl] = recognize_structure("fcurve_only.ini", "Size = FCurve\nEnd\n");
        CHECK_FALSE(l2_only_group.has_value());
        CHECK(l2_zero_lvl == 0);
    }

    SECTION(".inc recognition maps optional wrapper and inner levels to logical mandatory depths") {
        // Optional wrappers (G4_L1) and module blocks (G4_L2) both map to logical start_level 1
        for (const std::string_view sample : {
            std::string_view{ "AddModule\n    Behavior = AIUpdateInterface ModTag\n    End\nEnd\n" },
                std::string_view{ "ReplaceModule ModTag_Old\n    Body = ActiveBody ModTag_New\n    End\nEnd\n" },
                std::string_view{ "InheritableModule\n    Behavior = AIUpdateInterface ModTag\n    End\nEnd\n" },
                std::string_view{ "Draw = W3DScriptedModelDraw ModuleTag_01\nEnd\n" }
        }) {
            const auto [group, start_lvl] = recognize_structure("module.inc", sample);
            REQUIRE(group.has_value());
            CHECK(group->size() == schema_tables::G4.size());
            CHECK(group->schema_index() == 4);
            CHECK(start_lvl == 1);
        }

        // Disk-backed .inc at G4_L3 (logical depth 2)
        const std::filesystem::path inc_file = temp.write_file("sub/draw.inc", "LodOptions\n    AllowMultipleModels = YES\nEnd\n");
        const auto [group, start_lvl] = recognize_structure(inc_file.string());
        REQUIRE(group.has_value());
        CHECK(group->size() == schema_tables::G4.size());
        CHECK(group->schema_index() == 4);
        CHECK(start_lvl == 2);

        const auto [override_group, override_lvl] = recognize_structure("emotion.inc", "AddEmotion = OVERRIDE\nEnd\n");
        REQUIRE(override_group.has_value());
        CHECK(override_group->size() == schema_tables::G4.size());
        CHECK(override_group->schema_index() == 4);
        CHECK(override_lvl == 2);

        const auto [fcurve_group, fcurve_lvl] = recognize_structure("curve.inc", "Size = FCurve\nEnd\n");
        REQUIRE(fcurve_group.has_value());
        CHECK(fcurve_group->size() == schema_tables::G4.size());
        CHECK(fcurve_group->schema_index() == 4);
        CHECK(fcurve_lvl == 2);

        const auto [fcurve_no_eq_group, fcurve_no_eq_lvl] = recognize_structure("curve_no_eq.inc", "Size FCurve\nEnd\n");
        REQUIRE(fcurve_no_eq_group.has_value());
        CHECK(fcurve_no_eq_group->size() == schema_tables::G4.size());
        CHECK(fcurve_no_eq_group->schema_index() == 4);
        CHECK(fcurve_no_eq_lvl == 2);

        // Unshadowed depth-3 .inc keyword (G5_L3) maps to start_level 3
        const auto [view_group, view_lvl] = recognize_structure("view.inc", "ViewInfo\nEnd\n");
        REQUIRE(view_group.has_value());
        CHECK(view_group->size() == schema_tables::G5.size());
        CHECK(view_group->schema_index() == 5);
        CHECK(view_lvl == 3);
    }

    SECTION("Unsupported extension returns nullopt group and missing file throws") {
        const auto [group, start_lvl] = recognize_structure("readme.txt", "Object Foo\nEnd\n");
        CHECK_FALSE(group.has_value());
        CHECK(start_lvl == 0);

        CHECK_THROWS_AS(recognize_structure((temp.root() / "missing.ini").string()), IniParseError);
    }
}
