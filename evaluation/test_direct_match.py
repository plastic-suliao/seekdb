"""Regression probes for direct evidence, separate from cosine admission."""
import unittest

from evaluation.test_query_logic import record
from retrieval import Relevance, accepts, interpret


class DirectMatchTests(unittest.TestCase):
    def features(self, q, **fields):
        b = record(fields.pop('topics', '散文'), **fields)
        s = Relevance(q, [b], interpret(q))
        return s, s.extract(b, 1.3)

    def test_interior_word_never_triggers_author_filter(self):
        for q, author in [('Go', 'Ian Goodfellow'), ('an', 'Joan Blake'),
                          ('Art', 'Stuart Russell'), ('Pe', 'Peter Bell'), ('us', 'August')]:
            scorer, f = self.features(q, authors=[author])
            self.assertFalse(scorer.specific_author_query)
            self.assertFalse(scorer.author_ids)
            self.assertFalse(f.author or f.author_prefix)

    def test_author_word_exact_and_leading_prefix(self):
        for text, exact, prefix, contains in [
            ('THOMAS H Cormen', True, True, True), ('cormen', False, False, True),
            ('Thomas H.', False, True, True), ('Thomas H. Cor', False, True, False),
            ('Thom', False, True, False)]:
            s, f = self.features(text, authors=['Thomas H. Cormen'])
            self.assertTrue(s.specific_author_query)
            self.assertEqual((f.author_exact, f.author_prefix, f.author_contains), (exact, prefix, contains))
            self.assertTrue(f.author)
        _, f = self.features('Alex', authors=['Al Ex'])
        self.assertFalse(f.author_exact or f.author)

    def test_title_content_and_reverse_boundaries(self):
        for word, longer in [('go', 'Gothic'), ('SQL', 'MySQL'), ('C', 'C++'),
                             ('C', 'C#'), ('net', '.NET'), ('API', 'APIs')]:
            s, f = self.features(word, title=longer+'教程', topics=longer, summary=longer)
            self.assertFalse(s.has_title_match or f.title_contains or f.title_terms or f.content_contains)
            _, f = self.features(longer+'教程', title=word, authors=[word])
            self.assertFalse(f.title_in_query or f.title_terms or f.author_in_query)
            self.assertFalse(accepts(record(longer), interpret('主题：'+word)))

    def test_whole_technical_tokens(self):
        for word in ('C++', 'C#', '.NET', 'Go', 'SQL'):
            s, f = self.features(word, title=word+'实战', topics='基础 '+word, authors=['其他'])
            self.assertTrue(f.title_contains and f.content_contains)
            self.assertFalse(f.title_exact)
            self.assertTrue(accepts(record(word+'入门'), interpret('主题：'+word)))
            self.assertTrue(s.has_title_match)

    def test_chinese_short_words_and_codes(self):
        for q, name in [('叶', '叶南'), ('海', '林海'), ('小林', '陈小林')]:
            s, f = self.features(q, authors=[name], title='读'+q+'集')
            self.assertTrue(f.author_contains and f.title_contains)
        for q, code in [('9787123456789', '978-7-1234-5678-9'), ('CAT1234', 'CAT-1234')]:
            s, f = self.features(q, isbn=code)
            self.assertTrue(f.isbn_exact)
            self.assertTrue(s.exact_ids)
