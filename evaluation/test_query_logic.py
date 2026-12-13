"""Model-free query and business-boundary tests."""
import tempfile
import unittest

from query_logic import evaluate
from retrieval import Relevance, accepts, interpret, is_fiction
from runtime import create_runtime
from semantic import Semantic


def record(topics, **changes):
    book = dict(id="case", isbn="test", title="远行", authors=["陈北"],
                topics=topics, category_name="幻想小说", material_type="book",
                available=1, summary="一段旅程")
    return {**book, **changes}


class QueryTests(unittest.TestCase):
    def test_subtype_and_cross_genre(self):
        fantasy = record("魔法 冒险")
        self.assertTrue(accepts(fantasy, interpret("奇幻小说")))
        self.assertFalse(accepts(fantasy, interpret("玄幻小说")))
        query = interpret("既是奇幻又带悬疑的小说")
        self.assertFalse(accepts(fantasy, query))
        self.assertTrue(accepts(record("奇幻 悬疑"), query))

    def test_or_is_not_an_intersection(self):
        for topic in ("武侠", "仙侠", "修真"):
            self.assertTrue(accepts(record(topic), interpret("武侠或者修仙小说")))
        self.assertFalse(accepts(record("玄幻"), interpret("武侠或者修仙小说")))
        self.assertTrue(accepts(record("Python"), interpret("Python OR JavaScript")))
        self.assertFalse(accepts(record("Python"), interpret("Python AND JavaScript")))

    def test_grouping_and_scope(self):
        query = interpret("(SQL OR Python) AND NOT JavaScript")
        self.assertTrue(accepts(record("Python"), query))
        self.assertFalse(accepts(record("SQL JavaScript"), query))
        self.assertFalse(accepts(record("JavaScript"), query))
        query = interpret("（武侠或修真）小说，排除爱情和悬疑")
        self.assertTrue(accepts(record("武侠"), query))
        self.assertFalse(accepts(record("武侠 恋爱"), query))
        self.assertFalse(accepts(record("修仙 悬疑"), query))
        self.assertTrue(accepts(record("SQL"), interpret("SQL OR Python AND JavaScript")))

    def test_negative_phrases_removed_before_scoring(self):
        text = "科幻小说，不要人工智能题材，排除破案"
        query = interpret(text)
        self.assertEqual(query["positive"], "科幻小说")
        self.assertFalse(accepts(record("科幻 机器人"), query))
        self.assertTrue(accepts(record("科幻 文明"), query))
        self.assertFalse(query["topic_expansions"])
        scorer = Relevance(text, [record("科幻")], query)
        self.assertEqual(scorer.expanded, "科幻小说")
        self.assertNotIn("人工", scorer.core_terms)
        self.assertNotIn("破案", scorer.terms)

    def test_author_and_negated_compound(self):
        book = record("旅行")
        query = interpret("陈北的书，不要悬疑推理", visible=[book])
        self.assertEqual(query["positive"], "陈北的书")
        self.assertTrue(accepts(book, query))
        self.assertFalse(accepts(record("悬疑"), query))
        self.assertFalse(accepts(record("旅行", authors=["宋南"]), query))

    def test_exclusion_list_without_comma(self):
        query = interpret("奇幻小说但不要悬疑或爱情")
        self.assertEqual(query["positive"], "奇幻小说")
        self.assertTrue(accepts(record("奇幻 冒险"), query))
        self.assertFalse(accepts(record("奇幻 悬疑"), query))
        self.assertFalse(accepts(record("奇幻 爱情"), query))
        self.assertFalse(accepts(record("恋爱"), query))

    def test_title_is_opaque(self):
        book = record("传记", title="不要魔法与武侠")
        query = interpret("找《不要魔法与武侠》")
        self.assertTrue(accepts(book, query))
        self.assertFalse(query["negative"])
        self.assertFalse(accepts(record("魔法 武侠"), query))

    def test_explicit_field_combinations(self):
        query = interpret("分类：艺术设计 AND (主题：版画 OR 作者：林夕)")
        self.assertTrue(accepts(record("版画", category_name="艺术设计"), query))
        self.assertFalse(accepts(record("版画"), query))
        self.assertTrue(accepts(record("建筑", category_name="艺术设计", authors=["林夕"]), query))

    def test_preference_unknown_and_free_description(self):
        query = interpret("武侠小说，最好有爱情")
        self.assertTrue(query["preferences"])
        self.assertTrue(accepts(record("武侠"), query))
        self.assertFalse(accepts(record("奇幻"), query))
        self.assertTrue(interpret("讲多年以后重逢的故事")["unknown"])
        self.assertTrue(accepts(record("生活"), interpret("武侠或雨天能读完的故事")))
        self.assertTrue(accepts(record("生活"), interpret("想看讲朋友从小到大的故事")))
        self.assertTrue(accepts(record("算法"), interpret("如何提高逻辑推理能力")))

    def test_foreign_romance_and_structured_conflicts(self):
        book = record("爱情 婚姻", category_name="外国文学")
        self.assertTrue(accepts(book, interpret("爱情小说", category="外国文学")))
        self.assertFalse(accepts(book, interpret("外国文学", category="中国文学")))
        self.assertFalse(accepts(book, interpret("小说", material_type="journal")))
        self.assertFalse(accepts(dict(book, available=0), interpret("爱情或武侠", available=True)))
        self.assertFalse(accepts(record("科幻", available=0, material_type="journal"),
                                 interpret("能借的科普或科幻杂志")))

    def test_issue_year_number_and_serial(self):
        book = record("自然", title="原野 · 2025年第12期", material_type="journal",
                      issue_label="2025年第12期", publication_year=2025)
        query = interpret("原野2025年第12期", visible=[book])
        self.assertTrue(accepts(book, query))
        self.assertFalse(accepts(dict(book, title="新知 · 2025年第12期"), query))
        self.assertFalse(accepts(dict(book, publication_year=2024), query))
        self.assertFalse(accepts(dict(book, issue_label=""), query))
        self.assertFalse(accepts(book, interpret("第2期")))
        self.assertTrue(accepts(book, interpret("第12期")))
        self.assertFalse(accepts(book, interpret("2023年第12期")))

    def test_unverifiable_is_not_satisfied_even_under_not(self):
        for text in ("英语版", "第2版", "有声书", "语种：荷兰语", "不要电子版"):
            intent = interpret(text)
            self.assertTrue(intent["unsupported"])
            self.assertIsNone(evaluate(intent["expression"], record("生活"), is_fiction))
            self.assertFalse(accepts(record("生活"), intent))
        self.assertFalse(accepts(record(""), interpret("排除悬疑")))


