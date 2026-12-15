"""The worker runs in a PUBLIC repository: its log must never show links, names, emails or keys (owner 2026-12-14)."""
import ast
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import photo_worker  # noqa: E402

SRC = open(os.path.join(os.path.dirname(HERE), "photo_worker.py")).read()


class PublicLog(unittest.TestCase):
    def test_only_numbers_from_blender(self):
        out = 'Fra:1 Mem Kitchen of Jane Smith\nhttps://x.supabase.co/storage/v1/object/sign/a?token=abc\nDONE {"width": 1920, "height": 1010, "samples": 32, "renderSeconds": 190.2, "totalSeconds": 230, "groups": 300, "tris": 81234}\n'
        line = photo_worker.public_line(out)
        self.assertEqual(line, "render width=1920 height=1010 samples=32 renderSeconds=190.2 totalSeconds=230 groups=300 tris=81234")
        self.assertEqual(photo_worker.public_line('DONE {"width": "Jane", "height": 2}'), "render height=2")
        self.assertEqual(photo_worker.public_line("Traceback ... https://secret"), "render finished without stats")

    def test_every_print_is_fixed_text_or_numbers(self):
        allowed_calls = {"public_line"}
        allowed_names = {"STAGE"}
        for node in ast.walk(ast.parse(SRC)):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "print":
                for a in node.args:
                    ok = isinstance(a, ast.Constant) or (isinstance(a, ast.Subscript) and getattr(a.value, "id", "") in allowed_names) \
                        or (isinstance(a, ast.BinOp)) or (isinstance(a, ast.Call) and getattr(a.func, "id", "") in allowed_calls) \
                        or (isinstance(a, ast.Subscript) and isinstance(a.slice, ast.Constant) and a.slice.value == "workerSeconds")
                    self.assertTrue(ok, f"print at line {node.lineno} may show data in the public log")

    def test_no_traceback_reaches_the_log(self):
        self.assertIn('print("worker stopped unexpectedly at", STAGE[0]', SRC)
        self.assertNotIn("print(tail", SRC)
        self.assertNotIn('job.get("reason"', SRC)


if __name__ == "__main__":
    unittest.main()
