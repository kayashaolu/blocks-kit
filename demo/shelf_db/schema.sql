-- Block: shelf-db
-- Type: Relational Database
-- Owns: tables photos, shelf_changes, shelf_numbers
-- May call: nothing

CREATE TABLE IF NOT EXISTS photos (
    run_id   text        NOT NULL,
    photo_id text        NOT NULL,
    words    text        NOT NULL,
    indexed  boolean     NOT NULL DEFAULT false,
    made_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- One photo of one name in a run: the database keeps that promise, whichever copy of the Service writes.
    PRIMARY KEY (run_id, photo_id)
);

-- Where the file is, for a photo that a page sent itself (its path is new each time).
ALTER TABLE photos ADD COLUMN IF NOT EXISTS path text;

-- What happened to the shelf, numbered, so that an open page can be told and can ask for what it missed.
CREATE TABLE IF NOT EXISTS shelf_changes (
    run_id   text   NOT NULL,
    number   bigint NOT NULL,
    what     text   NOT NULL CHECK (what IN ('added', 'removed')),
    photo_id text   NOT NULL,
    words    text,
    path     text,
    PRIMARY KEY (run_id, number)
);
-- The last number of each run. The row stays locked until the change is committed, so numbers are committed in order.
CREATE TABLE IF NOT EXISTS shelf_numbers (run_id text PRIMARY KEY, last bigint NOT NULL);
