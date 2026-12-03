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

    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto fx_list_idx = find_builtin_group_index(schema_tables::G_FX_LIST).value();
    constexpr auto fx_ps_idx = find_builtin_group_index(schema_tables::G_FX_PARTICLE_SYSTEM).value();
    constexpr auto cah_idx = find_builtin_group_index(schema_tables::G_CREATE_A_HERO_SYSTEM).value();
    constexpr auto weapon_idx = find_builtin_group_index(schema_tables::G_WEAPON).value();
    constexpr auto skirmish_idx = find_builtin_group_index(schema_tables::G_SKIRMISH_AI_DATA).value();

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
        CHECK(group->schema_index() == weapon_idx);
        REQUIRE(group->size() == schema_tables::G_WEAPON.size());
        CHECK((*group)[0][0].raw == "Weapon");
        CHECK(start_lvl == 0);

        const auto [empty_group, zero_lvl] = recognize_structure("unknown.ini", "RandomKey = 123\n");
        CHECK_FALSE(empty_group.has_value());
        CHECK(zero_lvl == 0);

        const auto [l2_only_group, l2_zero_lvl] = recognize_structure("fcurve_only.ini", "Size = FCurve\nEnd\n");
        CHECK_FALSE(l2_only_group.has_value());
        CHECK(l2_zero_lvl == 0);
    }

    SECTION(".ini recognition resolves split FX groups, CrateData in G_SINGLE_LEVEL, and merged G_SKIRMISH_AI_DATA") {
        const auto [crate_grp, crate_lvl] = recognize_structure("crate.ini", "CrateData HealCrate\nEnd\n");
        REQUIRE(crate_grp.has_value());
        CHECK(crate_grp->schema_index() == single_idx);
        CHECK(crate_lvl == 0);

        const auto [fx_list_grp, fx_list_lvl] = recognize_structure("fxlist.ini", "FXList FX_Test\nEnd\n");
        REQUIRE(fx_list_grp.has_value());
        CHECK(fx_list_grp->schema_index() == fx_list_idx);
        CHECK(fx_list_grp->size() == schema_tables::G_FX_LIST.size());
        CHECK(fx_list_lvl == 0);

        const auto [fx_ps_grp, fx_ps_lvl] = recognize_structure("fxps.ini", "FXParticleSystem SmokeFX\nEnd\n");
        REQUIRE(fx_ps_grp.has_value());
        CHECK(fx_ps_grp->schema_index() == fx_ps_idx);
        CHECK(fx_ps_grp->size() == schema_tables::G_FX_PARTICLE_SYSTEM.size());
        CHECK(fx_ps_lvl == 0);

        for (const std::string_view sample : {
            std::string_view{ "SkirmishAIData\nEnd\n" },
                std::string_view{ "AIDozerAssignment Dozer1\nEnd\n" },
                std::string_view{ "AIBase MenBase\nEnd\n" },
                std::string_view{ "ArmyDefinition GondorArmy\nEnd\n" }
        }) {
            const auto [ai_grp, ai_lvl] = recognize_structure("skirmishaidata.ini", sample);
            REQUIRE(ai_grp.has_value());
            CHECK(ai_grp->schema_index() == skirmish_idx);
            CHECK(ai_lvl == 0);
        }
    }

    SECTION(".inc recognition maps optional wrapper and inner levels to logical mandatory depths") {
        // Optional wrappers (G_OBJECT_L1) and module blocks (G_OBJECT_L2) both map to logical start_level 1
        for (const std::string_view sample : {
            std::string_view{ "AddModule\n    Behavior = AIUpdateInterface ModTag\n    End\nEnd\n" },
                std::string_view{ "ReplaceModule ModTag_Old\n    Body = ActiveBody ModTag_New\n    End\nEnd\n" },
                std::string_view{ "InheritableModule\n    Behavior = AIUpdateInterface ModTag\n    End\nEnd\n" },
                std::string_view{ "Draw = W3DScriptedModelDraw ModuleTag_01\nEnd\n" }
        }) {
            const auto [group, start_lvl] = recognize_structure("module.inc", sample);
            REQUIRE(group.has_value());
            CHECK(group->size() == schema_tables::G_OBJECT.size());
            CHECK(group->schema_index() == object_idx);
            CHECK(start_lvl == 1);
        }

        // FXParticleSystem inner keyword resolves to G_FX_PARTICLE_SYSTEM at level 1
        const auto [alpha_grp, alpha_lvl] = recognize_structure("fx.inc", "Alpha = Default\nEnd\n");
        REQUIRE(alpha_grp.has_value());
        CHECK(alpha_grp->schema_index() == fx_ps_idx);
        CHECK(alpha_lvl == 1);

        // Disk-backed .inc at G_OBJECT_L3 (logical depth 2)
        const std::filesystem::path inc_file = temp.write_file("sub/draw.inc", "LodOptions\n    AllowMultipleModels = YES\nEnd\n");
        const auto [group, start_lvl] = recognize_structure(inc_file.string());
        REQUIRE(group.has_value());
        CHECK(group->size() == schema_tables::G_OBJECT.size());
        CHECK(group->schema_index() == object_idx);
        CHECK(start_lvl == 2);

        const auto [override_group, override_lvl] = recognize_structure("emotion.inc", "AddEmotion = OVERRIDE\nEnd\n");
        REQUIRE(override_group.has_value());
        CHECK(override_group->size() == schema_tables::G_OBJECT.size());
        CHECK(override_group->schema_index() == object_idx);
        CHECK(override_lvl == 2);

        const auto [fcurve_group, fcurve_lvl] = recognize_structure("curve.inc", "Size = FCurve\nEnd\n");
        REQUIRE(fcurve_group.has_value());
        CHECK(fcurve_group->size() == schema_tables::G_OBJECT.size());
        CHECK(fcurve_group->schema_index() == object_idx);
        CHECK(fcurve_lvl == 2);

        const auto [fcurve_no_eq_group, fcurve_no_eq_lvl] = recognize_structure("curve_no_eq.inc", "Size FCurve\nEnd\n");
        REQUIRE(fcurve_no_eq_group.has_value());
        CHECK(fcurve_no_eq_group->size() == schema_tables::G_OBJECT.size());
        CHECK(fcurve_no_eq_group->schema_index() == object_idx);
        CHECK(fcurve_no_eq_lvl == 2);

        // Unshadowed depth-3 .inc keyword (G_CREATE_A_HERO_SYSTEM_L3) maps to start_level 3
        const auto [view_group, view_lvl] = recognize_structure("view.inc", "ViewInfo\nEnd\n");
        REQUIRE(view_group.has_value());
        CHECK(view_group->size() == schema_tables::G_CREATE_A_HERO_SYSTEM.size());
        CHECK(view_group->schema_index() == cah_idx);
        CHECK(view_lvl == 3);

        // Standalone "Animation" matches G_SINGLE_LEVEL_L0 (shadowing G_OBJECT_L4) at start_level 0
        const auto [anim_group, anim_lvl] = recognize_structure("anim.inc", "Animation = GUSoldier_SKL\nEnd\n");
        REQUIRE(anim_group.has_value());
        CHECK(anim_group->schema_index() == single_idx);
        CHECK(anim_lvl == 0);
    }

    SECTION("Unsupported extension returns nullopt group and missing file throws") {
        const auto [group, start_lvl] = recognize_structure("readme.txt", "Object Foo\nEnd\n");
        CHECK_FALSE(group.has_value());
        CHECK(start_lvl == 0);

        CHECK_THROWS_AS(recognize_structure((temp.root() / "missing.ini").string()), IniParseError);
    }
}
