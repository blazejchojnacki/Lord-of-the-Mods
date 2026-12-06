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

    SECTION("CommentNode, StatementNode, and DefineNode equality") {
        const CommentNode c1{ "; comment A" };
        const CommentNode c2{ "; comment A" };
        const CommentNode c3{ "; comment B" };
        CHECK(c1 == c2);
        CHECK_FALSE(c1 == c3);

        const StatementNode s1{ "Damage = 100", "; inline" };
        const StatementNode s2{ "Damage = 100", "; inline" };
        const StatementNode s3{ "Damage = 200", "; inline" };
        CHECK(s1 == s2);
        CHECK_FALSE(s1 == s3);

        const DefineNode d1{ "#define MACRO 10", "; def cmt" };
        const DefineNode d2{ "#define MACRO 10", "; def cmt" };
        const DefineNode d3{ "#define MACRO 20", "; def cmt" };
        CHECK(d1 == d2);
        CHECK_FALSE(d1 == d3);
    }

    SECTION("IncludeNode::clean_path normalizes slashes and strips quotes/whitespace") {
        const IncludeNode empty_inc{ "   \t \"\" '' \t " };
        CHECK(empty_inc.clean_path().empty());

        const IncludeNode win_inc{ " \t \"..\\data\\ini\\includes\\weapon.inc\"  " };
        CHECK(win_inc.clean_path() == "../data/ini/includes/weapon.inc");

        const IncludeNode single_quote_inc{ "'sub\\path\\macros.inc'" };
        CHECK(single_quote_inc.clean_path() == "sub/path/macros.inc");

        CHECK(win_inc == IncludeNode{ " \t \"..\\data\\ini\\includes\\weapon.inc\"  " });
    }

    SECTION("ConstructLevel constructors, rule-of-five, iterators, and indexing") {
        ConstructLevel lvl{ "Object", "GondorArcher", "ModTag_01", "; lead", "; hdr", "End", "; tail" };
        CHECK(lvl.empty());
        CHECK(lvl.size() == 0);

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
        const AstNode ast_lvl = ConstructLevel{ "Object", "Test" };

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
        "    SpaceSep   100\n"
        "    BareKey\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw01\n"
        "        DefaultModelConditionState\n"
        "            Model = GUHero_SKN\n"
        "        End\n"
        "    End\n"
        "    Behavior = AIUpdateInterface ModuleTag_AI\n"
        "        AutoAcquireEnemiesWhenIdle = YES\n"
        "        AddEmotion = OVERRIDE\n"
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

    SECTION("find_block and find_all support direct, recursive, StructuredValue, and const queries") {
        const ConstructFile& const_doc = doc;
        REQUIRE(const_doc.find_block("Object", "GondorHero") != nullptr);
        CHECK(const_doc.find_block("Object", "MissingHero") == nullptr);
        CHECK(const_doc.find_block("DefaultModelConditionState", std::nullopt, std::nullopt, false) == nullptr);

        const ConstructLevel* nested_state = const_doc.find_block(
            "DefaultModelConditionState", std::nullopt, std::nullopt, true
        );
        REQUIRE(nested_state != nullptr);
        CHECK(nested_state->get_value("Model") == "GUHero_SKN");

        ConstructLevel* hero = doc.find_block("Object", "GondorHero");
        REQUIRE(hero != nullptr);
        const ConstructLevel& const_hero = *hero;

        CHECK(const_hero.find_block("Draw", "W3DScriptedModelDraw", "ModuleTag_Draw01") != nullptr);
        CHECK(const_hero.find_block("Draw =", "W3DScriptedModelDraw", "ModuleTag_Draw01") != nullptr);
        CHECK(const_hero.find_block("Draw", "W3DScriptedModelDraw", "WrongTag") == nullptr);

        ConstructLevel* behavior = hero->find_block("Behavior", "AIUpdateInterface", "ModuleTag_AI");
        REQUIRE(behavior != nullptr);

        // Query StructuredValue blocks both with and without trailing '='
        const ConstructLevel* override_blk = behavior->find_block("AddEmotion", "OVERRIDE");
        REQUIRE(override_blk != nullptr);
        CHECK(override_blk->get_value("Duration") == "5000");
        CHECK(behavior->find_block("AddEmotion =", "OVERRIDE") == override_blk);

        const ConstructLevel* curve_blk = const_doc.find_block("Size =", "FCurve", "TopCurve", true);
        REQUIRE(curve_blk != nullptr);
        CHECK(curve_blk->get_value("ControlPoint") == "0 1");
        CHECK(behavior->find_all("Size", "FCurve").size() == 2);
        CHECK(behavior->remove_block("AddEmotion", "OVERRIDE"));
        CHECK(behavior->find_block("AddEmotion", "OVERRIDE") == nullptr);

        CHECK(const_doc.find_all("Behavior", std::nullopt, std::nullopt, true).size() == 1);
        CHECK(const_hero.find_all("Behavior").size() == 1);
        CHECK(const_hero.find_all("DefaultModelConditionState", std::nullopt, std::nullopt, true).size() == 1);

        CHECK(hero->remove_block("Behavior", "AIUpdateInterface", "ModuleTag_AI"));
        CHECK_FALSE(hero->remove_block("Behavior", "AIUpdateInterface", "ModuleTag_AI"));
        CHECK(doc.remove_block("Object", "GondorHero"));
        CHECK_FALSE(doc.remove_block("Object", "GondorHero"));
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

        ConstructLevel* hero = doc.find_block("Object", "GondorHero");
        REQUIRE(hero != nullptr);
        CHECK(hero->get_value("Side") == "Gondor");
        CHECK(hero->get_value("") == std::nullopt);
        CHECK(hero->get_all_values("Side") == std::vector<std::string>{ "Men", "Gondor" });
        CHECK(hero->get_all_values("").empty());

        hero->set_value("EmptyEq", "Filled");
        CHECK(hero->get_value("EmptyEq") == "Filled");
        hero->set_value("SpaceSep", "200");
        CHECK(hero->get_value("SpaceSep") == "200");
        hero->set_value("BareKey", "300");
        CHECK(hero->get_value("BareKey") == "300");
        hero->set_value("AppendedEmpty", "");
        CHECK(hero->get_value("AppendedEmpty") == "");

        CHECK(hero->remove_value("Side", true));
        CHECK(hero->get_all_values("Side").empty());
        CHECK_FALSE(hero->remove_value("   "));
    }

    SECTION("set_value validates keys and values against separators, newlines, and 32-bit SAGE bounds") {
        ConstructLevel* hero = doc.find_block("Object", "GondorHero");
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
        CHECK_THROWS_AS(hero->set_value(overlong_key, "10"), IniParseError);
        CHECK_THROWS_AS(hero->set_value("ValidKey", overlong_val), IniParseError);
        CHECK_THROWS_AS(doc.set_value(overlong_key, "10"), IniParseError);
        CHECK_THROWS_AS(doc.set_value("ValidKey", overlong_val), IniParseError);
    }
}

