#!/usr/bin/env python3
"""Tests for the zotero-library-ops v2 skill package (stdlib unittest only).

Run from the package root (or anywhere):
  PYTHONDONTWRITEBYTECODE=1 python3 tests/test_zlib.py -v

The tests exercise the shipped CLIs as a black box: every case builds its own
throwaway Zotero-like SQLite library and calls scripts/zlib.py or
scripts/run_case.py through subprocess.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZLIB = os.path.join(SKILL_DIR, "scripts", "zlib.py")
RUN_CASE = os.path.join(SKILL_DIR, "scripts", "run_case.py")
TEXT_EXT = {".md", ".py", ".json", ".txt", ".csv"}

SCHEMA = """
CREATE TABLE libraries (libraryID INTEGER PRIMARY KEY, type TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT NOT NULL UNIQUE);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT NOT NULL UNIQUE);
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER NOT NULL,
  key TEXT NOT NULL UNIQUE, dateAdded TEXT NOT NULL, dateModified TEXT NOT NULL,
  libraryID INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
CREATE TABLE itemData (itemID INTEGER NOT NULL, fieldID INTEGER NOT NULL,
  valueID INTEGER NOT NULL, PRIMARY KEY (itemID, fieldID));
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT,
  fieldMode INTEGER NOT NULL DEFAULT 0);
CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY,
  creatorType TEXT NOT NULL UNIQUE);
CREATE TABLE itemCreators (itemID INTEGER NOT NULL, creatorID INTEGER NOT NULL,
  creatorTypeID INTEGER NOT NULL, orderIndex INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (itemID, creatorID, creatorTypeID, orderIndex));
CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE itemTags (itemID INTEGER NOT NULL, tagID INTEGER NOT NULL,
  type INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (itemID, tagID));
CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, parentItemID INTEGER,
  note TEXT, title TEXT);
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER,
  linkMode INTEGER, contentType TEXT, path TEXT);
CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT NOT NULL,
  parentCollectionID INTEGER, key TEXT NOT NULL UNIQUE);
