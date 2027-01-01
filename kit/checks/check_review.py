"""Is CODE-REVIEW.md filled in?    python -m kit.checks.check_review <CODE-REVIEW.md> <design.json>

IT CHECKS ONLY THE FORM: seven headings, every block of the design named under each, and for each answer at least one
path:line that exists in the repository (not in local/, .venv/ and such: kit/checks/folders.py). It cannot tell whether an
answer is true, or whether that line shows it.

A heading is "## " (a number may stand before the question) and the question word for word. An answer begins at a
"###" heading, a list item or a table row that begins with the block's name. path is from the folder of the repository
(the nearest one above the file with a ".git", else the folder of the file).
"""
import json
import os
import re
import sys

from kit.checks.folders import outside_the_design

QUESTIONS = (
    "Can you tell what each action in a block does from its name, and is each one small enough to test by itself?",
    "Does each block check everything that arrives from outside it before it acts?",
    "Does each block touch only its own data?",
    "If a business rule changes, is there exactly one block, and one place in it, to change?",
    "Is each promise kept by the storage block that holds the data, or only by careful code in a task block?",
    "When a block calls another block or an External Service and it is slow, fails, or answers twice, what happens?",
    "When work moves from one storage block to another, can a program stopping halfway lose it or count it twice?",
)
PROOF = re.compile(r"(?<![\w./:-])([\w.-]*(?:/[\w.-]+)*(?:\.\w+|/[\w-]+)):(\d+)\b")


def repository_of(folder):
    here = folder
    while not os.path.exists(os.path.join(here, ".git")):
        if os.path.dirname(here) == here:
            return folder
        here = os.path.dirname(here)
    return here


def exists(root, path, line):
    """Is there such a line in such a file of the repository?"""
    full = os.path.realpath(os.path.join(root, path))
    if not full.startswith(os.path.realpath(root) + os.sep) or not os.path.isfile(full) or outside_the_design(root, path):
        return False
    with open(full, encoding="utf-8", errors="replace") as f:
        return 0 < line <= sum(1 for _ in f)


def sections(text):
    """{question number: its lines}."""
    found, at = {}, None
    for line in text.splitlines():
        if re.match(r"##?\s", line):
            title = re.sub(r"^##?\s+(?:\d+[.)]?\s*)?", "", line).strip()
            at = QUESTIONS.index(title) if title in QUESTIONS else None
            if at is not None:
                found.setdefault(at, [])
        elif at is not None:
            found[at].append(line)
    return found


def answers(lines, names):
    """{block: the text of its answer}. A block answered twice has both."""
    starts = re.compile(r"^\s*(?:#{3,6}\s+|[-*]\s+|\|\s*)[*`_]*(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
                        + r")(?![\w-])")
    found, at = {}, None
    for line in lines:
        match = starts.match(line)
        if match:
            at = match[1]
        elif line.startswith("#"):
            at = None
        if at:
            found[at] = found.get(at, "") + line + "\n"
    return found


def check(text, design, root):
    names = [b["name"] for b in design["blocks"]]
    found, problems = sections(text), []
    for i, question in enumerate(QUESTIONS):
        if i not in found:
            problems.append(f'no heading for question {i + 1}: "{question}"')
            continue
        said = answers(found[i], names)
        for name in names:
            if name not in said:
                problems.append(f'question {i + 1}: nothing is answered for the block "{name}"')
            elif not any(exists(root, path, int(line)) for path, line in PROOF.findall(said[name])):
                problems.append(f'question {i + 1}, "{name}": no path:line that exists in the repository')
    return problems


def main(arguments):
    if len(arguments) != 2:
        print("usage: python -m kit.checks.check_review <CODE-REVIEW.md> <design.json>")
        return 1
    try:
        with open(arguments[0], encoding="utf-8") as f:
            text = f.read()
        with open(arguments[1], encoding="utf-8") as f:
            design = json.load(f)
    except (OSError, ValueError) as e:
        print(f"cannot read: {e}")
        return 1
    problems = check(text, design, repository_of(os.path.dirname(os.path.abspath(arguments[0]))))
    print("\n".join(problems) if problems else "nothing found")
    print("(form only: whether the answers are true is not checked)", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
