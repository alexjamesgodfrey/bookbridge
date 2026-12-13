"""Word-level KOReader XPointers (KOSYNC_WORD_LEVEL_XPATH).

The builder adds a character offset inside a block's own first text node; the
KoSync writer accepts it only inside the validated block anchor and only when it
round-trips close to the target.
"""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from lxml import html

from src.sync_clients.kosync_sync_client import KoSyncSyncClient
from src.utils.ebook_utils import EbookParser


def _paragraphs(body_inner):
    tree = html.fromstring(f"<html><body>{body_inner}</body></html>")
    return tree.find(".//body").findall("p")


class TestBuildWordOffsetXPath(unittest.TestCase):
    def setUp(self):
        self.parser = EbookParser(books_dir=".")

    def test_offset_snaps_back_to_word_start(self):
        p = _paragraphs("<p>Alpha beta gamma delta</p>")[0]
        # offset 13 is inside "gamma" (starts at 11)
        xp = self.parser._build_word_offset_xpath(p, p, False, p.text, 13, 4)
        self.assertEqual(xp, "/body/DocFragment[4]/body/p/text().11")

    def test_whitespace_runs_are_counted_collapsed(self):
        p = _paragraphs("<p>\n  Alpha\n   beta    gamma</p>")[0]
        stripped = p.text.strip()
        xp = self.parser._build_word_offset_xpath(p, p, False, p.text, stripped.index("gamma"), 4)
        self.assertEqual(xp, "/body/DocFragment[4]/body/p/text().11")

    def test_paragraph_start_defers_to_existing_builder(self):
        p = _paragraphs("<p>Alpha beta gamma</p>")[0]
        self.assertIsNone(self.parser._build_word_offset_xpath(p, p, False, p.text, 3, 4))

    def test_tail_text_uses_indexed_text_node(self):
        p = _paragraphs("<p>Before <i>italic</i> after the span words</p>")[0]
        i = p.find("i")
        xp = self.parser._build_word_offset_xpath(p, i, True, i.tail, len("after the "), 4)
        self.assertEqual(xp, "/body/DocFragment[4]/body/p/text()[2].11")

    def test_non_anchor_owner_falls_back(self):
        p = _paragraphs("<p>Before <span>inside the span text</span> after</p>")[0]
        span = p.find("span")
        self.assertIsNone(
            self.parser._build_word_offset_xpath(span, span, False, span.text, 7, 4))


class TestAdvanceCollapsedChars(unittest.TestCase):
    def test_counts_whitespace_runs_once(self):
        text = "Alpha\n   beta    gamma"
        idx = EbookParser._advance_collapsed_chars(text, 0, len("Alpha beta "))
        self.assertEqual(text[idx:], "gamma")

    def test_stops_at_end(self):
        self.assertEqual(EbookParser._advance_collapsed_chars("abc", 1, 10), 3)


class TestKoSyncWordLevelRefinement(unittest.TestCase):
    BLOCK = "/body/DocFragment[11]/body/div/p[10].0"

    def _client(self, word_xpath, block_start):
        """block_start: what the parser resolves the block anchor to (block granularity)."""
        parser = MagicMock()
        parser.get_perfect_ko_xpath.return_value = word_xpath
        parser.resolve_xpath_to_index.return_value = block_start
        client = KoSyncSyncClient.__new__(KoSyncSyncClient)
        client.ebook_parser = parser
        return client

    def _refine(self, client, match_index=5000):
        locator = SimpleNamespace(match_index=match_index, percentage=0.5)
        return client._word_level_xpath("book.epub", locator, 0.5, self.BLOCK)

    def test_accepts_offset_inside_the_same_block(self):
        word = "/body/DocFragment[11]/body/div/p[10]/text().1104"
        # block starts at 3900, target 5000 -> expected offset 1100, word snapped to 1104
        self.assertEqual(self._refine(self._client(word, 3900)), word)

    def test_rejects_pointer_in_a_different_block(self):
        word = "/body/DocFragment[11]/body/div/p[11]/text().40"
        self.assertIsNone(self._refine(self._client(word, 4960)))

    def test_rejects_indexed_text_nodes(self):
        word = "/body/DocFragment[11]/body/div/p[10]/text()[2].40"
        self.assertIsNone(self._refine(self._client(word, 4960)))

    def test_rejects_offset_inconsistent_with_block_start(self):
        word = "/body/DocFragment[11]/body/div/p[10]/text().1104"
        self.assertIsNone(self._refine(self._client(word, 3600)))   # expected 1400
        self.assertIsNone(self._refine(self._client(word, 5100)))   # target before block
        self.assertIsNone(self._refine(self._client(word, None)))   # block unresolvable

    def test_rejects_offset_zero(self):
        word = "/body/DocFragment[11]/body/div/p[10]/text().0"
        self.assertIsNone(self._refine(self._client(word, 5000)))


if __name__ == "__main__":
    unittest.main()
