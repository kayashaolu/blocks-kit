"""--check: what would be started, and with which engines. Nothing is started and nothing written."""
import os

from kit.laptop.engines import kv_choice
from kit.laptop.launch import programs_of, read_json
from kit.laptop.plan import expand, python_command, web_command
from kit.laptop.timers import Schedule


def describe(plan, local, kv=None, vector=None):
    kind = kv_choice(kv)
    lines = [f"{plan.design.get('name', 'This design')}: on this laptop it would be", "",
             "Engines",
             f"  Postgres: the real one (pixeltable-pgserver), with the databases {', '.join(plan.databases.values()) or 'none'}",
             "  Key value: " + ("Valkey, a real Redis-compatible engine" if kind == "valkey" else "fakeredis, standing in for Redis")
             + (f", for {', '.join(plan.keyvalues)}" if plan.keyvalues else ""),
             ]
    if any(b["type"] == "Vector Database" for b in plan.design["blocks"]):
        said = read_json(os.path.join(local, "state.json"), {}).get("engines", {}).get("vector")
        lines.append("  Vector search: " + (
            "the plain-SQL stand-in, as asked" if vector == "plain" else
            "tested at the start (--doctor tests it now)" if not said else
            "the extension, which worked here last time" if said["works"] else
            "the plain-SQL stand-in: the extension did not work here last time"))
    lines += ["", "Programs"]
    for program in plan.programs:
        if program.kind == "static":
            lines.append(f"  {program.name}: a static site, built by its buildCommand and served locally")
            continue
        words = [expand(w, {"PORT": "<port>", "PWD": "."}) for w in program.command]
        web, python = web_command(words), python_command(words)
        how = f"{web[0]} under waitress ({web[1]} threads), standing in for gunicorn" if web else " ".join(words)
        if program.kind == "cron":
            lines.append(f"  {program.name}: a timer standing in for the cron job, {Schedule(program.schedule).text} (UTC): {how}")
        else:
            lines.append(f"  {program.name}: {'web service' if program.kind == 'web' else f'worker, {program.copies} process(es)'}: {how}")
        if program.disk:
            lines.append(f"    its disk is a folder under local/files/{program.name}")
        if not (web or python):
            lines.append("    (not a python command: run as it is written)")
    declared = programs_of(plan)
    for block in plan.design["blocks"]:
        if block["type"] == "Worker" and block.get("copies"):
            run = sum(p.copies for p in plan.programs if p.name in declared.get(block["name"], []))
            if run and run != block["copies"]:
                lines.append(f"  note: design.json says {block['copies']} copies of {block['name']}; render.yaml starts {run} program(s)."
                             " That is right if the program runs them itself, as threads. As on Render, the number of"
                             " programs is render.yaml's (numInstances).")
    for path, names in plan.missing_packages():
        lines.append(f"Missing: {', '.join(names)}  (pip install -r {path})")
    lines += ["note: " + w for w in plan.warnings]
    return "\n".join(lines)
