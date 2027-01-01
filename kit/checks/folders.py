"""Folders that stand among a design's files and are not the design's: the checkers neither read them nor take a line in
them as proof. "local" is the laptop mode's own (kit/laptop): a copy of the design and its kit is in it."""
from __future__ import annotations

import os

NOT_OF_THE_DESIGN = {".git", ".venv", "venv", "node_modules", "__pycache__"}
LAPTOP_MARK = ".kit-laptop"          # the file by which the laptop mode knows a "local" that it made


def not_of_the_design(parent: str, name: str, root: str) -> bool:
    """Is the folder "name" in "parent" one of them? "local" is, right under root, and deeper down if the laptop made it:
    any other folder of that name is a folder of the design."""
    return name in NOT_OF_THE_DESIGN or name == "local" and (
        os.path.realpath(parent) == os.path.realpath(root) or os.path.exists(os.path.join(parent, name, LAPTOP_MARK)))


def outside_the_design(root: str, path: str) -> bool:
    """Does this path, from root, lead through one of them?"""
    parent = root
    for name in os.path.normpath(path).split(os.sep)[:-1]:
        if not_of_the_design(parent, name, root):
            return True
        parent = os.path.join(parent, name)
    return False
