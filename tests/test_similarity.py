import unittest

from tutor import similarity

ORIG = """    total = 0
    for item in items:
        if item.price > 0:
            total += item.price * item.qty
    return total
""".splitlines(True)


class TestSimilarity(unittest.TestCase):
    def test_identical(self):
        self.assertEqual(similarity.score(ORIG, ORIG, "a.py"), 1.0)

    def test_formatting_and_comments_ignored(self):
        rw = ["    total=0  # sum\n", "    for item in items:\n",
              "        if item.price>0: total += item.price*item.qty\n",
              "\n", "    return total\n"]
        self.assertGreaterEqual(similarity.score(ORIG, rw, "a.py"), 0.95)

    def test_consistent_renaming_ignored(self):
        rw = [l.replace("total", "acc").replace("item", "it") for l in ORIG]
        self.assertEqual(similarity.score(ORIG, rw, "a.py"), 1.0)

    def test_quotes_unified(self):
        a = ['echo "hello"\n']
        b = ["echo 'hello'\n"]
        self.assertEqual(similarity.score(a, b, "run.sh"), 1.0)

    def test_c_comments(self):
        a = ["int x = 1;\n", "x++;\n"]
        b = ["int x = 1; /* start */\n", "// next\n", "x++;\n"]
        self.assertEqual(similarity.score(a, b, "a.c"), 1.0)

    def test_different_code_scores_low(self):
        rw = ["    return 0\n"]
        self.assertLess(similarity.score(ORIG, rw, "a.py"), 0.5)
        self.assertEqual(similarity.score(ORIG, [], "a.py"), 0.0)

    def test_keywords_not_renamed(self):
        a = ["if x:\n", "    return y\n"]
        b = ["while x:\n", "    yield y\n"]
        self.assertLess(similarity.score(a, b, "a.py"), 0.8)

    def test_dockerfile(self):
        a = ["RUN apt-get update && \\\n", "    apt-get install -y nginx\n"]
        b = ["RUN apt-get update && apt-get install -y nginx\n"]
        self.assertEqual(similarity.score(a, b, "Dockerfile"), 1.0)


if __name__ == "__main__":
    unittest.main()
