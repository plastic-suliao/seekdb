"""Token boundaries and negation scope without BGE."""
import unittest

from evaluation.test_query_logic import record
from retrieval import Relevance, accepts, interpret, tokenize


class TokenTests(unittest.TestCase):
    def test_mixed_scripts_words_and_numbers(self):
        self.assertEqual(tokenize("SQL2026查询优化，Docker 42"), ["sql2026", "查询", "询优", "优化", "docker", "42"])
        self.assertEqual(tokenize("Stuart Russell"), ["stuart", "russell"])
        self.assertEqual(tokenize("中国文学 小说"), ["中国", "国文", "文学", "小说"])
        self.assertEqual(tokenize("黑洞、星球/银河"), ["黑洞", "星球", "银河"])
        self.assertEqual(tokenize(""), [])
        self.assertEqual(tokenize("甲 乙"), [])

    def test_technical_symbols(self):
        self.assertEqual(tokenize("C++与C#、.NET C net"), ["c++", "c#", ".net", "c", "net"])
        books = [record("语言", id=t, title=t) for t in ("C", "C++", "C#", ".NET", "net")]
        for title in ("C++", "C#", ".NET"):
            scorer = Relevance(title, books, interpret(title))
            self.assertEqual(scorer.exact_ids, {title})
            self.assertEqual(scorer.title_contains_ids, {title})

    def test_core_and_expansion_boundaries(self):
        text = "云端的工具，API 开发入门"
        scorer = Relevance(text, [], interpret(text))
        self.assertEqual(scorer.core_terms, {"云端", "工具", "api", "开发", "发入", "入门", "基础", "初学", "学者"})
        self.assertNotIn("端工", scorer.core_terms)
        self.assertNotIn("门基", scorer.terms)

    def test_fields_and_authors_are_separate(self):
        b = record("理论", authors=["林海", "王宁"], summary="研究", title="学术")
        scorer = Relevance("海王", [b], interpret("海王"))
        self.assertNotIn("海王", scorer.documents[b["id"]])
        self.assertNotIn("论研", scorer.documents[b["id"]])
        self.assertEqual(scorer.extract(b, 1).field_score, 0)
        self.assertFalse(Relevance("论研", [b], interpret("论研")).content_contains_ids)

    def test_single_character_and_isbn(self):
        b = record("生活", authors=["林南"], isbn="978-123-456")
        self.assertEqual(tokenize("林"), ["林"])
        self.assertTrue(Relevance("林", [b], interpret("林")).extract(b, 1).author_prefix)
        self.assertTrue(Relevance("978123456", [b], interpret("978123456")).extract(b, 1).isbn_exact)

    def test_overlap_no_longer_earns_a_fixed_bonus(self):
        b = record("城市 生活")
        c = Relevance("城市轨道", [b], interpret("城市轨道")).assess(b, 1)
        self.assertGreater(c.features.field_score, 0)
        self.assertGreater(c.features.bm25, 0)
        self.assertEqual(c.bonus, 0)
        self.assertEqual(c.score, c.base)


class NegationTests(unittest.TestCase):
    def test_optional_exclusion(self):
        for text in ("武侠小说，最好不要爱情", "武侠小说尽量不含爱情"):
            intent = interpret(text)
            self.assertTrue(intent["soft_negative"])
            self.assertFalse(intent["negative"])
            self.assertEqual(intent["positive"], "武侠小说")
            self.assertTrue(accepts(record("武侠 爱情"), intent))
            self.assertFalse(accepts(record("爱情"), intent))
        self.assertFalse(accepts(record("武侠 爱情"), interpret("武侠小说，最好有冒险，不要爱情")))

    def test_background_and_explicit_exclusion(self):
        for text in ("不是很了解数据库，想学 SQL", "我不是太熟悉编程，想学 SQL"):
            intent = interpret(text)
            self.assertFalse(intent["negative"])
            self.assertTrue(accepts(record("数据库 编程 SQL"), intent))
            self.assertFalse(accepts(record("数据库"), intent))
        self.assertFalse(accepts(record("数据库 SQL"), interpret("SQL，不是数据库")))
        self.assertFalse(accepts(record("编程"), interpret("不要 Rust 编程")))
