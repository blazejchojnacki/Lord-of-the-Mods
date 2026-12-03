/**
 * @file tests/cpp/ini/test_ini.cpp
 * @brief Unit tests for ConstructFile INI/INC parser features, special blocks, and limits in lotm::ini.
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
namespace fs = std::filesystem;

TEST_CASE("ConstructFile INI/INC parser features, special blocks, and depth security limits", "[ini][parser][security]") {
    TempDirFixture temp;

    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto fx_list_idx = find_builtin_group_index(schema_tables::G_FX_LIST).value();
    constexpr auto fx_ps_idx = find_builtin_group_index(schema_tables::G_FX_PARTICLE_SYSTEM).value();
    constexpr auto weapon_idx = find_builtin_group_index(schema_tables::G_WEAPON).value();

    SECTION("Default ConstructFile, container interface, equality, and extensionless filename print") {
        ConstructFile empty_cf;
        CHECK(empty_cf.empty());
        CHECK(empty_cf.size() == 0);
        CHECK(empty_cf.delimiters.empty());
        CHECK_FALSE(empty_cf.active_group.has_value());

        empty_cf.name = "virtual_buffer";
        empty_cf.append(AstNode{ DefineNode{ "#define LEGACY_DEF 1", "" } });
        empty_cf.append(AstNode{ ConstructLevel{ "Object", "GondorSoldier", "", "", "", "End", "" } });
        empty_cf.append(RootItem{ AstNode{ CommentNode{ "; cmt" } } });
        empty_cf.append(StrEntry{ "GUI", "Btn" });
        REQUIRE(empty_cf.size() == 4);
        CHECK_FALSE(empty_cf.empty());

        const std::string printed_extless = empty_cf.print();
        CHECK(printed_extless.find("#define LEGACY_DEF 1\n") != std::string::npos);
        CHECK(printed_extless.find("Object GondorSoldier\n") != std::string::npos);

        empty_cf[0] = AstNode{ StatementNode{ "Key = 2", "" } };
        const ConstructFile& const_cf = empty_cf;
        CHECK(std::get<StatementNode>(std::get<AstNode>(const_cf[0])).text == "Key = 2");

        ConstructFile copy_cf = empty_cf;
        CHECK(copy_cf == empty_cf);
        copy_cf.name = "b";
        CHECK_FALSE(copy_cf == empty_cf);

        std::size_t cnt = 0;
        for (auto it = empty_cf.begin(); it != empty_cf.end(); ++it) { ++cnt; }
        for (auto it = const_cf.begin(); it != const_cf.end(); ++it) { ++cnt; }
        for (auto it = const_cf.cbegin(); it != const_cf.cend(); ++it) { ++cnt; }
        CHECK(cnt == 12);
        CHECK_FALSE(empty_cf.print().empty());

        ConstructFile no_name{ "", false };
        CHECK(no_name.empty());

        CHECK_THROWS_AS(ConstructFile("bad.ext", false, ""), IniParseError);
    }

    SECTION("Delimiterless valid INI/INC leaves delimiters empty and active_group nullopt") {
        const std::string macro_only =
            "#define HERO_DAMAGE 120\n"
            "; standalone comment\n"
            "StandaloneProp = 42\n";
        ConstructFile cf{ "macros.inc", true, macro_only };
        CHECK(cf.errors.empty());
        CHECK(cf.delimiters.empty());
        CHECK_FALSE(cf.active_group.has_value());
        CHECK(cf.start_level == 0);
        REQUIRE(cf.size() == 3);
    }

    SECTION("construct_with_metadata preserves caller-supplied DelimiterGroups, isolates from built-ins, and validates active_group") {
        ConstructFile meta_cf;
        meta_cf.name = "custom.inc";
        meta_cf.delimiters = {
            DelimiterGroup{ std::vector<std::vector<std::string>>{
                { "CustomRoot" },
                { "CustomInner", "Custom = Pair", "Tag : Key", "= CustomCurve" }
            } },
            DelimiterGroup{ std::vector<std::vector<std::string>>{
                { "AltRoot" },
                { "AltInner" }
            } }
        };
        meta_cf.start_level = 1;
        meta_cf.strict = true;
        meta_cf.file_content =
            "\xEF\xBB\xBF"
            "CustomInner MyBlock\n"
            "    Value = 42\n"
            "ENd\n"
            "Custom = Pair PairName PairTag\n"
            "End\n"
            "Custom Pair NoEqPair\n"
            "End\n"
            "Tag:Key = ColonVal\n"
            "End\n"
            "Height = CustomCurve CurveTag\n"
            "    Point = 1\n"
            "End\n"
            "AltInner SwitchedBlock\n"
            "    Flag = YES\n"
            "End\n"
            "CustomInner ReturnedBlock\n"
            "End\n"
            "Draw = W3DScriptedModelDraw ShouldStayStatement\n";

        meta_cf.construct_with_metadata();
        CHECK(meta_cf.start_level == 1);
        CHECK(meta_cf.warnings.size() == 1);
        REQUIRE(meta_cf.delimiters.size() == 2);
        CHECK(meta_cf.active_group == 0);
        REQUIRE(meta_cf.size() == 8);

        const auto& blk0 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[0]));
        CHECK(blk0._class == "CustomInner");
        CHECK(blk0.name == "MyBlock");
        CHECK(blk0.end_token == "ENd");

        const auto& blk1 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[1]));
        CHECK(blk1._class == "Custom = Pair");
        CHECK(blk1.canonical_class == "Custom = Pair");
        CHECK(blk1.name == "PairName");
        CHECK(blk1.identifier == "PairTag");
        CHECK_FALSE(blk1.missing_equals);

        const auto& blk2 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[2]));
        CHECK(blk2._class == "Custom Pair");
        CHECK(blk2.canonical_class == "Custom = Pair");
        CHECK(blk2.name == "NoEqPair");
        CHECK(blk2.missing_equals);

        const auto& blk3 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[3]));
        CHECK(blk3._class == "Tag : Key");
        CHECK(blk3.canonical_class == "Tag : Key =");
        CHECK(blk3.name == "ColonVal");

        const auto& blk4 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[4]));
        CHECK(blk4._class == "Height =");
        CHECK(blk4.canonical_class == "Height =");
        CHECK(blk4.name == "CustomCurve");
        CHECK(blk4.identifier == "CurveTag");
        CHECK_FALSE(blk4.missing_equals);

        const auto& blk5 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[5]));
        CHECK(blk5._class == "AltInner");
        CHECK(blk5.name == "SwitchedBlock");

        const auto& blk6 = std::get<ConstructLevel>(std::get<AstNode>(meta_cf[6]));
        CHECK(blk6._class == "CustomInner");
        CHECK(blk6.name == "ReturnedBlock");

        // Built-in G_OBJECT_L2 "Draw =" was NOT matched because user-supplied groups are isolated from built-ins
        REQUIRE(std::holds_alternative<StatementNode>(std::get<AstNode>(meta_cf[7])));
        CHECK(std::get<StatementNode>(std::get<AstNode>(meta_cf[7])).text == "Draw = W3DScriptedModelDraw ShouldStayStatement");

        // Custom DelimiterGroup with an optional level supports both wrapped and direct children, and rejects stacking
        ConstructFile opt_custom;
        opt_custom.name = "custom_opt.ini";
        opt_custom.delimiters = {
            DelimiterGroup{
                std::vector<std::vector<std::string>>{
                    { "CustomRoot" },
                    { "CustomWrap" },
                    { "CustomMod" },
                    { "CustomLeaf" }
                },
                std::vector<std::size_t>{ 1 }
            }
        };
        opt_custom.start_level = 0;
        opt_custom.strict = true;
        opt_custom.file_content =
            "CustomRoot Alpha\n"
            "    CustomWrap WrapTag\n"
            "        CustomMod ModA\n"
            "            CustomLeaf LeafA\n"
            "                Key = 1\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "    CustomMod ModB\n"
            "        CustomLeaf LeafB\n"
            "            Key = 2\n"
            "        End\n"
            "    End\n"
            "End\n";
        opt_custom.construct_with_metadata();
        CHECK(opt_custom.errors.empty());
        CHECK(opt_custom.print() == opt_custom.file_content.value() + "\n");

        // Disk-backed construct_with_metadata
        const fs::path disk_inc = temp.write_file("disk_meta.inc", "CustomInner DiskBlock\nEnd\n");
        ConstructFile disk_meta;
        disk_meta.name = disk_inc.string();
        disk_meta.delimiters = {
            DelimiterGroup{ std::vector<std::vector<std::string>>{ { "CustomRoot" },{ "CustomInner" } } }
        };
        disk_meta.start_level = 1;
        disk_meta.strict = true;
        disk_meta.construct_with_metadata();
        REQUIRE(disk_meta.size() == 1);
        CHECK(disk_meta.active_group == 0);

        // .str construct_with_metadata: auto-populated, caller-supplied default active_group, and out-of-range active_group
        ConstructFile str_meta;
        str_meta.name = "meta.str";
        str_meta.file_content = "OBJECT:Hero\n    \"Aragorn\"\nEnd\n";
        str_meta.construct_with_metadata();
        REQUIRE(str_meta.size() == 1);
        REQUIRE(str_meta.delimiters.size() == 1);
        CHECK(str_meta.delimiters[0].is_str_schema());
        CHECK(str_meta.active_group == 0);

        str_meta.active_group.reset();
        str_meta.construct_with_metadata();
        CHECK(str_meta.active_group == 0);

        str_meta.active_group = 5;
        CHECK_THROWS_AS(str_meta.construct_with_metadata(), IniParseError);

        // Validation guards on user-supplied metadata for .ini/.inc
        ConstructFile bad_active;
        bad_active.name = "bad_active.ini";
        bad_active.delimiters = { DelimiterGroup::from_builtin(single_idx) };
        bad_active.active_group = 2;
        bad_active.file_content = "Armor A\nEnd\n";
        CHECK_THROWS_AS(bad_active.construct_with_metadata(), IniParseError);

        ConstructFile neg_start;
        neg_start.name = "neg_start.inc";
        neg_start.delimiters = { DelimiterGroup::from_builtin(single_idx) };
        neg_start.start_level = -1;
        neg_start.file_content = "Armor A\nEnd\n";
        CHECK_THROWS_AS(neg_start.construct_with_metadata(), IniParseError);

        ConstructFile invalid_meta;
        invalid_meta.name = "invalid.ext";
        CHECK_THROWS_AS(invalid_meta.construct_with_metadata(), IniParseError);
    }

    SECTION("ConstructFile delegates .str files and preserves StrEntry, CommentNode, and StatementNode items") {
        const std::string str_content =
            "; top comment\n"
            "\n"
            "OrphanStmt\n"
            "OBJECT:Hero\n"
            "    \"Aragorn\"\n"
            "End\n";
        ConstructFile cf{ "lotr.str", false, str_content };
        CHECK(cf.errors.size() == 1);
        REQUIRE(cf.size() == 3);
        REQUIRE(cf.delimiters.size() == 1);
        CHECK(cf.delimiters[0].is_str_schema());
        CHECK(cf.active_group == 0);
        CHECK_FALSE(cf.print().empty());
    }

    SECTION("Optional module wrapper level (AddModule, ReplaceModule, InheritableModule) indents +1 when present and rejects stacking") {
        const std::string wrapped_ini =
            "Object GondorUnit\n"
            "    AddModule\n"
            "        Behavior = EmotionTrackerUpdate ModuleTag_AddEmotion\n"
            "            AddEmotion = OVERRIDE\n"
            "                Duration = 3000\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "    ReplaceModule ModuleTag_OldBody\n"
            "        Body = ActiveBody ModuleTag_NewBody\n"
            "            MaxHealth = 2000\n"
            "        End\n"
            "    End\n"
            "    InheritableModule\n"
            "        Draw = W3DScriptedModelDraw ModuleTag_DrawWrap\n"
            "            DefaultModelConditionState\n"
            "                Model = GUUnit_SKN\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_DirectDraw\n"
            "        DefaultModelConditionState\n"
            "            Model = GUDirect_SKN\n"
            "        End\n"
            "    End\n"
            "End\n";

        ConstructFile cf{ "wrappers.ini", true, wrapped_ini };
        CHECK(cf.errors.empty());
        CHECK(cf.warnings.empty());
        CHECK(cf.print() == wrapped_ini + "\n");

        const ConstructLevel* obj = cf.find_block("Object", "GondorUnit");
        REQUIRE(obj != nullptr);
        REQUIRE(obj->find_block("AddModule") != nullptr);
        REQUIRE(obj->find_block("ReplaceModule", "ModuleTag_OldBody") != nullptr);
        REQUIRE(obj->find_block("InheritableModule") != nullptr);
        REQUIRE(obj->find_block("Draw", "W3DScriptedModelDraw", "ModuleTag_DirectDraw") != nullptr);
        CHECK(cf.find_block("AddEmotion", "OVERRIDE", std::nullopt, true) != nullptr);

        // Duplicate "Behavior =" was removed from G_OBJECT_L3; nesting Behavior inside Behavior does not open a child block
        const std::string nested_behavior =
            "Object BadNestedBehavior\n"
            "    Behavior = OuterMod ModTag_01\n"
            "        Behavior = InnerMod ModTag_02\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("nested_behavior.ini", true, nested_behavior), IniParseError);

        // Non-stackability: nesting AddModule inside ReplaceModule must NOT open a nested block
        const std::string stacked_mixed =
            "Object BadStack\n"
            "    ReplaceModule ModTag_01\n"
            "        AddModule\n"
            "            Body = ActiveBody ModTag_02\n"
            "                MaxHealth = 100\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("stacked_mixed.ini", true, stacked_mixed), IniParseError);
        ConstructFile stacked_lenient{ "stacked_mixed.ini", false, stacked_mixed };
        REQUIRE(stacked_lenient.errors.size() == 1);
        CHECK(stacked_lenient.errors[0].find("negative level reached") != std::string::npos);

        // Non-stackability: nesting ReplaceModule inside ReplaceModule must also fail in strict mode
        const std::string stacked_same =
            "Object BadSameStack\n"
            "    ReplaceModule ModTag_01\n"
            "        ReplaceModule ModTag_02\n"
            "            Body = ActiveBody ModTag_03\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("stacked_same.ini", true, stacked_same), IniParseError);

        // .inc starting with an optional wrapper allows wrappers, direct modules, and cross-group depth-1 siblings
        const std::string wrapper_inc =
            "ReplaceModule ModuleTag_OldBody\n"
            "    Body = ActiveBody ModuleTag_NewBody\n"
            "        MaxHealth = 1500\n"
            "    End\n"
            "End\n"
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "    ExtraPublicBone = BONE01\n"
            "End\n"
            "AddModule\n"
            "    Behavior = AIUpdateInterface ModuleTag_AI\n"
            "    End\n"
            "End\n"
            "DamageNugget\n"
            "    Damage = 40\n"
            "End\n";
        ConstructFile inc_cf{ "wrapper_siblings.inc", true, wrapper_inc };
        CHECK(inc_cf.start_level == 1);
        CHECK(inc_cf.errors.empty());
        REQUIRE(inc_cf.size() == 4);
        REQUIRE(inc_cf.delimiters.size() == 2);
        CHECK(inc_cf.delimiters[0].schema_index() == object_idx);
        CHECK(inc_cf.delimiters[1].schema_index() == weapon_idx);
    }

    SECTION("Handles #define ordering, #include, optional wrappers, split FX groups, StructuredValue blocks (FCurve, OVERRIDE), BeginScript, multi-flag headers, and deduplicated multi-group switching") {
        const std::string ini_content =
            "#include \"..\\first_include.inc\" ; inc before define\n"
            "#define DAMAGE_MACRO 100 ; macro cmt\n"
            "#include \"..\\common.inc\" ; inc cmt\n"
            "#include\n"
            "; leading comment\n"
            "\n"
            "BeginScript TopLevelScript\n"
            "    if a == 1 then end\n"
            "EndScript ; top scr end\n"
            "; pre-armor comment\n"
            "Armor HeroArmor\n"
            "    Armor = DEFAULT 50%\n"
            "End\n"
            "Object GondorHero\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            "        DefaultModelConditionState\n"
            "            Model = GUHero_SKN\n"
            "        End\n"
            "        AnimationState = MOVING SPECIAL_ONE DAMAGED AFLAME\n"
            "            BeginScript\n"
            "                CurDrawableSetTransitionAnimState(\"TRANS_Move\")\n"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "    Behavior = EmotionTrackerUpdate ModuleTag_Emotion\n"
            "        AddEmotion = OVERRIDE\n"
            "            Duration = 5000\n"
            "        End\n"
            "        CustomEmotion = OVERRIDE ExtraTag\n"
            "            Duration = 2000\n"
            "        End\n"
            "    End\n"
            "    ReplaceModule ModuleTag_OldBody\n"
            "        Body = ActiveBody ModuleTag_NewBody\n"
            "            MaxHealth = 3000\n"
            "        End\n"
            "    End\n"
            "    Behavior = CurveModule ModuleTag_Curve\n"
            "        Size = FCurve TopCurve\n"
            "            ControlPoint = 0 1\n"
            "        End\n"
            "        Color = FCurve\n"
            "            InPadding = 1\n"
            "        End\n"
            "    End\n"
            "ENd\n"
            "Armor SecondArmor\n"
            "    Armor = DEFAULT 25%\n"
            "End\n"
            "; trailing file comment\n";

        ConstructFile cf{ "hero.ini", true, ini_content };
        CHECK(cf.errors.empty());
        CHECK(cf.warnings.empty());
        REQUIRE(cf.size() >= 2);
        const auto& def_node = std::get<DefineNode>(std::get<AstNode>(cf[1]));
        CHECK(def_node.text == "#define DAMAGE_MACRO 100");
        CHECK(def_node.comment == "; macro cmt");

        // Verify G_SINGLE_LEVEL -> G_OBJECT -> G_SINGLE_LEVEL deduplication and active_group tracking
        REQUIRE(cf.delimiters.size() == 2);
        CHECK(cf.delimiters[0].is_static());
        CHECK(cf.delimiters[0].schema_index() == single_idx);
        CHECK(cf.delimiters[1].is_static());
        CHECK(cf.delimiters[1].schema_index() == object_idx);
        CHECK(cf.active_group == 0);

        // Verify symmetric ConstructLevel layout for StructuredValue blocks
        const ConstructLevel* add_emotion = cf.find_block("AddEmotion", "OVERRIDE", std::nullopt, true);
        REQUIRE(add_emotion != nullptr);
        CHECK(add_emotion->_class == "AddEmotion =");
        CHECK(add_emotion->canonical_class == "AddEmotion =");
        CHECK(add_emotion->name == "OVERRIDE");
        CHECK(add_emotion->identifier.empty());
        CHECK_FALSE(add_emotion->missing_equals);

        const ConstructLevel* custom_emotion = cf.find_block("CustomEmotion", "OVERRIDE", "ExtraTag", true);
        REQUIRE(custom_emotion != nullptr);
        CHECK(custom_emotion->_class == "CustomEmotion =");
        CHECK(custom_emotion->canonical_class == "CustomEmotion =");
        CHECK(custom_emotion->name == "OVERRIDE");
        CHECK(custom_emotion->identifier == "ExtraTag");
        CHECK_FALSE(custom_emotion->missing_equals);

        const ConstructLevel* size_fcurve = cf.find_block("Size", "FCurve", "TopCurve", true);
        REQUIRE(size_fcurve != nullptr);
        CHECK(size_fcurve->_class == "Size =");
        CHECK(size_fcurve->canonical_class == "Size =");
        CHECK(size_fcurve->name == "FCurve");
        CHECK(size_fcurve->identifier == "TopCurve");
        CHECK_FALSE(size_fcurve->missing_equals);

        const ConstructLevel* color_fcurve = cf.find_block("Color", "FCurve", std::nullopt, true);
        REQUIRE(color_fcurve != nullptr);
        CHECK(color_fcurve->_class == "Color =");
        CHECK(color_fcurve->name == "FCurve");
        CHECK(color_fcurve->identifier.empty());

        const std::string printed = cf.print();
        // Verify #include before #define stays before #define in serialized output
        CHECK(printed.find("#include \"..\\first_include.inc\"") < printed.find("#define DAMAGE_MACRO 100"));

        ConstructFile reparsed{ "hero.ini", true, printed };
        CHECK(reparsed.print() == printed);

        // Verify split FXParticleSystem and FXList groups switch cleanly inside a mixed .ini file
        const std::string fx_mixed =
            "FXParticleSystem SmokeEmitter\n"
            "    Alpha = Default\n"
            "        Alpha1 = 1.0 1.0 0\n"
            "    End\n"
            "    Draw = Default\n"
            "    End\n"
            "End\n"
            "FXList FX_Explosion\n"
            "    DynamicDecal\n"
            "        DecalName = EXScorch01\n"
            "    End\n"
            "End\n";
        ConstructFile fx_cf{ "cinematic_fx.ini", true, fx_mixed };
        CHECK(fx_cf.errors.empty());
        REQUIRE(fx_cf.size() == 2);
        REQUIRE(fx_cf.delimiters.size() == 2);
        CHECK(fx_cf.delimiters[0].schema_index() == fx_ps_idx);
        CHECK(fx_cf.delimiters[1].schema_index() == fx_list_idx);
        CHECK(fx_cf.find_block("Alpha", "Default", std::nullopt, true) != nullptr);
        CHECK(fx_cf.find_block("DynamicDecal", std::nullopt, std::nullopt, true) != nullptr);

        // Verify .inc base-level schema switching at start_level > 0 (level 1 blocks across G_OBJECT -> G_WEAPON -> G_OBJECT)
        const std::string inc_switch_content =
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "    ExtraPublicBone = BONE01\n"
            "End\n"
            "DamageNugget\n"
            "    Damage = 50\n"
            "End\n"
            "Body = ActiveBody ModuleTag_02\n"
            "    MaxHealth = 500\n"
            "End\n";
        ConstructFile inc_cf{ "mixed_level1.inc", true, inc_switch_content };
        CHECK(inc_cf.start_level == 1);
        REQUIRE(inc_cf.size() == 3);
        REQUIRE(inc_cf.delimiters.size() == 2);
        CHECK(inc_cf.delimiters[0].schema_index() == object_idx);
        CHECK(inc_cf.delimiters[1].schema_index() == weapon_idx);
        CHECK(inc_cf.active_group == 0);
        CHECK(std::get<ConstructLevel>(std::get<AstNode>(inc_cf[0]))._class == "Draw =");
        CHECK(std::get<ConstructLevel>(std::get<AstNode>(inc_cf[1]))._class == "DamageNugget");
        CHECK(std::get<ConstructLevel>(std::get<AstNode>(inc_cf[2]))._class == "Body =");
    }

    SECTION("Handles negative level End and unclosed EOF in strict and non-strict modes") {
        const std::string bad_ini =
            "Object TestUnit\n"
            "End\n"
            "End ; extra closing\n"
            "Object UnclosedUnit\n"
            "    Side = Men\n";

        ConstructFile non_strict{ "bad.ini", false, bad_ini };
        REQUIRE(non_strict.errors.size() == 2);
        CHECK(non_strict.errors[0].find("negative level reached") != std::string::npos);
        CHECK(non_strict.errors[1].find("unclosed block(s) remain") != std::string::npos);

        CHECK_THROWS_AS(ConstructFile("bad.ini", true, "End\n"), IniParseError);
        CHECK_THROWS_AS(ConstructFile("bad.ini", true, "Object Unclosed\n"), IniParseError);
    }

    SECTION("Enforces MAX_INI_DEPTH = 16 against stack exhaustion on blocks, StructuredValue blocks, and BeginScript") {
        // Build a custom 17-level DelimiterGroup to exercise MAX_INI_DEPTH cleanly without stacking wrappers
        std::vector<std::vector<std::string>> deep_levels;
        deep_levels.reserve(MAX_INI_DEPTH + 1);
        for (std::size_t i = 0; i <= MAX_INI_DEPTH; ++i) {
            if (i >= MAX_INI_DEPTH - 1) {
                deep_levels.push_back({ "Level" + std::to_string(i), "= FCurve" });
            }
            else {
                deep_levels.push_back({ "Level" + std::to_string(i) });
            }
        }
        const DelimiterGroup deep_group{ deep_levels };

        auto parse_deep = [&](std::string name, std::string content) {
            ConstructFile cf;
            cf.name = std::move(name);
            cf.delimiters = { deep_group };
            cf.start_level = 0;
            cf.strict = true;
            cf.file_content = std::move(content);
            cf.construct_with_metadata();
            };

        // Exact depth MAX_INI_DEPTH (16) ending on a StructuredValue block succeeds
        std::string ok_depth;
        for (std::size_t i = 0; i < MAX_INI_DEPTH - 1; ++i) {
            ok_depth += "Level" + std::to_string(i) + " Block\n";
        }
        ok_depth += "Size = FCurve\n";
        for (std::size_t i = 0; i < MAX_INI_DEPTH; ++i) {
            ok_depth += "End\n";
        }
        CHECK_NOTHROW(parse_deep("ok_depth.ini", ok_depth));

        // Exceeding MAX_INI_DEPTH on a StructuredValue block throws IniParseError
        std::string overflow_fcurve;
        for (std::size_t i = 0; i < MAX_INI_DEPTH; ++i) {
            overflow_fcurve += "Level" + std::to_string(i) + " Block\n";
        }
        overflow_fcurve += "Size = FCurve\n";
        CHECK_THROWS_AS(parse_deep("overflow_fcurve.ini", overflow_fcurve), IniParseError);

        // Exceeding MAX_INI_DEPTH on BeginScript throws IniParseError
        std::string overflow_script;
        for (std::size_t i = 0; i < MAX_INI_DEPTH; ++i) {
            overflow_script += "Level" + std::to_string(i) + " Block\n";
        }
        overflow_script += "BeginScript\n";
        CHECK_THROWS_AS(parse_deep("overflow_script.ini", overflow_script), IniParseError);

        // Exceeding MAX_INI_DEPTH on a ConstructClass block in handle_block_start throws IniParseError
        std::string overflow_block;
        for (std::size_t i = 0; i <= MAX_INI_DEPTH; ++i) {
            overflow_block += "Level" + std::to_string(i) + " Block\n";
        }
        CHECK_THROWS_AS(parse_deep("overflow_block.ini", overflow_block), IniParseError);
    }

    SECTION("Enforces legacy 32-bit SAGE Engine string buffer limits on classes, names, and identifiers") {
        const std::string valid_256(256, 'A');
        const std::string invalid_257(257, 'A');
        const std::string valid_512(512, 'B');
        const std::string invalid_513(513, 'B');

        // ConstructLevel
        CHECK_NOTHROW(ConstructLevel{ valid_256 + " =", valid_256, valid_512 });
        CHECK_THROWS_AS(ConstructLevel(invalid_257, "Name", ""), IniParseError);
        CHECK_THROWS_AS(ConstructLevel("Object", invalid_257, ""), IniParseError);
        CHECK_THROWS_AS(ConstructLevel("Object", "", invalid_513), IniParseError);

        // ScriptNode
        CHECK_NOTHROW(ScriptNode{ valid_256, valid_512 });
        CHECK_THROWS_AS(ScriptNode(invalid_257, ""), IniParseError);
        CHECK_THROWS_AS(ScriptNode("BeginScript", invalid_513), IniParseError);

        // StrEntry
        CHECK_NOTHROW(StrEntry{ valid_256, valid_512 });
        CHECK_THROWS_AS(StrEntry(invalid_257, ""), IniParseError);
        CHECK_THROWS_AS(StrEntry("GUI", invalid_513), IniParseError);

        // Parser enforcement on INI blocks, BeginScript, StructuredValue blocks (FCurve/OVERRIDE), and STR entries
        const std::string overlong_ini_block = "Object " + invalid_257 + "\nEnd\n";
        CHECK_THROWS_AS(ConstructFile("bounds_block.ini", true, overlong_ini_block), IniParseError);

        const std::string overlong_ini_ident = "Object ValidName " + invalid_513 + "\nEnd\n";
        CHECK_THROWS_AS(ConstructFile("bounds_ident.ini", true, overlong_ini_ident), IniParseError);

        const std::string overlong_script = "BeginScript " + invalid_513 + "\nEndScript\n";
        CHECK_THROWS_AS(ConstructFile("bounds_script.ini", true, overlong_script), IniParseError);

        const std::string overlong_fcurve =
            "Object Root\n"
            "    Behavior = ModTag\n"
            "        Size = FCurve " + invalid_513 + "\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("bounds_fcurve.ini", true, overlong_fcurve), IniParseError);

        const std::string overlong_fcurve_class =
            "Object Root\n"
            "    Behavior = ModTag\n"
            "        " + invalid_257 + " = FCurve\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("bounds_fcurve_cls.ini", true, overlong_fcurve_class), IniParseError);

        const std::string overlong_override_class =
            "Object Root\n"
            "    Behavior = ModTag\n"
            "        " + invalid_257 + " = OVERRIDE\n"
            "        End\n"
            "    End\n"
            "End\n";
        CHECK_THROWS_AS(ConstructFile("bounds_override_cls.ini", true, overlong_override_class), IniParseError);

        const std::string overlong_str = "OBJECT:" + invalid_513 + "\n    \"Text\"\nEnd\n";
        CHECK_THROWS_AS(StrParser::parse_file("bounds.str", true, overlong_str), IniParseError);
    }
}

TEST_CASE("ConstructFile detects closing End underflow below start_level in .inc fragments", "[ini][parser][inc][underflow]") {
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto weapon_idx = find_builtin_group_index(schema_tables::G_WEAPON).value();

    SECTION("Lenient mode records start_level underflow, clamps current_level, and preserves subsequent group switching") {
        const std::string inc_with_stray_end =
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "    ExtraPublicBone = BONE01\n"
            "End\n"
            "End ; stray closing\n"
            "DamageNugget\n"
            "    Damage = 50\n"
            "End\n";

        ConstructFile cf{ "stray_end.inc", false, inc_with_stray_end };
        CHECK(cf.start_level == 1);
        CHECK(cf.current_level == 1);
        REQUIRE(cf.errors.size() == 1);
        CHECK(cf.errors[0].find("level dropped below start_level (1)") != std::string::npos);
        CHECK(cf.errors[0].find("stray closing") != std::string::npos);

        REQUIRE(cf.size() == 3);
        CHECK(std::get<ConstructLevel>(std::get<AstNode>(cf[0]))._class == "Draw =");
        CHECK(std::get<StatementNode>(std::get<AstNode>(cf[1])).text == "End");
        CHECK(std::get<ConstructLevel>(std::get<AstNode>(cf[2]))._class == "DamageNugget");

        REQUIRE(cf.delimiters.size() == 2);
        CHECK(cf.delimiters[0].schema_index() == object_idx);
        CHECK(cf.delimiters[1].schema_index() == weapon_idx);
    }

    SECTION("Strict mode throws immediately and stray End cannot mask a later unclosed block") {
        const std::string masked_unclosed =
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "End\n"
            "End ; stray closing\n"
            "Body = ActiveBody ModuleTag_02\n"
            "    MaxHealth = 500\n";

        CHECK_THROWS_AS(ConstructFile("masked.inc", true, masked_unclosed), IniParseError);

        ConstructFile lenient{ "masked.inc", false, masked_unclosed };
        CHECK(lenient.start_level == 1);
        CHECK(lenient.current_level == 2);
        REQUIRE(lenient.errors.size() == 2);
        CHECK(lenient.errors[0].find("level dropped below start_level (1)") != std::string::npos);
        CHECK(lenient.errors[1].find("unclosed block(s) remain") != std::string::npos);
    }

    SECTION("Deeper .inc fragment (start_level == 2) reports level 2 underflow") {
        const std::string depth2_inc =
            "LodOptions = LOW\n"
            "    AllowMultipleModels = YES\n"
            "End\n"
            "End\n";

        CHECK_THROWS_AS(ConstructFile("depth2.inc", true, depth2_inc), IniParseError);

        ConstructFile lenient{ "depth2.inc", false, depth2_inc };
        CHECK(lenient.start_level == 2);
        CHECK(lenient.current_level == 2);
        REQUIRE(lenient.errors.size() == 1);
        CHECK(lenient.errors[0].find("level dropped below start_level (2)") != std::string::npos);
    }
}

TEST_CASE("Base-level group fallback skips already-tested built-in groups cleanly", "[ini][parser][fallback]") {
    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto weapon_idx = find_builtin_group_index(schema_tables::G_WEAPON).value();

    const std::string multi_group_with_statements =
        "Armor FirstArmor\n"
        "    Armor = DEFAULT 10%\n"
        "End\n"
        "StandaloneTopA = 1\n"
        "Object MidHero\n"
        "    Side = Men\n"
        "End\n"
        "StandaloneTopB = 2\n"
        "Weapon MidSword\n"
        "    Damage = 40\n"
        "End\n"
        "StandaloneTopC = 3\n"
        "Armor LastArmor\n"
        "    Armor = DEFAULT 20%\n"
        "End\n";

    ConstructFile cf{ "fallback_multi.ini", true, multi_group_with_statements };
    CHECK(cf.errors.empty());
    REQUIRE(cf.size() == 7);
    REQUIRE(cf.delimiters.size() == 3);
    CHECK(cf.delimiters[0].schema_index() == single_idx);
    CHECK(cf.delimiters[1].schema_index() == object_idx);
    CHECK(cf.delimiters[2].schema_index() == weapon_idx);
    CHECK(cf.active_group == 0);

    CHECK(std::get<StatementNode>(std::get<AstNode>(cf[1])).text == "StandaloneTopA = 1");
    CHECK(std::get<StatementNode>(std::get<AstNode>(cf[3])).text == "StandaloneTopB = 2");
    CHECK(std::get<StatementNode>(std::get<AstNode>(cf[5])).text == "StandaloneTopC = 3");

    const std::string printed = cf.print();
    ConstructFile reparsed{ "fallback_multi.ini", true, printed };
    CHECK(reparsed.print() == printed);
}