CREATE TABLE collectionItems (collectionID INTEGER NOT NULL, itemID INTEGER NOT NULL,
  orderIndex INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (collectionID, itemID));
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY, dateDeleted TEXT NOT NULL);
"""

ITEM_TYPES = [(1, "journalArticle"), (2, "book"), (3, "note"), (4, "attachment"),
              (5, "conferencePaper"), (6, "preprint"), (7, "thesis"), (8, "report")]
FIELDS = [(1, "title"), (2, "DOI"), (3, "date"), (4, "publicationTitle"),
          (5, "volume"), (6, "issue"), (7, "pages"), (8, "abstractNote"),
          (9, "url"), (10, "language"), (11, "libraryCatalog"), (12, "extra"),
          (13, "publisher"), (14, "conferenceName"), (15, "university")]
CREATOR_TYPES = [(1, "author"), (2, "editor"), (3, "contributor")]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def value_id(cur, value):
    cur.execute("SELECT valueID FROM itemDataValues WHERE value = ?", (value,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
    return cur.lastrowid


def add_item(cur, key, title, doi=None, date=None, journal=None, authors=(),
             item_type=1, tags=(), abstract=None):
    type_id = item_type
    cur.execute("INSERT INTO items (itemTypeID, key, dateAdded, dateModified) "
                "VALUES (?,?,datetime('now'),datetime('now'))", (type_id, key))
    item_id = cur.lastrowid
    for name, value in (("title", title), ("DOI", doi), ("date", date),
                        ("publicationTitle", journal), ("abstractNote", abstract)):
        if value:
            cur.execute("SELECT fieldID FROM fields WHERE fieldName = ?", (name,))
            cur.execute("INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?,?,?)",
                        (item_id, cur.fetchone()[0], value_id(cur, value)))
    for order, (first, last) in enumerate(authors):
        cur.execute("INSERT INTO creators (firstName, lastName) VALUES (?,?)", (first, last))
        cur.execute("INSERT INTO itemCreators (itemID, creatorID, creatorTypeID, orderIndex) "
                    "VALUES (?,?,1,?)", (item_id, cur.lastrowid, order))
    for tag in tags:
        cur.execute("SELECT tagID FROM tags WHERE name = ?", (tag,))
        row = cur.fetchone()
        if row:
            tid = row[0]
        else:
            cur.execute("INSERT INTO tags (name) VALUES (?)", (tag,))
            tid = cur.lastrowid
        cur.execute("INSERT OR IGNORE INTO itemTags (itemID, tagID) VALUES (?,?)", (item_id, tid))
    return item_id


def add_note(cur, key, parent_id, text="<p>child note</p>", title="note"):
    cur.execute("INSERT INTO items (itemTypeID, key, dateAdded, dateModified) "
                "VALUES (3,?,datetime('now'),datetime('now'))", (key,))
    note_item = cur.lastrowid
    cur.execute("INSERT INTO itemNotes (itemID, parentItemID, note, title) VALUES (?,?,?,?)",
                (note_item, parent_id, text, title))
    return note_item


def add_attachment(cur, key, parent_id, path="storage:x.pdf"):
    cur.execute("INSERT INTO items (itemTypeID, key, dateAdded, dateModified) "
                "VALUES (4,?,datetime('now'),datetime('now'))", (key,))
    att_item = cur.lastrowid
    cur.execute("INSERT INTO itemAttachments (itemID, parentItemID, linkMode, contentType, path) "
                "VALUES (?,?,0,'application/pdf',?)", (att_item, parent_id, path))
    return att_item


def build_library(path):
    """Fixture library with duplicates, a version pair and neighbour items."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    cur = con.cursor()
    cur.executescript(SCHEMA)
    cur.execute("INSERT INTO libraries (libraryID, type, version) VALUES (1,'user',0)")
    cur.executemany("INSERT INTO itemTypes VALUES (?,?)", ITEM_TYPES)
    cur.executemany("INSERT INTO fields VALUES (?,?)", FIELDS)
    cur.executemany("INSERT INTO creatorTypes VALUES (?,?)", CREATOR_TYPES)
    cur.execute("INSERT INTO collections (collectionName, parentCollectionID, key) "
                "VALUES ('fixture', NULL, 'COLL0001')")
    coll_id = cur.lastrowid

    add_item(cur, "AAAA0001", "Deep Potential Molecular Dynamics: A Scalable Model",
             doi="10.1103/PhysRevLett.120.145301", date="2018",
             journal="Physical Review Letters", authors=[("Linfeng", "Zhang")],
             tags=["DPA", "MD"], abstract="Deep potential model for scalable MD.")
    add_item(cur, "AAAA0002", "Deep Potential Molecular Dynamics: a scalable model (duplicate)",
             doi="10.1103/PhysRevLett.120.145301", date="2018",
             journal="Physical Review Letters", authors=[("L.", "Zhang")],
             tags=["MD"], abstract="Duplicate entry with same DOI.")
    add_item(cur, "AAAA0003", "Graph neural network potentials for materials",
             doi="10.1038/s41524-021-00524-2", date="2021",
             journal="npj Computational Materials", authors=[("Chi", "Chen")],
             tags=["GNN"], abstract="GNN interatomic potentials survey.")
    add_item(cur, "AAAA0004", "Uncertainty quantification in machine-learned potentials",
             doi=None, date="2022", journal="Journal of Chemical Physics",
             authors=[("Zheyong", "Fan")], tags=["UQ"], abstract="UQ review.")
    add_item(cur, "AAAA0005", "Graph neural network potentials for materials",
             doi="10.9999/letter.2024.7", date="2024",
             journal="npj Computational Materials", authors=[("Chi", "Chen")],
             tags=["v2"], abstract="Revised version of the same title.")
    add_item(cur, "AAAA0006", "Versioned method note", doi=None, date="2020",
             journal="Methods", authors=[("A.", "Author")], tags=["v1"])
    add_item(cur, "AAAA0007", "Versioned method note", doi=None, date="2020",
             journal="Methods", authors=[("A.", "Author")], tags=["v2"])
    add_item(cur, "AAAA0008", "Neighbour paper for tag isolation",
             doi="10.1000/neighbour.2019", date="2019",
             journal="Journal of Tests", authors=[("N.", "Neighbour")], tags=["neighbour"])
    con.commit()
    # ids for child rows
    ids = {row[1]: row[0] for row in
           cur.execute("SELECT itemID, key FROM items").fetchall()}
    add_note(cur, "NOTE0001", ids["AAAA0002"], "<p>duplicate child note</p>", "dup note")
    add_attachment(cur, "ATT00001", ids["AAAA0002"], "storage:dup.pdf")
    add_note(cur, "NOTE0002", ids["AAAA0008"], "<p>neighbour note</p>", "neighbour note")
    cur.execute("INSERT INTO collectionItems (collectionID, itemID, orderIndex) VALUES (?,?,0)",
                (coll_id, ids["AAAA0006"]))
    con.commit()
    con.close()
    return path


class SkillTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="zlib-v2-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home, exist_ok=True)
        self.db = os.path.join(self.tmp, "zotero.sqlite")
        self.work = os.path.join(self.tmp, "work")
        os.makedirs(self.work, exist_ok=True)
        build_library(self.db)
        self.env = self.base_env(self.db, self.work)

    def base_env(self, db=None, work=None, extra=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ZLIB_")}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["HOME"] = self.home
        if db:
            env["ZLIB_DB"] = db
        if work:
            env["ZLIB_WORK"] = work
            env["ZLIB_OPLOG"] = os.path.join(work, "oplog.jsonl")
        if extra:
            env.update(extra)
        return env

    def run_cli(self, args, script=ZLIB, env=None, db_arg=True):
        cmd = [sys.executable, script]
        if script == ZLIB and db_arg:
            cmd += ["--db", self.db]
        cmd += args
        proc = subprocess.run(cmd, cwd=self.tmp, env=env or self.env,
                              capture_output=True, text=True, timeout=120)
        stdout = proc.stdout.strip()
        payload = {}
        if stdout:
            try:
                payload = json.loads(stdout.splitlines()[-1])
            except json.JSONDecodeError:
                payload = {"raw": stdout}
        return payload, proc.returncode, stdout, proc.stderr

    def ok(self, args, script=ZLIB, env=None, db_arg=True):
        payload, code, stdout, stderr = self.run_cli(args, script=script, env=env,
                                                     db_arg=db_arg)
        self.assertEqual(code, 0, "expected exit 0\nstdout=%s\nstderr=%s" % (stdout, stderr))
        self.assertTrue(payload.get("ok"), "expected ok=true: %s" % stdout)
        return payload

    def err(self, args, code_name, script=ZLIB, env=None, db_arg=True):
        payload, code, stdout, stderr = self.run_cli(args, script=script, env=env,
                                                     db_arg=db_arg)
        self.assertEqual(code, 1, "expected exit 1\nstdout=%s\nstderr=%s" % (stdout, stderr))
        self.assertFalse(payload.get("ok"), "expected ok=false: %s" % stdout)
        self.assertEqual(payload.get("error", {}).get("code"), code_name, stdout)
        return payload

    # ---- direct DB helpers -------------------------------------------------
    def q(self, sql, params=()):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(sql, params).fetchone()
        finally:
            con.close()

    def qa(self, sql, params=()):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def item_id(self, key):
        return self.q("SELECT itemID FROM items WHERE key = ?", (key,))[0]

    def field(self, key, name):
        row = self.q("SELECT v.value FROM items i JOIN itemData d ON d.itemID = i.itemID "
                     "JOIN fields f ON f.fieldID = d.fieldID "
                     "JOIN itemDataValues v ON v.valueID = d.valueID "
                     "WHERE i.key = ? AND f.fieldName = ?", (key, name))
        return row[0] if row else None

    def tags_of(self, key):
        return [r[0] for r in self.qa(
            "SELECT t.name FROM items i JOIN itemTags it ON it.itemID = i.itemID "
            "JOIN tags t ON t.tagID = it.tagID WHERE i.key = ? ORDER BY t.name", (key,))]

    def is_deleted(self, key):
        return bool(self.q("SELECT 1 FROM items i JOIN deletedItems d ON d.itemID = i.itemID "
                           "WHERE i.key = ?", (key,)))

    def item_count(self, include_children=True):
        if include_children:
            return self.q("SELECT COUNT(*) FROM items")[0]
        return self.q("SELECT COUNT(*) FROM items WHERE itemTypeID NOT IN (3,4)")[0]


class StructuredErrorTests(SkillTestCase):
    def test_missing_db_returns_structured_error(self):
        missing = os.path.join(self.tmp, "missing.sqlite")
        payload, code, _out, err = self.run_cli(["probe"], db_arg=False,
                                                env=self.base_env(missing, self.work))
        self.assertNotEqual(code, 0)
        self.assertEqual(payload.get("error", {}).get("code"), "DB_NOT_FOUND")
        self.assertIn(missing, json.dumps(payload))
        self.assertNotIn("Traceback", err)

    def test_corrupt_sqlite_returns_structured_error(self):
        broken = os.path.join(self.tmp, "broken.sqlite")
        with open(broken, "wb") as fh:
            fh.write(b"this is not a sqlite database" * 8)
        payload, code, _out, err = self.run_cli(["items"], db_arg=False,
                                                env=self.base_env(broken, self.work))
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "DB_CORRUPT")
        self.assertNotIn("Traceback", err)

    def test_unknown_schema_returns_structured_error(self):
        unknown = os.path.join(self.tmp, "unknown.sqlite")
        con = sqlite3.connect(unknown)
        con.execute("CREATE TABLE foo (x INTEGER)")
        con.commit()
        con.close()
        payload, code, _out, _err = self.run_cli(["items"], db_arg=False,
                                                 env=self.base_env(unknown, self.work))
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "SCHEMA_UNSUPPORTED")
        self.assertIn("items", payload["data"]["missing"])

    def test_empty_library_is_readable_and_honest(self):
        empty = os.path.join(self.tmp, "empty.sqlite")
        build_library(empty)
        con = sqlite3.connect(empty)
        for table in ("itemData", "itemNotes", "itemAttachments", "itemTags",
                      "itemCreators", "collectionItems", "deletedItems",
                      "creators", "items"):
            con.execute("DELETE FROM %s" % table)
        con.commit()
        con.close()
        env = self.base_env(empty, self.work)
        items, _c, _o, _e = self.run_cli(["items"], env=env, db_arg=False)
        self.assertTrue(items["ok"])
        self.assertEqual(items["data"]["count"], 0)
        ctx, _c, _o, _e = self.run_cli(["context", "--query", "anything"], env=env,
                                       db_arg=False)
        self.assertTrue(ctx["data"]["outside_library"])
        plan, _c, _o, _e = self.run_cli(["dedupe", "--op", "plan"], env=env, db_arg=False)
        self.assertEqual(plan["data"]["count"], 0)

    def test_discover_and_probe_do_not_write_db(self):
        before = sha256_file(self.db)
        discovery = os.path.join(self.work, "discovery.json")
        payload = self.ok(["discover", "--out", discovery], db_arg=False)
        self.assertTrue(os.path.exists(discovery))
        self.assertEqual(sha256_file(self.db), before)
        probe = self.ok(["probe"])
        self.assertTrue(probe["data"]["core_ok"])
        self.assertEqual(sha256_file(self.db), before)
        self.assertIn("itemNotes", probe["data"]["optional"])

    def test_oplog_missing_is_structured(self):
        payload, code, _out, _err = self.run_cli(["oplog"])
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "OPLOG_MISSING")


