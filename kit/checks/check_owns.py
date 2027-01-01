"""Does the code keep each block to its own data?    python -m kit.checks.check_owns <design.json> <repo root>

A PLAIN TEXT SCAN. It reads files and looks for words; it runs nothing and understands no SQL. It can miss (a table
name put together while running) and it can be wrong (words that only look like SQL). It reports:

- a table created in a schema file (or in code) that no block owns;
- a file whose header disagrees with design.json;
- a file of one block that names another block's table in SQL;
- a render.yaml (in the repo root, or beside design.json) that gives no program an OWNER_KEY, or writes its value down;
- a file of code that writes the owner's key down, also as what to use when there is none.

A file belongs to the block its header names, else to the nearest folder above it named like a block. A Service or a
Worker may name the tables of a Relational Database block in its "talks_to": that is how it calls that block.

Prints "nothing found" and exits 0, or a list and exits 1.
"""
import json
import os
import re
import sys

from kit.checks.folders import not_of_the_design
from kit.checks.owns import DATABASE, home, table_name, tables_of

CODE = (".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".sql")
SKIPPED = {"build", "dist", "tests"}          # besides those of kit/checks/folders.py
KIT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HEADER_LINES = 30
FIELDS = ("Block", "Type", "Owns", "May call")
FIELD = re.compile(r'^\s*(?:#|//|--|/?\*+|""")?\s*(Block|Type|Owns|May call):\s*(.*?)\s*(?:"""|\*/)?\s*$')
CREATED = re.compile(r'\bCREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?("?\w+"?(?:\."?\w+"?)?)', re.I)
DECLARED = re.compile(r"""\bkey:\s*["']?OWNER_KEY\b""")
WRITTEN = re.compile(r"""(?<![A-Za-z])(?:value|previewValue):\s*[^\s#]""")             # not "generateValue: true"
LITERAL = re.compile(r"""\bOWNER_KEY["'\]]*\s*(?:=|:|,|\|\||\?\?|\bor\b)\s*(["'`])(?!OWNER_KEY\1)[^"'`$]+\1""")
COMMENT = ("#", "//", "--", "*", "/*")


def files_of(root):
    for where, folders, names in os.walk(root):
        folders[:] = sorted(f for f in folders if f not in SKIPPED and not f.startswith(".")
                            and not not_of_the_design(where, f, root)
                            and os.path.realpath(os.path.join(where, f)) != KIT)
        for name in sorted(names):
            if name.endswith(CODE):
                yield os.path.join(where, name)


def header_of(lines):
    """{field: (value, line number)} from the top of a file. Empty without a "Block:" line."""
    found = {}
    for n, line in enumerate(lines[:HEADER_LINES], 1):
        match = FIELD.match(line)
        if match:
            found.setdefault(match[1], (match[2], n))
    return found if "Block" in found else {}


def block_of(path, header, blocks):
    if header:
        return blocks.get(header["Block"][0])
    folders = {name.replace("-", "_"): block for name, block in blocks.items()}
    for folder in reversed(path.split(os.sep)[:-1]):
        if folder.replace("-", "_") in folders:
            return folders[folder.replace("-", "_")]
    return None


def names_in(text):
    """"a, b" as a set; "nothing" as the empty one."""
    return {part.strip() for part in text.split(",") if part.strip() and part.strip() != "nothing"}


def owns_line(block):
    """What the "Owns:" line of this block should say."""
    owns = block.get("owns") or {}
    if owns.get("folder"):
        return f"folder {owns['folder']}"
    if not tables_of(block):
        return "nothing"
    lives_in = f" in {owns['in']}" if owns.get("in") else ""
    return f"tables {', '.join(tables_of(block))}{lives_in}"


def owns_agrees(said, block):
    if block["type"] in ("Key-Value Store", "Queue"):
        return said == "nothing" or said.startswith("keys ")
    match = re.fullmatch(r"tables?\s+(.*?)(?:\s+in\s+([\w-]+))?", said)
    if tables_of(block):
        return bool(match) and {table_name(t) for t in names_in(match[1])} == set(tables_of(block)) \
            and match[2] in ((block["owns"].get("in"),) if block["owns"].get("in") else (None, block["name"]))
    return said == owns_line(block)


def check_header(header, blocks, where):
    name, line = header["Block"]
    block = blocks.get(name)
    if not block:
        return [f'{where}:{line}: the header names the block "{name}", which design.json does not have']
    found = [f'{where}:{line}: the header has no "{field}:" line' for field in FIELDS if field not in header]
    for field, agrees, wanted in (("Type", lambda said: said == block["type"], block["type"]),
                                  ("Owns", lambda said: owns_agrees(said, block), owns_line(block)),
                                  ("May call", lambda said: names_in(said) == set(block.get("talks_to") or []),
                                   ", ".join(block.get("talks_to") or []) or "nothing")):
        if field in header and not agrees(header[field][0]):
            found.append(f'{where}:{header[field][1]}: "{field}: {header[field][0]}" but design.json says "{wanted}"')
    return found


def patterns(table):
    """The ways SQL, or a call of the Database wrapper, names a table."""
    t = rf'(?:public\.)?"?{re.escape(table)}"?(?![\w.])'
    return [
        re.compile(rf"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|ALTER\s+TABLE(?:\s+IF\s+EXISTS)?|"
                   rf"CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?|DROP\s+TABLE(?:\s+IF\s+EXISTS)?|REFERENCES|COPY)\s+(?:ONLY\s+)?{t}", re.I),
        re.compile(rf"\bINDEX\b.*\bON\s+{t}", re.I),
        re.compile(rf"\b(?:FROM|JOIN)\s+{t}"),                      # capitals, or "import" lines would be caught
        re.compile(rf"(?i:\bselect\b).*\b(?i:from|join)\s+{t}"),
        re.compile(rf"""write\(\s*["'](?:insert|update|delete)["']\s*,\s*["']{re.escape(table)}["']"""),
        re.compile(rf"""\btable\s*=\s*["']{re.escape(table)}["']"""),
    ]


def may_name(block, owner):
    return block["name"] == owner["name"] or (block["type"] in ("Service", "Worker") and owner["type"] == DATABASE
                                              and owner["name"] in (block.get("talks_to") or []))


def check_design(design, blocks):
    found, owner_of = [], {}
    for block in design["blocks"]:
        lives_in = home(block)
        if lives_in and block["type"] != "Vector Database" and blocks.get(lives_in, {}).get("type") != DATABASE:
            found.append(f'design.json: the tables of "{block["name"]}" are "in" "{lives_in}", which is not a Relational Database block')
        for table in tables_of(block):
            if table in owner_of and owner_of[table]["name"] != block["name"]:
                found.append(f'design.json: the table "{table}" is given to "{owner_of[table]["name"]}" and to "{block["name"]}"')
            owner_of.setdefault(table, block)
    return found, owner_of


def check_owner_key(path, where):
    """The settings of a cloud build: is the owner's key there, and is it made by Render and not written down?"""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [re.sub(r"(^|\s)#.*", "", line) for line in f.read().splitlines()]
    declared = [n for n, line in enumerate(lines) if DECLARED.search(line)]
    if not declared:
        return [f"{where}: no program is given OWNER_KEY, so the console would refuse everybody. Give it to the Service of the "
                "console: { key: OWNER_KEY, generateValue: true }"]
    found = []
    for n in declared:
        entry = [lines[n]]
        for line in lines[n + 1:]:                       # written over several lines, up to the next entry
            if not line.strip() or line.lstrip().startswith("- ") or re.match(r"\s*\w+:\s*$", line):
                break
            entry.append(line)
        if not lines[n].lstrip().startswith("-") and n:  # "- value: ..." above "key: ..."
            entry.append(lines[n - 1])
        if any(WRITTEN.search(line) for line in entry):
            found.append(f"{where}:{n + 1}: the owner's key is written down here. Let Render make it: generateValue: true")
    return found


def check(design, root, beside=None):
    """beside: the folder design.json is in."""
    blocks = {b["name"]: b for b in design["blocks"]}
    found, owner_of = check_design(design, blocks)
    wanted = {table: patterns(table) for table in owner_of}
    for path in sorted({os.path.realpath(os.path.join(folder, "render.yaml")) for folder in (root, beside or root)}):
        if os.path.isfile(path):
            found += check_owner_key(path, os.path.relpath(path, os.path.realpath(root)))
    for path in files_of(root):
        where = os.path.relpath(path, root)
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        header = header_of(lines)
        if header:
            found += check_header(header, blocks, where)
        block = block_of(where, header, blocks)
        for n, line in enumerate(lines, 1):
            if line.lstrip().startswith(COMMENT):
                continue
            if LITERAL.search(line):
                found.append(f"{where}:{n}: the owner's key is written down here. It is read from the environment and nowhere else")
            for match in CREATED.finditer(line):
                table = table_name(match[1])
                if table not in owner_of and not table.startswith("observe."):
                    found.append(f'{where}:{n}: the table "{table}" is created, and no block owns it')
            for table, ways in wanted.items():
                if block and not may_name(block, owner_of[table]) and any(way.search(line) for way in ways):
                    found.append(f'{where}:{n}: a file of "{block["name"]}" names the table "{table}" of "{owner_of[table]["name"]}"')
    return found


def main(arguments):
    if len(arguments) != 2:
        print("usage: python -m kit.checks.check_owns <design.json> <repo root>")
        return 1
    try:
        with open(arguments[0], encoding="utf-8") as f:
            design = json.load(f)
        if not os.path.isdir(arguments[1]):
            raise OSError(f"{arguments[1]} is not a folder")
    except (OSError, ValueError) as e:
        print(f"cannot read: {e}")
        return 1
    found = check(design, arguments[1], os.path.dirname(os.path.abspath(arguments[0])))
    print("\n".join(found) if found else "nothing found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
