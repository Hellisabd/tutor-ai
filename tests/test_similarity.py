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
        import re
        rw = [re.sub(r"\bitem\b", "it", l.replace("total", "acc")) for l in ORIG]
        self.assertEqual(similarity.score(ORIG, rw, "a.py"), 1.0)

    def test_quotes_unified_only_where_equivalent(self):
        self.assertEqual(similarity.score(['x = "hi"\n'], ["x = 'hi'\n"], "a.py"), 1.0)
        a, b = ['echo "$USER"\n'], ["echo '$USER'\n"]
        self.assertLess(similarity.score(a, b, "run.sh"), 0.8)

    def test_attributes_and_calls_not_renamed(self):
        a = ["total += item.price * item.qty\n"]
        b = ["total += item.qty * item.price\n"]
        self.assertLess(similarity.score(a, b, "a.py"), 1.0)
        r = lambda x, f: similarity.renamed(similarity.tokens(x, f))
        self.assertNotEqual(r(a, "a.py"), r(b, "a.py"))
        self.assertNotEqual(r(["p = malloc(n);\n"], "a.c"), r(["p = free(n);\n"], "a.c"))

    def test_shell_and_docker_not_renamed(self):
        a = ["RUN apt-get install -y nginx\n"]
        b = ["RUN yum install -y httpd\n"]
        self.assertLess(similarity.score(a, b, "Dockerfile"), 0.8)

    def test_comment_markers_inside_strings_kept(self):
        a = ['fetch("http://api/x").then(handle);\n']
        b = ['fetch("http://api/x").catch(oops);\n']
        self.assertIn("handle", similarity.tokens(a, "a.js"))
        self.assertLess(similarity.score(a, b, "a.js"), 1.0)
        self.assertIn('"a #b"', similarity.tokens(['print("a #b", x)\n'], "a.py"))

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

    def test_outside_names_and_swaps_not_renamed(self):
        self.assertLess(similarity.score(["return end - start\n"], ["return start - end\n"], "a.py"), 1.0)
        self.assertLess(similarity.score(["return MAX\n"], ["return MIN\n"], "a.py"), 1.0)

    def test_shell_length_is_not_a_comment(self):
        a = ["n=${#arr[@]}; echo ok\n"]
        b = ["n=${#arr[@]}; rm -rf /tmp/x\n"]
        self.assertLess(similarity.score(a, b, "a.sh"), 1.0)

    def test_multiline_strings(self):
        a = ['    """a\n', '    # b c d\n', '    """\n', "    return 1\n"]
        b = ['    """a\n', '    # zz\n', '    """\n', "    return 1\n"]
        self.assertLess(similarity.score(a, b, "a.py"), 1.0)

    def test_dockerfile(self):
        a = ["RUN apt-get update && \\\n", "    apt-get install -y nginx\n"]
        b = ["RUN apt-get update && apt-get install -y nginx\n"]
        self.assertEqual(similarity.score(a, b, "Dockerfile"), 1.0)


if __name__ == "__main__":
    unittest.main()
