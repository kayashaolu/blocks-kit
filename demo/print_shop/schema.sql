-- Block: print-shop
-- Type: External Service
-- Owns: tables print_orders in shelf-db
-- May call: shelf-db

CREATE TABLE IF NOT EXISTS print_orders (
    run_id     text        NOT NULL,
    photo_id   text        NOT NULL,
    ordered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- One print for one photo: asking twice cannot print twice.
    PRIMARY KEY (run_id, photo_id)
);
