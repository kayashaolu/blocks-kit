"""Are the seven questions asked of every design answered?    python -m kit.checks.check_standing <README.md>

IT CHECKS ONLY THE FORM: each question word for word, with something written under it. It cannot tell whether an
answer is true. A question is a heading ("## 3. If this step runs twice, what happens?", any depth, the number may be
left out), and its answer the lines up to the next heading; or it is a cell of a table row, and its answer the cells
after it.
"""
import re
import sys

QUESTIONS = (
    "What in here would hurt us if a stranger got hold of it?",
    "Should one customer ever be able to see another customer's information?",
    "If this step runs twice, what happens?",
    "If the place this is saved disappeared tonight, what could we never get back?",
    "When the outside service is down, or its answer is wrong, what does the person see?",
    "How would you know it broke?",
    "When someone says it did not work for them, can a person without the code find their one request and put it right?",
)


def answered(text):
    """The questions that have an answer, by number from 0."""
    found, at = set(), None
    for line in text.splitlines():
        heading = re.match(r"#{1,6}\s+(?:\d+[.)]?\s*)?(.*?)\s*$", line)
        if heading:
            at = QUESTIONS.index(heading[1]) if heading[1] in QUESTIONS else None
        elif line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            for i, cell in enumerate(cells):
                if cell in QUESTIONS and any(cells[i + 1:]):
                    found.add(QUESTIONS.index(cell))
        elif at is not None and line.strip():
            found.add(at)
    return found


def check(text):
    have = answered(text)
    return [f'question {n + 1} has no answer: "{q}"' for n, q in enumerate(QUESTIONS) if n not in have]


def main(arguments):
    if len(arguments) != 1:
        print("usage: python -m kit.checks.check_standing <README.md>")
        return 1
    try:
        with open(arguments[0], encoding="utf-8") as f:
            text = f.read()
    except (OSError, ValueError) as e:
        print(f"cannot read: {e}")
        return 1
    problems = check(text)
    print("\n".join(problems) if problems else "nothing found")
    print("(form only: whether the answers are true is not checked)", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
