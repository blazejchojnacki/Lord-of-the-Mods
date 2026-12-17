/**
 * @file tests/cpp/strings/test_str_ast.cpp
 * @brief Unit tests for StrEntry, StrDocument, wildcard queries, pointer-identity removal, positional mutations, clone(), and StrFormatOptions.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <strings/exceptions.hpp>
#include <strings/str_ast.hpp>
#include <strings/str_parser.hpp>

#include <array>
#include <span>
#include <stdexcept>
#include <string>
#include <vector>

using namespace lotm::strings;

TEST_CASE("StrEntry and StrDocument container protocols, positional mutations, clone, equality, and bounds", "[strings][ast]") {
    SECTION("StrEntry and StrDocument container sequence operations, positional mutations, clone, and equality") {
        StrEntry entry{ "OBJECT", "GondorSoldier" };
        CHECK(entry.empty());
        CHECK(entry.size() == 0);

        entry.append(CommentNode{ "; localized cmt" });
        entry.append(StatementNode{ "\"Gondor Soldier\"", "" });
        REQUIRE(entry.size() == 2);
        CHECK_FALSE(entry.empty());

        entry.insert(1, CommentNode{ "; inserted mid" });
        REQUIRE(entry.size() == 3);
        const StrChildNode* mid_ptr = &entry[1];
        entry.move(1, 0);
        CHECK(&entry[0] == mid_ptr);
        const StrChildNode popped_child = entry.pop(0);
        CHECK(std::get<CommentNode>(popped_child).text == "; inserted mid");
        REQUIRE(entry.size() == 2);

        entry[1] = StatementNode{ "\"Gondor Infantry\"", "; updated" };
        const StrEntry& const_entry = entry;
        CHECK(std::get<StatementNode>(const_entry[1]).text == "\"Gondor Infantry\"");

        StrEntry cloned_entry = entry.clone();
        CHECK(cloned_entry == entry);
        cloned_entry.set_text("Mutated Clone");
        CHECK(entry.get_text() == "Gondor Infantry");
        CHECK(cloned_entry.get_text() == "Mutated Clone");

        std::size_t entry_iter_count = 0;
        for (auto it = entry.begin(); it != entry.end(); ++it) { ++entry_iter_count; }
        for (auto it = const_entry.begin(); it != const_entry.end(); ++it) { ++entry_iter_count; }
        for (auto it = const_entry.cbegin(); it != const_entry.cend(); ++it) { ++entry_iter_count; }
        CHECK(entry_iter_count == 6);

        StrDocument doc{ "lotr.str" };
        CHECK(doc.empty());
        CHECK(doc.size() == 0);
        CHECK(doc.source_encoding == "utf-8");

        doc.append(CommentNode{ "; doc header" });
        doc.append(entry);
        REQUIRE(doc.size() == 2);
        CHECK_FALSE(doc.empty());

        const StrDocEntry* entry_ptr = &doc[1];
        doc.move(1, 0);
        CHECK(&doc[0] == entry_ptr);
        doc.move(0, 1);
        CHECK(&doc[1] == entry_ptr);

        doc[0] = CommentNode{ "; updated doc header" };
        const StrDocument& const_doc = doc;
        CHECK(std::get<CommentNode>(const_doc[0]).text == "; updated doc header");

        std::size_t doc_iter_count = 0;
        for (auto it = doc.begin(); it != doc.end(); ++it) { ++doc_iter_count; }
        for (auto it = const_doc.begin(); it != const_doc.end(); ++it) { ++doc_iter_count; }
        for (auto it = const_doc.cbegin(); it != const_doc.cend(); ++it) { ++doc_iter_count; }
        CHECK(doc_iter_count == 6);

        StrDocument doc_copy = doc.clone();
        CHECK(doc_copy == doc);
        CHECK(doc_copy.source_encoding == doc.source_encoding);
        doc_copy.name = "other.str";
        CHECK_FALSE(doc_copy == doc);

        doc_copy.clear();
        CHECK(doc_copy.empty());
        CHECK(doc.size() == 2);
    }

    SECTION("validate_str_bounds and StrEntry constructor enforce 32-bit SAGE limits via StrSecurityError") {
        const std::string valid_cat(SAGE_MAX_BLOCK_NAME_LEN, 'C');
        const std::string over_cat(SAGE_MAX_BLOCK_NAME_LEN + 1, 'C');
        const std::string valid_ident(SAGE_MAX_IDENTIFIER_LEN, 'I');
        const std::string over_ident(SAGE_MAX_IDENTIFIER_LEN + 1, 'I');

        CHECK_NOTHROW(StrEntry{ valid_cat, valid_ident });
        CHECK_THROWS_AS(StrEntry(over_cat, "Id"), StrSecurityError);
        CHECK_THROWS_AS(StrEntry("OBJECT", over_ident), StrSecurityError);
        CHECK_THROWS_AS(validate_str_bounds(over_cat, "Id"), StrError);
    }
}

TEST_CASE("StrEntry and StrDocument query, wildcard search, mutation, and pointer-identity removal", "[strings][query]") {
    const std::string sample_str =
        "; Top-level document comment\n"
        "\n"
        "; Lead comment\n"
        "OBJECT:GondorHero ; header cmt\n"
        "    ; inner comment\n"
        "    \"Initial \\\"Aragorn\\\"\\nLine 2\" ; inline cmt\n"
        "End\n"
        "OBJECT:GondorHero\n"
        "    \"Overridden Aragorn\" ; override cmt\n"
        "End\n"
        "OBJECT:GondorArcher\n"
        "    \"Gondor Archer\"\n"
        "End\n"
        "GUI:StartLabel\n"
        "    \"Start Label\"\n"
        "End\n"
        "GUI:EmptyEntry\n"
        "    ; comment only, no text statement\n"
        "End\n";

    StrDocument doc = StrParser::parse_file("lotr.str", true, sample_str);

    SECTION("StrEntry get_text and set_text handle quoting, escaping, multi-statement override, and empty entries") {
        StrEntry raw_entry{ "OBJECT", "RawSample" };
        CHECK_FALSE(raw_entry.get_text().has_value());

        raw_entry.append(CommentNode{ "; only comment" });
        CHECK_FALSE(raw_entry.get_text().has_value());

        raw_entry.append(StatementNode{ "UnquotedRaw", "" });
        CHECK(raw_entry.get_text() == "UnquotedRaw");

        raw_entry.append(StatementNode{ "\"First\"", "" });
        raw_entry.append(StatementNode{ "\"Second \\\"Quoted\\\"\"", "; keep inline" });
        CHECK(raw_entry.get_text() == "Second \"Quoted\"");

        raw_entry.set_text("Updated \"King\"\\nElessar");
        CHECK(raw_entry.get_text() == "Updated \"King\"\\nElessar");
        CHECK(std::get<StatementNode>(raw_entry[3]).text == "\"Updated \\\"King\\\"\\nElessar\"");
        CHECK(std::get<StatementNode>(raw_entry[3]).comment == "; keep inline");

        StrEntry comment_only{ "GUI", "Title" };
        comment_only.append(CommentNode{ "; header note" });
        comment_only.set_text("");
        CHECK(comment_only.get_text() == "");
        REQUIRE(comment_only.size() == 2);
        CHECK(std::get<StatementNode>(comment_only[1]).text == "\"\"");

        CHECK_THROWS_AS(raw_entry.set_text("Line1\nLine2"), std::invalid_argument);
        CHECK_THROWS_AS(raw_entry.set_text("Line1\rLine2"), std::invalid_argument);
    }

    SECTION("find_entry enforces uniqueness and raises StrAmbiguousMatchError on multiple matches") {
        const StrDocument& const_doc = doc;

        // Unique exact and split lookups succeed
        StrEntry* archer = doc.find_entry("OBJECT", "  gondorarcher  ");
        REQUIRE(archer != nullptr);
        CHECK(archer->get_text() == "Gondor Archer");
        CHECK(const_doc.find_entry("object:gondorarcher") == archer);

        // Unique wildcard lookups succeed
        CHECK(const_doc.find_entry("GUI:Start*") != nullptr);
        CHECK(const_doc.find_entry("GUI", "Empty?????") != nullptr);
        CHECK(const_doc.find_entry("G*I:StartLabel") != nullptr);
        CHECK(doc.find_entry("*:GondorArcher") == archer);

        // Ambiguous lookups (duplicates, broad category, broad wildcard) throw StrAmbiguousMatchError
        CHECK_THROWS_AS(doc.find_entry("OBJECT:GondorHero"), StrAmbiguousMatchError);
        CHECK_THROWS_AS(const_doc.find_entry("OBJECT", "GondorHero"), StrAmbiguousMatchError);
        CHECK_THROWS_AS(const_doc.find_entry("GUI"), StrAmbiguousMatchError);
        CHECK_THROWS_AS(doc.find_entry("OBJECT:Gondor*"), StrAmbiguousMatchError);

        // Non-matching and empty queries return nullptr
        CHECK(const_doc.find_entry("") == nullptr);
        CHECK(const_doc.find_entry("   ") == nullptr);
        CHECK(const_doc.find_entry(":GondorHero") == nullptr);
        CHECK(const_doc.find_entry("   ", "GondorHero") == nullptr);
        CHECK(const_doc.find_entry("GUI:") == nullptr);
        CHECK(const_doc.find_entry("OBJECT:Missing") == nullptr);
        CHECK(doc.find_entry("UNKNOWN:Key") == nullptr);
    }

    SECTION("find_all returns all matching entries with wildcard and const overloads") {
        const StrDocument& const_doc = doc;

        const auto const_all_obj = const_doc.find_all("OBJECT");
        const auto mut_all_obj = doc.find_all("OBJECT");
        REQUIRE(const_all_obj.size() == 3);
        REQUIRE(mut_all_obj.size() == 3);
        CHECK(const_all_obj[0] == mut_all_obj[0]);

        CHECK(const_doc.find_all("OBJECT:GondorHero").size() == 2);
        CHECK(doc.find_all("OBJECT", "GondorHero").size() == 2);
        CHECK(const_doc.find_all("OBJECT:Gondor*").size() == 3);
        CHECK(const_doc.find_all("*:*Label").size() == 1);
        CHECK(const_doc.find_all("   ").empty());
        CHECK(const_doc.find_all(":Missing").empty());
    }

    SECTION("get_text and set_text follow SAGE last-wins precedence, preserve comments, and validate inputs") {
        CHECK(doc.get_text("object:gondorhero") == "Overridden Aragorn");
        CHECK(doc.get_text("OBJECT:GondorArcher") == "Gondor Archer");
        CHECK(doc.get_text("GUI:StartLabel") == "Start Label");
        CHECK_FALSE(doc.get_text("GUI").has_value());
        CHECK_FALSE(doc.get_text("GUI:").has_value());
        CHECK_FALSE(doc.get_text("GUI:EmptyEntry").has_value());
        CHECK_FALSE(doc.get_text("OBJECT:Missing").has_value());
        CHECK_FALSE(doc.get_text("   ").has_value());

        doc.set_text("OBJECT:GondorHero", "King \"Aragorn\"");
        CHECK(doc.get_text("OBJECT:GondorHero") == "King \"Aragorn\"");
        const auto dups = doc.find_all("OBJECT:GondorHero");
        REQUIRE(dups.size() == 2);
        CHECK(dups[0]->get_text() == "Initial \"Aragorn\"\\nLine 2");
        CHECK(dups[1]->get_text() == "King \"Aragorn\"");
        CHECK(std::get<StatementNode>((*dups[1])[0]).comment == "; override cmt");

        doc.set_text("GUI:EmptyEntry", "Now Filled");
        CHECK(doc.get_text("GUI:EmptyEntry") == "Now Filled");
        const StrEntry* filled_entry = doc.find_entry("GUI:EmptyEntry");
        REQUIRE(filled_entry != nullptr);
        REQUIRE(filled_entry->size() == 2);
        CHECK(std::holds_alternative<CommentNode>((*filled_entry)[0]));

        const std::string long_desc(1024, 'L');
        doc.set_text("CUSTOM_MOD:LongDescription", long_desc);
        CHECK(doc.get_text("CUSTOM_MOD:LongDescription") == long_desc);

        // Validation guards
        CHECK_THROWS_AS(doc.set_text("", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("   ", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text(":NoCategory", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("CREDITS", "End Credits"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("CREDITS:", "End Credits"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("CREDITS:   ", "End Credits"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("Bad Category:Id", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("Bad=Category:Id", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("Bad\nCat:Id", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("OBJECT:Bad\nId", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("OBJECT:Bad\rId", "Text"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("OBJECT:GoodId", "Line1\nLine2"), std::invalid_argument);
        CHECK_THROWS_AS(doc.set_text("OBJECT:GoodId", "Line1\rLine2"), std::invalid_argument);

        const std::string overlong_cat(SAGE_MAX_BLOCK_NAME_LEN + 1, 'C');
        const std::string overlong_ident(SAGE_MAX_IDENTIFIER_LEN + 1, 'I');
        CHECK_THROWS_AS(doc.set_text(overlong_cat + ":GoodId", "Text"), StrSecurityError);
        CHECK_THROWS_AS(doc.set_text("OBJECT:" + overlong_ident, "Text"), StrSecurityError);
    }

    SECTION("Pointer-identity remove() removes exact single or batch nodes across all StrDocEntry variants") {
        doc.append(StatementNode{ "OrphanStmt", "" });

        // Removing an unrelated stack object returns false even with identical fields
        const StrEntry stack_copy{ "GUI", "StartLabel" };
        CHECK_FALSE(doc.remove(stack_copy));

        // Empty batch removal returns 0
        CHECK(doc.remove(std::span<const StrEntry* const>{}) == 0);
        CHECK(doc.remove_by_ptrs(std::span<const void* const>{}) == 0);

        // Remove top-level CommentNode and StatementNode by pointer identity
        const CommentNode& top_cmt = std::get<CommentNode>(doc[0]);
        CHECK(doc.remove(top_cmt));
        CHECK_FALSE(doc.remove(top_cmt));

        const StatementNode& orphan_stmt = std::get<StatementNode>(doc[doc.size() - 1]);
        CHECK(doc.remove(orphan_stmt));

        // Remove single unique StrEntry returned by find_entry
        StrEntry* start_label = doc.find_entry("GUI:StartLabel");
        REQUIRE(start_label != nullptr);
        CHECK(doc.remove(*start_label));
        CHECK(doc.find_entry("GUI:StartLabel") == nullptr);

        // Remove duplicate batch returned by find_all (including nullptr resilience)
        const auto obj_entries = doc.find_all("OBJECT");
        REQUIRE(obj_entries.size() == 3);
        std::vector<const StrEntry*> ptr_batch{ nullptr, obj_entries[0], obj_entries[1] };
        CHECK(doc.remove(ptr_batch) == 2);
        CHECK(doc.find_all("OBJECT").size() == 1);
        CHECK(doc.find_entry("OBJECT:GondorArcher") != nullptr);
    }
}

TEST_CASE("StrEntry and StrDocument serialization with lossless and StrFormatOptions modes", "[strings][serializer]") {
    StrEntry e1{ "OBJECT", "GondorArcher", "// lead 1\n// lead 2", "// hdr cmt", "END", "// end cmt",{
        CommentNode{ "//   inside str" },
        StatementNode{ "\"Gondor Archer\"", "// text cmt" }
    } };
    StrEntry e2_unclosed{ "GUI", "", "", "", "", "",{
        StatementNode{ "\"No Identifier\"", "" }
    } };

    SECTION("Lossless default serialization preserves original tokens and comments") {
        CHECK(e1.print() ==
            "// lead 1\n"
            "// lead 2\n"
            "OBJECT:GondorArcher // hdr cmt\n"
            "    //   inside str\n"
            "    \"Gondor Archer\" // text cmt\n"
            "END // end cmt\n"
        );
        CHECK(e2_unclosed.print() ==
            "GUI\n"
            "    \"No Identifier\"\n"
        );

        StrDocument doc{ "test.str",{ e1, CommentNode{ "// doc cmt" }, StatementNode{ "orphan", "// s" } },{} };
        CHECK(doc.print() == e1.print() + "\n// doc cmt\n\norphan // s\n\n");
    }

    SECTION("StrFormatOptions and StrFormatOptions::canonical() normalize indent, end tokens, headers, comments, and blank lines") {
        StrEntry messy{ "OBJECT", "  Gondor   Sword  ", "// lead", "// hdr", "end", "// end",{
            CommentNode{ "//   inner" },
            StatementNode{ "\"Sword\"", "// text" }
        } };
        StrDocument doc{ "test.str",{ messy, CommentNode{ "// tail" }, StatementNode{ "orphan", "// s" } },{} };

        const StrFormatOptions default_canonical = StrFormatOptions::canonical();
        CHECK(default_canonical.indent == LEVEL_INDENT);
        CHECK(default_canonical.normalize_end_tokens);
        CHECK(default_canonical.normalize_header_spacing);
        CHECK(default_canonical.normalize_comments);
        CHECK(default_canonical.coalesce_blank_lines);

        const StrFormatOptions opts = StrFormatOptions::canonical("  ");
        CHECK(opts == opts);
        CHECK_FALSE(opts == StrFormatOptions{});

        CHECK(messy.print(opts) ==
            "; lead\n"
            "OBJECT:Gondor Sword ; hdr\n"
            "  ; inner\n"
            "  \"Sword\" ; text\n"
            "End ; end\n"
        );
        CHECK(doc.print(opts) ==
            "; lead\n"
            "OBJECT:Gondor Sword ; hdr\n"
            "  ; inner\n"
            "  \"Sword\" ; text\n"
            "End ; end\n\n"
            "; tail\n\n"
            "orphan ; s\n\n"
        );
    }

    SECTION("source_line/source_end_line tracking, leaf clone(), atomic update(), find_duplicates(), validate(), and max_bytes") {
        const std::string src =
            "; top comment 1\n"
            "; top comment 2\n"
            "\n"
            "OBJECT:Hero\n"
            "    \"Aragorn\"\n"
            "End\n"
            "object:hero\n"
            "    \"Strider\"\n"
            "End\n";

        const StrDocument doc = StrParser::parse_file("lotr.str", true, src);
        REQUIRE(doc.entries.size() == 3);
        const auto& cmt = std::get<CommentNode>(doc.entries[0]);
        CHECK(cmt.source_line == 1);
        CHECK(cmt.source_end_line == 2);
        CHECK(cmt == CommentNode{ "; top comment 1\n; top comment 2", 99, 100 });
        CHECK(cmt.clone() == cmt);

        const auto& e0 = std::get<StrEntry>(doc.entries[1]);
        CHECK(e0.source_line == 4);
        CHECK(e0.source_end_line == 6);
        const auto& stmt0 = std::get<StatementNode>(e0.items[0]);
        CHECK(stmt0.source_line == 5);
        CHECK(stmt0.source_end_line == 5);
        CHECK(stmt0.clone() == stmt0);

        // find_duplicates returns lowercase canonical key -> 0-based indices into entries
        const auto dups = doc.find_duplicates();
        REQUIRE(dups.size() == 1);
        REQUIRE(dups.count("object:hero") == 1);
        CHECK(dups.at("object:hero") == std::vector<std::size_t>{ 1, 2 });

        // validate() emits warning for duplicate key
        const auto diags = doc.validate();
        REQUIRE(diags.size() == 1);
        CHECK(diags[0].severity == DiagnosticSeverity::Warning);
        CHECK(diags[0].code == "duplicate-key");
        CHECK(diags[0].line == 7);

        // validate() mirrors StrParser errors (stray-end, orphan-statement, unclosed-entry, missing-identifier, bounds-exceeded)
        StrDocument bad_doc;
        bad_doc.name = "bad.str";
        bad_doc.entries.emplace_back(StatementNode{ "End", "", 1, 1 });
        bad_doc.entries.emplace_back(StatementNode{ "\"Orphan\"", "", 2, 2 });
        bad_doc.entries.emplace_back(StrEntry{ "OBJECT", "", "", "", "NotEnd", "", {}, 3, 0 });
        StrEntry oversized{ "OBJECT", "Ok" };
        oversized.category = std::string(SAGE_MAX_BLOCK_NAME_LEN + 1, 'C');
        bad_doc.entries.emplace_back(std::move(oversized));

        const auto bad_diags = bad_doc.validate();
        auto has_diag = [&](std::string_view code) {
            return std::ranges::any_of(bad_diags, [&](const StrDiagnostic& d) { return d.code == code; });
        };
        CHECK(has_diag("stray-end"));
        CHECK(has_diag("orphan-statement"));
        CHECK(has_diag("unclosed-entry"));
        CHECK(has_diag("missing-identifier"));
        CHECK(has_diag("bounds-exceeded"));

        // Atomic StrEntry::update()
        StrEntry entry{ "OBJECT", "Old" };
        entry.update("GUI", "New", "; c", "; h", "End", "; e");
        CHECK(entry.category == "GUI");
        CHECK(entry.identifier == "New");
        CHECK_THROWS_AS(entry.update(std::string(SAGE_MAX_BLOCK_NAME_LEN + 1, 'X'), "ShouldNotApply"), StrSecurityError);
        CHECK(entry.category == "GUI");
        CHECK(entry.identifier == "New");

        // Optional max_bytes ceiling on StrParser
        CHECK_NOTHROW(StrParser::parse_file("ok.str", true, src, src.size()));
        CHECK_THROWS_AS(StrParser::parse_file("ok.str", true, src, 8), StrSecurityError);
        CHECK_THROWS_AS(StrParser::parse_file("ok.str", true, src, MAX_STR_FILE_SIZE + 1), std::invalid_argument);
    }
}
