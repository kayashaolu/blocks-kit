"""What powers each block: the thing on the platform it runs on, and what can be seen of it right now.

The names, kinds and plans come from "runs_on" in design.json, the owned things from "owns", and the rest is asked of
the store itself, read-only. NOTHING HERE MAY SHOW a password, a connection string, a host name or an address:
only names, kinds, plans, counts and versions.

An answer: {"facts": [[label, value]], "tables": [[name, rows]], "notes": [sentence], "missing": [sentence]}.
"missing" is what was declared and is not there; the console shows it in red.
"""
import logging
import re
import threading
import time
from contextlib import contextmanager

import psycopg
from psycopg import sql

from kit.laptop import mode, on_laptop
from kit.blocks.database import Database
from kit.checks.owns import DATABASE, home, tables_of
from kit.record.recorder import clean_text
from kit.console.support import NEEDS_STORE, bytes_of, not_given, plural

log = logging.getLogger("observe")
FRESH_FOR = 5             # seconds an answer is used again, however many people ask
KEYED = ("Key-Value Store", "Queue")
# What a name or a plan never looks like, and an address does.
ADDRESS = re.compile(r"://|@|\b\d{1,3}(?:\.\d{1,3}){3}\b|:\d{2,5}\b|\b[\w-]+\.(?:[\w-]+\.)*(?:com|net|org|io|dev|app|cloud|internal|local)\b", re.I)
VECTOR_TABLE = "kit_vectors"


def public(value):
    """A word from design.json as it may be shown: an address written there by mistake is not."""
    text = clean_text(value, 120)
    return "[address removed]" if ADDRESS.search(text) else text


def answer():
    return {"facts": [], "tables": [], "notes": [], "missing": []}


@contextmanager
def looking(database):
    """A connection in a transaction that can only read, and not for long."""
    with database.connection() as conn, conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '3s'")
        yield conn


def rows_in(database, table):
    """How many rows the table has now, as words or a number. None if there is no such table."""
    name = sql.Identifier(*table.split("."))
    with looking(database) as conn:
        if conn.execute("SELECT to_regclass(%s) AS t", (name.as_string(conn),)).fetchone()["t"] is None:
            return None
    try:
        with looking(database) as conn:
            return conn.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(name)).fetchone()["n"]
    except psycopg.errors.QueryCanceled:
        return "too many to count quickly"


def postgres_facts(database, out):
    with looking(database) as conn:
        row = conn.execute("SELECT current_database() AS name, current_setting('server_version') AS version").fetchone()
    out["facts"] += [["Database", row["name"]], ["Postgres version", row["version"].split()[0]]]
    return row["name"]


