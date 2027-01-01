"""Which block's data is which: the "owns" entries of design.json.

    "owns": {"tables": ["orders"]}                              a Relational Database, or a Vector Database
    "owns": {"tables": ["card_charges"], "in": "orders-db"}     another block that keeps rows of its own, and where they are
    "owns": {"folder": "/var/data/files"}                       a File Store

A Key-Value Store and a Queue declare nothing: every key begins with "<block>:<run>".
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any
    from kit.checks.shapes import Block, Design

DATABASE = "Relational Database"


def table_name(table: str) -> str:
    """The same table however it is written: orders, "orders", public.orders."""
    name = str(table).replace('"', "").lower()
    return name[len("public."):] if name.startswith("public.") else name


def tables_of(block: Block) -> list[str]:
    return [table_name(t) for t in (block.get("owns") or {}).get("tables") or []]


def declares_any(design: Design) -> bool:
    return any(block.get("owns") for block in design.get("blocks", []))


def home(block: Block) -> str | None:
    """The name of the database block in which this block's tables are, or None if it has none."""
    if not tables_of(block):
        return None
    return block["owns"].get("in") or block["name"]


def place(design: Design, name: str) -> str:
    """What the database block really is on the platform. Two blocks with the same "runs_on" name are one thing."""
    block: Block | dict[str, Any] = next((b for b in design.get("blocks", []) if b["name"] == name), {})
    return (block.get("runs_on") or {}).get("name") or name


def owners(design: Design, database: str) -> dict[str, str]:
    """{table: the block that owns it}, for every table in the same place as the database block of this name."""
    found: dict[str, str]
    here, found = place(design, database), {}
    for block in design.get("blocks", []):
        lives_in = home(block)
        if lives_in is None or place(design, lives_in) != here:
            continue
        for table in tables_of(block):
            if found.setdefault(table, block["name"]) != block["name"]:
                raise ValueError(f'design.json gives the table "{table}" to two blocks, "{found[table]}" and "{block["name"]}"')
    return found
