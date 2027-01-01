"""The pages in examples/: only their form. Whether a page is a good design is for a person to read."""
import os
import re
import unittest

from kit.checks.check_standing import QUESTIONS

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
EXAMPLES = ("messaging", "online-store", "photo-gallery")
SECTIONS = ["1. The ask", "2. The five requirements", "3. The design", "4. What a person sees", "5. How we will know",
            "6. The seven questions", "7. How it is built"]
# Six of the seven. No example has to find things by meaning, so none has a Vector Database: examples/README.md says so.
KINDS = {"Service", "Worker", "Key-Value Store", "File Store", "Queue", "Relational Database"}
BLOCK = re.compile(r"^- \*\*[a-z-]+\*\* \(([^)]+)\)", re.M)          # - **loan-service** (Service): takes loans ...
OUTSIDE = re.compile(r"^- (User|External Service|Time): ", re.M)


def page(name):
    with open(os.path.join(ROOT, "examples", name, "PROMPT.md"), encoding="utf-8") as f:
        return f.read()


class Pages(unittest.TestCase):
    def test_every_folder_is_looked_at(self):
        folders = [e.name for e in os.scandir(os.path.join(ROOT, "examples")) if e.is_dir()]
        self.assertEqual(sorted(folders), list(EXAMPLES))

    def test_the_seven_sections(self):
        for name in EXAMPLES:
            with self.subTest(name):
                self.assertEqual(re.findall(r"^## (.*)$", page(name), re.M), SECTIONS)

    def test_five_requirements(self):
        for name in EXAMPLES:
            with self.subTest(name):
                self.assertEqual(re.findall(r"^(\d)\. The system must ", page(name), re.M), list("12345"))
                self.assertEqual(page(name).count("The system must"), 5)

    def test_the_seven_questions(self):
        for name in EXAMPLES:
            for question in QUESTIONS:
                with self.subTest(name, question=question):
                    self.assertRegex(page(name), rf"(?m)^\d\. {re.escape(question)} \S")

    def test_the_kinds_of_block_together(self):
        self.assertEqual({kind for name in EXAMPLES for kind in BLOCK.findall(page(name))}, KINDS)

    def test_the_outside_entities_together(self):
        self.assertEqual({kind for name in EXAMPLES for kind in OUTSIDE.findall(page(name))}, {"User", "External Service", "Time"})

    def test_the_last_section_is_the_same_in_all(self):
        self.assertEqual(len({page(name).partition("## 7. ")[2] for name in EXAMPLES}), 1)

    def test_where_it_runs_is_one_word_on_the_third_line(self):
        """What a person changes for a build on a laptop. The last section and kit/BUILD.md must know both words."""
        with open(os.path.join(ROOT, "kit", "BUILD.md"), encoding="utf-8") as f:
            build = f.read()
        for name in EXAMPLES:
            with self.subTest(name):
                self.assertIn("  Where it runs: Render  ", page(name).splitlines()[2])
                self.assertEqual(page(name).count("Where it runs: "), 1)
                for where in ("`Render`", "`this laptop`"):
                    self.assertIn(where, page(name).partition("## 7. ")[2])
                    self.assertIn(where, build)


if __name__ == "__main__":
    unittest.main()
