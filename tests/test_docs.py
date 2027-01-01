"""The pages people and builders read: that they agree with each other, and that what they give to be typed works."""
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
VERSION = "0.15.3"
EXAMPLES = ("messaging", "online-store", "photo-gallery")


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as f:
        return f.read()


def section(text, heading):
    return text.split(f"\n## {heading}", 1)[1].split("\n## ", 1)[0]


class TheSameEverywhere(unittest.TestCase):
    def test_the_version(self):
        self.assertIn(f"Version {VERSION}.", read("README.md"))
        for name in EXAMPLES:
            with self.subTest(name):
                self.assertEqual(re.findall(r"(?:version |--branch v)(\d+\.\d+\.\d+)", read("examples", name, "PROMPT.md")), [VERSION] * 2)

    def test_what_a_laptop_does_not_give_is_said_on_all_three_pages(self):
        for page in (section(read("kit", "BUILD.md"), "12. "), read("START-HERE.md"), read("KNOWN-LIMITS.md")):
            for words in ("not met on a laptop", "backed up", "on a phone", "nobody pressing anything"):
                with self.subTest(page[:30], words=words):
                    self.assertIn(words, page)

    def test_the_rows_the_builder_is_sent_to(self):
        """A row that BUILD.md does not name is seldom built."""
        self.assertRegex(read("kit", "BUSINESS-DEFAULTS.md"), r"(?m)^\| `asks-first` \|")
        self.assertIn("`asks-first`", section(read("kit", "BUILD.md"), "8. "))
        title = "A page that shows part of a list"
        self.assertIn(f"\n## {title}\n", read("kit", "ENGINEERING-DEFAULTS.md"))
        self.assertIn(f'"{title}"', section(read("kit", "BUILD.md"), "8. "))

    def test_what_start_here_tells_a_person_to_go_on_from_is_what_the_builder_writes(self):
        self.assertIn("SPIKE-LOG.md", section(read("START-HERE.md"), "If it stops partway"))
        first = section(read("kit", "BUILD.md"), "1. ")
        self.assertIn("Where this build stands", first)
        self.assertIn("Asked to go on", first)


class NamesToTry(unittest.TestCase):
    def test_they_are_names_that_the_easy_checks_refuse(self):
        names = re.search(r"wherever a person can type a name: (.*?)Each is saved", read("kit", "BUILD.md")).group(1)
        names = re.findall(r"`([^`]+)`", names)
        self.assertEqual(len(names), 4)
        for name in names:
            with self.subTest(name):
                self.assertIsNone(re.fullmatch(r"[\w .'-]+", name))
        kinds = {unicodedata.category(letter) for name in names for letter in name}
        self.assertLessEqual({"Mn", "Mc", "Cf"}, kinds)


@unittest.skipIf(os.name == "nt", "the page says to keep the window open on Windows")
class TheStart(unittest.TestCase):
    def test_the_start_command_outlives_the_terminal_it_was_typed_in(self):
        """The command of kit/BUILD.md, as it stands there, with a launcher that only writes its id and waits."""
        command = re.search(r"(?m)^python -c .*kit\.laptop.*$", read("kit", "BUILD.md")).group(0)
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "kit", "laptop"))
            os.makedirs(os.path.join(folder, ".work"))
            with open(os.path.join(folder, "kit", "laptop", "__main__.py"), "w") as f:
                f.write("import os, sys, time\nprint(os.getpid(), *sys.argv[1:], flush=True)\ntime.sleep(60)\n")
            log = os.path.join(folder, ".work", "laptop.log")
            env = {**os.environ, "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]}
            shell = subprocess.Popen(["sh", "-c", command.replace("python ", f"'{sys.executable}' ", 1) + "\nsleep 60"], cwd=folder, env=env,
                                     start_new_session=True)
            said = []
            try:
                end = time.monotonic() + 30
                while not said and time.monotonic() < end:
                    time.sleep(0.1)
                    if os.path.exists(log):
                        with open(log) as f:
                            said = f.read().split()
                self.assertEqual(said[1:], ["--port-base", "9800"])
                pid = int(said[0])
                os.killpg(shell.pid, signal.SIGHUP)          # the terminal is closed
                os.killpg(shell.pid, signal.SIGKILL)
                shell.wait(10)
                time.sleep(0.5)
                self.assertEqual(os.getsid(pid), pid)        # it is there, and leads a session of its own
            finally:
                if shell.poll() is None:
                    os.killpg(shell.pid, signal.SIGKILL)
                    shell.wait(10)
                if said:
                    os.kill(int(said[0]), signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
