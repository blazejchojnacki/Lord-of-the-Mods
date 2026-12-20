/**
 * @file tests/cpp/ini/test_ast.cpp
 * @brief Unit tests for AST types, node operations, and conversions in lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "ini/ast.hpp"
#include "ini/parser.hpp"

#include <stdexcept>

using namespace lotm::ini;

TEST_CASE("AST types, node operations, and SerializableNodeRef conversions", "[ini][types]") {
    SECTION("is_ini_end recognizes exact SAGE closing tokens") {
        STATIC_REQUIRE(is_ini_end("End"));
        STATIC_REQUIRE(is_ini_end("END"));
        STATIC_REQUIRE(is_ini_end("end"));
        STATIC_REQUIRE(is_ini_end("EnD"));
        STATIC_REQUIRE(is_ini_end("eNd"));
        STATIC_REQUIRE_FALSE(is_ini_end("Enx"));
        STATIC_REQUIRE_FALSE(is_ini_end("EndScript"));
        STATIC_REQUIRE_FALSE(is_ini_end(""));
    }

    SECTION("CommentNode, StatementNode, and DefineNode equality, source_line exclusion, and StatementNode accessors") {
        const CommentNode c1{ "; comment A", 1, 2 };
        const CommentNode c2{ "; comment A", 10, 12 };
        const CommentNode c3{ "; comment B", 1, 2 };
        CHECK(c1 == c2);
        CHECK_FALSE(c1 == c3);

        const StatementNode s1{ "Damage = 100", "; inline", 5 };
        const StatementNode s2{ "Damage = 100", "; inline", 99 };
        const StatementNode s3{ "Damage = 200", "; inline", 5 };
        CHECK(s1 == s2);
        CHECK_FALSE(s1 == s3);
        CHECK(s1.key() == "Damage");
        CHECK(s1.value() == "100");
        CHECK(s1.has_equals());

        const StatementNode space_stmt{ "  SpaceSep   42  ", "" };
        CHECK(space_stmt.key() == "SpaceSep");
        CHECK(space_stmt.value() == "42");
        CHECK_FALSE(space_stmt.has_equals());

        const StatementNode bare_stmt{ "BareFlag", "" };
        CHECK(bare_stmt.key() == "BareFlag");
        CHECK(bare_stmt.value().empty());
        CHECK_FALSE(bare_stmt.has_equals());

        const StatementNode empty_eq_stmt{ "EmptyEq =", "" };
        CHECK(empty_eq_stmt.key() == "EmptyEq");
        CHECK(empty_eq_stmt.value().empty());
        CHECK(empty_eq_stmt.has_equals());

        const StatementNode blank_stmt{ "   \t ", "" };
        CHECK(blank_stmt.key().empty());
        CHECK(blank_stmt.value().empty());
        CHECK_FALSE(blank_stmt.has_equals());

        const DefineNode d1{ "#define MACRO 10", "; def cmt", 3 };
        const DefineNode d2{ "#define MACRO 10", "; def cmt", 40 };
        const DefineNode d3{ "#define MACRO 20", "; def cmt", 3 };
        CHECK(d1 == d2);
        CHECK_FALSE(d1 == d3);

        const ScriptNode scr1{ "BeginScript", "OnInit", "", "", "EndScript", "", { "x = 1" }, 10, 12 };
        const ScriptNode scr2{ "BeginScript", "OnInit", "", "", "EndScript", "", { "x = 1" }, 50, 55 };
        CHECK(scr1 == scr2);

        const ConstructLevel lvl1{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 1, 4 };
        const ConstructLevel lvl2{ "Object", { "Hero" }, "", false, "", "", "End", "", false, Arity::One, 20, 25 };
        CHECK(lvl1 == lvl2);
    }

    SECTION("IncludeNode::clean_path normalizes slashes and strips quotes/whitespace") {
        const IncludeNode empty_inc{ "   \t \"\" '' \t " };
        CHECK(empty_inc.clean_path().empty());

        const IncludeNode win_inc{ " \t \"..\\data\\ini\\includes\\weapon.inc\"  ", "", 4 };
        CHECK(win_inc.clean_path() == "../data/ini/includes/weapon.inc");

        const IncludeNode single_quote_inc{ "'sub\\path\\macros.inc'" };
        CHECK(single_quote_inc.clean_path() == "sub/path/macros.inc");

        CHECK(win_inc == IncludeNode{ " \t \"..\\data\\ini\\includes\\weapon.inc\"  ", "", 88 });
    }

    SECTION("ConstructLevel constructors, rule-of-five, iterators, and indexing") {
        ConstructLevel lvl{ "Object", { "GondorArcher", "ModTag_01" }, "", false, "; lead", "; hdr", "End", "; tail" };
        CHECK(lvl.empty());
        CHECK(lvl.size() == 0);
        CHECK(lvl.source_line == 0);
        CHECK(lvl.source_end_line == 0);

        lvl.append(CommentNode{ "; inner comment" });
        lvl.append(StatementNode{ "Health = 100", "" });
        REQUIRE(lvl.size() == 2);
        CHECK_FALSE(lvl.empty());

        CHECK(std::holds_alternative<CommentNode>(lvl[0]));
        lvl[1] = StatementNode{ "Health = 150", "; buffed" };

        const ConstructLevel& const_lvl = lvl;
        CHECK(std::get<StatementNode>(const_lvl[1]).text == "Health = 150");

        std::size_t count = 0;
        for (auto it = lvl.begin(); it != lvl.end(); ++it) {
            ++count;
        }
        CHECK(count == 2);

        std::size_t const_count = 0;
        for (auto it = const_lvl.begin(); it != const_lvl.end(); ++it) {
            ++const_count;
        }
        CHECK(const_count == 2);

        std::size_t cbegin_count = 0;
        for (auto it = const_lvl.cbegin(); it != const_lvl.cend(); ++it) {
            ++cbegin_count;
        }
        CHECK(cbegin_count == 2);

        ConstructLevel copy_constructed{ lvl };
        CHECK(copy_constructed == lvl);

        ConstructLevel copy_assigned;
        copy_assigned = lvl;
        CHECK(copy_assigned == lvl);

        ConstructLevel move_constructed{ std::move(copy_constructed) };
        CHECK(move_constructed == lvl);

        ConstructLevel move_assigned;
        move_assigned = std::move(copy_assigned);
        CHECK(move_assigned == lvl);
    }

    SECTION("to_serializable_ref conversion overloads") {
        const AstNode ast_cmt = CommentNode{ "; c" };
        const AstNode ast_stmt = StatementNode{ "x = 1" };
        const AstNode ast_inc = IncludeNode{ "\"a.inc\"" };
        const AstNode ast_def = DefineNode{ "#define K 1" };
        const AstNode ast_scr = ScriptNode{};
        const AstNode ast_lvl = ConstructLevel{ "Object", { "Test" } };

        CHECK(std::holds_alternative<const CommentNode*>(to_serializable_ref(ast_cmt)));
        CHECK(std::holds_alternative<const StatementNode*>(to_serializable_ref(ast_stmt)));
        CHECK(std::holds_alternative<const IncludeNode*>(to_serializable_ref(ast_inc)));
        CHECK(std::holds_alternative<const DefineNode*>(to_serializable_ref(ast_def)));
        CHECK(std::holds_alternative<const ScriptNode*>(to_serializable_ref(ast_scr)));
        CHECK(std::holds_alternative<const ConstructLevel*>(to_serializable_ref(ast_lvl)));
    }
}

TEST_CASE("ConstructLevel and ConstructFile AST query, mutation, and key/value validation", "[ini][ast][query]") {
    const std::string sample_ini =
        "TopKey = InitialTop\n"
        "TopKey = OverriddenTop\n"
        "Object GondorHero\n"
        "    Side = Men\n"
        "    Side = Gondor\n"
        "    EmptyEq =\n"
        "    EmptyNoSpace=\n"
        "    SpaceSep   100\n"
        "    BareKey\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw01\n"
        "        DefaultModelConditionState\n"
        "            Model = GUHero_SKN\n"
        "        End\n"
        "    End\n"
        "    Behavior = AIUpdateInterface ModuleTag_AI\n"
        "        AutoAcquireEnemiesWhenIdle = YES\n"
        "        AddEmotion = OVERRIDE FearTag\n"
        "            Duration = 5000\n"
        "        End\n"
        "        Size = FCurve TopCurve\n"
        "            ControlPoint = 0 1\n"
        "        End\n"
        "        Size FCurve\n"
        "            ControlPoint = 1 2\n"
        "        End\n"
        "    End\n"
        "End\n";

    ConstructFile doc{ "query_test.ini", true, sample_ini };

    SECTION("find_block and find_all support direct, recursive, StructuredValue, wildcards, ambiguity errors, and const queries") {
        const ConstructFile& const_doc = doc;
        REQUIRE(const_doc.find_block("Object", { "GondorHero" }) != nullptr);
        CHECK(const_doc.find_block("Object", { "MissingHero" }) == nullptr);
        CHECK(const_doc.find_block("DefaultModelConditionState", {}, std::nullopt, false) == nullptr);
        CHECK(const_doc.find_block("", {}, std::nullopt, true) == nullptr);
        CHECK(const_doc.find_block(" = ", {}, std::nullopt, true) == nullptr);

        const ConstructLevel* nested_state = const_doc.find_block(
            "DefaultModelConditionState", {}, std::nullopt, true
        );
        REQUIRE(nested_state != nullptr);
        CHECK(nested_state->get_value("Model") == "GUHero_SKN");

        ConstructLevel* hero = doc.find_block("Object", { "GondorHero" });
        REQUIRE(hero != nullptr);
        const ConstructLevel& const_hero = *hero;

        CHECK(const_hero.find_block("Draw", { "W3DScriptedModelDraw", "ModuleTag_Draw01" }) != nullptr);
        CHECK(const_hero.find_block("Draw =", { "ModuleTag_Draw01", "W3DScriptedModelDraw" }) != nullptr);
        CHECK(const_hero.find_block("Draw", { "W3DScriptedModelDraw", "WrongTag" }) == nullptr);
        CHECK(const_hero.find_block("Draw", { "W3DScripted*", "*Draw01" }) != nullptr);

        ConstructLevel* behavior = hero->find_block("Behavior", { "AIUpdateInterface", "ModuleTag_AI" });
        REQUIRE(behavior != nullptr);

        // Query StructuredValue blocks using delimiter + target_property (with or without leading '=')
        const ConstructLevel* override_blk = behavior->find_block("OVERRIDE", { "FearTag" }, "AddEmotion");
        REQUIRE(override_blk != nullptr);
        CHECK(override_blk->get_value("Duration") == "5000");
        CHECK(behavior->find_block("= OVERRIDE", {}, "addemotion") == override_blk);
        CHECK(behavior->find_block("OVERRIDE", {}, "WrongProperty") == nullptr);

        const ConstructLevel* curve_blk = const_doc.find_block("= FCurve", { "TopCurve" }, "Size", true);
        REQUIRE(curve_blk != nullptr);
        CHECK(curve_blk->get_value("ControlPoint") == "0 1");
        CHECK(behavior->find_all("FCurve", {}, "Size").size() == 2);

        // Ambiguous match throws IniAmbiguousMatchError (both with and without property/args)
        CHECK_THROWS_AS((void)behavior->find_block("FCurve", {}, "Size"), IniAmbiguousMatchError);
        CHECK_THROWS_AS((void)behavior->find_block("FCurve", {}, "Size"), IniError);
        CHECK_THROWS_AS((void)const_doc.find_block("FCurve", {}, std::nullopt, true), IniAmbiguousMatchError);

        CHECK(const_doc.find_all("Behavior", {}, std::nullopt, true).size() == 1);
        CHECK(const_hero.find_all("Behavior").size() == 1);
        CHECK(const_hero.find_all("DefaultModelConditionState", {}, std::nullopt, true).size() == 1);

        // Remove blocks by node reference
        CHECK(behavior->remove(*override_blk));
        CHECK(behavior->find_block("OVERRIDE", {}, "AddEmotion") == nullptr);

        CHECK(hero->remove(*behavior));
        CHECK_FALSE(hero->remove(*behavior));
        CHECK(doc.remove(*hero));
        CHECK_FALSE(doc.remove(*hero));
    }

    SECTION("get_value, get_all_values, set_value, and remove_value preserve formatting and handle edge cases") {
        CHECK(doc.get_value("TopKey") == "OverriddenTop");
        CHECK(doc.get_value("   ").has_value() == false);
        CHECK(doc.get_all_values("TopKey") == std::vector<std::string>{ "InitialTop", "OverriddenTop" });
        CHECK(doc.get_all_values("").empty());

        doc.set_value("TopKey", "FinalTop");
        CHECK(doc.get_value("TopKey") == "FinalTop");
        doc.set_value("NewTopEmpty", "");
        CHECK(doc.get_value("NewTopEmpty") == "");
        doc.set_value("NewTopVal", "42");
        CHECK(doc.get_value("NewTopVal") == "42");

        CHECK(doc.remove_value("TopKey", false));
        CHECK(doc.get_value("TopKey") == "InitialTop");
        CHECK(doc.remove_value("TopKey", true));
        CHECK_FALSE(doc.get_value("TopKey").has_value());
        CHECK_FALSE(doc.remove_value(""));

        ConstructLevel* hero = doc.find_block("Object", { "GondorHero" });
        REQUIRE(hero != nullptr);
        CHECK(hero->get_value("Side") == "Gondor");
        CHECK(hero->get_value("") == std::nullopt);
        CHECK(hero->get_all_values("Side") == std::vector<std::string>{ "Men", "Gondor" });
        CHECK(hero->get_all_values("").empty());

        hero->set_value("EmptyEq", "Filled");
        CHECK(hero->get_value("EmptyEq") == "Filled");
        hero->set_value("EmptyNoSpace", "Tight");
        CHECK(hero->get_value("EmptyNoSpace") == "Tight");
        hero->set_value("SpaceSep", "200");
        CHECK(hero->get_value("SpaceSep") == "200");
        hero->set_value("BareKey", "");
        CHECK(hero->get_value("BareKey") == "");
        hero->set_value("BareKey", "300");
        CHECK(hero->get_value("BareKey") == "300");
        hero->set_value("AppendedEmpty", "");
        CHECK(hero->get_value("AppendedEmpty") == "");

        CHECK(hero->remove_value("Side", true));
        CHECK(hero->get_all_values("Side").empty());
        CHECK_FALSE(hero->remove_value("   "));
    }

    SECTION("set_value validates keys and values against separators, newlines, and 32-bit SAGE bounds") {
        ConstructLevel* hero = doc.find_block("Object", { "GondorHero" });
        REQUIRE(hero != nullptr);

        CHECK_THROWS_AS(hero->set_value("", "10"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("   ", "10"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("Bad Key", "10"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("Bad=Key", "10"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("Bad:Key", "10"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("ValidKey", "Line1\nLine2"), std::invalid_argument);
        CHECK_THROWS_AS(hero->set_value("ValidKey", "Line1\rLine2"), std::invalid_argument);

        const std::string overlong_key(SAGE_MAX_BLOCK_NAME_LEN + 1, 'K');
        const std::string overlong_val(SAGE_MAX_IDENTIFIER_LEN + 1, 'V');
        CHECK_THROWS_AS(hero->set_value(overlong_key, "10"), IniSecurityError);
        CHECK_THROWS_AS(hero->set_value("ValidKey", overlong_val), IniSecurityError);
        CHECK_THROWS_AS(doc.set_value(overlong_key, "10"), IniSecurityError);
        CHECK_THROWS_AS(doc.set_value("ValidKey", overlong_val), IniSecurityError);
        CHECK_THROWS_AS(doc.set_value(overlong_key, "10"), IniError);
    }
}

TEST_CASE("AST queries support unordered bipartite wildcard arg matching and const traversal", "[ini][ast][query][const]") {
    ConstructFile doc;
    doc.name = "const_query.ini";
    doc.delimiters = {
        DelimiterGroup{ std::vector<std::vector<std::string>>{
            { "Object" },
            { "Custom = Pair", "Draw =" },
            { "AnimationState =" }
        } }
    };
    doc.start_level = 0;
    doc.strict = true;
    doc.file_content =
        "Object GondorHero\n"
        "    Custom = Pair Alpha   ModTag_A\n"
        "        AnimationState = MOVING   SPECIAL_ONE\tDAMAGED\n"
        "            StateName = MovingState\n"
        "        End\n"
        "        AnimationState = AB AC\n"
        "            StateName = BipartiteState\n"
        "        End\n"
        "    End\n"
        "    Draw = W3DScriptedModelDraw\n"
        "        AnimationState = IDLE\n"
        "            StateName = IdleState\n"
        "        End\n"
        "    End\n"
        "End\n";
    doc.construct_with_metadata();

    const ConstructFile& const_doc = doc;

    // Delimiter matching with wildcards and leading/trailing '=' normalization
    const ConstructLevel* pair_blk = const_doc.find_block("custom pair", { "alpha", "  modtag_a " }, std::nullopt, true);
    REQUIRE(pair_blk != nullptr);
    CHECK(const_doc.find_block("Custom Pair =", { "ModTag_A", "Alpha" }, std::nullopt, true) == pair_blk);
    CHECK(const_doc.find_block("Custom", { "Alpha" }, std::nullopt, true) == nullptr);
    CHECK(const_doc.find_block("Custom Pair Extra", { "Alpha" }, std::nullopt, true) == nullptr);
    CHECK(const_doc.find_block("", {}, std::nullopt, true) == nullptr);

    // Unordered subset/wildcard args matching
    const ConstructLevel* moving_state = pair_blk->find_block(
        "AnimationState", { "damaged", "moving" }, std::nullopt, false
    );
    REQUIRE(moving_state != nullptr);
    CHECK(moving_state->get_value("StateName") == "MovingState");
    CHECK(pair_blk->find_block("AnimationState", { "SPECIAL_*" }, std::nullopt, false) == moving_state);
    CHECK(pair_blk->find_block("AnimationState", { "MOVING", "SPECIAL_ONE", "DAMAGED", "EXTRA" }, std::nullopt, false) == nullptr);
    CHECK(pair_blk->find_block("AnimationState", { "MOVING", "SPECIAL_TWO" }, std::nullopt, false) == nullptr);

    // Bipartite augmenting-path matching: "A*" greedily matches "AB" first, then augments to "AC" so "AB" matches "AB"
    const ConstructLevel* bipartite_state = pair_blk->find_block(
        "AnimationState", { "A*", "AB" }, std::nullopt, false
    );
    REQUIRE(bipartite_state != nullptr);
    CHECK(bipartite_state->get_value("StateName") == "BipartiteState");
    CHECK(pair_blk->find_block("AnimationState", { "A*", "AZ" }, std::nullopt, false) == nullptr);

    // Ambiguous match with args patterns formats query label cleanly
    CHECK_THROWS_AS((void)pair_blk->find_block("AnimationState", { "*A*" }), IniAmbiguousMatchError);

    const ConstructLevel* draw_blk = const_doc.find_block("Draw=", { "W3DScriptedModelDraw" }, std::nullopt, true);
    REQUIRE(draw_blk != nullptr);
    CHECK(draw_blk->find_block("AnimationState=", { "IDLE" }, std::nullopt, false) != nullptr);

    // Const and mutable find_all() return identical block counts and addresses
    const auto const_all_anims = const_doc.find_all("AnimationState", {}, std::nullopt, true);
    const auto mut_all_anims = doc.find_all("AnimationState", {}, std::nullopt, true);
    REQUIRE(const_all_anims.size() == 3);
    REQUIRE(mut_all_anims.size() == 3);
    CHECK(const_all_anims[0] == mut_all_anims[0]);
    CHECK(const_all_anims[1] == mut_all_anims[1]);
    CHECK(const_all_anims[2] == mut_all_anims[2]);

    const ConstructLevel* const_hero = const_doc.find_block("Object", { "GondorHero" });
    REQUIRE(const_hero != nullptr);
    CHECK(const_hero->find_all("AnimationState", {}, std::nullopt, true).size() == 3);
    CHECK(const_hero->find_all("Draw").size() == 1);
    CHECK(const_hero->find_all("Missing").empty());
}

TEST_CASE("ConstructLevel and ConstructFile remove overloads, batch removal, and zero-copy move_to", "[ini][ast][mutation]") {
    SECTION("remove(const NodeT&) covers all 6 AST node types and recursive batch removal") {
        ConstructFile doc{
            "remove_all_types.ini",
            true,
            "; file comment\n"
            "#define TOP_DEF 1\n"
            "#include \"top.inc\"\n"
            "TopStmt = 1\n"
            "BeginScript TopScr\n"
            "    x = 1\n"
            "EndScript\n"
            "Object Hero\n"
            "    ; inner comment\n"
            "    #define INNER_DEF 2\n"
            "    #include \"inner.inc\"\n"
            "    InnerStmt = 2\n"
            "    BeginScript InnerScr\n"
            "        y = 2\n"
            "    EndScript\n"
            "    Draw = W3DScriptedModelDraw Tag_Draw1\n"
            "    End\n"
            "    Draw = W3DScriptedModelDraw Tag_Draw2\n"
            "    End\n"
            "End\n"
        };

        auto* hero = doc.find_block("Object", { "Hero" });
        REQUIRE(hero != nullptr);

        // Remove all 5 non-block node types via ConstructLevel::remove
        const auto& inner_cmt = std::get<CommentNode>((*hero)[0]);
        const auto& inner_def = std::get<DefineNode>((*hero)[1]);
        const auto& inner_inc = std::get<IncludeNode>((*hero)[2]);
        const auto& inner_stmt = std::get<StatementNode>((*hero)[3]);
        const auto& inner_scr = std::get<ScriptNode>((*hero)[4]);

        CHECK(hero->remove(inner_cmt));
        CHECK(hero->remove(inner_def));
        CHECK(hero->remove(inner_inc));
        CHECK(hero->remove(inner_stmt));
        CHECK(hero->remove(inner_scr));
        CHECK_FALSE(hero->remove(inner_stmt));
        REQUIRE(hero->size() == 2);

        // Batch ConstructLevel::remove(span<const ConstructLevel* const>) with empty, nullptr, and duplicates
        std::vector<const ConstructLevel*> empty_lvl_targets;
        CHECK(hero->remove(empty_lvl_targets) == 0);
        auto draws = hero->find_all("Draw");
        REQUIRE(draws.size() == 2);
        std::vector<const ConstructLevel*> draw_targets = { nullptr, draws[0], draws[0], draws[1] };
        CHECK(hero->remove(draw_targets) == 2);
        CHECK(hero->empty());

        // Remove all 6 node types via ConstructFile::remove
        const auto& top_cmt = std::get<CommentNode>(doc[0]);
        const auto& top_def = std::get<DefineNode>(doc[1]);
        const auto& top_inc = std::get<IncludeNode>(doc[2]);
        const auto& top_stmt = std::get<StatementNode>(doc[3]);
        const auto& top_scr = std::get<ScriptNode>(doc[4]);

        CHECK(doc.remove(top_cmt));
        CHECK(doc.remove(top_def));
        CHECK(doc.remove(top_inc));
        CHECK(doc.remove(top_stmt));
        CHECK(doc.remove(top_scr));
        CHECK(doc.remove(*hero));
        CHECK(doc.empty());

        // ConstructFile and ConstructLevel remove_by_ptrs (empty, nullptr-only, nested mixed pointers)
        ConstructFile nested_doc{
            "batch_ptrs.ini",
            true,
            "Object UnitA\n"
            "    Draw = W3DScriptedModelDraw TagA\n"
            "        DefaultModelConditionState\n"
            "            Model = A\n"
            "        End\n"
            "    End\n"
            "End\n"
        };
        std::vector<const void*> empty_void;
        std::vector<const void*> null_only = { nullptr, nullptr };
        CHECK(nested_doc.remove_by_ptrs(empty_void) == 0);
        CHECK(nested_doc.remove_by_ptrs(null_only) == 0);

        auto* unit_a = nested_doc.find_block("Object", { "UnitA" });
        REQUIRE(unit_a != nullptr);
        auto* draw_a = unit_a->find_block("Draw");
        auto* state_a = nested_doc.find_block("DefaultModelConditionState", {}, std::nullopt, true);
        REQUIRE(draw_a != nullptr);
        REQUIRE(state_a != nullptr);
        const auto* model_stmt = &std::get<StatementNode>((*state_a)[0]);

        std::vector<const void*> nested_ptrs = { model_stmt, state_a, model_stmt };
        CHECK(unit_a->remove_by_ptrs(nested_ptrs) == 1);
        CHECK(draw_a->empty());

        std::vector<const ConstructLevel*> file_lvl_targets = { draw_a };
        CHECK(nested_doc.remove(file_lvl_targets) == 1);
        CHECK(unit_a->empty());

        std::vector<const void*> top_ptr = { unit_a };
        CHECK(nested_doc.remove_by_ptrs(top_ptr) == 1);
        CHECK(nested_doc.empty());
    }

    SECTION("move_to supports cross-container, nested, same-container reorder, address preservation, and cycle/foreign guards") {
        ConstructFile src_doc{
            "src.ini",
            true,
            "Object UnitA\n"
            "    Draw = W3DScriptedModelDraw TagA\n"
            "        DefaultModelConditionState\n"
            "            Model = A\n"
            "        End\n"
            "    End\n"
            "    Side = Men\n"
            "End\n"
            "Object UnitB\n"
            "    Side = Elves\n"
            "End\n"
        };
        ConstructFile dst_doc{ "dst.ini", true, "Object Existing\nEnd\n" };

        auto* unit_a = src_doc.find_block("Object", { "UnitA" });
        auto* unit_b = src_doc.find_block("Object", { "UnitB" });
        auto* draw_a = unit_a->find_block("Draw");
        auto* state_a = draw_a->find_block("DefaultModelConditionState");
        auto* existing = dst_doc.find_block("Object", { "Existing" });
        REQUIRE(unit_a != nullptr);
        REQUIRE(unit_b != nullptr);
        REQUIRE(draw_a != nullptr);
        REQUIRE(state_a != nullptr);
        REQUIRE(existing != nullptr);

        // Foreign / nullptr rejection
        CHECK_THROWS_AS(src_doc.move_to(nullptr, dst_doc, 0), std::invalid_argument);
        CHECK_THROWS_AS(src_doc.move_to(existing, dst_doc, 0), std::invalid_argument);
        CHECK_THROWS_AS(unit_a->move_to(unit_b, *existing, 0), std::invalid_argument);

        // Self-move and descendant-cycle rejection
        CHECK_THROWS_AS(src_doc.move_to(unit_a, *unit_a, 0), std::invalid_argument);
        CHECK_THROWS_AS(src_doc.move_to(unit_a, *draw_a, 0), std::invalid_argument);
        CHECK_THROWS_AS(src_doc.move_to(unit_a, *state_a, 0), std::invalid_argument);
        CHECK_THROWS_AS(unit_a->move_to(draw_a, *state_a, 0), std::invalid_argument);

        // Same-container reorder: forward, no-op, backward
        CHECK(src_doc.move_to(unit_a, src_doc, 2)); // moves index 0 past index 1 -> index 1
        CHECK(&std::get<ConstructLevel>(src_doc[0]) == unit_b);
        CHECK(&std::get<ConstructLevel>(src_doc[1]) == unit_a);

        CHECK(src_doc.move_to(unit_a, src_doc, 1)); // no-op
        CHECK(&std::get<ConstructLevel>(src_doc[1]) == unit_a);

        CHECK(src_doc.move_to(unit_a, src_doc, 0)); // backward move
        CHECK(&std::get<ConstructLevel>(src_doc[0]) == unit_a);

        // Move nested block from ConstructLevel into another ConstructLevel
        CHECK(unit_a->move_to(draw_a, *unit_b, 0));
        CHECK(&std::get<ConstructLevel>((*unit_b)[0]) == draw_a);
        CHECK(unit_b->find_block("DefaultModelConditionState", {}, std::nullopt, true) == state_a);

        // Move node from ConstructLevel to ConstructFile
        const auto* side_stmt = &std::get<StatementNode>((*unit_a)[0]);
        CHECK(unit_a->move_to(side_stmt, dst_doc, 100)); // clamps index to end
        CHECK(&std::get<StatementNode>(dst_doc.items.back()) == side_stmt);

        // Move from ConstructFile to ConstructLevel and to ConstructFile
        CHECK(src_doc.move_to(unit_b, *existing, 0));
        CHECK(&std::get<ConstructLevel>((*existing)[0]) == unit_b);
        CHECK(src_doc.move_to(unit_a, dst_doc, 0));
        CHECK(&std::get<ConstructLevel>(dst_doc[0]) == unit_a);
        CHECK(src_doc.empty());
    }
}

TEST_CASE("ConstructLevel and ConstructFile positional mutations and deep clone()", "[ini][ast][mutation]") {
    ConstructFile doc{
        "clone_mut.ini",
        true,
        "Weapon FirstSword\n"
        "    Damage = 10\n"
        "    AttackRange = 20\n"
        "End\n"
        "Weapon SecondSword\n"
        "    Damage = 30\n"
        "End\n"
    };

    REQUIRE(doc.size() == 2);
    const AstNode* first_ptr = &doc[0];
    doc.insert(1, CommentNode{ "; mid separator" });
    REQUIRE(doc.size() == 3);
    CHECK(&doc[0] == first_ptr);

    doc.move(0, 2);
    CHECK(&doc[2] == first_ptr);
    CHECK(std::get<ConstructLevel>(doc[2]).delimiter == "Weapon");
    CHECK(std::get<ConstructLevel>(doc[2]).args == std::vector<std::string>{ "FirstSword" });

    const AstNode popped_sep = doc.pop(0);
    CHECK(std::get<CommentNode>(popped_sep).text == "; mid separator");
    REQUIRE(doc.size() == 2);

    ConstructLevel& first_lvl = std::get<ConstructLevel>(doc[1]);
    first_lvl.insert(0, StatementNode{ "Radius = 5", "" });
    first_lvl.move(0, 2);
    CHECK(std::get<StatementNode>(first_lvl[2]).text == "Radius = 5");

    ConstructLevel cloned_lvl = first_lvl.clone();
    CHECK(cloned_lvl == first_lvl);
    cloned_lvl.set_value("Damage", "999");
    CHECK(first_lvl.get_value("Damage") == "10");
    CHECK(cloned_lvl.get_value("Damage") == "999");

    ConstructFile cloned_doc = doc.clone();
    CHECK(cloned_doc == doc);
    CHECK(cloned_doc.source_encoding == doc.source_encoding);
    CHECK(cloned_doc.delimiters == doc.delimiters);
    cloned_doc.clear();
    CHECK(cloned_doc.empty());
    CHECK(doc.size() == 2);
}

TEST_CASE("Leaf clone(), StatementNode::set_key_value(), atomic update(), and max_bytes", "[ini][ast][ergonomics]") {
    SECTION("Leaf nodes clone cleanly with independent storage") {
        CommentNode c{ "; hello", 3, 4 };
        CommentNode c_copy = c.clone();
        CHECK(c_copy == c);
        CHECK(c_copy.source_line == 3);
        c_copy.text = "; changed";
        CHECK(c.text == "; hello");

        StatementNode s{ "Damage = 10", "; dmg", 5 };
        StatementNode s_copy = s.clone();
        CHECK(s_copy == s);
        s_copy.text = "Damage = 20";
        CHECK(s.text == "Damage = 10");

        IncludeNode inc{ "\"a.inc\"", "; inc", 6 };
        IncludeNode inc_copy = inc.clone();
        CHECK(inc_copy == inc);
        inc_copy.raw_path = "\"b.inc\"";
        CHECK(inc.raw_path == "\"a.inc\"");

        DefineNode def{ "#define X 1", "; def", 7 };
        DefineNode def_copy = def.clone();
        CHECK(def_copy == def);
        def_copy.text = "#define X 2";
        CHECK(def.text == "#define X 1");

        ScriptNode scr{ "BeginScript", "OnInit", "; lead", "; hdr", "EndScript", "; end", { "x = 1" }, 8, 10 };
        ScriptNode scr_copy = scr.clone();
        CHECK(scr_copy == scr);
        scr_copy.content.push_back("y = 2");
        CHECK(scr.content.size() == 1);
    }

    SECTION("StatementNode::set_key_value preserves separator style and enforces validation") {
        StatementNode s1{ "Damage   =   10", "" };
        s1.set_key_value("FireDamage", "25");
        CHECK(s1.text == "FireDamage   =   25");

        StatementNode s2{ "Damage=10", "" };
        s2.set_key_value("Range", "50");
        CHECK(s2.text == "Range=50");

        StatementNode s3{ "Flag   YES", "" };
        s3.set_key_value("Active", "NO");
        CHECK(s3.text == "Active   NO");

        // Explicit has_equals toggle
        s3.set_key_value("Active", "YES", true);
        CHECK(s3.text == "Active = YES");
        s3.set_key_value("Active", "NO", false);
        CHECK(s3.text == "Active NO");

        // Empty value and empty original statement
        StatementNode s4{ "Key =", "" };
        s4.set_key_value("Key2", "Val");
        CHECK(s4.text == "Key2 = Val");
        s4.set_key_value("Key2", "");
        CHECK(s4.text == "Key2 =");

        StatementNode s_empty;
        s_empty.set_key_value("BareFlag", "");
        CHECK(s_empty.text == "BareFlag");
        s_empty.set_key_value("BareFlag", "1");
        CHECK(s_empty.text == "BareFlag = 1");

        // Strong exception safety on invalid inputs
        const std::string before = s1.text;
        CHECK_THROWS_AS(s1.set_key_value("", "1"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value("Bad Key", "1"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value("Bad=Key", "1"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value("Bad:Key", "1"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value("Bad\vKey", "1"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value("GoodKey", "line1\nline2"), std::invalid_argument);
        CHECK_THROWS_AS(s1.set_key_value(std::string(SAGE_MAX_BLOCK_NAME_LEN + 1, 'K'), "1"), IniSecurityError);
        CHECK_THROWS_AS(s1.set_key_value("GoodKey", std::string(SAGE_MAX_IDENTIFIER_LEN + 1, 'V')), IniSecurityError);
        CHECK(s1.text == before);
    }

    SECTION("ConstructLevel::update and ScriptNode::update enforce atomic SAGE bounds") {
        ConstructLevel lvl{ "Object", { "Hero" } };
        lvl.update("ChildObject", std::vector<std::string>{ "Hero2", "Hero" }, std::string{}, false, "; c", "; h", "End", "; e", false, Arity::Two);
        CHECK(lvl.delimiter == "ChildObject");
        CHECK(lvl.args == std::vector<std::string>{ "Hero2", "Hero" });
        CHECK(lvl.expected_arity == Arity::Two);

        // Failing bounds check leaves all fields untouched
        const std::string over(SAGE_MAX_BLOCK_NAME_LEN + 1, 'X');
        CHECK_THROWS_AS(lvl.update(over, std::vector<std::string>{ "Changed" }), IniSecurityError);
        CHECK(lvl.delimiter == "ChildObject");
        CHECK(lvl.args == std::vector<std::string>{ "Hero2", "Hero" });

        ScriptNode scr{ "BeginScript", "Init" };
        scr.update("BeginScript", "Updated", "; c", "; h", "EndScript", "; e", std::vector<std::string>{ "a = 1" });
        CHECK(scr.identifier == "Updated");
        CHECK(scr.content == std::vector<std::string>{ "a = 1" });

        CHECK_THROWS_AS(scr.update(over, "ShouldNotApply"), IniSecurityError);
        CHECK(scr.identifier == "Updated");
    }

    SECTION("ConstructFile honors optional max_bytes ceiling on string and buffer") {
        const std::string content = "Weapon Sword\n    Damage = 10\nEnd\n";
        CHECK_NOTHROW(ConstructFile("w.ini", true, content, content.size()));
        CHECK_THROWS_AS(ConstructFile("w.ini", true, content, content.size() - 1), IniSecurityError);
        CHECK_THROWS_AS(ConstructFile("w.ini", true, content, MAX_INI_FILE_SIZE + 1), std::invalid_argument);

        const std::span<const uint8_t> buf(reinterpret_cast<const uint8_t*>(content.data()), content.size());
        CHECK_NOTHROW(ConstructFile("w.ini", true, buf, content.size()));
        CHECK_THROWS_AS(ConstructFile("w.ini", true, buf, 4), IniSecurityError);
    }
}