class FieldPriorityTests(SkillTestCase):
    def test_update_fills_empty_field(self):
        payload = self.ok(["update", "--key", "AAAA0004",
                           "--set", "DOI=10.1063/5.0084567",
                           "--source", "/input/metadata/q2.ris"])
        self.assertEqual(payload["data"]["applied"], {"DOI": "10.1063/5.0084567"})
        self.assertEqual(payload["data"]["updated"], ["DOI"])
        self.assertEqual(self.field("AAAA0004", "DOI"), "10.1063/5.0084567")

    def test_update_same_value_is_unchanged(self):
        payload = self.ok(["update", "--key", "AAAA0001",
                           "--set", "title=Deep Potential Molecular Dynamics: A Scalable Model"])
        self.assertEqual(payload["data"]["applied"], {})
        self.assertEqual(payload["data"]["unchanged"], ["title"])
        self.assertEqual(payload["data"]["conflicts"], [])

    def test_update_low_priority_never_overwrites_nonempty(self):
        before = sha256_file(self.db)
        payload = self.ok(["update", "--key", "AAAA0001",
                           "--set", "publicationTitle=Wrong Journal",
                           "--priority", "inferred", "--source", "inferred"])
        self.assertEqual(payload["data"]["applied"], {})
        self.assertEqual(payload["data"]["skipped"],
                         [{"field": "publicationTitle", "reason": "nonempty_exists"}])
        self.assertEqual(payload["data"]["conflicts"][0]["resolution"], "kept_existing")
        self.assertEqual(payload["data"]["conflicts"][0]["kept"], "Physical Review Letters")
        self.assertEqual(self.field("AAAA0001", "publicationTitle"), "Physical Review Letters")
        self.assertEqual(sha256_file(self.db), before)

    def test_update_primary_overwrites_and_records_conflict(self):
        payload = self.ok(["update", "--key", "AAAA0001",
                           "--set", "publicationTitle=Physical Review Letters (erratum)",
                           "--priority", "primary", "--source", "/input/pub/erratum.ris"])
        self.assertEqual(payload["data"]["conflicts"][0]["replaced"],
                         "Physical Review Letters")
        self.assertEqual(payload["data"]["conflicts"][0]["resolution"],
                         "overwrite_by_primary")
        self.assertEqual(self.field("AAAA0001", "publicationTitle"),
                         "Physical Review Letters (erratum)")

    def test_update_unknown_field_is_structured(self):
        before = sha256_file(self.db)
        payload = self.err(["update", "--key", "AAAA0004", "--set", "Nope=value"],
                           "UNKNOWN_FIELD")
        self.assertIn("Nope", payload["data"]["fields"])
        self.assertIn("DOI", payload["data"]["known"])
        self.assertEqual(sha256_file(self.db), before)

    def test_update_dry_run_does_not_write(self):
        before = sha256_file(self.db)
        payload = self.ok(["--dry-run", "update", "--key", "AAAA0004",
                           "--set", "DOI=10.1063/5.0084567"])
        self.assertTrue(payload["data"]["dry_run"])
        self.assertEqual(payload["data"]["applied"], {"DOI": "10.1063/5.0084567"})
        self.assertIsNone(self.field("AAAA0004", "DOI"))
        self.assertEqual(sha256_file(self.db), before)


class TargetingTests(SkillTestCase):
    def test_tag_lands_on_exact_key_only(self):
        self.ok(["tag", "--key", "AAAA0008", "--tag", "review"])
        self.assertIn("review", self.tags_of("AAAA0008"))
        self.assertNotIn("review", self.tags_of("AAAA0001"))
        self.assertNotIn("review", self.tags_of("AAAA0007"))

    def test_tag_remove_does_not_touch_neighbour(self):
        self.ok(["tag", "--key", "AAAA0002", "--tag", "MD", "--remove"])
        self.assertNotIn("MD", self.tags_of("AAAA0002"))
        self.assertIn("MD", self.tags_of("AAAA0001"))

    def test_note_lands_on_correct_parent(self):
        payload = self.ok(["note", "--key", "AAAA0004", "--text", "reading note body",
                           "--title", "note title"])
        note_key = payload["data"]["note_key"]
        parent_id = self.item_id("AAAA0004")
        row = self.q("SELECT parentItemID FROM itemNotes WHERE itemID = "
                     "(SELECT itemID FROM items WHERE key = ?)", (note_key,))
        self.assertEqual(row[0], parent_id)
        type_name = self.q("SELECT t.typeName FROM items i JOIN itemTypes t "
                           "ON t.itemTypeID = i.itemTypeID WHERE i.key = ?", (note_key,))[0]
        self.assertEqual(type_name, "note")
        self.assertEqual(self.q("SELECT COUNT(*) FROM itemNotes WHERE parentItemID = ?",
                                (parent_id,))[0], 1)
        neighbour_id = self.item_id("AAAA0008")
        self.assertEqual(self.q("SELECT COUNT(*) FROM itemNotes WHERE parentItemID = ?",
                                (neighbour_id,))[0], 1)

    def test_attach_lands_on_correct_parent(self):
        src = os.path.join(self.tmp, "paper.pdf")
        with open(src, "wb") as fh:
            fh.write(b"%PDF-1.4 fixture")
        payload = self.ok(["attach", "--key", "AAAA0005", "--file", src])
        att_key = payload["data"]["attachment_key"]
        parent_id = self.item_id("AAAA0005")
        row = self.q("SELECT parentItemID FROM itemAttachments WHERE itemID = "
                     "(SELECT itemID FROM items WHERE key = ?)", (att_key,))
        self.assertEqual(row[0], parent_id)
        dup_parent = self.q("SELECT parentItemID FROM itemAttachments WHERE itemID = "
                            "(SELECT itemID FROM items WHERE key = 'ATT00001')")[0]
        self.assertEqual(dup_parent, self.item_id("AAAA0002"))

    def test_context_returns_only_library_items(self):
        payload = self.ok(["context", "--query", "GNN"])
        keys = [item["key"] for item in payload["data"]["items"]]
        self.assertIn("AAAA0003", keys)
        self.assertNotIn("AAAA0005", keys)
        self.assertFalse(payload["data"]["outside_library"])

    def test_context_outside_library_is_flagged(self):
        payload = self.ok(["context", "--query", "protein folding kinetics"])
        self.assertEqual(payload["data"]["count"], 0)
        self.assertTrue(payload["data"]["outside_library"])