TEST_CASE("AST queries support zero-allocation class/identifier matching and const traversal", "[ini][ast][query][const]") {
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
        "    End\n"
        "    Draw = W3DScriptedModelDraw\n"
        "        AnimationState = IDLE\n"
        "            StateName = IdleState\n"
        "        End\n"
        "    End\n"
        "End\n";
    doc.construct_with_metadata();

    const ConstructFile& const_doc = doc;

    // Class spec matching with trailing/infix '=' and whitespace normalization
    const ConstructLevel* pair_blk = const_doc.find_block("custom=pair", "alpha", "  modtag_a ", true);
    REQUIRE(pair_blk != nullptr);
    CHECK(const_doc.find_block("Custom = Pair =", "Alpha", "ModTag_A", true) == pair_blk);
    CHECK(const_doc.find_block("Custom", "Alpha", std::nullopt, true) == nullptr);
    CHECK(const_doc.find_block("Custom = Pair Extra", "Alpha", std::nullopt, true) == nullptr);
    CHECK(const_doc.find_block("", std::nullopt, std::nullopt, true) == nullptr);

    // Identifier collapsed-whitespace matching (exact, extra whitespace, token mismatch, count mismatch, empty)
    const ConstructLevel* moving_state = pair_blk->find_block(
        "AnimationState", "MOVING", "  special_one   damaged  ", false
    );
    REQUIRE(moving_state != nullptr);
    CHECK(moving_state->get_value("StateName") == "MovingState");
    CHECK(pair_blk->find_block("AnimationState", "MOVING", "SPECIAL_ONE", false) == nullptr);
    CHECK(pair_blk->find_block("AnimationState", "MOVING", "SPECIAL_ONE DAMAGED EXTRA", false) == nullptr);
    CHECK(pair_blk->find_block("AnimationState", "MOVING", "SPECIAL_TWO DAMAGED", false) == nullptr);

    // Empty identifier matches whitespace-only query
    const ConstructLevel* draw_blk = const_doc.find_block("Draw=", "W3DScriptedModelDraw", "  \t ", true);
    REQUIRE(draw_blk != nullptr);
    CHECK(draw_blk->find_block("AnimationState=", "IDLE", "", false) != nullptr);

    // Const and mutable find_all() return identical block counts and addresses
    const auto const_all_anims = const_doc.find_all("AnimationState", std::nullopt, std::nullopt, true);
    const auto mut_all_anims = doc.find_all("AnimationState", std::nullopt, std::nullopt, true);
    REQUIRE(const_all_anims.size() == 2);
    REQUIRE(mut_all_anims.size() == 2);
    CHECK(const_all_anims[0] == mut_all_anims[0]);
    CHECK(const_all_anims[1] == mut_all_anims[1]);

    const ConstructLevel* const_hero = const_doc.find_block("Object", "GondorHero");
    REQUIRE(const_hero != nullptr);
    CHECK(const_hero->find_all("AnimationState", std::nullopt, std::nullopt, true).size() == 2);
    CHECK(const_hero->find_all("Draw").size() == 1);
    CHECK(const_hero->find_all("Missing").empty());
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
    CHECK(std::get<ConstructLevel>(doc[2]).name == "FirstSword");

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