class Powers:
    def __init__(self, design, database, stores, copies_seen):
        """database: the kit Database given to mount. stores: {block: the kit's object for it}; a database block with a
        Postgres of its own has its Database here too. copies_seen(block): how many copies of a Worker the record knows."""
        self.design, self.database, self.stores, self.copies_seen = design, database, stores, copies_seen
        self.blocks = {b["name"]: b for b in design["blocks"]}
        self._kept, self._locks = {}, {name: threading.Lock() for name in self.blocks}

    def of(self, name):
        """A few seconds old at most, so that a console cannot load a store with it."""
        with self._locks[name]:
            at, found = self._kept.get(name, (0, None))
            if time.monotonic() - at >= FRESH_FOR:
                found = self._look(self.blocks[name])
                self._kept[name] = (time.monotonic(), found)
            return found

    def _look(self, block):
        out = {"block": block["name"], "type": block["type"], **answer()}
        here = mode.laptop()
        if here is None:
            self._platform(block, out)
        else:
            # Two parts: what is read from this laptop, and what design.json says it is in the cloud.
            out.update(says=[], cloud=on_laptop.cloud(block, public))
        if block["type"] in NEEDS_STORE and block["name"] not in self.stores:
            out["missing"].append(not_given(block["name"]))
            return out
        kind = {DATABASE: self._database, "Vector Database": self._vectors, "Key-Value Store": self._keys,
                "Queue": self._queue, "File Store": self._files, "Worker": self._worker, "Time": self._time}.get(block["type"])
        if here is not None and block["type"] in ("Worker", "Time"):
            kind = None              # on_laptop.describe says what runs here
        for one in (kind, self._own_rows if block["type"] not in (DATABASE, "Vector Database") else None, self._shared):
            if one:
                try:
                    one(block, out)
                except Exception as e:          # the store did not answer. Its words may hold an address: not shown
                    log.info("powers of %s: %s", block["name"], type(e).__name__)
                    out["missing"].append("It could not be asked just now.")
        if here is not None:
            try:
                on_laptop.describe(here, block, out, self.stores.get(block["name"]))
            except Exception as e:
                log.info("powers of %s: %s", block["name"], type(e).__name__)
                out["missing"].append("It could not be asked just now.")
        return out

    # ---------- what design.json says ----------

    def _runs_on(self, name):
        return self.blocks.get(name, {}).get("runs_on") or {}

    def _platform(self, block, out):
        said = self._runs_on(block["name"])
        out["facts"] += [[label, public(said[key])] for key, label in (("name", "Name there"), ("kind", "Kind"), ("plan", "Plan"))
                         if said.get(key)]
        if not said:
            out["notes"].append("design.json does not say what it runs on.")

    def _worker(self, block, out):
        said = block.get("copies")
        seen = said or self.copies_seen(block["name"])
        if seen:
            out["facts"].append(["Copies", f"{seen}, as design.json says" if said else f"{seen} seen in the record"])

    def _time(self, block, out):
        schedule = self._runs_on(block["name"]).get("schedule")
        if schedule:
            out["facts"].append(["Schedule there", public(schedule)])

    # ---------- Postgres ----------

    def _database_of(self, name):
        """The Database for the database block of this name: its own if it was given, else the one of mount."""
        given = self.stores.get(name)
        return given if isinstance(given, Database) else self.database

    def _count_tables(self, database, tables, out):
        for table in tables:
            rows = rows_in(database, table)
            if rows is None:
                out["missing"].append(f'The table "{table}" that design.json gives this block is not in the database.')
            else:
                out["tables"].append([table, rows])

    def _database(self, block, out):
        database = self._database_of(home(block) or block["name"])
        postgres_facts(database, out)
        if not tables_of(block):
            out["notes"].append("design.json does not say which tables it owns.")
        self._count_tables(database, tables_of(block), out)

    def _own_rows(self, block, out):
        """A block that is not a database and keeps rows of its own."""
        lives_in = home(block)
        if not lives_in:
            return
        if self.blocks.get(lives_in, {}).get("type") != DATABASE:
            out["missing"].append(f'design.json says its tables are in "{lives_in}", which is not a database block of this design.')
            return
        database = self._database_of(lives_in)
        postgres_facts(database, out)
        out["notes"].append(f"It keeps rows of its own, in the database block {lives_in}. No other block may touch them.")
        self._count_tables(database, tables_of(block), out)

    def _vectors(self, block, out):
        store = self.stores[block["name"]]
        postgres_facts(store._pool, out)
        with looking(store._pool) as conn:
            extension = conn.execute("SELECT extversion AS v FROM pg_extension WHERE extname = 'vector'").fetchone()
            column = conn.execute("SELECT atttypmod AS n FROM pg_attribute WHERE attrelid = to_regclass(%s)"
                                  " AND attname = 'embedding'", (VECTOR_TABLE,)).fetchone()
        if store.stand_in:          # on a laptop where the extension does not work: nothing of it to look for
            out["facts"].append(["Dimensions", store.dimensions])
        else:
            if extension:
                out["facts"].append(["Vector extension", extension["v"]])
            else:
                out["missing"].append("The vector extension is not in this database.")
            if column:
                out["facts"].append(["Dimensions", column["n"]])
        self._count_tables(store._pool, tables_of(block) or [VECTOR_TABLE], out)

    # ---------- Redis and files ----------

    def _keys(self, block, out):
        name = block["name"]
        out["facts"] += [["Keys begin", f"{name}:<run> and {name}:<run>:<more>"], ["Keys held now", self.stores[name].total()]]

    def _queue(self, block, out):
        name = block["name"]
        out["facts"] += [["Keys begin", f"{name}:<run>, a line for each run, and {name}:runs"],
                         ["Messages waiting now", self.stores[name].total()]]

    def _files(self, block, out):
        declared = (block.get("owns") or {}).get("folder")
        found = self.stores[block["name"]].totals()
        if mode.laptop() is not None:        # the folder is the one that stands in for the disk
            out["facts"].append(["Folder", on_laptop.folder(found["folder"])])
        elif declared:
            out["facts"].append(["Folder", public(declared)])
            actual = found["folder"].rstrip("/")
            if not (actual + "/").endswith("/" + declared.strip("/") + "/"):
                out["missing"].append("The file program does not write to the folder that design.json names.")
        else:
            out["notes"].append("design.json does not say which folder it owns.")
        out["facts"] += [["Files now", found["files"]], ["Bytes now", bytes_of(found["bytes"])]]

    # ---------- two blocks, one thing ----------

    def _shared(self, block, out):
        others = [b for b in self.design["blocks"] if b["name"] != block["name"]]
        if block["type"] in KEYED:
            self._shared_keys(block, out, [b for b in others if b["type"] in KEYED])
        elif block["type"] in (DATABASE, "Vector Database") or home(block):
            self._shared_database(block, out, [b for b in others if b["type"] in (DATABASE, "Vector Database") or home(b)])
        if block["type"] not in (DATABASE, "Vector Database", *KEYED):
            self._shared_platform(block, out, others)

    def _shared_platform(self, block, out, others):
        mine = self._runs_on(block["name"])
        same = [b["name"] for b in others if mine.get("name") and b["type"] != DATABASE
                and (self._runs_on(b["name"]).get("name"), self._runs_on(b["name"]).get("kind")) == (mine["name"], mine.get("kind"))]
        if same:
            shares = "Shares" if mode.laptop() is None else "In the cloud it shares"
            out["notes"].append(f"{shares} the {public(mine.get('kind', 'thing'))} {public(mine['name'])} with {' and '.join(same)}.")

    def _redis(self, name):
        """Which Redis the block's client talks to. Compared, never shown."""
        store = self.stores.get(name)
        if not store:
            return None
        kwargs = store.client.connection_pool.connection_kwargs
        return tuple(kwargs.get(k) for k in ("host", "port", "path", "db"))

    def _shared_keys(self, block, out, others):
        name, here = self._runs_on(block["name"]).get("name"), self._redis(block["name"])
        same = [b["name"] for b in others
                if (name and self._runs_on(b["name"]).get("name") == name) or (here and self._redis(b["name"]) == here)]
        if same:
            which = f" ({public(name)})" if name else ""
            out["notes"].append(f"Shares one instance{which} with {' and '.join(same)}. "
                                "Their keys cannot collide, because each begins with its block's name.")

    def _postgres(self, block):
        """(the platform's name or None, the Database object, whether that object was given for this block itself)."""
        if block["type"] == "Vector Database":
            store = self.stores.get(block["name"])
            return self._runs_on(block["name"]).get("name"), store and store._pool, bool(store)
        lives_in = home(block) or block["name"]
        return self._runs_on(lives_in).get("name"), self._database_of(lives_in), isinstance(self.stores.get(lives_in), Database)

    def _shared_database(self, block, out, others):
        name, database, given = self._postgres(block)
        if not database:
            return
        same = []
        for other in others:
            theirs, their_database, their_given = self._postgres(other)
            if name and theirs == name:
                same.append(other["name"])
            # Without both names, or with both connections given, the connections themselves say.
            elif their_database and (not (name and theirs) or (given and their_given)):
                if _where(database) == _where(their_database):
                    same.append(other["name"])
        if same:
            with looking(database) as conn:
                called = conn.execute("SELECT current_database() AS name").fetchone()["name"]
            mine = tables_of(block)
            own = f" Its tables are its own: {', '.join(mine)}." if mine else ""
            out["notes"].append(f"Shares the database {called} with {' and '.join(same)}.{own}")


def _where(database):
    """Which database a Database object connects to. Compared, never shown."""
    with database.connection() as conn:
        return conn.info.host, conn.info.port, conn.info.dbname
