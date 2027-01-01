# Part: on a laptop

Read this if you will start the design with `python -m kit.laptop`. Reasons: `kit/WHY.md`, "On a laptop".

## On a laptop

The same design, unchanged, on one computer. Python 3.11 or newer; no Docker, no database server. **A design's code never asks whether it is on a laptop.** Only the launcher sets that.

```sh
python -m pip install -r kit/laptop/requirements-laptop.txt      # once. Also the design's own requirements
python -m kit.laptop                                             # in the design's folder. Ctrl-C stops everything
```

| | |
|---|---|
| `--check` | says what would be started, with which engines, and what is missing. Starts nothing |
| `--doctor` | checks the machine and prints a report to paste. The first thing to run on a new one |
| `--stop` | stops the one that runs in this folder, however it was started, waits until all has ended, exits 0. Also when nothing runs |
| `--fresh` | wipes the data of earlier starts, then starts |
| `--render`, `--design`, `--folder` | where the files are, if not `./render.yaml` with `design.json` beside it |
| `--port-base 9000` | the first port to try. Without it 8600, or the ports of last time |
| `--kv fakeredis`, `--vector plain` | try the stand-ins that a different machine would get |

- **The folder `local/` belongs to laptop mode.** Keep your own notes and files elsewhere. The data stays there, and the next start finds it at the same addresses. Logs: `local/logs/<name>.log`.
- **It ends with the terminal that started it**, also with `&` behind it and also under `nohup`. To let it go on, start it in a session of its own: `kit/BUILD.md`, section 12, has the command, for Linux and macOS. On Windows leave the window open.
- **Started in the background**, by you or by a tool: stop it with `--stop` in the same folder. **Do not signal the shell that started it**: the launcher would go on with the old code. After a change of the code: `--stop`, then a start. A second start in the same folder is refused.
- **Ports.** Each program, site and engine takes the next free port from the base on, and passes over one that is taken. They are kept in `local/ports.json`, so the addresses stay. `--fresh` forgets them, and makes new keys: links that were handed out stop working.
- **For a script**: the addresses and process ids are in `local/state.json` (`programs`, each with its `port` and its `processes`), the keys in `local/secrets.json` (`OWNER_KEY`, the others as `<program>.<name>`). What the launcher prints holds the owner's key: keep that file out of git.
- **The addresses begin with `http://127.0.0.1`** and open on this computer only, not on a phone. Use them as printed: with `localhost` a page is another site to the Service, and is refused.
- **Several pages in one browser block each other.** A browser opens at most six lines to one address, and here every page talks to the same one. A page that holds a line open (`kit/manual/push.md`) keeps one of the six for as long as it is open, or two if it holds two. Once six are taken, the next page stays empty or a button seems to do nothing, and no error shows. Closing a page mends it at once. **The way round: each person in a browser of their own, or in a private window.** That also keeps apart two people whom the page remembers in the browser. We have seen this on a laptop only: Render's newer protocol has no such limit.
- A program that dies is reported at once with its last lines, and **is not started again**.
- It makes the owner's key, keeps it in `local/secrets.json` and says it once at the start. A program that you start by hand needs `OWNER_KEY` like one in the cloud.
- It prints the addresses. Give the Service's to `simulate.py` and `check_actions.py`. **Run all** in the console works as in the cloud.

### Breaking it on purpose

With a process id from `local/state.json`, never by name. On Linux and macOS:
- `kill -9 <pid>` ends a program at once. It stays gone until `--stop` and a start, which bring everything back with its data.
- `kill -STOP <pid>` makes a program go silent: it takes calls and answers none. `kill -CONT <pid>` lets it go on, and it then answers what has piled up. Good for an External Service that is down for a while. Not for a Worker: it would keep its locks in the database, which a dead one does not.

### What it reads: render.yaml

The programs are described once, there. A design usually needs nothing else.

| In render.yaml | On the laptop |
|---|---|
| `databases` | databases in one real Postgres 16 |
| `type: keyvalue` | one Redis-compatible engine; each is a database number of its own in it |
| `web`, `pserv` started by `gunicorn` | the same `module:app` under **waitress**, on its own port, with `workers x threads` threads (4 at least), up to 1,000 connections |
| `web`, `pserv`, `worker` started by `python ...` | the same command, with this Python |
| `numInstances` | that many processes of a worker. A web service is one. **Not `copies` of `design.json`** |
| a `disk:` | a folder under `local/files/<service>`; values that begin with its `mountPath` point there |
| `type: cron` | a timer: the same command, the same `schedule` in UTC, one run at a time |
| `runtime: static` | built by its `buildCommand` in a copy under `local/sites`, served on its own port |
| `preDeployCommand` | run once before the services start |
| `fromDatabase`, `fromService`, `envVarKey`, `generateValue`, `fromGroup` | the same names, with this laptop's addresses; secrets are made once |
| `OWNER_KEY` | made here, one for the whole system, whatever `render.yaml` or your shell says |
| `sync: false` | from your shell, or from `local/env.json` (`{"NAME": "value"}`); else empty, and said so |
| `PORT`, `RENDER_EXTERNAL_URL`, `RENDER_EXTERNAL_HOSTNAME` | set as Render sets them |
| `buildCommand` of a program | **not run**. `pip install -r` is checked, and the launcher stops if something is missing; any other step is named, for you to run once |

- `startCommand` may set variables in front (`PYTHONPATH=$PWD gunicorn ...`), use `$PORT` and `$PWD`, begin with `cd x &&` and use `--chdir`. Anything more that needs a shell stops the start, with the reason.
- For that, `design.json` may have `"laptop": { "services": { "name-in-render-yaml": { "command": ["python", "-m", "worker"], "copies": 2 } } }`.
- Order: the engines, the kit's tables, the web services (each waited for at its `healthCheckPath`), the workers, the timers, the static sites.

### What stands in for what

| Block | On a laptop |
|---|---|
| Relational Database | the real engine, PostgreSQL 16 |
| Vector Database | the real `vector` extension; where the machine's processor cannot run it, a **stand-in** in SQL, found out at the start |
| Key-Value Store, Queue | the real engine, Valkey; on Windows a **stand-in**, `fakeredis`, saved every second |
| File Store | the real file program; a folder **stands in** for the disk |
| Service | the design's program; **waitress stands in** for gunicorn and Render's proxy |
| Worker, External Service | the design's program; the design's own stand-in |
| Time | **stand-in**: a timer in the launcher |

The console says so in a banner and in each block's drawer.

### What a laptop cannot show

- Several machines, a private network, Render's proxy with its time limits and HTTPS, the memory and processor limits of a plan, real outside companies.
- Deploys, with old and new copies side by side.
- How late a real cron job may start. Timers run only while laptop mode runs; one that was due while the laptop slept runs once on waking.
- gunicorn: here there is one process for each service, no config file and no `--preload`. **A loop that was started by hand works on a laptop and not on Render** (core manual, **Housekeeping**). waitress reads a whole request before the program sees it.
- `headers` and `routes` of a static site.
- The `vector` extension on some chips, and a real Redis-compatible engine on Windows.