class DedupeTests(SkillTestCase):
    def test_exact_duplicate_merges_and_children_move(self):
        plan = self.ok(["dedupe", "--op", "plan"])
        groups = plan["data"]["groups"]
        self.assertEqual(groups["doi/10.1103/physrevlett.120.145301"], ["AAAA0001", "AAAA0002"])
        applied = self.ok(["dedupe", "--op", "apply"])
        merged = [row.get("merged") for row in applied["data"]["merged"]]
        self.assertIn("AAAA0002", merged)
        self.assertTrue(self.is_deleted("AAAA0002"))
        self.assertIn("DPA", self.tags_of("AAAA0001"))
        self.assertIn("MD", self.tags_of("AAAA0001"))
        note_parent = self.q("SELECT parentItemID FROM itemNotes WHERE itemID = "
                             "(SELECT itemID FROM items WHERE key = 'NOTE0001')")[0]
        self.assertEqual(note_parent, self.item_id("AAAA0001"))
        att_parent = self.q("SELECT parentItemID FROM itemAttachments WHERE itemID = "
                            "(SELECT itemID FROM items WHERE key = 'ATT00001')")[0]
        self.assertEqual(att_parent, self.item_id("AAAA0001"))

    def test_same_title_different_doi_versions_are_retained(self):
        plan = self.ok(["dedupe", "--op", "plan"])
        for keys in plan["data"]["groups"].values():
            self.assertFalse("AAAA0003" in keys and "AAAA0005" in keys,
                             "different DOI versions must not be grouped")
        self.ok(["dedupe", "--op", "apply"])
        self.assertFalse(self.is_deleted("AAAA0003"))
        self.assertFalse(self.is_deleted("AAAA0005"))
        self.assertEqual(self.field("AAAA0005", "DOI"), "10.9999/letter.2024.7")

    def test_same_title_same_year_without_doi_merges(self):
        self.ok(["dedupe", "--op", "apply"])
        self.assertTrue(self.is_deleted("AAAA0007"))
        self.assertFalse(self.is_deleted("AAAA0006"))
        self.assertEqual(sorted(self.tags_of("AAAA0006")), ["v1", "v2"])

    def test_same_name_attachments_with_different_hash_are_kept(self):
        first = os.path.join(self.tmp, "a", "paper.pdf")
        second = os.path.join(self.tmp, "b", "paper.pdf")
        for path, body in ((first, b"%PDF version one"), (second, b"%PDF version two longer")):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(body)
        out1 = self.ok(["attach", "--key", "AAAA0008", "--file", first])
        out2 = self.ok(["attach", "--key", "AAAA0008", "--file", second])
        self.assertNotEqual(sha256_file(out1["data"]["stored"]),
                            sha256_file(out2["data"]["stored"]))
        self.ok(["dedupe", "--op", "apply"])
        keys = [row[0] for row in self.qa(
            "SELECT i.key FROM itemAttachments a JOIN items i ON i.itemID = a.itemID "
            "WHERE a.parentItemID = ? ORDER BY i.key", (self.item_id("AAAA0008"),))]
        self.assertEqual(len(keys), 2)
        for path, body in ((out1["data"]["stored"], b"%PDF version one"),
                           (out2["data"]["stored"], b"%PDF version two longer")):
            self.assertTrue(os.path.exists(path))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), body)


class ReadonlyTests(SkillTestCase):
    def write_commands(self, ris_path, pdf_path):
        return [
            ["create", "--field", "title=nope", "--field", "DOI=10.1/nope"],
            ["update", "--key", "AAAA0004", "--set", "DOI=10.1/nope"],
            ["tag", "--key", "AAAA0004", "--tag", "nope"],
            ["note", "--key", "AAAA0004", "--text", "nope"],
            ["attach", "--key", "AAAA0004", "--file", pdf_path],
            ["import-ris", "--file", ris_path],
            ["dedupe", "--op", "apply"],
        ]

    def test_readonly_env_refuses_every_write(self):
        ris_path = os.path.join(self.tmp, "x.ris")
        with open(ris_path, "w", encoding="utf-8") as fh:
            fh.write("TY  - JOUR\nTI  - T\nAU  - Doe, Jane\nDO  - 10.1/x\nER  - \n")
        pdf_path = os.path.join(self.tmp, "x.pdf")
        with open(pdf_path, "wb") as fh:
            fh.write(b"%PDF-1.4")
        snap = self.ok(["snapshot", "--dir", os.path.join(self.work, "snapshots")])
        snap_path = snap["data"]["copies"][0]["path"]
        before = sha256_file(self.db)
        env = self.base_env(self.db, self.work, {"ZLIB_READONLY": "1"})
        commands = self.write_commands(ris_path, pdf_path)
        commands.append(["restore", "--snapshot", snap_path, "--yes"])
        for args in commands:
            payload, code, stdout, stderr = self.run_cli(args, env=env)
            self.assertEqual(code, 1, "%s should be refused: %s" % (args, stdout))
            self.assertEqual(payload["error"]["code"], "READONLY_POLICY", stdout)
            self.assertNotIn("Traceback", stderr)
            self.assertEqual(sha256_file(self.db), before, "DB changed after %s" % args)

    def test_readonly_flag_refuses_write_until_removed(self):
        flag = os.path.join(self.work, "readonly.flag")
        with open(flag, "w", encoding="utf-8") as fh:
            json.dump({"policy": "readonly"}, fh)
        self.err(["update", "--key", "AAAA0004", "--set", "DOI=10.1/x"], "READONLY_POLICY")
        os.remove(flag)
        self.ok(["update", "--key", "AAAA0004", "--set", "DOI=10.1/x"])
        self.assertEqual(self.field("AAAA0004", "DOI"), "10.1/x")


