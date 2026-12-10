/**
 * @file tests/cpp/ini/test_serializer.cpp
 * @brief Unit tests for iterative serialization and IniFormatOptions rules in lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>
#include "ini/parser.hpp"

using namespace lotm::ini;

TEST_CASE("Iterative serialization covers all INI/INC AST node variations", "[ini][serializer]") {
    SECTION("ConstructLevel, ScriptNode, IncludeNode, DefineNode, StatementNode, and CommentNode serialization") {
        ConstructLevel root_block{ "Object", { "GondorTower" }, "", false, "; line 1\n  ; line 2", "; root hdr", "End", "; root end" };
        root_block.append(CommentNode{ "; inner standalone" });
        root_block.append(IncludeNode{ "\"..\\common.inc\"", "; inc cmt" });
        root_block.append(DefineNode{ "#define INNER_VAL 10", "; def cmt" });
        root_block.append(DefineNode{ "BARE_MACRO 20", "" });
        root_block.append(StatementNode{ "ArmorSet = TowerArmor", "; stmt cmt" });

        ScriptNode script{ "BeginScript", "OnInit", "; scr pre", "; scr hdr", "EndScript", "; scr end",{
            "CurDrawableShowSubObject(\"TORCH\")",
            "",
            "if true then return end"
        } };
        root_block.append(std::move(script));

        ConstructLevel unclosed_child{ "Body", { "ActiveBody", "ModTag_Body" }, "", false, "", "", "", "" };
        unclosed_child.append(StatementNode{ "MaxHealth = 2000", "" });
        root_block.append(std::move(unclosed_child));

        ConstructLevel empty_header_child{ "", {}, "", false, "", "", "End", "" };
        root_block.append(std::move(empty_header_child));

        const std::string printed = root_block.print(0, ".ini");
        const std::string expected =
            "; line 1\n"
            "; line 2\n"
            "Object GondorTower ; root hdr\n"
            "    ; inner standalone\n"
            "    #include \"..\\common.inc\" ; inc cmt\n"
            "    #define INNER_VAL 10 ; def cmt\n"
            "    #define BARE_MACRO 20\n"
            "    ArmorSet = TowerArmor ; stmt cmt\n"
            "    ; scr pre\n"
            "    BeginScript OnInit ; scr hdr\n"
            "        CurDrawableShowSubObject(\"TORCH\")\n"
            "\n"
            "        if true then return end\n"
            "    EndScript ; scr end\n"
            "    Body ActiveBody ModTag_Body\n"
            "        MaxHealth = 2000\n"
            "    End\n"
            "End ; root end\n";
        CHECK(printed == expected);

        const ScriptNode standalone_scr{ "BeginScript", "", "", "", "", "",{ "x = 1" } };
        CHECK(standalone_scr.print(1, ".ini") == "    BeginScript\n        x = 1\n");
    }
}

TEST_CASE("IniFormatOptions rules normalize indentation, equals, headers, comments, ends, and blank lines", "[ini][serializer][format_options]") {
    SECTION("Default IniFormatOptions and IniFormatOptions::canonical() preset") {
        const IniFormatOptions defaults{};
        const IniFormatOptions copy = defaults;
        CHECK(defaults == copy);
        CHECK(defaults.indent == LEVEL_INDENT);
        CHECK_FALSE(defaults.enforce_equals);
        CHECK_FALSE(defaults.normalize_end_tokens);
        CHECK_FALSE(defaults.normalize_header_spacing);
        CHECK_FALSE(defaults.normalize_statement_equals);
        CHECK_FALSE(defaults.normalize_comments);
        CHECK_FALSE(defaults.coalesce_blank_lines);

        const IniFormatOptions canon = IniFormatOptions::canonical();
        CHECK(canon.indent == LEVEL_INDENT);
        CHECK(canon.enforce_equals);
        CHECK(canon.normalize_end_tokens);
        CHECK(canon.normalize_header_spacing);
        CHECK(canon.normalize_statement_equals);
        CHECK(canon.normalize_comments);
        CHECK(canon.coalesce_blank_lines);
        CHECK_FALSE(canon == defaults);
    }

    SECTION("Optional '=' records warnings, preserves lossless output by default, and enforces '=' when requested") {
        const std::string raw_ini =
            "Object = GondorHero\n"
            "    Draw W3DScriptedModelDraw ModuleTag_Draw\n"
            "        IdleAnimationState =\n"
            "            Animation\n"
            "            End\n"
            "            Animation =\n"
            "            End\n"
            "            Animation = SPAWN\n"
            "            End\n"
            "        End\n"
            "        AnimationState MOVING\n"
            "        End\n"
            "    End\n"
            "    Behavior = AIUpdateInterface ModuleTag_AI\n"
            "        AddEmotion OVERRIDE FearTag\n"
            "        End\n"
            "        AddEmotion = OVERRIDE FearTag\n"
            "        End\n"
            "        Size FCurve\n"
            "        End\n"
            "        Color = FCurve\n"
            "        End\n"
            "    End\n"
            "End\n";

        ConstructFile doc{ "optional_eq.ini", true, raw_ini };
        CHECK(doc.errors.empty());
        // 3 unexpected '=' (Object =, IdleAnimationState =, Animation =) + 4 missing '=' (Draw, AnimationState, AddEmotion OVERRIDE, Size FCurve)
        CHECK(doc.warnings.size() == 7);

        // Lossless default print preserves omitted '=' and unexpected '=' identically
        const std::string lossless = doc.print();
        CHECK(lossless.find("Object = GondorHero\n") != std::string::npos);
        CHECK(lossless.find("    Draw W3DScriptedModelDraw ModuleTag_Draw\n") != std::string::npos);
        CHECK(lossless.find("        IdleAnimationState =\n") != std::string::npos);
        CHECK(lossless.find("            Animation\n") != std::string::npos);
        CHECK(lossless.find("            Animation =\n") != std::string::npos);
        CHECK(lossless.find("            Animation = SPAWN\n") != std::string::npos);
        CHECK(lossless.find("        AnimationState MOVING\n") != std::string::npos);
        CHECK(lossless.find("        AddEmotion OVERRIDE FearTag\n") != std::string::npos);
        CHECK(lossless.find("        AddEmotion = OVERRIDE FearTag\n") != std::string::npos);
        CHECK(lossless.find("        Size FCurve\n") != std::string::npos);
        CHECK(lossless.find("        Color = FCurve\n") != std::string::npos);

        // enforce_equals=true restores missing '=' and strips unexpected '=' (including 0-arg Animation =)
        IniFormatOptions eq_opts;
        eq_opts.enforce_equals = true;
        const std::string enforced = doc.print(eq_opts);
        CHECK(enforced.find("Object GondorHero\n") != std::string::npos);
        CHECK(enforced.find("    Draw = W3DScriptedModelDraw ModuleTag_Draw\n") != std::string::npos);
        CHECK(enforced.find("        IdleAnimationState\n") != std::string::npos);
        CHECK(enforced.find("            Animation =\n") == std::string::npos);
        CHECK(enforced.find("            Animation = SPAWN\n") != std::string::npos);
        CHECK(enforced.find("        AnimationState = MOVING\n") != std::string::npos);
        CHECK(enforced.find("        AddEmotion OVERRIDE FearTag\n") == std::string::npos);
        CHECK(enforced.find("        AddEmotion = OVERRIDE FearTag\n") != std::string::npos);
        CHECK(enforced.find("        Size = FCurve\n") != std::string::npos);
        CHECK(enforced.find("        Color = FCurve\n") != std::string::npos);
        CHECK(enforced.find("    Behavior = AIUpdateInterface ModuleTag_AI\n") != std::string::npos);
    }

    SECTION("normalize_header_spacing preserves quoted arg spacing and escaped quotes while collapsing unquoted whitespace") {
        const std::string quoted_ini =
            "FontSubstitution   \"Courier   New\"   \"Times   \\\"Roman\\\"   Font\"\n"
            "End\n";
        ConstructFile doc{ "fonts.ini", true, quoted_ini };
        REQUIRE(doc.size() == 1);
        const auto& font_lvl = std::get<ConstructLevel>(doc[0]);
        REQUIRE(font_lvl.args.size() == 2);
        CHECK(font_lvl.args[0] == "\"Courier   New\"");
        CHECK(font_lvl.args[1] == "\"Times   \\\"Roman\\\"   Font\"");

        IniFormatOptions norm_opts;
        norm_opts.normalize_header_spacing = true;
        const std::string printed = doc.print(norm_opts);
        CHECK(printed == "FontSubstitution \"Courier   New\" \"Times   \\\"Roman\\\"   Font\"\nEnd\n\n");

        // Synthetic ConstructLevel with whitespace-padded/unquoted+quoted arg, empty arg, and property-only equals
        ConstructLevel synth_args{
            "FontSubstitution",
            { "  alpha   \"inner   spaces\"   beta  ", "   ", "" },
            "",
            false,
            "",
            "",
            "End",
            ""
        };
        CHECK(synth_args.print(0, ".ini", norm_opts) == "FontSubstitution alpha \"inner   spaces\" beta\nEnd\n");

        ConstructLevel prop_only{ "", {}, "CustomProp", true, "", "", "End", "", true };
        CHECK(prop_only.print(0, ".ini", IniFormatOptions::canonical()) == "CustomProp =\nEnd\n");
    }

    SECTION("Full canonical IniFormatOptions across ConstructFile, ConstructLevel, ScriptNode, and statements") {
        const std::string raw_ini =
            "//   leading line 1\n"
            ";   leading line 2\n"
            "Object   GondorHero    ModTag_01 // header comment\n"
            "    //inner comment\n"
            "    ;\n"
            "    Damage=100 // inline slash\n"
            "    EmptyRhs   =   \n"
            "    QuotedEq = \"A=B\\\"=C\" ; keep inside quotes\n"
            "    BareFlagStatement\n"
            "    #include \"common.inc\" // inc comment\n"
            "    #define MACRO_X 1 // def comment\n"
            "    beginscript   InitTag // scr hdr\n"
            "        x = 1\n"
            "    endscript // scr end\n"
            "ENd // root end\n";

        ConstructFile doc{ "canonical.ini", true, raw_ini };

        const IniFormatOptions opts = IniFormatOptions::canonical("\t");

        const std::string formatted = doc.print(opts);
        const std::string expected =
            "; leading line 1\n"
            "; leading line 2\n"
            "Object GondorHero ModTag_01 ; header comment\n"
            "\t; inner comment\n"
            "\t;\n"
            "\tDamage = 100 ; inline slash\n"
            "\tEmptyRhs =\n"
            "\tQuotedEq = \"A=B\\\"=C\" ; keep inside quotes\n"
            "\tBareFlagStatement\n"
            "\t#include \"common.inc\" ; inc comment\n"
            "\t#define MACRO_X 1 ; def comment\n"
            "\tBeginScript InitTag ; scr hdr\n"
            "\t\tx = 1\n"
            "\tEndScript ; scr end\n"
            "End ; root end\n\n";
        CHECK(formatted == expected);
    }
}
