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
        CHECK_FALSE(defaults.format_scripts);
        CHECK_FALSE(defaults.lua_options.has_value());

        const IniFormatOptions canon = IniFormatOptions::canonical();
        CHECK(canon.indent == LEVEL_INDENT);
        CHECK(canon.enforce_equals);
        CHECK(canon.normalize_end_tokens);
        CHECK(canon.normalize_header_spacing);
        CHECK(canon.normalize_statement_equals);
        CHECK(canon.normalize_comments);
        CHECK(canon.coalesce_blank_lines);
        CHECK(canon.format_scripts);
        CHECK_FALSE(canon.lua_options.has_value());
        CHECK_FALSE(canon == defaults);

        IniFormatOptions diff_scripts = defaults;
        diff_scripts.format_scripts = true;
        CHECK_FALSE(diff_scripts == defaults);

        IniFormatOptions diff_lua = diff_scripts;
        diff_lua.lua_options = lotm::lua::LuaFormatOptions{};
        CHECK_FALSE(diff_lua == diff_scripts);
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

TEST_CASE("INI Format: Embedded BeginScript Lua formatting, lua_options overrides, blank-line preservation, and error fallback", "[ini][serializer][lua][format_options]") {
    SECTION("Single-line Lua stays raw when format_scripts is false and expands idempotently when true or canonical") {
        const std::string raw_ini =
            "Object HeroUnit\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            "        AnimationState = MOVING\n"
            "            BeginScript\n"
            "                if Prev==\"A\" then CurDrawableShowSubObject(\"AXE\") end\n"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "End\n";

        ConstructFile doc{ "hero.ini", true, raw_ini };
        CHECK(doc.errors.empty());

        const std::string raw_printed = doc.print();
        CHECK(raw_printed == raw_ini + "\n");

        const std::string expected_expanded =
            "Object HeroUnit\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            "        AnimationState = MOVING\n"
            "            BeginScript\n"
            "                if Prev == \"A\" then\n"
            "                    CurDrawableShowSubObject(\"AXE\")\n"
            "                end\n"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "End\n\n";

        IniFormatOptions script_only_opts;
        script_only_opts.format_scripts = true;
        std::vector<std::string> warnings;
        const std::string expanded = doc.print(script_only_opts, &warnings);
        CHECK(warnings.empty());
        CHECK(expanded == expected_expanded);

        ConstructFile reparsed_script_only{ "hero.ini", true, expanded };
        CHECK(reparsed_script_only.print(script_only_opts) == expanded);

        const IniFormatOptions canon_opts = IniFormatOptions::canonical();
        const std::string canon_printed = doc.print(canon_opts, &warnings);
        CHECK(warnings.empty());
        CHECK(canon_printed == expected_expanded);

        ConstructFile reparsed_canon{ "hero.ini", true, canon_printed };
        CHECK(reparsed_canon.print(canon_opts) == canon_printed);
    }

    SECTION("lua_options nullopt inherits indent, normalize_comments, and coalesce_blank_lines with allow_ini_comments enabled") {
        const std::string raw_ini =
            "Object ScriptComments\n"
            "    BeginScript\n"
            "        ;semi comment\n"
            "        //slash comment\n"
            "        --lua comment\n"
            "\n"
            "\n"
            "        if Prev==\"A\" then CurDrawableShowSubObject(\"AXE\") end\n"
            "    EndScript\n"
            "End\n";

        ConstructFile doc{ "comments.ini", true, raw_ini };
        IniFormatOptions opts;
        opts.indent = "\t";
        opts.normalize_comments = true;
        opts.coalesce_blank_lines = true;
        opts.format_scripts = true;
        opts.lua_options = std::nullopt;

        std::vector<std::string> warnings;
        const std::string formatted = doc.print(opts, &warnings);
        CHECK(warnings.empty());

        const std::string expected =
            "Object ScriptComments\n"
            "\tBeginScript\n"
            "\t\t; semi comment\n"
            "\t\t// slash comment\n"
            "\t\t-- lua comment\n"
            "\n"
            "\t\tif Prev == \"A\" then\n"
            "\t\t\tCurDrawableShowSubObject(\"AXE\")\n"
            "\t\tend\n"
            "\tEndScript\n"
            "End\n\n";
        CHECK(formatted == expected);

        ConstructFile reparsed{ "comments.ini", true, formatted };
        CHECK(reparsed.print(opts) == formatted);
    }

    SECTION("Explicit lua_options overrides defaults and preserves double blank lines inside BeginScript while collapsing outside") {
        const std::string single_line_ini =
            "Object SingleLineKeep\n"
            "    BeginScript\n"
            "        if Prev==\"A\" then CurDrawableShowSubObject(\"AXE\") end\n"
            "    EndScript\n"
            "End\n";

        ConstructFile single_doc{ "keep_single.ini", true, single_line_ini };
        IniFormatOptions keep_single_opts;
        keep_single_opts.format_scripts = true;
        lotm::lua::LuaFormatOptions lua_keep_single;
        lua_keep_single.expand_single_line_blocks = false;
        lua_keep_single.allow_ini_comments = true;
        keep_single_opts.lua_options = lua_keep_single;

        const std::string kept = single_doc.print(keep_single_opts);
        CHECK(kept ==
            "Object SingleLineKeep\n"
            "    BeginScript\n"
            "        if Prev == \"A\" then CurDrawableShowSubObject(\"AXE\") end\n"
            "    EndScript\n"
            "End\n\n");

        // Preserve double blank lines inside BeginScript while collapsing triple newlines outside
        const CommentNode cmt_before{ "; outside before 1\n\n\n; outside before 2" };
        const ScriptNode scr_first{ "BeginScript", "First", "", "", "EndScript", "", {
            "x=1",
            "",
            "",
            "y=2"
        } };
        const CommentNode cmt_mid{ "; outside mid 1\n\n\n; outside mid 2" };
        const ScriptNode scr_second{ "BeginScript", "Second", "", "", "EndScript", "", {
            "a=1",
            "",
            "",
            "b=2"
        } };
        const CommentNode cmt_after{ "; outside after 1\n\n\n; outside after 2" };

        const std::vector<SerializableNodeRef> refs{
            &cmt_before,
            &scr_first,
            &cmt_mid,
            &scr_second,
            &cmt_after
        };

        IniFormatOptions blank_opts;
        blank_opts.coalesce_blank_lines = true;
        blank_opts.format_scripts = true;
        lotm::lua::LuaFormatOptions lua_keep_blanks;
        lua_keep_blanks.coalesce_blank_lines = false;
        lua_keep_blanks.allow_ini_comments = true;
        blank_opts.lua_options = lua_keep_blanks;

        const std::string printed = serialize_iterative(refs, 0, ".ini", blank_opts);
        const std::string expected =
            "; outside before 1\n"
            "\n"
            "; outside before 2\n"
            "BeginScript First\n"
            "    x = 1\n"
            "\n"
            "\n"
            "    y = 2\n"
            "EndScript\n"
            "; outside mid 1\n"
            "\n"
            "; outside mid 2\n"
            "BeginScript Second\n"
            "    a = 1\n"
            "\n"
            "\n"
            "    b = 2\n"
            "EndScript\n"
            "; outside after 1\n"
            "\n"
            "; outside after 2\n";
        CHECK(printed == expected);

        ConstructLevel blk{
            "Object", { "BlankPreservation" }, "", false,
            "; leading 1\n\n\n; leading 2",
            "", "End", ""
        };
        blk.append(scr_first);
        CHECK(blk.print(0, ".ini", blank_opts) ==
            "; leading 1\n"
            "\n"
            "; leading 2\n"
            "Object BlankPreservation\n"
            "    BeginScript First\n"
            "        x = 1\n"
            "\n"
            "\n"
            "        y = 2\n"
            "    EndScript\n"
            "End\n");
    }

    SECTION("Empty BeginScript serializes cleanly with format_scripts enabled") {
        const std::string empty_script_ini =
            "Object EmptyScriptUnit\n"
            "    BeginScript\n"
            "    EndScript\n"
            "End\n";

        ConstructFile doc{ "empty_script.ini", true, empty_script_ini };
        std::vector<std::string> warnings;
        CHECK(doc.print(IniFormatOptions::canonical(), &warnings) == empty_script_ini + "\n");
        CHECK(warnings.empty());

        // Also cover preserve_script_blanks=true with empty script body (output.size() == body_start)
        IniFormatOptions opts;
        opts.coalesce_blank_lines = true;
        opts.format_scripts = true;
        lotm::lua::LuaFormatOptions lua_opts;
        lua_opts.coalesce_blank_lines = false;
        lua_opts.allow_ini_comments = true;
        opts.lua_options = lua_opts;
        CHECK(doc.print(opts, &warnings) == empty_script_ini + "\n");
        CHECK(warnings.empty());
    }

    SECTION("Malformed Lua and Lua 5.x syntax fall back non-destructively and populate warnings_out") {
        const std::string broken_ini =
            "Object BrokenScripts\n"
            "    BeginScript UnclosedIf\n"
            "        if x then\n"
            "            y()\n"
            "    EndScript\n"
            "    BeginScript LocalFn\n"
            "        local function f() end\n"
            "    EndScript\n"
            "    BeginScript ModuloOp\n"
            "        local r = a % b\n"
            "    EndScript\n"
            "End\n";

        ConstructFile doc{ "broken_scripts.ini", true, broken_ini };
        IniFormatOptions opts;
        opts.format_scripts = true;

        std::vector<std::string> warnings;
        const std::string formatted = doc.print(opts, &warnings);
        // Fallback re-indents original lines at frame.level + 1 without destroying relative inner indent
        CHECK(formatted == broken_ini + "\n");

        REQUIRE(warnings.size() == 3);
        CHECK(warnings[0].find("broken_scripts.ini (BeginScript line 1, file line 3): [unclosed-block] ") == 0);
        CHECK(warnings[1].find("broken_scripts.ini (BeginScript line 1, file line 7): [compat-local-function] ") == 0);
        CHECK(warnings[2].find("broken_scripts.ini (BeginScript line 1, file line 10): [compat-modulo-operator] ") == 0);

        // Passing warnings_out == nullptr falls back cleanly without crashing
        CHECK(doc.print(opts, nullptr) == formatted);

        // Direct ScriptNode::print() with all combinations of source_name and source_line
        const ScriptNode sourced_scr{ "BeginScript", "", "", "", "EndScript", "", { "if x then", "    y()" }, 10, 13 };
        std::vector<std::string> scr_warnings;
        const std::string scr_out = sourced_scr.print(1, ".ini", opts, "direct.ini", &scr_warnings);
        CHECK(scr_out == "    BeginScript\n        if x then\n            y()\n    EndScript\n");
        REQUIRE(scr_warnings.size() == 1);
        CHECK(scr_warnings[0].find("direct.ini (BeginScript line 1, file line 11): [unclosed-block] ") == 0);

        std::vector<std::string> empty_name_sourced_warnings;
        (void)sourced_scr.print(0, ".ini", opts, "", &empty_name_sourced_warnings);
        REQUIRE(empty_name_sourced_warnings.size() == 1);
        CHECK(empty_name_sourced_warnings[0].find("(BeginScript line 1, file line 11): [unclosed-block] ") == 0);

        const ScriptNode synthetic_scr{ "BeginScript", "", "", "", "EndScript", "", { "if x then" }, 0, 0 };
        std::vector<std::string> synth_empty_warnings;
        (void)synthetic_scr.print(0, ".ini", opts, "", &synth_empty_warnings);
        REQUIRE(synth_empty_warnings.size() == 1);
        CHECK(synth_empty_warnings[0].find("(BeginScript line 1): [unclosed-block] ") == 0);

        std::vector<std::string> synth_named_warnings;
        (void)synthetic_scr.print(0, ".ini", opts, "synth.ini", &synth_named_warnings);
        REQUIRE(synth_named_warnings.size() == 1);
        CHECK(synth_named_warnings[0].find("synth.ini (BeginScript line 1): [unclosed-block] ") == 0);

        // Direct ConstructLevel::print() forwards source_name and warnings_out
        const auto& obj = std::get<ConstructLevel>(doc[0]);
        std::vector<std::string> lvl_warnings;
        const std::string lvl_out = obj.print(0, ".ini", opts, "level.ini", &lvl_warnings);
        CHECK(lvl_out == broken_ini);
        REQUIRE(lvl_warnings.size() == 3);
        CHECK(lvl_warnings[0].find("level.ini (BeginScript line 1, file line 3): [unclosed-block] ") == 0);
    }

    SECTION("Embedded newlines in synthetic ScriptNode content, quoted statement '=' before quotes, and cross-item newline coalescing") {
        // Synthetic ScriptNode::content entry containing embedded LF and CRLF splits and re-indents cleanly
        const ScriptNode multiline_scr{
            "BeginScript", "", "", "", "EndScript", "",
            { "if x then\n    y()  \r\n\r\nend" }
        };
        CHECK(multiline_scr.print(1, ".ini") ==
            "    BeginScript\n"
            "        if x then\n"
            "            y()\n"
            "\n"
            "        end\n"
            "    EndScript\n");

        // Statement with quoted key containing escaped quote and '=' before the real '=' separator
        ConstructLevel stmt_blk{ "Object", { "QuotedStmt" }, "", false, "", "", "End", "" };
        stmt_blk.append(StatementNode{ "\"Key\\\"=Inner\"=Val", "" });
        IniFormatOptions stmt_opts;
        stmt_opts.normalize_statement_equals = true;
        CHECK(stmt_blk.print(0, ".ini", stmt_opts) ==
            "Object QuotedStmt\n"
            "    \"Key\\\"=Inner\" = Val\n"
            "End\n");

        // ConstructFile::print with coalesce_blank_lines strips leading '\n' on subsequent non-ScriptNode items
        ConstructFile cf;
        cf.name = "coalesce_items.ini";
        cf.append(ConstructLevel{ "Armor", { "FirstArmor" }, "", false, "", "", "End", "" });
        cf.append(CommentNode{ "\n\n; after leading newlines" });
        IniFormatOptions coal_opts;
        coal_opts.coalesce_blank_lines = true;
        CHECK(cf.print(coal_opts) ==
            "Armor FirstArmor\n"
            "End\n"
            "\n"
            "; after leading newlines\n"
            "\n");
    }

    SECTION("Oversized BeginScript exceeding MAX_LUA_SCRIPT_SIZE falls back safely and records lua size-exceeded warning") {
        IniFormatOptions opts;
        opts.format_scripts = true;

        const std::string half(lotm::lua::MAX_LUA_SCRIPT_SIZE / 2 + 1, 'a');

        // Overflow triggered by line.size() exceeding remaining byte budget
        ScriptNode over_line{ "BeginScript", "OverLine", "", "", "EndScript", "", { half, half }, 4, 7 };
        std::vector<std::string> warnings_line;
        const std::string out_line = over_line.print(0, ".ini", opts, "huge.ini", &warnings_line);
        CHECK(out_line.starts_with("BeginScript OverLine\n    a"));
        CHECK(out_line.ends_with("EndScript\n"));
        REQUIRE(warnings_line.size() == 1);
        CHECK(warnings_line[0].find("huge.ini (BeginScript line 1, file line 5): [size-exceeded] ") == 0);

        // Overflow triggered specifically by the trailing newline byte (exact MAX_LUA_SCRIPT_SIZE content)
        std::string exact_rest(lotm::lua::MAX_LUA_SCRIPT_SIZE - half.size() - 1, 'b');
        ScriptNode over_nl{ "BeginScript", "OverNl", "", "", "EndScript", "", { half, std::move(exact_rest) }, 0, 0 };
        std::vector<std::string> warnings_nl;
        const std::string out_nl = over_nl.print(0, ".ini", opts, "", &warnings_nl);
        CHECK(out_nl.starts_with("BeginScript OverNl\n    a"));
        REQUIRE(warnings_nl.size() == 1);
        CHECK(warnings_nl[0].find("(BeginScript line 1): [size-exceeded] ") == 0);
    }
}