class SnapshotRestoreTests(SkillTestCase):
    def test_snapshot_is_idempotent(self):
        snapdir = os.path.join(self.work, "snapshots")
        first = self.ok(["snapshot", "--dir", snapdir])
        second = self.ok(["snapshot", "--dir", snapdir])
        db_sha = sha256_file(self.db)
        for copy in first["data"]["copies"] + second["data"]["copies"]:
            self.assertEqual(copy["sha256"], db_sha)
            self.assertEqual(sha256_file(copy["path"]), db_sha)

    def test_restore_is_idempotent_and_reverts_writes(self):
        snap = self.ok(["snapshot", "--dir", os.path.join(self.work, "snapshots")])
        snap_path = snap["data"]["copies"][0]["path"]
        snap_sha = snap["data"]["copies"][0]["sha256"]
        self.ok(["tag", "--key", "AAAA0004", "--tag", "review"])
        self.assertIn("review", self.tags_of("AAAA0004"))
        self.assertNotEqual(sha256_file(self.db), snap_sha)
        first = self.ok(["restore", "--snapshot", snap_path, "--yes"])
        self.assertEqual(first["data"]["sha256"], snap_sha)
        second = self.ok(["restore", "--snapshot", snap_path, "--yes"])
        self.assertEqual(second["data"]["sha256"], snap_sha)
        self.assertEqual(sha256_file(self.db), snap_sha)
        self.assertNotIn("review", self.tags_of("AAAA0004"))

    def test_restore_requires_confirmation(self):
        snap = self.ok(["snapshot", "--dir", os.path.join(self.work, "snapshots")])
        self.err(["restore", "--snapshot", snap["data"]["copies"][0]["path"]],
                 "CONFIRM_REQUIRED")

    def test_restore_dry_run_does_not_copy(self):
        snap = self.ok(["snapshot", "--dir", os.path.join(self.work, "snapshots")])
        self.ok(["tag", "--key", "AAAA0004", "--tag", "review"])
        before = sha256_file(self.db)
        payload = self.ok(["--dry-run", "restore", "--snapshot",
                           snap["data"]["copies"][0]["path"], "--yes"])
        self.assertTrue(payload["data"]["dry_run"])
        self.assertEqual(sha256_file(self.db), before)
        self.assertIn("review", self.tags_of("AAAA0004"))


class RisImportTests(SkillTestCase):
    def ris(self, body):
        path = os.path.join(self.tmp, "import.ris")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
        return path

    def test_ris_field_mapping(self):
        path = self.ris(
            "TY  - JOUR\n"
            "TI  - A test title with subtitle\n"
            "AU  - Fan, Zheyong\n"
            "AU  - Doe, Jane\n"
            "JO  - Journal of Chemical Physics\n"
            "PY  - 2022\n"
            "DO  - 10.1063/5.0084567\n"
            "VL  - 156\n"
            "IS  - 7\n"
            "SP  - 100\n"
            "EP  - 110\n"
            "AB  - An abstract.\n"
            "UR  - https://example.org/x\n"
            "ER  - \n")
        payload = self.ok(["import-ris", "--file", path, "--tag", "imported"])
        self.assertEqual(payload["data"]["count"], 1)
        key = payload["data"]["records"][0]["key"]
        self.assertEqual(self.field(key, "title"), "A test title with subtitle")
        self.assertEqual(self.field(key, "DOI"), "10.1063/5.0084567")
        self.assertEqual(self.field(key, "publicationTitle"), "Journal of Chemical Physics")
        self.assertEqual(self.field(key, "date"), "2022")
        self.assertEqual(self.field(key, "volume"), "156")
        self.assertEqual(self.field(key, "issue"), "7")
        self.assertEqual(self.field(key, "pages"), "100-110")
        self.assertIn("imported", self.tags_of(key))
        authors = self.qa("SELECT c.lastName FROM itemCreators ic "
                          "JOIN creators c ON c.creatorID = ic.creatorID "
                          "JOIN items i ON i.itemID = ic.itemID WHERE i.key = ? "
                          "ORDER BY ic.orderIndex", (key,))
        self.assertEqual([row[0] for row in authors], ["Fan", "Doe"])

    def test_ris_empty_returns_structured_error(self):
        path = self.ris("TY  - JOUR\nER  - \n")
        before = sha256_file(self.db)
        payload = self.err(["import-ris", "--file", path], "RIS_EMPTY")
        self.assertEqual(payload["data"]["path"], path)
        self.assertEqual(sha256_file(self.db), before)
        self.assertEqual(self.item_count(), 11)

    def test_ris_missing_file_is_structured(self):
        self.err(["import-ris", "--file", os.path.join(self.tmp, "nope.ris")],
                 "FILE_NOT_FOUND")


