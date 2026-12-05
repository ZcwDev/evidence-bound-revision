-- ILLUSTRATIVE EXAMPLE ONLY (not a formal evaluation case).
-- Build a matching SQLite database via:
--   python3 -c "import sqlite3, pathlib; c=sqlite3.connect('/tmp/sample_measurements.sqlite'); c.executescript(pathlib.Path('example/sample_seed.sql').read_text()); c.close()"

DROP TABLE IF EXISTS measurements;
CREATE TABLE measurements (
    sample_id TEXT NOT NULL,
    cohort TEXT NOT NULL,
    strength_mpa REAL,
    age_days INTEGER NOT NULL,
    note TEXT
);

INSERT INTO measurements (sample_id, cohort, strength_mpa, age_days, note) VALUES
    ('S01', 'A', 32.5, 28, 'ok'),
    ('S02', 'A', 36.5, 28, 'ok'),
    ('S03', 'B', 29.0, 14, 'ok'),
    ('S04', 'B', NULL, 14, 'missing_reading'),
    ('S05', 'C', 41.0, 56, 'singleton_group');
