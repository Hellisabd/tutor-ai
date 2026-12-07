from __future__ import annotations

import unittest

from tutor.blocks import find_blocks


def c_func(body_len: int, prefix: str = "") -> list[str]:
    lines = ["int f(int x)\n", "{\n"]
    lines += [f"    x += {i};\n" for i in range(body_len)]
    lines += ["    return x;\n"][:0]
    lines.append("}\n")
    return lines


class BlocksTest(unittest.TestCase):
    def test_c_function_body(self):
        lines = c_func(7)
        self.assertIn((2, 9), find_blocks("a.c", lines, 5, 15))

    def test_c_nested_if(self):
        lines = ["int f(int x)\n", "{\n", "    int y = 0;\n", "    if (x) {\n"]
        lines += [f"        y += {i};\n" for i in range(5)]
        lines += ["    }\n", "    return y;\n", "}\n"]
        blocks = find_blocks("a.c", lines, 5, 15)
        self.assertIn((4, 9), blocks)
        self.assertIn((2, 11), blocks)
        self.assertEqual(blocks, sorted(set(blocks)))

    def test_too_small_ignored(self):
        self.assertNotIn((2, 5), find_blocks("a.c", c_func(3), 5, 15))
        self.assertEqual(find_blocks("a.c", c_func(3), 5, 15), [])

    def test_too_big_ignored(self):
        self.assertEqual(find_blocks("a.c", c_func(20), 5, 15), [])

    def test_python_def(self):
        lines = ["def f(x):\n"] + [f"    x += {i}\n" for i in range(6)]
        lines += ["\n", "y = 1\n"]
        self.assertEqual(find_blocks("m.py", lines, 5, 15), [(1, 7)])

    def test_yaml_service(self):
        lines = ["services:\n", "  web:\n"]
        lines += ["    image: nginx\n", "    ports:\n", "      - 80:80\n",
                  "    environment:\n", "      A: 1\n", "      B: 2\n"]
        self.assertIn((2, 8), find_blocks("docker-compose.yml", lines, 5, 15))

    def test_dockerfile_paragraph(self):
        lines = ["FROM debian\n", "\n"]
        lines += ["RUN apt-get update\n", "ENV A=1\n", "RUN a\n", "ENV B=2\n",
                  "RUN b\n", "RUN c\n", "\n", "CMD x\n"]
        # whole instructions after FROM; blank lines are skipped when counting
        self.assertEqual(find_blocks("Dockerfile", lines, 5, 15), [(2, 10), (3, 10), (4, 10)])

    def test_braces_in_strings(self):
        lines = ['void g(void)\n', '{\n', '    puts("{");\n', '    a();\n',
                 '    b();\n', "    c('{');\n", '    // {\n', '    d();\n', '}\n']
        self.assertEqual(find_blocks("a.c", lines, 5, 15), [(2, 8)])

    def test_crlf(self):
        lines = [l.rstrip("\n") + "\r\n" for l in c_func(7)]
        self.assertIn((2, 9), find_blocks("a.c", lines, 5, 15))
        py = ["def f(x):\r\n"] + [f"    x += {i}\r\n" for i in range(6)]
        self.assertEqual(find_blocks("m.py", py, 5, 15), [(1, 7)])


if __name__ == "__main__":
    unittest.main()