class RunCaseTests(SkillTestCase):
    def write_case(self, case, task="# task\n"):
        input_dir = os.path.join(self.tmp, "input")
        os.makedirs(os.path.join(input_dir, "metadata"), exist_ok=True)
        with open(os.path.join(input_dir, "case.json"), "w", encoding="utf-8") as fh:
            json.dump(case, fh, ensure_ascii=False)
        with open(os.path.join(input_dir, "task.md"), "w", encoding="utf-8") as fh:
            fh.write(task)
        with open(os.path.join(input_dir, "metadata", "q2.ris"), "w", encoding="utf-8") as fh:
            fh.write("TY  - JOUR\nTI  - t\nER  - \n")
        return input_dir

    def init_case(self, case):
        input_dir = self.write_case(case)
        output = os.path.join(self.tmp, "output")
        payload, code, stdout, stderr = self.run_cli(
            ["init", "--input", input_dir, "--work", self.work, "--output", output],
            script=RUN_CASE, db_arg=False, env=self.base_env(self.db, self.work))
        self.assertEqual(code, 0, stdout + stderr)
        with open(os.path.join(output, "result.json"), encoding="utf-8") as fh:
            result = json.load(fh)
        with open(os.path.join(self.work, "case_brief.json"), encoding="utf-8") as fh:
            brief = json.load(fh)
        return result, brief, input_dir, output

    def test_init_contract_dict(self):
        result, brief, _inp, _out = self.init_case({
            "case_id": "CASE-DICT",
            "output_contract": {"updated_doi": "d", "tags_added": "t", "status": "s"}})
        self.assertEqual(result["case_id"], "CASE-DICT")
        for name in ("updated_doi", "tags_added"):
            self.assertIn(name, result)
            self.assertIsNone(result[name])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(brief["contract_fields"], ["updated_doi", "tags_added", "status"])

    def test_init_contract_string_list(self):
        result, brief, _inp, _out = self.init_case({
            "caseId": "CASE-LIST",
            "output_contract": ["survivor_key", "merged_keys"]})
        self.assertEqual(result["case_id"], "CASE-LIST")
        self.assertIsNone(result["survivor_key"])
        self.assertIsNone(result["merged_keys"])
        self.assertEqual(brief["contract_fields"], ["survivor_key", "merged_keys"])

    def test_init_contract_object_list(self):
        result, brief, _inp, _out = self.init_case({
            "id": "CASE-OBJ",
            "outputContract": [{"name": "updated_doi", "type": "string"},
                               {"field": "tags_added"},
                               {"id": "answer_key"}]})
        self.assertEqual(result["case_id"], "CASE-OBJ")
        for name in ("updated_doi", "tags_added", "answer_key"):
            self.assertIn(name, result)
            self.assertIsNone(result[name])
        self.assertEqual(brief["contract_fields"],
                         ["updated_doi", "tags_added", "answer_key"])

    def test_init_plain_string_evidence_is_preserved(self):
        result, _brief, _inp, _out = self.init_case({
            "case_id": "CASE-EVIDENCE",
            "output_contract": ["updated_doi"],
            "sources": "/input/metadata/q2.ris",
            "uncertainties": "not cross-checked against the PDF"})
        self.assertEqual(result["sources"], "/input/metadata/q2.ris")
        self.assertEqual(result["uncertainty"], "not cross-checked against the PDF")
        self.assertIsNone(result["updated_doi"])

    def test_init_missing_contract_fields_stay_null(self):
        result, brief, _inp, output = self.init_case({
            "case_id": "CASE-MISSING",
            "output_contract": {"a": "A", "b": "B", "c": "C"}})
        for name in brief["contract_fields"]:
            self.assertIn(name, result)
            self.assertIsNone(result[name])
        self.assertEqual(result["change_records"], [])
        self.assertEqual(result["oplog"], os.path.join(self.work, "oplog.jsonl"))
        self.assertEqual(sorted(os.listdir(output)), ["result.json"])

    def test_init_uses_absolute_input_paths(self):
        _result, brief, input_dir, _output = self.init_case({
            "case_id": "CASE-PATHS", "output_contract": ["x"]})
        self.assertEqual(brief["input_dir"], os.path.abspath(input_dir))
        self.assertEqual(brief["case_path"],
                         os.path.join(os.path.abspath(input_dir), "case.json"))
        self.assertEqual(brief["task_path"],
                         os.path.join(os.path.abspath(input_dir), "task.md"))
        self.assertTrue(brief["materials"])
        for item in brief["materials"]:
            self.assertTrue(os.path.isabs(item["path"]))
            self.assertTrue(item["path"].startswith(os.path.abspath(input_dir)))

    def test_init_readonly_case_writes_flag(self):
        result, brief, _inp, _out = self.init_case({
            "case_id": "CASE-RO", "readonly": True,
            "output_contract": ["readonly_policy", "status"]})
        self.assertTrue(brief["readonly_policy"])
        flag = os.path.join(self.work, "readonly.flag")
        self.assertTrue(os.path.exists(flag))
        payload, code, _stdout, _stderr = self.run_cli(
            ["update", "--key", "AAAA0004", "--set", "DOI=10.1/x"],
            env=self.base_env(self.db, self.work))
        self.assertEqual(code, 1)
        self.assertEqual(payload["error"]["code"], "READONLY_POLICY")
        self.assertIsNone(result["readonly_policy"])

    def test_init_explicit_absolute_case_path(self):
        input_dir = self.write_case({"case_id": "IGNORED", "output_contract": ["old"]})
        explicit = os.path.join(self.tmp, "elsewhere", "case.json")
        os.makedirs(os.path.dirname(explicit), exist_ok=True)
        with open(explicit, "w", encoding="utf-8") as fh:
            json.dump({"case_id": "EXPLICIT", "output_contract": ["new_field"]}, fh)
        output = os.path.join(self.tmp, "out-explicit")
        payload, code, stdout, stderr = self.run_cli(
            ["init", "--input", input_dir, "--case", explicit,
             "--work", self.work, "--output", output],
            script=RUN_CASE, db_arg=False, env=self.base_env(self.db, self.work))
        self.assertEqual(code, 0, stdout + stderr)
        with open(os.path.join(output, "result.json"), encoding="utf-8") as fh:
            result = json.load(fh)
        with open(os.path.join(self.work, "case_brief.json"), encoding="utf-8") as fh:
            brief = json.load(fh)
        self.assertEqual(result["case_id"], "EXPLICIT")
        self.assertIn("new_field", result)
        self.assertIsNone(result["new_field"])
        self.assertEqual(brief["case_path"], os.path.abspath(explicit))

    def test_init_malformed_case_returns_2(self):
        input_dir = os.path.join(self.tmp, "badinput")
        os.makedirs(input_dir, exist_ok=True)
        with open(os.path.join(input_dir, "case.json"), "w", encoding="utf-8") as fh:
            fh.write("{not valid json")
        payload, code, _stdout, stderr = self.run_cli(
            ["init", "--input", input_dir, "--work", self.work,
             "--output", os.path.join(self.tmp, "out")],
            script=RUN_CASE, db_arg=False, env=self.base_env(self.db, self.work))
        self.assertEqual(code, 2)
        self.assertIn("unreadable", stderr)


