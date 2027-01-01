"""python -m kit.laptop            start the design of this folder on this laptop (Ctrl-C stops it)
python -m kit.laptop --stop     stop the one that runs in this folder, also when it was started in the background
python -m kit.laptop --check    only say what would be started, and with which engines
python -m kit.laptop --doctor   check this machine
python -m kit.laptop --fresh    wipe the data of earlier starts (./local), then start"""
import argparse
import os
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m kit.laptop", description="Run a design on this laptop.")
    parser.add_argument("--folder", default=".", help="the folder that render.yaml's paths start from (default: here)")
    parser.add_argument("--render", help="default: render.yaml in the folder")
    parser.add_argument("--design", help="default: design.json beside render.yaml")
    parser.add_argument("--stop", action="store_true", help="stop the laptop system of this folder, however it was started")
    parser.add_argument("--check", action="store_true", help="say what would be started, and start nothing")
    parser.add_argument("--doctor", action="store_true", help="check this machine and print a report to paste")
    parser.add_argument("--fresh", action="store_true", help="wipe ./local first")
    parser.add_argument("--port-base", type=int, help="the first port to try (default 8600, or those of last time)")
    parser.add_argument("--kv", choices=["valkey", "fakeredis"], help="which key value engine (default: what this machine gets)")
    parser.add_argument("--vector", choices=["plain"], help="use the stand-in even if the vector extension works")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if args.doctor:
        from kit.laptop import doctor
        text, code = doctor.report()
        print(text)
        return code
    try:
        from kit.laptop.launch import make_local, run, stop_running, wipe
        from kit.laptop.plan import Plan, PlanError
    except ImportError as e:
        print(f"A package of the laptop mode is missing ({e.name}). Install them with:\n"
              "    python -m pip install -r kit/laptop/requirements-laptop.txt", file=sys.stderr)
        return 2
    root = os.path.abspath(args.folder)
    render = os.path.abspath(args.render or os.path.join(root, "render.yaml"))
    design = os.path.abspath(args.design or os.path.join(os.path.dirname(render), "design.json"))
    local = os.path.join(root, "local")
    if args.stop:
        return stop_running(local)
    try:
        plan = Plan(root, render, design)
        if args.check:
            from kit.laptop.check import describe
            print(describe(plan, local, args.kv, args.vector))
            return 0
        if args.fresh:
            wipe(local)
            print("wiped the data of earlier starts")
        return run(plan, local, port_base=args.port_base, kv=args.kv, vector=args.vector)
    except PlanError as e:
        print(f"\n{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
