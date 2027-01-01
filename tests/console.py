"""The smallest harness for the console: run a few lines of JavaScript with node, with the modules of kit/console/pages."""
import json
import os
import subprocess

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def run(script, given=None):
    """script: an ES module. It reads `given` and calls out(value) once; that value is returned."""
    start = ("const given = JSON.parse(process.env.GIVEN);\n"
             "const out = (value) => process.stdout.write(JSON.stringify(value));\n")
    done = subprocess.run(["node", "--input-type=module", "-"], input=start + script, cwd=ROOT, capture_output=True,
                          encoding="utf-8", timeout=60, env={**os.environ, "GIVEN": json.dumps(given)})
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)