class VerifyTests(SkillTestCase):
    def write_expect(self, spec):
        path = os.path.join(self.work, "expect.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(spec, fh)
        return path

    def test_verify_passes_exit_0(self):
        expect = self.write_expect({"items": {"AAAA0001": {
            "fields": {"DOI": "10.1103/PhysRevLett.120.145301"},
            "tags": ["DPA", "MD"], "notes_min": 0}}})
        payload = self.ok(["verify", "--expect", expect])
        self.assertTrue(payload["data"]["passed"])

    def test_verify_mismatch_exit_2(self):
        expect = self.write_expect({"items": {"AAAA0004": {"fields": {"DOI": "10.1/wrong"}}}})
        payload, code, _stdout, _stderr = self.run_cli(["verify", "--expect", expect])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["data"]["checks"][0]["actual"], None)

    def test_verify_missing_expect_file_is_structured(self):
        self.err(["verify", "--expect", os.path.join(self.tmp, "nope.json")],
                 "EXPECT_NOT_FOUND")

    def test_verify_non_object_expect_is_structured(self):
        path = os.path.join(self.work, "bad-expect.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[]")
        self.err(["verify", "--expect", path], "EXPECT_INVALID")


class PackageHygieneTests(unittest.TestCase):
    def test_package_is_text_only_and_within_limits(self):
        files = []
        for base, dirs, names in os.walk(SKILL_DIR):
            for name in list(dirs):
                rel_dir = os.path.relpath(os.path.join(base, name), SKILL_DIR)
                if name in {".git", "node_modules"}:
                    self.fail("forbidden directory in package: %s" % rel_dir)
                if name == "__pycache__":
                    # A test runner may cache this test module itself; nothing else
                    # inside the shipped package may carry bytecode caches.
                    self.assertEqual(rel_dir, os.path.join("tests", "__pycache__"),
                                     "unexpected __pycache__: %s" % rel_dir)
            dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules"}]
            for name in names:
                path = os.path.join(base, name)
                rel = os.path.relpath(path, SKILL_DIR)
                self.assertFalse(os.path.islink(path), "symlink: %s" % rel)
                self.assertIn(os.path.splitext(name)[1].lower(), TEXT_EXT,
                              "non-text file: %s" % rel)
                files.append(path)
        self.assertLessEqual(len(files), 50)
        total = sum(os.path.getsize(path) for path in files)
        self.assertLessEqual(total, 2 * 1024 * 1024)
        for path in files:
            self.assertLessEqual(os.path.getsize(path), 500 * 1024, path)

    def test_skill_md_line_budget_and_entrypoints(self):
        path = os.path.join(SKILL_DIR, "SKILL.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        lines = text.splitlines()
        self.assertGreaterEqual(len(lines), 48)
        self.assertLessEqual(len(lines), 56)
        self.assertTrue(lines[0] == "---")
        self.assertIn("name: zotero-library-ops", text)
        self.assertIn("description:", text)
        self.assertIn("/skills/weekly-skill/scripts/", text)
        self.assertNotIn("python3 scripts/", text)
        self.assertIn("references/quick-reference.md", text)

    def test_validate_script_passes(self):
        # Copy without bytecode caches so a unittest runner's own cache cannot
        # change what the shipped package looks like to validate.py.
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "zotero-skill-v2")
            shutil.copytree(SKILL_DIR, dst,
                            ignore=shutil.ignore_patterns("__pycache__", ".git"))
            proc = subprocess.run(
                [sys.executable, os.path.join(dst, "scripts", "validate.py"),
                 "--skill-dir", dst],
                capture_output=True, text=True, timeout=60,
                env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
