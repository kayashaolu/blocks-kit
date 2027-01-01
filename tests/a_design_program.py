"""For tests/test_home.py: a program that reads its design as it starts, as a design's Service does."""
import os

from flask import Flask

from kit.console.api import load_design

design = load_design(os.environ["A_DESIGN"])
app = Flask(__name__)
