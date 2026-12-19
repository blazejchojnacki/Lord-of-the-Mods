/**
 * @file tests/cpp/ini/test_diagnostics_repair.cpp
 * @brief Exhaustive Catch2 unit, boundary, security, and repair tests for ConstructFile::validate() and ConstructFile::repair().
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "ini/ast.hpp"
#include "ini/delimiter_group.hpp"
#include "ini/diagnostics.hpp"
#include "ini/parser.hpp"
#include "ini/schema.hpp"

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

using namespace lotm::ini;

namespace {

    [[nodiscard]] std::size_t count_by_code(
        const std::vector<IniDiagnostic>& diags,
        std::string_view code
    ) {
        return static_cast<std::size_t>(std::ranges::count_if(diags, [&](const IniDiagnostic& d) {
            return d.code == code;
        }));
    }

    [[nodiscard]] const IniDiagnostic* find_by_code(
        const std::vector<IniDiagnostic>& diags,
        std::string_view code
    ) {
        const auto it = std::ranges::find_if(diags, [&](const IniDiagnostic& d) {
            return d.code == code;
        });
        return it == diags.end() ? nullptr : &(*it);
    }

    [[nodiscard]] ConstructLevel make_nested_chain(std::size_t count, std::size_t leaf_line = 100) {
        ConstructLevel leaf{ "LevelLeaf", {}, "", false, "", "", "End", "", false, Arity::Zero, leaf_line, leaf_line + 1 };
        for (std::size_t i = 1; i < count; ++i) {
            ConstructLevel parent{
                "Level" + std::to_string(count - 1 - i),
                {},
                "",
                false,
                "",
                "",
                "End",
                "",
                false,
                Arity::Zero,
                count - i,
                leaf_line + i
            };
            parent.append(std::move(leaf));
            leaf = std::move(parent);
        }
        return leaf;
    }

} // namespace

TEST_CASE("INI Diagnostics: IniDiagnostic types, severity labels, and helper predicates", "[ini][diagnostics]") {
    SECTION("diagnostic_severity_label covers Error, Warning, and out-of-range fallback") {
        STATIC_REQUIRE(diagnostic_severity_label(DiagnosticSeverity::Error) == "error");
        STATIC_REQUIRE(diagnostic_severity_label(DiagnosticSeverity::Warning) == "warning");

        CHECK(diagnostic_severity_label(DiagnosticSeverity::Error) == "error");
        CHECK(diagnostic_severity_label(DiagnosticSeverity::Warning) == "warning");

        const auto invalid_severity = static_cast<DiagnosticSeverity>(99);
        CHECK(diagnostic_severity_label(invalid_severity) == "error");
    }

    SECTION("IniDiagnostic defaults and equality comparison across all fields") {
        const IniDiagnostic def{};
        CHECK(def.message.empty());
        CHECK(def.severity == DiagnosticSeverity::Error);
        CHECK(def.line == 0);
        CHECK(def.column == 0);
        CHECK(def.code.empty());

        const IniDiagnostic a{ "msg", DiagnosticSeverity::Warning, 12, 1, std::string{ DIAG_MISSING_EQUALS } };
        const IniDiagnostic b = a;
        CHECK(a == b);

        IniDiagnostic diff_msg = a;
        diff_msg.message = "other";
        CHECK_FALSE(a == diff_msg);

        IniDiagnostic diff_sev = a;
        diff_sev.severity = DiagnosticSeverity::Error;
        CHECK_FALSE(a == diff_sev);

        IniDiagnostic diff_line = a;
        diff_line.line = 13;
        CHECK_FALSE(a == diff_line);

        IniDiagnostic diff_col = a;
        diff_col.column = 2;
        CHECK_FALSE(a == diff_col);

        IniDiagnostic diff_code = a;
        diff_code.code = std::string{ DIAG_UNEXPECTED_EQUALS };
        CHECK_FALSE(a == diff_code);
    }

    SECTION("check_construct_level_bounds_error and check_script_bounds_error cover exact limits and all overflow paths") {
        const std::string max_block(SAGE_MAX_BLOCK_NAME_LEN, 'A');
        const std::string over_block(SAGE_MAX_BLOCK_NAME_LEN + 1, 'A');
        const std::string max_ident(SAGE_MAX_IDENTIFIER_LEN, 'B');
        const std::string over_ident(SAGE_MAX_IDENTIFIER_LEN + 1, 'B');

        // Exact valid boundaries
        const std::vector<std::string> valid_two_args{ max_block, std::string(SAGE_MAX_IDENTIFIER_LEN - SAGE_MAX_BLOCK_NAME_LEN - 1, 'C') };
        CHECK_FALSE(check_construct_level_bounds_error(max_block, max_block, valid_two_args).has_value());
        CHECK_FALSE(check_construct_level_bounds_error("", max_block, valid_two_args).has_value());

        const std::vector<std::string> valid_sv_arg{ max_ident };
        CHECK_FALSE(check_construct_level_bounds_error("Curve", "FCurve", valid_sv_arg).has_value());

        // Property overflow
        const auto prop_err = check_construct_level_bounds_error(over_block, "FCurve", {});
        REQUIRE(prop_err.has_value());
        CHECK(prop_err->find("Block property length") != std::string::npos);

        // Delimiter overflow
        const auto delim_err = check_construct_level_bounds_error("", over_block, {});
        REQUIRE(delim_err.has_value());
        CHECK(delim_err->find("Block delimiter length") != std::string::npos);

        // args[0] overflow when property is empty (> SAGE_MAX_BLOCK_NAME_LEN)
        const std::vector<std::string> over_name_args{ over_block };
        const auto name_err = check_construct_level_bounds_error("", "Object", over_name_args);
        REQUIRE(name_err.has_value());
        CHECK(name_err->find("Block name length") != std::string::npos);

        // Single argument overflow (> SAGE_MAX_IDENTIFIER_LEN) with non-empty property
        const std::vector<std::string> over_sv_arg{ over_ident };
        const auto sv_arg_err = check_construct_level_bounds_error("Curve", "FCurve", over_sv_arg);
        REQUIRE(sv_arg_err.has_value());
        CHECK(sv_arg_err->find("Block argument length") != std::string::npos);

        // Subsequent argument overflow (> SAGE_MAX_IDENTIFIER_LEN) with empty property
        const std::vector<std::string> over_second_arg{ "Valid", over_ident };
        const auto second_arg_err = check_construct_level_bounds_error("", "Object", over_second_arg);
        REQUIRE(second_arg_err.has_value());
        CHECK(second_arg_err->find("Block argument length") != std::string::npos);

        // Joined arguments overflow (256 + 1 + 256 = 513 > 512)
        const std::vector<std::string> over_joined{ max_block, max_block };
        const auto joined_err = check_construct_level_bounds_error("", "Object", over_joined);
        REQUIRE(joined_err.has_value());
        CHECK(joined_err->find("Joined block arguments length") != std::string::npos);

        // ScriptNode exact valid boundaries and overflows
        CHECK_FALSE(check_script_bounds_error(max_block, max_ident).has_value());
        CHECK(check_script_bounds_error(over_block, "").has_value());
        CHECK(check_script_bounds_error("BeginScript", over_ident).has_value());
    }

    SECTION("DelimiterGroup::match_level_with_fallthrough covers valid, optional, structured, and invalid queries") {
        constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
        const DelimiterGroup obj_group = DelimiterGroup::from_builtin(object_idx);

        // Direct hits and optional fallthrough (L1 AddModule/ReplaceModule is optional -> falls through to L2)
        CHECK(obj_group.match_level_with_fallthrough(0, "Object") == 0);
        CHECK(obj_group.match_level_with_fallthrough(1, "AddModule") == 1);
        CHECK(obj_group.match_level_with_fallthrough(1, "Behavior") == 2);
        CHECK(obj_group.match_level_with_fallthrough(2, "Draw") == 2);
        CHECK(obj_group.match_level_with_fallthrough(3, "= FCurve") == 3);

        // Stops at mandatory L2 when searching from optional L1
        CHECK_FALSE(obj_group.match_level_with_fallthrough(1, "ModelConditionState").has_value());

        // StructuredValue query does not match ConstructClass rule
        CHECK_FALSE(obj_group.match_level_with_fallthrough(2, "= Draw").has_value());

        // Out-of-range, malformed template, overlong token count, and empty query
        CHECK_FALSE(obj_group.match_level_with_fallthrough(obj_group.size(), "Object").has_value());
        CHECK_FALSE(obj_group.match_level_with_fallthrough(0, "Object <unclosed").has_value());
        CHECK_FALSE(obj_group.match_level_with_fallthrough(0, "T1 T2 T3 T4 T5 T6 T7 T8 T9").has_value());
        CHECK_FALSE(obj_group.match_level_with_fallthrough(0, "").has_value());
        CHECK_FALSE(obj_group.match_level_with_fallthrough(0, "=").has_value());
    }
}

TEST_CASE("INI Diagnostics: ConstructFile::validate() structural, security, and bounds checks", "[ini][diagnostics][security]") {
    SECTION("Empty document and non-diagnostic node kinds return zero diagnostics") {
        ConstructFile cf;
        CHECK(cf.validate().empty());

        cf.append(CommentNode{ "; standalone comment", 1, 1 });
        cf.append(IncludeNode{ "\"common.inc\"", "", 2 });
        cf.append(DefineNode{ "#define DAMAGE 10", "", 3 });
        cf.append(StatementNode{ "MaxHealth = 500", "; hp", 4 });
        cf.append(StatementNode{ "EndGame = YES", "", 5 });
        cf.append(StatementNode{ "", "", 6 });
        cf.append(StatementNode{ "   \t  ", "", 7 });
        cf.append(ScriptNode{ "BeginScript", "OnCreated", "", "", "EndScript", "", { "x = 1" }, 8, 10 });
        CHECK(cf.validate().empty());
    }

    SECTION("unclosed-block: parsed malformed INI and synthetic ConstructLevel / ScriptNode") {
        // Parsed malformed INI with unclosed ConstructLevel
        ConstructFile parsed_lvl{
            "unclosed_lvl.ini",
            false,
            "Object GondorSoldier\n"
            "    Side = Men\n"
        };
        const auto parsed_lvl_diags = parsed_lvl.validate();
        REQUIRE(count_by_code(parsed_lvl_diags, DIAG_UNCLOSED_BLOCK) == 1);
        const auto* d_lvl = find_by_code(parsed_lvl_diags, DIAG_UNCLOSED_BLOCK);
        REQUIRE(d_lvl != nullptr);
        CHECK(d_lvl->severity == DiagnosticSeverity::Error);
        CHECK(d_lvl->line == 1);
        CHECK(d_lvl->column == 1);
        CHECK(d_lvl->message.find("Unclosed 'Object' block at unclosed_lvl.ini:1") != std::string::npos);

        // Parsed malformed INI with unclosed ScriptNode
        ConstructFile parsed_script{
            "unclosed_script.ini",
            false,
            "Object ScriptHolder\n"
            "    BeginScript\n"
            "        CurDrawableShowSubObject(\"SWORD\")\n"
        };
        const auto parsed_script_diags = parsed_script.validate();
        REQUIRE(count_by_code(parsed_script_diags, DIAG_UNCLOSED_BLOCK) == 2);
        CHECK(std::ranges::any_of(parsed_script_diags, [](const IniDiagnostic& d) {
            return d.code == DIAG_UNCLOSED_BLOCK &&
                d.message.find("Unclosed BeginScript block at unclosed_script.ini:2") != std::string::npos;
        }));

        // Synthetic nodes with empty end_token and empty file name -> "<memory>"
        ConstructFile synthetic;
        ConstructLevel open_lvl{ "Object", { "Hero" }, "", false, "", "", "", "", false, Arity::One, 4, 0 };
        open_lvl.append(ScriptNode{ "BeginScript", "", "", "", "", "", {}, 5, 0 });
        synthetic.append(std::move(open_lvl));

        const auto synth_diags = synthetic.validate();
        REQUIRE(synth_diags.size() == 2);
        CHECK(synth_diags[0].code == DIAG_UNCLOSED_BLOCK);
        CHECK(synth_diags[0].message == "Unclosed 'Object' block at <memory>:4");
        CHECK(synth_diags[1].code == DIAG_UNCLOSED_BLOCK);
        CHECK(synth_diags[1].message == "Unclosed BeginScript block at <memory>:5");
    }

    SECTION("stray-end: case-insensitive End / END / end at root and nested") {
        ConstructFile cf;
        cf.name = "stray.ini";
        cf.append(StatementNode{ "End", "", 1 });
        cf.append(StatementNode{ "  END ; comment-like", "", 2 });

        ConstructLevel blk{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 3, 7 };
        blk.append(StatementNode{ "Side = Men", "", 4 });
        blk.append(StatementNode{ "end", "; stray nested", 5 });
        blk.append(StatementNode{ "EndTime = 10", "", 6 });
        cf.append(std::move(blk));

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 3);
        CHECK(diags[0].code == DIAG_STRAY_END);
        CHECK(diags[0].severity == DiagnosticSeverity::Error);
        CHECK(diags[0].line == 1);
        CHECK(diags[0].column == 1);
        CHECK(diags[0].message.find("Stray closing keyword 'End' at stray.ini:1") != std::string::npos);

        CHECK(diags[1].code == DIAG_STRAY_END);
        CHECK(diags[1].line == 2);

        CHECK(diags[2].code == DIAG_STRAY_END);
        CHECK(diags[2].line == 5);
        CHECK(diags[2].message.find("Stray closing keyword 'end' at stray.ini:5") != std::string::npos);
    }

    SECTION("depth-exceeded: exact MAX_INI_DEPTH - 1 boundary vs MAX_INI_DEPTH for ConstructLevel and ScriptNode") {
        // Exact valid boundary: 16 nested ConstructLevels -> depths 0..15 (MAX_INI_DEPTH - 1)
        ConstructFile valid_cf;
        valid_cf.name = "depth_ok.ini";
        valid_cf.append(make_nested_chain(MAX_INI_DEPTH, 20));
        CHECK(valid_cf.validate().empty());

        // Exact overflow: 17 nested ConstructLevels -> leaf at depth 16 (MAX_INI_DEPTH)
        ConstructFile overflow_cf;
        overflow_cf.name = "depth_bad.ini";
        overflow_cf.append(make_nested_chain(MAX_INI_DEPTH + 1, 30));
        const auto overflow_diags = overflow_cf.validate();
        REQUIRE(overflow_diags.size() == 1);
        CHECK(overflow_diags[0].code == DIAG_DEPTH_EXCEEDED);
        CHECK(overflow_diags[0].severity == DiagnosticSeverity::Error);
        CHECK(overflow_diags[0].line == 30);
        CHECK(overflow_diags[0].message.find("Maximum INI depth (16) exceeded in depth_bad.ini") != std::string::npos);

        // ScriptNode at exact boundary MAX_INI_DEPTH - 1 (inside 15 levels) -> valid
        ConstructFile script_ok;
        script_ok.name = "script_depth_ok.ini";
        {
            ConstructLevel chain = make_nested_chain(MAX_INI_DEPTH - 1, 15);
            ConstructLevel* cursor = &chain;
            while (!cursor->items.empty()) {
                cursor = &std::get<ConstructLevel>(cursor->items[0]);
            }
            cursor->append(ScriptNode{ "BeginScript", "", "", "", "EndScript", "", {}, 16, 17 });
            script_ok.append(std::move(chain));
        }
        CHECK(script_ok.validate().empty());

        // ScriptNode at MAX_INI_DEPTH (inside 16 levels) -> flagged
        ConstructFile script_bad;
        script_bad.name = ""; // Also covers "<memory>" branch in format_depth_exceeded_error
        {
            ConstructLevel chain = make_nested_chain(MAX_INI_DEPTH, 16);
            ConstructLevel* cursor = &chain;
            while (!cursor->items.empty()) {
                cursor = &std::get<ConstructLevel>(cursor->items[0]);
            }
            cursor->append(ScriptNode{ "BeginScript", "", "", "", "EndScript", "", {}, 17, 18 });
            script_bad.append(std::move(chain));
        }
        const auto script_bad_diags = script_bad.validate();
        REQUIRE(script_bad_diags.size() == 1);
        CHECK(script_bad_diags[0].code == DIAG_DEPTH_EXCEEDED);
        CHECK(script_bad_diags[0].line == 17);
        CHECK(script_bad_diags[0].message.find("<memory>") != std::string::npos);

        // start_level + depth boundary: start_level = MAX_INI_DEPTH - 1 -> root valid (15), child flagged (16)
        ConstructFile inc_depth;
        inc_depth.name = "fragment.inc";
        inc_depth.start_level = static_cast<int>(MAX_INI_DEPTH - 1);
        ConstructLevel root_blk{ "Draw", {}, "", false, "", "", "End", "", false, Arity::Zero, 1, 4 };
        root_blk.append(ConstructLevel{ "Child", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 3 });
        inc_depth.append(std::move(root_blk));
        const auto inc_diags = inc_depth.validate();
        REQUIRE(inc_diags.size() == 1);
        CHECK(inc_diags[0].code == DIAG_DEPTH_EXCEEDED);
        CHECK(inc_diags[0].line == 2);

        // Negative start_level is clamped to 0 without crashing
        ConstructFile neg_start;
        neg_start.start_level = -5;
        neg_start.append(ConstructLevel{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 1, 2 });
        CHECK(neg_start.validate().empty());

        // Extreme start_level (INT_MAX) clamps cleanly to MAX_INI_DEPTH without signed overflow
        ConstructFile max_start;
        max_start.name = "max_start.ini";
        max_start.start_level = std::numeric_limits<int>::max();
        {
            ConstructLevel outer{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 1, 4 };
            outer.append(ConstructLevel{ "ArmorSet", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 3 });
            max_start.append(std::move(outer));
        }
        const auto max_diags = max_start.validate();
        CHECK(count_by_code(max_diags, DIAG_DEPTH_EXCEEDED) == 2);

        // Unnamed custom DelimiterGroup renders '<custom>' in invalid-nesting message
        const DelimiterGroup unnamed_custom{
            std::vector<std::vector<std::string>>{ { "RootBlock" }, { "ChildBlock" } }
        };
        ConstructFile unnamed_cf;
        unnamed_cf.name = "unnamed_custom.ini";
        unnamed_cf.delimiters = { unnamed_custom };
        {
            ConstructLevel root{ "RootBlock", {}, "", false, "", "", "End", "", false, Arity::Zero, 1, 4 };
            root.append(ConstructLevel{ "WrongChild", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 3 });
            unnamed_cf.append(std::move(root));
        }
        const auto unnamed_diags = unnamed_cf.validate();
        REQUIRE(unnamed_diags.size() == 1);
        CHECK(unnamed_diags[0].code == DIAG_INVALID_NESTING);
        CHECK(unnamed_diags[0].message.find("inside schema '<custom>'") != std::string::npos);
    }

    SECTION("bounds-exceeded: programmatically mutated ConstructLevel and ScriptNode fields") {
        const std::string over_256(SAGE_MAX_BLOCK_NAME_LEN + 1, 'X');
        const std::string exact_256(SAGE_MAX_BLOCK_NAME_LEN, 'Y');
        const std::string over_512(SAGE_MAX_IDENTIFIER_LEN + 1, 'Z');

        ConstructFile cf;
        cf.name = "mutated_bounds.ini";

        // Mutated property > 256
        ConstructLevel bad_prop{ "FCurve", {}, "Curve", true, "", "", "End", "", true, Arity::Zero, 1, 2 };
        bad_prop.property = over_256;
        cf.append(std::move(bad_prop));

        // Mutated delimiter > 256
        ConstructLevel bad_delim{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 3, 4 };
        bad_delim.delimiter = over_256;
        cf.append(std::move(bad_delim));

        // Mutated args[0] > 256 (empty property)
        ConstructLevel bad_arg0{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 5, 6 };
        bad_arg0.args[0] = over_256;
        cf.append(std::move(bad_arg0));

        // Mutated args[1] > 512
        ConstructLevel bad_arg1{ "ChildObject", { "Hero", "Parent" }, "", false, "", "", "End", "", false, Arity::Two, 7, 8 };
        bad_arg1.args[1] = over_512;
        cf.append(std::move(bad_arg1));

        // Mutated joined args > 512 (256 + 1 + 256 = 513)
        ConstructLevel bad_joined{ "ChildObject", { "A", "B" }, "", false, "", "", "End", "", false, Arity::Two, 9, 10 };
        bad_joined.args = { exact_256, exact_256 };
        cf.append(std::move(bad_joined));

        // Mutated ScriptNode name > 256
        ScriptNode bad_script_name{ "BeginScript", "", "", "", "EndScript", "", {}, 11, 12 };
        bad_script_name.name = over_256;
        cf.append(std::move(bad_script_name));

        // Mutated ScriptNode identifier > 512
        ScriptNode bad_script_id{ "BeginScript", "Ok", "", "", "EndScript", "", {}, 13, 14 };
        bad_script_id.identifier = over_512;
        cf.append(std::move(bad_script_id));

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 7);
        for (const auto& diag : diags) {
            CHECK(diag.code == DIAG_BOUNDS_EXCEEDED);
            CHECK(diag.severity == DiagnosticSeverity::Error);
            CHECK(diag.column == 1);
        }
        CHECK(diags[0].line == 1);
        CHECK(diags[1].line == 3);
        CHECK(diags[2].line == 5);
        CHECK(diags[3].line == 7);
        CHECK(diags[4].line == 9);
        CHECK(diags[5].line == 11);
        CHECK(diags[6].line == 13);
    }
}

TEST_CASE("INI Diagnostics: ConstructFile::validate() schema nesting, equals, and arity checks", "[ini][diagnostics][schema]") {
    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto weapon_idx = find_builtin_group_index(schema_tables::G_WEAPON).value();

    SECTION("Multi-group root files (SingleLevel + Object) validate with zero false positives") {
        ConstructFile cf;
        cf.name = "mixed.ini";
        cf.delimiters = {
            DelimiterGroup::from_builtin(single_idx),
            DelimiterGroup::from_builtin(object_idx)
        };
        cf.append(ConstructLevel{ "AudioEvent", { "SwordClang" }, "", false, "", "", "End", "", false, Arity::One, 1, 3 });
        cf.append(ConstructLevel{ "Object", { "GondorSoldier" }, "", false, "", "", "End", "", false, Arity::One, 4, 6 });

        CHECK(cf.validate().empty());
    }

    SECTION("Invalid root block fails without cascading invalid-nesting onto children") {
        ConstructFile cf;
        cf.name = "bad_root.ini";
        cf.delimiters = { DelimiterGroup::from_builtin(object_idx) };

        ConstructLevel bad_root{ "Weapon", { "Anduril" }, "", false, "", "", "End", "", false, Arity::One, 1, 5 };
        bad_root.append(ConstructLevel{ "DamageNugget", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 4 });
        cf.append(std::move(bad_root));

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].code == DIAG_INVALID_NESTING);
        CHECK(diags[0].severity == DiagnosticSeverity::Error);
        CHECK(diags[0].line == 1);
        CHECK(diags[0].message.find("Invalid root block 'Weapon' for active schema(s) at bad_root.ini:1") != std::string::npos);
    }

    SECTION("Invalid child block (Weapon inserted inside Object) emits invalid-nesting") {
        ConstructFile cf{
            "bad_child.ini",
            true,
            "Object GondorSoldier\n"
            "    Side = Men\n"
            "End\n"
        };
        auto* obj = cf.find_block("Object");
        REQUIRE(obj != nullptr);
        obj->append(ConstructLevel{ "Weapon", { "Sword" }, "", false, "", "", "End", "", false, Arity::One, 10, 12 });

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].code == DIAG_INVALID_NESTING);
        CHECK(diags[0].severity == DiagnosticSeverity::Error);
        CHECK(diags[0].line == 10);
        CHECK(diags[0].message.find("Invalid nested block 'Weapon' inside schema 'Object' at bad_child.ini:10") != std::string::npos);
    }

    SECTION("Optional wrapper fallthrough vs stacked optional wrappers") {
        // Valid fallthrough: Object -> Behavior = -> ModelConditionState =
        // AND Object -> AddModule -> Behavior =
        const std::string valid_ini =
            "Object GondorTower\n"
            "    Behavior = SlowDeathBehavior ModuleTag_Death\n"
            "        ModelConditionState = DYING\n"
            "        End\n"
            "    End\n"
            "    AddModule\n"
            "        Behavior = PassiveAreaEffectBehavior ModuleTag_Aura\n"
            "        End\n"
            "    End\n"
            "End\n";
        ConstructFile valid_cf{ "optional_ok.ini", true, valid_ini };
        CHECK(valid_cf.validate().empty());

        // Invalid stacked optional wrappers: Object -> ReplaceModule -> AddModule
        ConstructFile stacked_cf;
        stacked_cf.name = "stacked.ini";
        stacked_cf.delimiters = { DelimiterGroup::from_builtin(object_idx) };

        ConstructLevel obj{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 1, 7 };
        ConstructLevel replace_mod{ "ReplaceModule", { "ModuleTag_01" }, "", false, "", "", "End", "", false, Arity::One, 2, 6 };
        replace_mod.append(ConstructLevel{ "AddModule", {}, "", false, "", "", "End", "", false, Arity::Zero, 3, 5 });
        obj.append(std::move(replace_mod));
        stacked_cf.append(std::move(obj));

        const auto diags = stacked_cf.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].code == DIAG_INVALID_NESTING);
        CHECK(diags[0].line == 3);
        CHECK(diags[0].message.find("Invalid nested block 'AddModule' inside schema 'Object'") != std::string::npos);
    }

    SECTION("StructuredValue matching and mismatching (level mismatch and ConstructClass kind mismatch)") {
        // Valid StructuredValue: Object -> Behavior = -> Curve = FCurve
        const std::string valid_sv =
            "Object ParticleHost\n"
            "    Behavior = SlowDeathBehavior ModuleTag_01\n"
            "        Curve = FCurve\n"
            "            Key = 0 1\n"
            "        End\n"
            "    End\n"
            "End\n";
        ConstructFile sv_ok{ "sv_ok.ini", true, valid_sv };
        CHECK(sv_ok.validate().empty());

        // Mismatch 1: StructuredValue FCurve directly under Object (L1/L2, not L3)
        ConstructFile sv_wrong_level;
        sv_wrong_level.name = "sv_wrong_level.ini";
        sv_wrong_level.delimiters = { DelimiterGroup::from_builtin(object_idx) };
        {
            ConstructLevel obj{ "Object", { "Host" }, "", false, "", "", "End", "", false, Arity::One, 1, 5 };
            obj.append(ConstructLevel{ "FCurve", {}, "Curve", true, "", "", "End", "", true, Arity::Zero, 2, 4 });
            sv_wrong_level.append(std::move(obj));
        }
        const auto wrong_lvl_diags = sv_wrong_level.validate();
        REQUIRE(wrong_lvl_diags.size() == 1);
        CHECK(wrong_lvl_diags[0].code == DIAG_INVALID_NESTING);
        CHECK(wrong_lvl_diags[0].line == 2);

        // Mismatch 2: StructuredValue query ("= Draw") against ConstructClass rule ("Draw =") at L2
        ConstructFile sv_wrong_kind;
        sv_wrong_kind.name = "sv_wrong_kind.ini";
        sv_wrong_kind.delimiters = { DelimiterGroup::from_builtin(object_idx) };
        {
            ConstructLevel obj{ "Object", { "Host" }, "", false, "", "", "End", "", false, Arity::One, 1, 5 };
            obj.append(ConstructLevel{ "Draw", { "W3D", "Tag" }, "SomeProp", true, "", "", "End", "", true, Arity::Two, 2, 4 });
            sv_wrong_kind.append(std::move(obj));
        }
        const auto wrong_kind_diags = sv_wrong_kind.validate();
        REQUIRE(wrong_kind_diags.size() == 1);
        CHECK(wrong_kind_diags[0].code == DIAG_INVALID_NESTING);
        CHECK(wrong_kind_diags[0].line == 2);

        // Bare ConstructClass FCurve (empty property) and spoofed '= FCurve' must not match '= FCurve'
        ConstructFile cc_spoof_sv;
        cc_spoof_sv.name = "cc_spoof_sv.ini";
        cc_spoof_sv.delimiters = { DelimiterGroup::from_builtin(object_idx) };
        {
            ConstructLevel obj{ "Object", { "Host" }, "", false, "", "", "End", "", false, Arity::One, 1, 9 };
            ConstructLevel beh{ "Behavior", { "SlowDeathBehavior", "Tag_01" }, "", true, "", "", "End", "", true, Arity::Two, 2, 8 };
            beh.append(ConstructLevel{ "FCurve", {}, "", false, "", "", "End", "", false, Arity::Zero, 3, 4 });
            beh.append(ConstructLevel{ "= FCurve", {}, "", false, "", "", "End", "", false, Arity::Zero, 5, 6 });
            beh.append(ConstructLevel{ "= FCurve", {}, "Angle", true, "", "", "End", "", true, Arity::Zero, 7, 7 });
            obj.append(std::move(beh));
            cc_spoof_sv.append(std::move(obj));
        }
        const auto spoof_diags = cc_spoof_sv.validate();
        REQUIRE(spoof_diags.size() == 3);
        CHECK(spoof_diags[0].code == DIAG_INVALID_NESTING);
        CHECK(spoof_diags[0].line == 3);
        CHECK(spoof_diags[1].code == DIAG_INVALID_NESTING);
        CHECK(spoof_diags[1].line == 5);
        CHECK(spoof_diags[2].code == DIAG_INVALID_NESTING);
        CHECK(spoof_diags[2].line == 7);
    }

    SECTION(".inc fragment with start_level > 0 validates Draw = and AddModule at root and rejects L0 Object") {
        const std::string inc_text =
            "Draw = W3DScriptedModelDraw ModuleTag_01\n"
            "    DefaultModelConditionState\n"
            "    End\n"
            "End\n";
        ConstructFile inc_cf{ "hero_draw.inc", true, inc_text };
        REQUIRE(inc_cf.start_level == 1);
        CHECK(inc_cf.validate().empty());

        // AddModule at start_level = 1 with Draw child -> valid
        ConstructFile inc_wrap;
        inc_wrap.name = "wrap.inc";
        inc_wrap.delimiters = { DelimiterGroup::from_builtin(object_idx) };
        inc_wrap.start_level = 1;
        ConstructLevel add_mod{ "AddModule", {}, "", false, "", "", "End", "", false, Arity::Zero, 1, 4 };
        add_mod.append(ConstructLevel{ "Draw", { "W3D", "Tag_01" }, "", true, "", "", "End", "", true, Arity::Two, 2, 3 });
        inc_wrap.append(std::move(add_mod));
        CHECK(inc_wrap.validate().empty());

        // L0 Object at start_level = 1 -> invalid root block
        inc_wrap.append(ConstructLevel{ "Object", { "IllegalAtL1" }, "", false, "", "", "End", "", false, Arity::One, 5, 6 });
        const auto diags = inc_wrap.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].code == DIAG_INVALID_NESTING);
        CHECK(diags[0].line == 5);
    }

    SECTION("Empty delimiters skips nesting checks without crashing") {
        ConstructFile cf;
        cf.name = "no_schema.ini";
        cf.delimiters.clear();

        ConstructLevel outer{ "ArbitraryRoot", { "Foo" }, "", false, "", "", "End", "", false, Arity::One, 1, 5 };
        outer.append(ConstructLevel{ "ArbitraryChild", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 4 });
        cf.append(std::move(outer));

        CHECK(cf.validate().empty());
    }

    SECTION("missing-equals and unexpected-equals cover StructuredValue and ConstructClass cases") {
        ConstructFile cf;
        cf.name = "equals.ini";

        // StructuredValue missing '=' -> missing-equals
        cf.append(ConstructLevel{ "FCurve", {}, "Curve", false, "", "", "End", "", true, Arity::Zero, 1, 2 });
        // StructuredValue with '=' -> valid
        cf.append(ConstructLevel{ "FCurve", {}, "Curve", true, "", "", "End", "", true, Arity::Zero, 3, 4 });
        // ConstructClass expects_equals=true, non-empty args, has_equals=false -> missing-equals
        cf.append(ConstructLevel{ "Draw", { "W3D", "Tag_01" }, "", false, "", "", "End", "", true, Arity::Two, 5, 6 });
        // ConstructClass expects_equals=true, non-empty args, has_equals=true -> valid
        cf.append(ConstructLevel{ "Draw", { "W3D", "Tag_01" }, "", true, "", "", "End", "", true, Arity::Two, 7, 8 });
        // ConstructClass expects_equals=true, empty args, has_equals=true -> unexpected-equals
        cf.append(ConstructLevel{ "Animation", {}, "", true, "", "", "End", "", true, Arity::Any, 9, 10 });
        // ConstructClass expects_equals=true, empty args, has_equals=false -> valid
        cf.append(ConstructLevel{ "Animation", {}, "", false, "", "", "End", "", true, Arity::Any, 11, 12 });
        // ConstructClass expects_equals=false, has_equals=true -> unexpected-equals
        cf.append(ConstructLevel{ "Object", { "Hero" }, "", true, "", "", "End", "", false, Arity::One, 13, 14 });
        // ConstructClass expects_equals=false, has_equals=false -> valid
        cf.append(ConstructLevel{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 15, 16 });

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 4);

        CHECK(diags[0].code == DIAG_MISSING_EQUALS);
        CHECK(diags[0].severity == DiagnosticSeverity::Warning);
        CHECK(diags[0].line == 1);
        CHECK(diags[0].message.find("missing '=' after property 'Curve' for delimiter 'FCurve'") != std::string::npos);

        CHECK(diags[1].code == DIAG_MISSING_EQUALS);
        CHECK(diags[1].severity == DiagnosticSeverity::Warning);
        CHECK(diags[1].line == 5);
        CHECK(diags[1].message.find("missing '=' after delimiter 'Draw'") != std::string::npos);

        CHECK(diags[2].code == DIAG_UNEXPECTED_EQUALS);
        CHECK(diags[2].severity == DiagnosticSeverity::Warning);
        CHECK(diags[2].line == 9);
        CHECK(diags[2].message.find("unexpected '=' after delimiter 'Animation'") != std::string::npos);

        CHECK(diags[3].code == DIAG_UNEXPECTED_EQUALS);
        CHECK(diags[3].severity == DiagnosticSeverity::Warning);
        CHECK(diags[3].line == 13);
        CHECK(diags[3].message.find("unexpected '=' after delimiter 'Object'") != std::string::npos);
    }

    SECTION("arity-mismatch covers Zero, One, Two (too few and too many) vs Any") {
        ConstructFile cf;
        cf.name = "arity.ini";

        // Arity::Zero: 0 valid, 1 mismatch
        cf.append(ConstructLevel{ "AddModule", {}, "", false, "", "", "End", "", false, Arity::Zero, 1, 2 });
        cf.append(ConstructLevel{ "AddModule", { "Extra" }, "", false, "", "", "End", "", false, Arity::Zero, 3, 4 });

        // Arity::One: 0 mismatch, 1 valid, 2 mismatch
        cf.append(ConstructLevel{ "Object", {}, "", false, "", "", "End", "", false, Arity::One, 5, 6 });
        cf.append(ConstructLevel{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 7, 8 });
        cf.append(ConstructLevel{ "Object", { "Hero", "(Extra)" }, "", false, "", "", "End", "", false, Arity::One, 9, 10 });

        // Arity::Two: 1 mismatch, 2 valid, 3 mismatch
        cf.append(ConstructLevel{ "ChildObject", { "OnlyOne" }, "", false, "", "", "End", "", false, Arity::Two, 11, 12 });
        cf.append(ConstructLevel{ "ChildObject", { "Child", "Parent" }, "", false, "", "", "End", "", false, Arity::Two, 13, 14 });
        cf.append(ConstructLevel{ "ChildObject", { "Child", "Parent", "Extra" }, "", false, "", "", "End", "", false, Arity::Two, 15, 16 });

        // Arity::Any: 0, 1, 2, 4 args all valid
        cf.append(ConstructLevel{ "ModelConditionState", {}, "", false, "", "", "End", "", true, Arity::Any, 17, 18 });
        cf.append(ConstructLevel{ "ModelConditionState", { "A" }, "", true, "", "", "End", "", true, Arity::Any, 19, 20 });
        cf.append(ConstructLevel{ "ModelConditionState", { "A", "B", "C", "D" }, "", true, "", "", "End", "", true, Arity::Any, 21, 22 });

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 5);

        CHECK(diags[0].code == DIAG_ARITY_MISMATCH);
        CHECK(diags[0].severity == DiagnosticSeverity::Warning);
        CHECK(diags[0].line == 3);
        CHECK(diags[0].message.find("(expected 0, got 1)") != std::string::npos);

        CHECK(diags[1].code == DIAG_ARITY_MISMATCH);
        CHECK(diags[1].line == 5);
        CHECK(diags[1].message.find("(expected 1, got 0)") != std::string::npos);

        CHECK(diags[2].code == DIAG_ARITY_MISMATCH);
        CHECK(diags[2].line == 9);
        CHECK(diags[2].message.find("(expected 1, got 2)") != std::string::npos);

        CHECK(diags[3].code == DIAG_ARITY_MISMATCH);
        CHECK(diags[3].line == 11);
        CHECK(diags[3].message.find("(expected 2, got 1)") != std::string::npos);

        CHECK(diags[4].code == DIAG_ARITY_MISMATCH);
        CHECK(diags[4].line == 15);
        CHECK(diags[4].message.find("(expected 2, got 3)") != std::string::npos);
    }

    SECTION("Weapon schema group validates valid weapon and flags invalid child") {
        ConstructFile cf;
        cf.name = "weapon.ini";
        cf.delimiters = { DelimiterGroup::from_builtin(weapon_idx) };

        ConstructLevel w{ "Weapon", { "Sword" }, "", false, "", "", "End", "", false, Arity::One, 1, 6 };
        w.append(ConstructLevel{ "DamageNugget", {}, "", false, "", "", "End", "", false, Arity::Zero, 2, 3 });
        w.append(ConstructLevel{ "Draw", { "W3D", "Tag" }, "", true, "", "", "End", "", true, Arity::Two, 4, 5 });
        cf.append(std::move(w));

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].code == DIAG_INVALID_NESTING);
        CHECK(diags[0].line == 4);
    }
}

TEST_CASE("INI Repair: ConstructFile::repair(false) safe mode fixes", "[ini][repair]") {
    SECTION("Clean file with all node types returns empty repair list") {
        ConstructFile cf;
        cf.name = "clean.ini";
        cf.append(CommentNode{ "; header", 1, 1 });
        cf.append(IncludeNode{ "\"defs.inc\"", "", 2 });
        cf.append(DefineNode{ "#define VAL 1", "", 3 });
        cf.append(StatementNode{ "Key = 1", "", 4 });
        cf.append(ScriptNode{ "BeginScript", "", "", "", "EndScript", "", {}, 5, 6 });
        cf.append(ConstructLevel{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 7, 8 });

        CHECK(cf.repair(false).empty());
        CHECK(cf.repair(true).empty());
    }

    SECTION("Closes unclosed ConstructLevel with 'End' and unclosed ScriptNode with 'EndScript'") {
        ConstructFile cf;
        cf.name = "unclosed.ini";

        ConstructLevel open_lvl{ "Object", { "GondorSoldier" }, "", false, "", "", "", "", false, Arity::One, 1, 0 };
        open_lvl.append(ScriptNode{ "BeginScript", "Init", "", "", "", "", { "x = 1" }, 2, 0 });
        cf.append(std::move(open_lvl));

        const auto applied = cf.repair(false);
        REQUIRE(applied.size() == 2);
        CHECK(applied[0].code == DIAG_UNCLOSED_BLOCK);
        CHECK(applied[0].severity == DiagnosticSeverity::Error);
        CHECK(applied[0].line == 1);
        CHECK(applied[0].message == "Closed unclosed 'Object' block with 'End' at unclosed.ini:1");

        CHECK(applied[1].code == DIAG_UNCLOSED_BLOCK);
        CHECK(applied[1].severity == DiagnosticSeverity::Error);
        CHECK(applied[1].line == 2);
        CHECK(applied[1].message == "Closed unclosed BeginScript block with 'EndScript' at unclosed.ini:2");

        const auto& repaired_lvl = std::get<ConstructLevel>(cf[0]);
        CHECK(repaired_lvl.end_token == "End");
        const auto& repaired_script = std::get<ScriptNode>(repaired_lvl[0]);
        CHECK(repaired_script.end_token == "EndScript");

        CHECK(cf.validate().empty());
        CHECK(cf.repair(false).empty());
    }

    SECTION("Comments out stray End statements into CommentNode preserving inline comment and line numbers") {
        ConstructFile cf;
        cf.name = "stray_repair.ini";
        cf.append(StatementNode{ "End", "", 3 });
        cf.append(StatementNode{ "END", "; extra close", 7 });

        ConstructLevel blk{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 10, 15 };
        blk.append(StatementNode{ "Side = Men", "", 11 });
        blk.append(StatementNode{ "end", "// nested stray", 12 });
        cf.append(std::move(blk));

        const auto applied = cf.repair(false);
        REQUIRE(applied.size() == 3);

        for (const auto& d : applied) {
            CHECK(d.code == DIAG_STRAY_END);
            CHECK(d.severity == DiagnosticSeverity::Error);
            CHECK(d.column == 1);
        }

        const auto& c0 = std::get<CommentNode>(cf[0]);
        CHECK(c0.text == "; [lotm] End");
        CHECK(c0.source_line == 3);
        CHECK(c0.source_end_line == 3);

        const auto& c1 = std::get<CommentNode>(cf[1]);
        CHECK(c1.text == "; [lotm] END ; extra close");
        CHECK(c1.source_line == 7);
        CHECK(c1.source_end_line == 7);

        const auto& repaired_blk = std::get<ConstructLevel>(cf[2]);
        CHECK(std::holds_alternative<StatementNode>(repaired_blk[0]));
        const auto& c_nested = std::get<CommentNode>(repaired_blk[1]);
        CHECK(c_nested.text == "; [lotm] end // nested stray");
        CHECK(c_nested.source_line == 12);
        CHECK(c_nested.source_end_line == 12);

        CHECK(cf.validate().empty());
        CHECK(cf.repair(false).empty());
    }

    SECTION("Fixes missing-equals and unexpected-equals while leaving excess header tokens untouched") {
        ConstructFile cf;
        cf.name = "safe_equals.ini";

        // StructuredValue missing '='
        cf.append(ConstructLevel{ "FCurve", {}, "Curve", false, "", "", "End", "", true, Arity::Zero, 1, 2 });
        // ConstructClass missing '='
        cf.append(ConstructLevel{ "Draw", { "W3D", "Tag_01" }, "", false, "", "", "End", "", true, Arity::Two, 3, 4 });
        // ConstructClass unexpected '=' (expects_equals=false)
        cf.append(ConstructLevel{ "Object", { "Hero", "(Extra)" }, "", true, "", "", "End", "", false, Arity::One, 5, 6 });
        // ConstructClass unexpected '=' (expects_equals=true, 0 args)
        cf.append(ConstructLevel{ "Animation", {}, "", true, "", "", "End", "", true, Arity::Any, 7, 8 });

        const auto applied = cf.repair(false);
        REQUIRE(applied.size() == 4);
        CHECK(applied[0].code == DIAG_MISSING_EQUALS);
        CHECK(applied[0].severity == DiagnosticSeverity::Warning);
        CHECK(applied[1].code == DIAG_MISSING_EQUALS);
        CHECK(applied[2].code == DIAG_UNEXPECTED_EQUALS);
        CHECK(applied[3].code == DIAG_UNEXPECTED_EQUALS);
        CHECK(count_by_code(applied, DIAG_ARITY_MISMATCH) == 0);

        CHECK(std::get<ConstructLevel>(cf[0]).has_equals);
        CHECK(std::get<ConstructLevel>(cf[1]).has_equals);

        const auto& obj = std::get<ConstructLevel>(cf[2]);
        CHECK_FALSE(obj.has_equals);
        // Excess token MUST remain untouched in safe mode
        CHECK(obj.args == std::vector<std::string>{ "Hero", "(Extra)" });
        CHECK(obj.header_comment.empty());

        CHECK_FALSE(std::get<ConstructLevel>(cf[3]).has_equals);

        // Only arity-mismatch remains after safe repair
        const auto remaining = cf.validate();
        REQUIRE(remaining.size() == 1);
        CHECK(remaining[0].code == DIAG_ARITY_MISMATCH);
    }
}

TEST_CASE("INI Repair: ConstructFile::repair(true) unsafe mode, 0-arg '=' rule, and idempotency", "[ini][repair]") {
    SECTION("Moves excess token in 'Object MoriaDebrisPileA (Rocks)' into header comment") {
        ConstructFile cf{
            "debris.ini",
            false,
            "Object MoriaDebrisPileA (Rocks)\n"
            "    Side = Neutral\n"
            "End\n"
        };
        REQUIRE(count_by_code(cf.validate(), DIAG_ARITY_MISMATCH) == 1);

        const auto applied = cf.repair(true);
        REQUIRE(applied.size() == 1);
        CHECK(applied[0].code == DIAG_ARITY_MISMATCH);
        CHECK(applied[0].severity == DiagnosticSeverity::Warning);
        CHECK(applied[0].line == 1);
        CHECK(applied[0].message.find("Moved excess header token(s) '(Rocks)' into comment for delimiter 'Object'") != std::string::npos);

        const auto& obj = std::get<ConstructLevel>(cf[0]);
        CHECK(obj.args == std::vector<std::string>{ "MoriaDebrisPileA" });
        CHECK(obj.header_comment == "; (Rocks)");

        const std::string printed = cf.print();
        CHECK(printed == "Object MoriaDebrisPileA ; (Rocks)\n    Side = Neutral\nEnd\n\n");
        CHECK(cf.validate().empty());
        CHECK(cf.repair(true).empty());
    }

    SECTION("Preserves existing header_comment after single space and joins multiple excess tokens") {
        ConstructFile cf;
        cf.name = "excess_comments.ini";

        // Existing header_comment preserved after single space
        cf.append(ConstructLevel{
            "Object",
            { "Hero", "ExtraOne" },
            "",
            false,
            "",
            "; existing note",
            "End",
            "",
            false,
            Arity::One,
            1,
            2
        });

        // Multiple excess tokens joined with single spaces
        cf.append(ConstructLevel{
            "Object",
            { "HeroTwo", "Tok1", "Tok2", "Tok3" },
            "",
            false,
            "",
            "",
            "End",
            "",
            false,
            Arity::One,
            3,
            4
        });

        // Under-arity (too few args) and Arity::Any are left untouched
        cf.append(ConstructLevel{
            "ChildObject",
            { "OnlyOne" },
            "",
            false,
            "",
            "",
            "End",
            "",
            false,
            Arity::Two,
            5,
            6
        });
        cf.append(ConstructLevel{
            "ModelConditionState",
            { "A", "B", "C" },
            "",
            true,
            "",
            "",
            "End",
            "",
            true,
            Arity::Any,
            7,
            8
        });

        const auto applied = cf.repair(true);
        REQUIRE(applied.size() == 2);
        CHECK(applied[0].code == DIAG_ARITY_MISMATCH);
        CHECK(applied[1].code == DIAG_ARITY_MISMATCH);

        const auto& first = std::get<ConstructLevel>(cf[0]);
        CHECK(first.args == std::vector<std::string>{ "Hero" });
        CHECK(first.header_comment == "; ExtraOne ; existing note");

        const auto& second = std::get<ConstructLevel>(cf[1]);
        CHECK(second.args == std::vector<std::string>{ "HeroTwo" });
        CHECK(second.header_comment == "; Tok1 Tok2 Tok3");

        const auto& under = std::get<ConstructLevel>(cf[2]);
        CHECK(under.args == std::vector<std::string>{ "OnlyOne" });
        CHECK(under.header_comment.empty());

        const auto& any_arity = std::get<ConstructLevel>(cf[3]);
        CHECK(any_arity.args == std::vector<std::string>{ "A", "B", "C" });
    }

    SECTION("Re-applies 0-arg '=' rule without spurious missing-equals or unexpected-equals diagnostics") {
        ConstructFile cf;
        cf.name = "zero_arg_eq.ini";

        // ConstructClass Arity::Zero, expects_equals=true, has_equals=true, 1 excess arg ->
        // shrinks to 0 args and clears has_equals=false in the unsafe pass (no extra equals diagnostic).
        cf.append(ConstructLevel{
            "ZeroEqBlock",
            { "Junk" },
            "",
            true,
            "",
            "",
            "End",
            "",
            true,
            Arity::Zero,
            1,
            2
        });

        // ConstructClass Arity::Zero, expects_equals=true, has_equals=false, 1 excess arg ->
        // shrinks to 0 args BEFORE equals check, so no spurious missing-equals is emitted.
        cf.append(ConstructLevel{
            "ZeroNoEqBlock",
            { "Junk" },
            "",
            false,
            "",
            "",
            "End",
            "",
            true,
            Arity::Zero,
            3,
            4
        });

        // ConstructClass Arity::Zero, expects_equals=false, has_equals=true, 1 excess arg ->
        // shrinks to 0 args and clears has_equals=false cleanly.
        cf.append(ConstructLevel{
            "IdleAnimationState",
            { "ExtraIdle" },
            "",
            true,
            "",
            "",
            "End",
            "",
            false,
            Arity::Zero,
            5,
            6
        });

        // StructuredValue Arity::Zero, property non-empty, has_equals=true, 1 excess arg ->
        // shrinks to 0 args and keeps has_equals=true because property is non-empty.
        cf.append(ConstructLevel{
            "FCurve",
            { "ExtraCurveArg" },
            "Angle",
            true,
            "",
            "",
            "End",
            "",
            true,
            Arity::Zero,
            7,
            8
        });

        const auto applied = cf.repair(true);
        REQUIRE(applied.size() == 4);
        CHECK(count_by_code(applied, DIAG_ARITY_MISMATCH) == 4);
        CHECK(count_by_code(applied, DIAG_MISSING_EQUALS) == 0);
        CHECK(count_by_code(applied, DIAG_UNEXPECTED_EQUALS) == 0);

        const auto& b0 = std::get<ConstructLevel>(cf[0]);
        CHECK(b0.args.empty());
        CHECK_FALSE(b0.has_equals);
        CHECK(b0.header_comment == "; Junk");

        const auto& b1 = std::get<ConstructLevel>(cf[1]);
        CHECK(b1.args.empty());
        CHECK_FALSE(b1.has_equals);
        CHECK(b1.header_comment == "; Junk");

        const auto& b2 = std::get<ConstructLevel>(cf[2]);
        CHECK(b2.args.empty());
        CHECK_FALSE(b2.has_equals);
        CHECK(b2.header_comment == "; ExtraIdle");

        const auto& b3 = std::get<ConstructLevel>(cf[3]);
        CHECK(b3.args.empty());
        CHECK(b3.has_equals);
        CHECK(b3.header_comment == "; ExtraCurveArg");

        CHECK(cf.validate().empty());
        CHECK(cf.repair(true).empty());
    }

    SECTION("Full end-to-end repair(true) clears all repairable diagnostics, is idempotent, and roundtrips strictly") {
        const std::string broken_ini =
            "Object = MoriaDebrisPileA (Rocks)\n"
            "    Draw W3DScriptedModelDraw ModuleTag_01\n"
            "        IdleAnimationState = ExtraIdle\n"
            "            Animation =\n"
            "            End\n"
            "        End\n"
            "    End\n"
            "    Behavior = EmotionTrackerUpdate ModuleTag_Emo\n"
            "        Angle FCurve ExtraCurveArg\n"
            "        End\n"
            "    End\n"
            "    BeginScript\n"
            "        x = 1\n";

        ConstructFile cf{ "broken.ini", false, broken_ini };
        // Also inject a stray End at root
        cf.insert(0, StatementNode{ "END", "; stray root", 0 });

        const auto before_diags = cf.validate();
        CHECK(count_by_code(before_diags, DIAG_STRAY_END) == 1);
        CHECK(count_by_code(before_diags, DIAG_UNCLOSED_BLOCK) == 2);
        CHECK(count_by_code(before_diags, DIAG_MISSING_EQUALS) == 2);
        CHECK(count_by_code(before_diags, DIAG_UNEXPECTED_EQUALS) == 3);
        CHECK(count_by_code(before_diags, DIAG_ARITY_MISMATCH) == 3);

        const auto first_repair = cf.repair(true);
        CHECK_FALSE(first_repair.empty());

        // Zero diagnostics remain after repair(true)
        CHECK(cf.validate().empty());

        // Second repair(true) is strictly idempotent
        CHECK(cf.repair(true).empty());

        // Serialized output re-parses cleanly in strict mode with zero errors/warnings
        const std::string repaired_text = cf.print();
        ConstructFile reparsed{ "repaired.ini", true, repaired_text };
        CHECK(reparsed.errors.empty());
        CHECK(reparsed.warnings.empty());
        CHECK(reparsed.validate().empty());
    }

    SECTION("Replacing stray End retires the old StatementNode via StableVector::replace_at for pointer stability") {
        ConstructFile cf{ "stable_repair.ini", false, "Object UnitA\nEnd\nEnd ; root stray\n" };
        auto& blk = std::get<ConstructLevel>(cf[0]);
        blk.append(StatementNode{ "END", "; nested stray", 9 });

        const StatementNode* root_stmt_ptr = &std::get<StatementNode>(cf[1]);
        const StatementNode* nested_stmt_ptr = &std::get<StatementNode>(blk[0]);

        const auto applied = cf.repair(false);
        CHECK(count_by_code(applied, DIAG_STRAY_END) == 2);

        REQUIRE(std::holds_alternative<CommentNode>(cf[1]));
        REQUIRE(std::holds_alternative<CommentNode>(blk[0]));
        CHECK(std::get<CommentNode>(cf[1]).text == "; [lotm] End ; root stray");
        CHECK(std::get<CommentNode>(blk[0]).text == "; [lotm] END ; nested stray");

        // Retired StatementNode pointers remain intact and readable while the container lives
        CHECK(root_stmt_ptr->text == "End");
        CHECK(root_stmt_ptr->comment == "; root stray");
        CHECK(nested_stmt_ptr->text == "END");
        CHECK(nested_stmt_ptr->comment == "; nested stray");
    }
}

TEST_CASE("INI Diagnostics: ConstructFile::validate() embedded BeginScript Lua validation and opt-out", "[ini][diagnostics][lua]") {
    SECTION("Valid Lua 4.0 and SAGE INI comments inside BeginScript produce zero diagnostics") {
        const std::string valid_ini =
            "Object GondorHero\n"
            "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            "        AnimationState = MOVING\n"
            "            BeginScript\n"
            "                ; INI semicolon comment\n"
            "                // INI slash comment\n"
            "                -- Lua comment\n"
            "                local x = 1\n"
            "                if Prev == \"A\" then\n"
            "                    CurDrawableShowSubObject(\"AXE\")\n"
            "                end\n"
            "            EndScript\n"
            "            BeginScript Empty\n"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "End\n";

        ConstructFile cf{ "valid_scripts.ini", true, valid_ini };
        CHECK(cf.errors.empty());
        CHECK(cf.validate().empty());
        CHECK(cf.validate(true, lotm::lua::LuaDialectId::Lua40).empty());
    }

    SECTION("Broken Lua syntax and Lua 4.0 incompatible syntax emit lua-* Error diagnostics with adjusted file lines") {
        const std::string broken_ini =
            "Object BrokenHero\n"                  // 1
            "    BeginScript Unclosed\n"           // 2
            "        if x then\n"                  // 3 (BeginScript line 1)
            "            y()\n"                    // 4
            "    EndScript\n"                      // 5
            "    BeginScript LocalFn\n"            // 6
            "        local function f() end\n"     // 7 (BeginScript line 1)
            "    EndScript\n"                      // 8
            "    BeginScript Modulo\n"             // 9
            "        local x = 5\n"                // 10 (BeginScript line 1)
            "        local a = x % 2\n"            // 11 (BeginScript line 2, col 13)
            "    EndScript\n"                      // 12
            "    BeginScript BlockCmt\n"           // 13
            "        --[[ block ]]\n"              // 14 (BeginScript line 1, col 1)
            "    EndScript\n"                      // 15
            "End\n";                               // 16

        ConstructFile cf{ "script_errors.ini", true, broken_ini };
        CHECK(cf.errors.empty());

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 4);

        for (const auto& d : diags) {
            CHECK(d.severity == DiagnosticSeverity::Error);
            CHECK(d.code.starts_with(DIAG_LUA_PREFIX));
        }

        const auto* d_unclosed = find_by_code(diags, "lua-unclosed-block");
        REQUIRE(d_unclosed != nullptr);
        CHECK(d_unclosed->line == 3);
        CHECK(d_unclosed->column == 1);
        CHECK(d_unclosed->message.starts_with("script_errors.ini (BeginScript line 1): "));

        const auto* d_local_fn = find_by_code(diags, "lua-compat-local-function");
        REQUIRE(d_local_fn != nullptr);
        CHECK(d_local_fn->line == 7);
        CHECK(d_local_fn->column == 7);
        CHECK(d_local_fn->message.starts_with("script_errors.ini (BeginScript line 1): "));

        const auto* d_modulo = find_by_code(diags, "lua-compat-modulo-operator");
        REQUIRE(d_modulo != nullptr);
        CHECK(d_modulo->line == 11);
        CHECK(d_modulo->column == 13);
        CHECK(d_modulo->message.starts_with("script_errors.ini (BeginScript line 2): "));

        const auto* d_block_cmt = find_by_code(diags, "lua-compat-block-comment");
        REQUIRE(d_block_cmt != nullptr);
        CHECK(d_block_cmt->line == 14);
        CHECK(d_block_cmt->column == 1);
        CHECK(d_block_cmt->message.starts_with("script_errors.ini (BeginScript line 1): "));

        // Explicit Lua40 dialect call produces identical diagnostics
        CHECK(cf.validate(true, lotm::lua::LuaDialectId::Lua40) == diags);
    }

    SECTION("Synthetic ScriptNode with source_line 0 and empty filename validates cleanly without leading space") {
        ConstructFile cf;
        cf.append(ScriptNode{
            "BeginScript",
            "",
            "",
            "",
            "EndScript",
            "",
            { "local x = 1", "local a = x % 2" },
            0,
            0
        });

        const auto diags = cf.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].severity == DiagnosticSeverity::Error);
        CHECK(diags[0].code == "lua-compat-modulo-operator");
        CHECK(diags[0].line == 2);
        CHECK(diags[0].column == 13);
        CHECK(diags[0].message.starts_with("(BeginScript line 2): "));
    }

    SECTION("Opt-out validate(false) skips Lua validation while preserving INI structural errors") {
        ConstructFile cf;
        cf.name = "opt_out.ini";

        // Unclosed BeginScript with broken Lua
        cf.append(ScriptNode{
            "BeginScript",
            "UnclosedScr",
            "",
            "",
            "",
            "",
            { "if x then" },
            2,
            0
        });

        // Depth-exceeded ScriptNode with Lua 5.x syntax
        {
            ConstructLevel chain = make_nested_chain(MAX_INI_DEPTH, 16);
            ConstructLevel* cursor = &chain;
            while (!cursor->items.empty()) {
                cursor = &std::get<ConstructLevel>(cursor->items[0]);
            }
            cursor->append(ScriptNode{
                "BeginScript",
                "DeepScr",
                "",
                "",
                "EndScript",
                "",
                { "local function f() end" },
                20,
                22
            });
            cf.append(std::move(chain));
        }

        // Bounds-exceeded ScriptNode with Lua 5.x syntax
        ScriptNode over_id{
            "BeginScript",
            "Ok",
            "",
            "",
            "EndScript",
            "",
            { "local a = x % 2" },
            30,
            32
        };
        over_id.identifier = std::string(SAGE_MAX_IDENTIFIER_LEN + 1, 'Z');
        cf.append(std::move(over_id));

        const auto full_diags = cf.validate();
        CHECK(count_by_code(full_diags, DIAG_UNCLOSED_BLOCK) == 1);
        CHECK(count_by_code(full_diags, DIAG_DEPTH_EXCEEDED) == 1);
        CHECK(count_by_code(full_diags, DIAG_BOUNDS_EXCEEDED) == 1);
        CHECK(count_by_code(full_diags, "lua-unclosed-block") == 1);
        CHECK(count_by_code(full_diags, "lua-compat-local-function") == 1);
        CHECK(count_by_code(full_diags, "lua-compat-modulo-operator") == 1);
        CHECK(full_diags.size() == 6);

        const auto ini_only_diags = cf.validate(false);
        CHECK(ini_only_diags.size() == 3);
        CHECK(count_by_code(ini_only_diags, DIAG_UNCLOSED_BLOCK) == 1);
        CHECK(count_by_code(ini_only_diags, DIAG_DEPTH_EXCEEDED) == 1);
        CHECK(count_by_code(ini_only_diags, DIAG_BOUNDS_EXCEEDED) == 1);
        CHECK_FALSE(std::ranges::any_of(ini_only_diags, [](const IniDiagnostic& d) {
            return d.code.starts_with(DIAG_LUA_PREFIX);
        }));
    }

    SECTION("Oversized BeginScript exceeding MAX_LUA_SCRIPT_SIZE emits lua-size-exceeded without copying script") {
        const std::string half(lotm::lua::MAX_LUA_SCRIPT_SIZE / 2 + 1, 'a');

        // Overflow triggered by line.size() > remaining bytes (with named file and source_line > 0)
        ConstructFile cf_named;
        cf_named.name = "oversized.ini";
        cf_named.append(ScriptNode{
            "BeginScript", "OverLine", "", "", "EndScript", "",
            { half, half },
            10,
            13
        });

        const auto named_diags = cf_named.validate();
        REQUIRE(named_diags.size() == 1);
        CHECK(named_diags[0].severity == DiagnosticSeverity::Error);
        CHECK(named_diags[0].code == "lua-size-exceeded");
        CHECK(named_diags[0].line == 11);
        CHECK(named_diags[0].column == 1);
        CHECK(named_diags[0].message.starts_with("oversized.ini (BeginScript line 1): Security abort: Lua script size exceeds maximum limit ("));

        // Overflow triggered by trailing newline byte (with empty file name and source_line == 0)
        ConstructFile cf_unnamed;
        std::string exact_rest(lotm::lua::MAX_LUA_SCRIPT_SIZE - half.size() - 1, 'b');
        cf_unnamed.append(ScriptNode{
            "BeginScript", "OverNl", "", "", "EndScript", "",
            { half, std::move(exact_rest) },
            0,
            0
        });

        const auto unnamed_diags = cf_unnamed.validate();
        REQUIRE(unnamed_diags.size() == 1);
        CHECK(unnamed_diags[0].severity == DiagnosticSeverity::Error);
        CHECK(unnamed_diags[0].code == "lua-size-exceeded");
        CHECK(unnamed_diags[0].line == 1);
        CHECK(unnamed_diags[0].column == 1);
        CHECK(unnamed_diags[0].message.starts_with("(BeginScript line 1): Security abort: Lua script size exceeds maximum limit ("));

        // Opt-out validate(false) skips the Lua size check cleanly
        CHECK(cf_named.validate(false).empty());
    }
}

TEST_CASE("DelimiterGroup::allowed_child_specs and ConstructFile::validate_move", "[ini][schema][validate_move]") {
    SECTION("allowed_child_specs returns structured metadata including optional wrappers and StructuredValue") {
        const DelimiterGroup custom(
            {
                { "Object" },
                { "AddModule", "ReplaceModule" },
                { "Draw =", "= OVERRIDE" }
            },
            { 1 },
            "CustomObject"
        );

        const auto root_specs = custom.allowed_child_specs();
        REQUIRE(root_specs.size() == 1);
        CHECK(root_specs[0].raw_token == "Object");
        CHECK(root_specs[0].delimiter == "Object");
        CHECK_FALSE(root_specs[0].expects_equals);
        CHECK_FALSE(root_specs[0].is_structured_value);
        CHECK_FALSE(root_specs[0].is_optional_wrapper);

        // From Object, optional wrappers AND fallthrough Draw / = OVERRIDE are returned
        const auto obj_specs = custom.allowed_child_specs("Object");
        REQUIRE(obj_specs.size() == 4);
        CHECK(obj_specs[0].delimiter == "AddModule");
        CHECK(obj_specs[0].is_optional_wrapper);
        CHECK(obj_specs[2].raw_token == "Draw =");
        CHECK(obj_specs[2].delimiter == "Draw");
        CHECK(obj_specs[2].expects_equals);
        CHECK_FALSE(obj_specs[2].is_structured_value);
        CHECK_FALSE(obj_specs[2].is_optional_wrapper);
        CHECK(obj_specs[3].raw_token == "= OVERRIDE");
        CHECK(obj_specs[3].delimiter == "OVERRIDE");
        CHECK(obj_specs[3].expects_equals);
        CHECK(obj_specs[3].is_structured_value);

        // From optional wrapper AddModule, only level 2 (non-optional) is allowed (no stacking)
        const auto wrap_specs = custom.allowed_child_specs("AddModule", 1);
        REQUIRE(wrap_specs.size() == 2);
        CHECK(wrap_specs[0].delimiter == "Draw");
        CHECK(wrap_specs[1].delimiter == "OVERRIDE");

        // Invalid or out-of-range queries return empty
        CHECK(custom.allowed_child_specs("Bad == =").empty());
        CHECK(custom.allowed_child_specs("Object", 99).empty());
        CHECK(DelimiterGroup{}.allowed_child_specs().empty());
    }

    SECTION("ConstructFile::validate_move enforces ownership, cycles, schema, optional wrappers, ScriptNode, and MAX_INI_DEPTH") {
        const std::string ini_src =
            "Object HeroA\n"
            "    AddModule\n"
            "        Draw = W3DScriptedModelDraw TagA\n"
            "            BeginScript\n"
            "                x = 1\n"
            "            EndScript\n"
            "        End\n"
            "    End\n"
            "End\n"
            "Object HeroB\n"
            "    ReplaceModule\n"
            "        Body = ActiveBody TagB\n"
            "        End\n"
            "    End\n"
            "End\n";

        ConstructFile doc{ "object.ini", true, ini_src };
        ConstructLevel* hero_a = doc.find_block("Object", { "HeroA" });
        ConstructLevel* hero_b = doc.find_block("Object", { "HeroB" });
        REQUIRE(hero_a != nullptr);
        REQUIRE(hero_b != nullptr);

        ConstructLevel* add_mod = hero_a->find_block("AddModule");
        ConstructLevel* rep_mod = hero_b->find_block("ReplaceModule");
        ConstructLevel* draw = add_mod->find_block("Draw");
        REQUIRE(add_mod != nullptr);
        REQUIRE(rep_mod != nullptr);
        REQUIRE(draw != nullptr);

        // Valid move: Draw from AddModule into HeroB directly or into ReplaceModule
        CHECK_FALSE(doc.validate_move(draw, hero_b).has_value());
        CHECK_FALSE(doc.validate_move(draw, rep_mod).has_value());

        // Null / foreign source or target rejected
        CHECK(doc.validate_move(nullptr, hero_b).has_value());
        ConstructLevel foreign{ "Object", { "Ghost" } };
        CHECK(doc.validate_move(&foreign, hero_b).has_value());
        CHECK(doc.validate_move(draw, &foreign).has_value());

        // Cycle rejection: moving HeroA into itself or descendant Draw
        const auto self_cycle = doc.validate_move(hero_a, hero_a);
        REQUIRE(self_cycle.has_value());
        CHECK(self_cycle->find("itself or one of its descendants") != std::string::npos);
        CHECK(doc.validate_move(hero_a, draw).has_value());

        // Non-stackable optional wrapper rejection: AddModule into ReplaceModule
        const auto stack_err = doc.validate_move(add_mod, rep_mod);
        REQUIRE(stack_err.has_value());
        CHECK(stack_err->find("optional wrapper") != std::string::npos);

        // Schema root rejection: Draw cannot move to file root
        const auto root_err = doc.validate_move(draw, nullptr);
        REQUIRE(root_err.has_value());
        CHECK(root_err->find("not allowed at root level") != std::string::npos);

        // Invalid target parent block (target_group == nullptr under active schema) rejects child moves
        ConstructLevel invalid_parent{ "Weapon",{ "Misplaced" }, "", false, "", "", "End" };
        doc.append(std::move(invalid_parent));
        const ConstructLevel* invalid_parent_ptr = &std::get<ConstructLevel>(doc[doc.size() - 1]);
        const auto invalid_parent_err = doc.validate_move(draw, invalid_parent_ptr);
        REQUIRE(invalid_parent_err.has_value());
        CHECK(invalid_parent_err->find("Target parent block is not valid") != std::string::npos);

        // Depth limit rejection for ScriptNode and ConstructLevel
        ConstructFile deep_doc;
        deep_doc.name = "deep.inc";
        deep_doc.start_level = static_cast<int>(MAX_INI_DEPTH - 1);
        ConstructLevel outer{ "Block", {}, "", false, "", "", "End" };
        ScriptNode script{ "BeginScript" };
        deep_doc.append(std::move(outer));
        deep_doc.append(std::move(script));
        const ConstructLevel* outer_ptr = &std::get<ConstructLevel>(deep_doc[0]);
        const ScriptNode* script_ptr = &std::get<ScriptNode>(deep_doc[1]);
        CHECK_FALSE(deep_doc.validate_move(script_ptr, nullptr).has_value());
        CHECK(deep_doc.validate_move(script_ptr, outer_ptr).has_value());
    }
}
