"""CODE-REVIEW.md and README.md: their form, and that the manual asks the same seven and seven."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from kit.checks import check_standing
from kit.checks.check_review import QUESTIONS, exists
from tests import common

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DESIGN = {"blocks": [{"name": "order", "type": "Service"}, {"name": "order-db", "type": "Relational Database"}]}


def review(answer=lambda question, block: f"Yes. `app.py:2` shows it.", questions=QUESTIONS):
    out = ["# Code review", ""]
    for n, question in enumerate(questions, 1):
        out += [f"## {n}. {question}", ""]
        for block in ("order", "order-db"):
            said = answer(n, block)
            if said:
                out += [f"### {block}", said, ""]
    return "\n".join(out)


class TheForm(unittest.TestCase):
    def check(self, text, design=DESIGN, app="a\nb\n", env=None):
        with tempfile.TemporaryDirectory() as root:
            for name, body in (("CODE-REVIEW.md", text), ("design.json", json.dumps(design, ensure_ascii=False)), ("app.py", app)):
                with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                    f.write(body)
            done = subprocess.run([sys.executable, "-m", "kit.checks.check_review", os.path.join(root, "CODE-REVIEW.md"),
                                   os.path.join(root, "design.json")], cwd=ROOT, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=60)
        return done.returncode, done.stdout.splitlines()

    def test_filled_in(self):
        self.assertEqual(self.check(review()), (0, ["nothing found"]))

    def test_words_beyond_ascii_are_read_as_utf_8_whatever_the_computer_prefers(self):
        quote = "the customer\u2019s \u201corder\u201d"
        self.assertEqual(self.check(review(lambda *_: f"Yes, {quote}: app.py:2"), {**DESIGN, "name": quote}, f"# {quote}\n# {quote}\n",
                                    common.NOT_UTF_8), (0, ["nothing found"]))

    def test_list_items_and_no_as_an_answer(self):
        text = "\n".join(f"## {q}\n- **order**: no, see app.py:1\n- `order-db`: yes (app.py:2)\n" for q in QUESTIONS)
        self.assertEqual(self.check(text), (0, ["nothing found"]))

    def test_a_missing_heading(self):
        code, lines = self.check(review(questions=QUESTIONS[:6]))
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertIn("no heading for question 7", lines[0])

    def test_a_block_not_answered_and_proof_that_is_not_there(self):
        def answer(question, block):
            if (question, block) == (1, "order-db"):
                return ""
            return {2: "Yes, app.py:3", 3: "Yes, gone.py:1", 4: "Yes.", 5: "Yes, ../etc/passwd:1"}.get(question, "Yes, app.py:1")
        code, lines = self.check(review(answer))
        self.assertEqual(code, 1)
        self.assertEqual(lines[0], 'question 1: nothing is answered for the block "order-db"')
        self.assertEqual(len(lines), 1 + 4 * 2, lines)


    def test_a_line_in_a_folder_that_is_not_the_designs_is_no_proof(self):
        with tempfile.TemporaryDirectory() as root:
            for folder in ("local", ".venv", "node_modules", "order"):
                os.makedirs(os.path.join(root, folder, "x"))
                with open(os.path.join(root, folder, "x", "app.py"), "w") as f:
                    f.write("a\n")
            self.assertEqual([f for f in ("local", ".venv", "node_modules", "order") if exists(root, f + "/x/app.py", 1)], ["order"])


class TheWords(unittest.TestCase):
    def test_the_manual_asks_the_same_seven(self):
        with open(os.path.join(ROOT, "kit", "README.md")) as f:
            manual = f.read()
        for question in QUESTIONS:
            self.assertIn(question, manual)
        record = os.path.join(ROOT, "dev-notes", "CODE-QUESTIONS.md")       # where the words were ratified; not part of the kit
        if os.path.exists(record):
            with open(record) as f:
                for line in f:
                    cells = [c.strip() for c in line.split("|")]
                    if len(cells) > 5 and cells[1].isdigit():
                        self.assertIn(cells[2], manual)
                        self.assertIn(cells[4], manual)


class TheStandingSeven(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "README.md")
            with open(path, "w") as f:
                f.write(text)
            done = subprocess.run([sys.executable, "-m", "kit.checks.check_standing", path], cwd=ROOT, capture_output=True,
                                  text=True, timeout=60)
        return done.returncode, done.stdout.splitlines()

    def test_headings_or_a_table(self):
        questions = check_standing.QUESTIONS
        headings = "\n".join(f"### {n}. {q}\nBecause.\n" for n, q in enumerate(questions, 1))
        table = "| # | Question | Answer |\n|---|---|---|\n" + "\n".join(f"| {n} | {q} | Because. |" for n, q in enumerate(questions, 1))
        for text in (headings, table):
            self.assertEqual(self.check(text), (0, ["nothing found"]))

    def test_one_left_empty_and_one_left_out(self):
        first, *rest, last = check_standing.QUESTIONS
        text = f"## {first}\n\n## {rest[0]}\nBecause.\n" + "".join(f"## {q}\nYes.\n" for q in rest[1:])
        code, lines = self.check(text)
        self.assertEqual(code, 1)
        self.assertEqual([line.split()[1] for line in lines], ["1", "7"])

    def test_the_manual_asks_the_same_seven(self):
        with open(os.path.join(ROOT, "kit", "README.md")) as f:
            manual = f.read()
        record = os.path.join(ROOT, "dev-notes", "STANDING-QUESTIONS.md")      # where the words were ratified; not part of the kit
        rows = []
        if os.path.exists(record):
            with open(record) as f:
                rows = [c for c in ([x.strip() for x in line.split("|")] for line in f) if len(c) > 4 and c[1].isdigit()]
            self.assertEqual([r[2] for r in rows], list(check_standing.QUESTIONS))
        for question in check_standing.QUESTIONS:
            self.assertIn(question, manual)
        for row in rows:
            self.assertIn(row[4], manual)


class TheDemonstration(unittest.TestCase):
    """The demonstration answers both sevens and keeps each block to its own data."""

    def nothing_found(self, *command):
        done = subprocess.run([sys.executable, "-m", *command], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "nothing found"), command)

    def test_the_standing_and_owns_checks(self):
        self.nothing_found("kit.checks.check_standing", "demo/README.md")
        self.nothing_found("kit.checks.check_owns", "demo/design.json", "demo")

    @unittest.skipUnless(os.path.exists(os.path.join(ROOT, ".git")),
                         "no .git folder: check_review finds the repository, which its path:line proofs start at, by it")
    def test_the_review_check(self):
        self.nothing_found("kit.checks.check_review", "demo/CODE-REVIEW.md", "demo/design.json")
