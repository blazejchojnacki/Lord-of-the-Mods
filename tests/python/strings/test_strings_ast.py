"""
@file tests/python/strings/test_strings_ast.py
@brief Unit tests for lotm.strings C++ AST bindings, wildcard queries, and pointer-identity removal.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from typing import Any

import pytest

from lotm import strings


def test_leaf_nodes_and_str_entry_bindings() -> None:
    """Verify CommentNode, StatementNode, and StrEntry properties, bounds, sequence protocol, and repr."""
    c1 = strings.CommentNode("; note")
    c2 = strings.CommentNode()
    c2.text = "; note"
    assert c1 == c2
    assert "CommentNode" in repr(c1)

    s1 = strings.StatementNode('"Soldier"', "; inline")
    s2 = strings.StatementNode()
    s2.text = '"Soldier"'
    s2.comment = "; inline"
    assert s1 == s2
    assert "StatementNode" in repr(s1)

    entry = strings.StrEntry(
        category="OBJECT",
        identifier="GondorSoldier",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; end",
        items=[strings.CommentNode("; c"), strings.StatementNode('"Soldier"')],
    )
    entry.category = "OBJECT"
    entry.identifier = "GondorSoldier"
    entry.comment = "; lead"
    entry.header_comment = "; hdr"
    entry.end_token = "End"
    entry.end_comment = "; end"
    entry.items = [strings.CommentNode("; c"), strings.StatementNode('"Soldier"')]

    with pytest.raises(strings.StrSecurityError):
        entry.category = "C" * (strings.SAGE_MAX_BLOCK_NAME_LEN + 1)
    with pytest.raises(strings.StrSecurityError):
        entry.identifier = "I" * (strings.SAGE_MAX_IDENTIFIER_LEN + 1)

    entry.append(strings.CommentNode("; appended"))
    assert len(entry) == 3
    assert isinstance(entry[-1], strings.CommentNode)
    entry[-1] = strings.CommentNode("; replaced")
    assert list(entry)[-1] == strings.CommentNode("; replaced")

    with pytest.raises(IndexError):
        _ = entry[10]
    with pytest.raises(IndexError):
        _ = entry[-10]

    assert "StrEntry" in repr(entry)
    assert "OBJECT:GondorSoldier" in entry.print()
    assert entry == strings.StrEntry(
        category="OBJECT",
        identifier="GondorSoldier",
        comment="; lead",
        header_comment="; hdr",
        end_token="End",
        end_comment="; end",
        items=[
            strings.CommentNode("; c"),
            strings.StatementNode('"Soldier"'),
            strings.CommentNode("; replaced"),
        ],
    )


def test_str_document_wildcard_queries_mutations_and_remove() -> None:
    """Verify StrDocument find_entry, find_all, StrAmbiguousMatchError, get_text/set_text, and remove()."""
    raw_str = (
        "; File comment\n"
        "\n"
        "OBJECT:GondorHero ; hdr\n"
        '    "First \\"Hero\\"\\nSubtitle" ; cmt1\n'
        "End\n"
        "OBJECT:GondorHero\n"
        '    "Second Hero" ; cmt2\n'
        "End\n"
        "OBJECT:GondorArcher\n"
        '    "Gondor Archer"\n'
        "End\n"
        "GUI:StartLabel\n"
        '    "Start Label"\n'
        "End\n"
        "GUI:EmptySlot\n"
        "    ; no text yet\n"
        "End\n"
    )
    doc = strings.parse_str("lotr.str", strict=True, file_content=raw_str)
    assert "StrDocument" in repr(doc)
    assert doc.name == "lotr.str"
    assert doc.errors == []

    # Unique find_entry returns live internal reference supporting exact, split, and wildcard lookups
    archer = doc.find_entry("OBJECT", "GondorArcher")
    assert archer is not None
    assert archer.get_text() == "Gondor Archer"
    archer.set_text('Elite "Archer"')
    assert '"Elite \\"Archer\\""' in doc.print()

    assert doc.find_entry("GUI:Start*") is not None
    assert doc.find_entry("*:GondorArcher") is not None
    assert doc.find_entry("OBJECT:DoesNotExist") is None

    # Ambiguous find_entry raises StrAmbiguousMatchError
    with pytest.raises(strings.StrAmbiguousMatchError, match="Ambiguous"):
        doc.find_entry("OBJECT:GondorHero")
    with pytest.raises(strings.StrAmbiguousMatchError, match="Ambiguous"):
        doc.find_entry("OBJECT")
    with pytest.raises(strings.StrAmbiguousMatchError, match="Ambiguous"):
        doc.find_entry("GUI:*")

    # find_all supports duplicates, category-wide, and wildcards with live reference semantics
    all_heroes = doc.find_all("OBJECT:GondorHero")
    assert len(all_heroes) == 2
    assert len(doc.find_all("OBJECT:Gondor*")) == 3
    all_heroes[1].set_text("Live Ref Updated")
    assert doc.get_text("OBJECT:GondorHero") == "Live Ref Updated"

    # Empty entry get_text respects default parameter
    empty_slot = doc.find_entry("GUI:EmptySlot")
    assert empty_slot is not None
    assert empty_slot.get_text() is None
    assert empty_slot.get_text(default="Fallback") == "Fallback"

    # get_text / set_text follow SAGE last-wins precedence and validate inputs
    assert doc.get_text("GUI:StartLabel") == "Start Label"
    assert doc.get_text("GUI") is None
    assert doc.get_text("GUI:EmptySlot", default="DefaultVal") == "DefaultVal"
    assert doc.get_text("OBJECT:Missing") is None

    doc.set_text("OBJECT:GondorHero", 'King "Aragorn"')
    assert doc.get_text("OBJECT:GondorHero") == 'King "Aragorn"'
    assert '"King \\"Aragorn\\"" ; cmt2' in doc.print()

    doc.set_text("GUI:EmptySlot", "Filled Slot")
    assert doc.get_text("GUI:EmptySlot") == "Filled Slot"

    long_tooltip = "T" * 1024
    doc.set_text("CUSTOM_MOD:LongHelp", long_tooltip)
    assert doc.get_text("CUSTOM_MOD:LongHelp") == long_tooltip

    with pytest.raises(ValueError, match="newline"):
        archer.set_text("Line1\nLine2")
    with pytest.raises(ValueError, match="cannot be empty"):
        doc.set_text("   ", "Text")
    with pytest.raises(ValueError, match="CATEGORY:Identifier"):
        doc.set_text("GUI", "Text")
    with pytest.raises(ValueError, match="CATEGORY:Identifier"):
        doc.set_text("GUI:", "Text")
    with pytest.raises(ValueError, match="invalid whitespace or separator"):
        doc.set_text("Bad Cat:Id", "Text")
    with pytest.raises(ValueError, match="newline"):
        doc.set_text("OBJECT:Bad\nId", "Text")
    with pytest.raises(ValueError, match="newline"):
        doc.set_text("OBJECT:GoodId", "Line1\rLine2")
    with pytest.raises(strings.StrSecurityError, match="exceeds SAGE engine limit"):
        doc.set_text("C" * (strings.SAGE_MAX_BLOCK_NAME_LEN + 1) + ":Id", "Text")
    with pytest.raises(strings.StrSecurityError, match="exceeds SAGE engine limit"):
        doc.set_text("OBJECT:" + "I" * (strings.SAGE_MAX_IDENTIFIER_LEN + 1), "Text")

    # Pointer-identity remove() for CommentNode, StatementNode, single StrEntry, and sequences
    doc.append(strings.StatementNode("OrphanStmt"))
    top_cmt = doc[0]
    assert isinstance(top_cmt, strings.CommentNode)
    assert doc.remove(top_cmt) is True
    assert doc.remove(top_cmt) is False

    orphan_stmt = doc[-1]
    assert isinstance(orphan_stmt, strings.StatementNode)
    assert doc.remove(orphan_stmt) is True

    # Stack-constructed copy with identical fields does not match by pointer identity
    assert doc.remove(strings.StrEntry("GUI", "StartLabel")) is False

    start_entry = doc.find_entry("GUI:StartLabel")
    assert start_entry is not None
    assert doc.remove(start_entry) is True
    assert doc.find_entry("GUI:StartLabel") is None

    # Batch sequence remove() over find_all() and mixed node lists
    heroes_batch = doc.find_all("OBJECT:GondorHero")
    assert doc.remove(heroes_batch) == 2
    assert doc.find_all("OBJECT:GondorHero") == []

    doc.append(strings.CommentNode("; batch cmt"))
    doc.append(strings.StatementNode("batch_stmt"))
    mixed_batch = [doc[-2], doc[-1]]
    assert doc.remove(mixed_batch) == 2

    # Invalid argument types for remove() raise TypeError
    invalid_str: Any = "OBJECT:GondorArcher"
    invalid_bytes: Any = b"OBJECT:GondorArcher"
    invalid_bytearray: Any = bytearray(b"OBJECT:GondorArcher")
    invalid_seq: Any = [12345]
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(invalid_str)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(invalid_bytes)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(invalid_bytearray)
    with pytest.raises(TypeError, match="not str/bytes/bytearray"):
        doc.remove(bytearray())  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Expected StrEntry, CommentNode"):
        doc.remove(invalid_seq)


def test_str_document_sequence_and_memory_safety() -> None:
    """Verify StrDocument sequence protocol, equality, and StableVector reference survival."""
    doc = strings.StrDocument("custom.str", [], ["warn 1"])
    doc.name = "updated.str"
    doc.errors = []
    entry = strings.StrEntry("OBJECT", "Hero", items=[strings.StatementNode('"Hero"')])
    doc.entries = [entry]
    doc.append(strings.CommentNode("; tail"))
    assert len(doc) == 2

    hero_ref = doc[0]
    assert isinstance(hero_ref, strings.StrEntry)

    # Trigger internal pointer-vector reallocations
    for i in range(128):
        doc.append(strings.CommentNode(f"; pad {i}"))

    hero_ref.identifier = "KingAragorn"
    assert "OBJECT:KingAragorn" in doc.print()

    # Replace index 0 while retaining hero_ref safely
    doc[0] = strings.CommentNode("; replaced 0")
    assert hero_ref.identifier == "KingAragorn"
    assert len(list(doc)) == 130

    doc_copy = strings.StrDocument("updated.str", list(doc), [])
    assert doc == doc_copy

    with pytest.raises(IndexError):
        _ = doc[999]


def test_str_positional_mutations_and_clone() -> None:
    """Verify insert, pop, move, del, clear, and deep clone() on StrDocument and StrEntry."""
    doc = strings.parse_str(
        "mut.str",
        strict=True,
        file_content=(
            'OBJECT:First\n    "First"\nEnd\nOBJECT:Second\n    "Second"\nEnd\n'
        ),
    )

    first_ref = doc[0]
    assert isinstance(first_ref, strings.StrEntry)

    # insert() clamps out - of - bounds indices and preserves live references to siblings
    doc.insert(0, strings.CommentNode("; top"))
    doc.insert(-99, strings.CommentNode("; clamped start"))
    doc.insert(999, strings.CommentNode("; clamped end"))
    assert len(doc) == 5
    assert isinstance(doc[2], strings.StrEntry)
    first_ref.set_text("Updated First")
    assert doc.get_text("OBJECT:First") == "Updated First"

    # move() preserves live proxy identity across forward, backward, negative, and no - op moves
    doc.move(2, 0)
    assert isinstance(doc[0], strings.StrEntry)
    first_ref.set_text("Moved First")
    assert doc[0].get_text() == "Moved First"
    doc.move(0, 0)
    doc.move(-1, 1)
    assert isinstance(doc[1], strings.CommentNode)
    assert doc[1].text == "; clamped end"

    with pytest.raises(IndexError):
        doc.move(0, 99)

    # pop() returns a detached copy and __delitem__ removes by index
    popped = doc.pop(1)
    assert isinstance(popped, strings.CommentNode)
    assert popped.text == "; clamped end"
    popped_tail = doc.pop()
    assert isinstance(popped_tail, strings.StrEntry)
    assert popped_tail.identifier == "Second"
    del doc[-1]
    assert len(doc) == 2

    with pytest.raises(IndexError):
        doc.pop(99)
    with pytest.raises(IndexError):
        del doc[99]

    # StrEntry positional mutations and clone()
    entry = doc[0]
    assert isinstance(entry, strings.StrEntry)
    entry.insert(0, strings.CommentNode("; before"))
    entry.insert(99, strings.CommentNode("; after"))
    stmt_ref = entry[1]
    assert isinstance(stmt_ref, strings.StatementNode)
    entry.move(1, 0)
    stmt_ref.text = '"Moved Text"'
    assert entry[0] == strings.StatementNode('"Moved Text"')
    popped_item = entry.pop()
    assert popped_item == strings.CommentNode("; after")
    del entry[-1]
    assert len(entry) == 1

    entry_copy = entry.clone()
    assert entry_copy == entry
    entry_copy.set_text("Cloned Only")
    assert entry.get_text() == "Moved Text"
    assert entry_copy.get_text() == "Cloned Only"

    doc_copy = doc.clone()
    assert doc_copy == doc
    assert doc_copy.source_encoding == doc.source_encoding
    doc_copy.clear()
    assert len(doc_copy) == 0
    assert len(doc) == 2
