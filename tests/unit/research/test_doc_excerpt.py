import unittest
from doc_excerpt import excerpts

class Lines(unittest.TestCase):
    def test_hit(self):
        self.assertEqual(excerpts("Top\r\nfind   ME here\nlast\nother\nfind me", "Find me"),[(1,3,"Top find ME here last"), (4,5,"other find me")])
        self.assertEqual(excerpts("term\nterm\nterm", "term"),[(1,2,"term term")])
    def test_bounds(self):
        self.assertEqual(excerpts("x"*901+" term", "term"), [])
        self.assertEqual(excerpts("문서\n검색 결과", "검색"), [(1,2,"문서 검색 결과")])
        self.assertEqual(excerpts("a\rb\nc", "b"),[(1,2,"a b c")])
        self.assertEqual(excerpts("untouched", "other"),[])
