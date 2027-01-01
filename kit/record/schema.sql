-- The kit's own tables, in their own schema. Every statement is safe to run again.
CREATE SCHEMA IF NOT EXISTS observe;

-- One row per thing a block did.
CREATE TABLE IF NOT EXISTS observe.events (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at         timestamptz NOT NULL,
    run_id     text        NOT NULL,
    trace_id   text,
    actor      text        NOT NULL,
    block      text        NOT NULL,
    block_type text        NOT NULL,
    action     text        NOT NULL,
    subject    text        NOT NULL DEFAULT '',
    detail     jsonb       NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_by_block ON observe.events (run_id, block, at DESC, id DESC);
CREATE INDEX IF NOT EXISTS events_by_actor ON observe.events (run_id, actor, at DESC, id DESC);
CREATE INDEX IF NOT EXISTS events_by_trace ON observe.events (trace_id, at, id) WHERE trace_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_by_time  ON observe.events (at);

-- What one program knows and the others need: keep_hours, the hours live work is kept (see record.py).
CREATE TABLE IF NOT EXISTS observe.settings (
    name  text PRIMARY KEY,
    value double precision NOT NULL
);
-- words: home_zone, which is a name, and work, the kinds of work. Looked for first: ALTER TABLE locks the whole table even when the column is there,
-- and this file runs each time a program starts, beside programs that are using the table.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'observe.settings'::regclass AND attname = 'words') THEN
    ALTER TABLE observe.settings ADD COLUMN words text;
  END IF;
END $$;

-- One start of one or more simulations, and the run id handed out for each.
CREATE TABLE IF NOT EXISTS observe.starts (
    start_id     text PRIMARY KEY,
    key_hash     text        NOT NULL,
    started_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS observe.runs (
    run_id      text PRIMARY KEY,
    start_id    text        NOT NULL REFERENCES observe.starts ON DELETE CASCADE,
    simulation  text        NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    held        boolean,
    numbers     text
);
CREATE INDEX IF NOT EXISTS runs_by_start ON observe.runs (start_id);

-- One row per use of something that has a limit.
CREATE TABLE IF NOT EXISTS observe.uses (
    id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    what   text        NOT NULL,
    caller text        NOT NULL,
    at     timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS uses_by_what ON observe.uses (what, at);

-- How far the clock of one simulation is ahead of the real one (see clock.py). The live system has no row.
CREATE TABLE IF NOT EXISTS observe.clock (
    run_id text PRIMARY KEY CHECK (run_id <> 'live'),
    ahead  double precision NOT NULL,
    set_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- One row for each time a schedule fired, so that the same moment cannot fire twice.
CREATE TABLE IF NOT EXISTS observe.fired (
    run_id   text        NOT NULL,
    block    text        NOT NULL,
    name     text        NOT NULL,
    due      timestamptz NOT NULL,
    by_clock timestamptz NOT NULL,
    at       timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (run_id, block, name, due)
);

-- What a kind's finisher has done about work that stopped (finish.py). most: how many tries the design gives. state is worked
-- out by the database each time the row is written, so it cannot disagree with the rest, whoever wrote the row.
CREATE TABLE IF NOT EXISTS observe.finishing (
    run_id text NOT NULL, kind text NOT NULL, work_id text NOT NULL, tries int NOT NULL, until timestamptz NOT NULL,
    done_at timestamptz, at timestamptz NOT NULL DEFAULT now(), said timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, kind, work_id));
DO $$ BEGIN          -- also for a table of v0.13, or of the first v0.14
  IF NOT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = 'observe.finishing'::regclass AND attname = 'state') THEN
    ALTER TABLE observe.finishing ADD COLUMN IF NOT EXISTS presses int NOT NULL DEFAULT 0, ADD COLUMN IF NOT EXISTS pressed_at timestamptz,
      ADD COLUMN IF NOT EXISTS pressed_by text, ADD COLUMN IF NOT EXISTS most int, ADD COLUMN state text GENERATED ALWAYS AS (
      CASE WHEN done_at IS NOT NULL THEN 'mended' WHEN most IS NULL THEN 'not known' WHEN tries >= most THEN 'spent'
           WHEN tries = 0 THEN 'given back' ELSE 'tries left' END) STORED;
  END IF;
END $$;

-- How each piece of work stands. Written only by kit/record/standing.py, and shown by the support desk as it is. due_by: when the next
-- step is late, or when somebody gave up. Stuck is due_by < now(). NULL once the work has ended.
CREATE TABLE IF NOT EXISTS observe.work (
    run_id    text        NOT NULL,
    work_id   text        NOT NULL,
    kind      text        NOT NULL,
    state     text        NOT NULL CHECK (state IN ('moving', 'gave up', 'finished', 'closed')),
    step_no   int         NOT NULL,          -- the furthest step of the path it reached, 1 the first; 0 none
    reached   int[]       NOT NULL DEFAULT '{}',          -- the steps that were saved; 1 also for the begin of work with no path
    step      text,
    next      text,
    at_block  text,
    ended_as  text,                          -- which of "ends" closed it, or who gave up
    allowed   int         NOT NULL,          -- seconds the next step may take
    begun_at  timestamptz NOT NULL,
    moved_at  timestamptz NOT NULL,
    due_by    timestamptz,
    helped_at timestamptz,
    helped_by text,
    PRIMARY KEY (run_id, work_id),
    CHECK ((due_by IS NULL) = (state IN ('finished', 'closed')))
);