class CatalogBoundaryTests(unittest.TestCase):
    def test_ineligible_records_never_reach_encoding(self):
        with tempfile.TemporaryDirectory() as directory:
            lib, _ = create_runtime(directory, "sqlite", False)
            try:
                reader = lib.login("reader", "123456")
                admin = lib.login("admin", "123456")
                engine = Semantic(lib, None)
                engine.ready = True  # No model. Any attempt to encode fails the test.
                for n, (public, copies, deleted) in enumerate([(0, 1, False), (1, 0, False), (1, 1, True)]):
                    book = lib.save_book(admin, dict(title=f"边界样本{n}", isbn=f"EDGE-{n}",
                        category_name="测试", authors=["测试"], summary="测试资料", topics="测试",
                        total_copies=copies, location="A", is_public=public, price_cents=10))
                    if deleted:
                        lib.delete_book(admin, book["id"])
                    result = engine.search(reader, "《" + book["title"] + "》 OR 《不存在》",
                                           available=True)
                    self.assertEqual(result["items"], [])
                result = engine.search(reader, "某本书的德语有声版")
                self.assertTrue(result["unsupported"])
                self.assertIn("无法确认", result["message"])
            finally:
                lib.db.close()


class ScopeBoundaryTests(unittest.TestCase):
    def test_unresolved_exclusion_keeps_its_whole_scope(self):
        for text in ('不要 Rust', '排除 Erlang 编程', '不看星际航海武侠', 'NOT Kotlin', '不要 Rust 编程'):
            with self.subTest(text=text):
                intent = interpret(text)
                self.assertEqual(intent['constraint_state'], 'unknown')
                self.assertEqual(intent['expression']['args'][0]['field'], 'unknown')
                self.assertFalse(intent['positive'])
                for book in (record('编程'), record('诗词')):
                    self.assertIsNone(evaluate(intent['expression'], book, is_fiction))
                    self.assertFalse(accepts(book, intent))
        self.assertFalse(accepts(record('武侠'), interpret('武侠小说，不含冷门设定')))
        self.assertTrue(accepts(record('编程'), interpret('不要 Python 编程')))
        self.assertFalse(accepts(record('Python 编程'), interpret('不要 Python 编程')))

    def test_states_and_residual(self):
        self.assertEqual(interpret('')['constraint_state'], 'none')
        self.assertEqual(interpret('不要电子版')['constraint_state'], 'unsupported')
        self.assertEqual(interpret('科幻小说，不要人工智能题材')['constraint_state'], 'evaluable')
        self.assertTrue(interpret('讲时间旅行的科幻小说')['residual'])
        self.assertEqual(interpret('未知的书', available=True)['constraint_state'], 'evaluable')
        self.assertFalse(accepts(record('武侠', available=0), interpret('武侠或杂志', available=True)))

    def test_format_as_alternative_or_as_shared_suffix(self):
        for text in ('科幻或期刊', '科幻 OR 杂志', '科幻或者周刊'):
            self.assertTrue(accepts(record('科幻'), interpret(text)))
            self.assertTrue(accepts(record('艺术', material_type='journal'), interpret(text)))
            self.assertFalse(accepts(record('艺术'), interpret(text)))
        self.assertFalse(accepts(record('科幻'), interpret('科幻或者科普期刊')))

    def test_attached_preference(self):
        for text in ('武侠小说最好有爱情', '武侠小说偏好悬疑', '武侠小说优先看爱情', '武侠小说最好有爱情和悬疑'):
            intent = interpret(text)
            self.assertTrue(intent['preferences'])
            self.assertTrue(accepts(record('武侠'), intent))
            self.assertFalse(accepts(record('爱情 悬疑'), intent))
        self.assertTrue(accepts(record('爱情'), interpret('最好是武侠小说')))
