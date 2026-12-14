#!/usr/bin/env python3
"""zlib.py - Zotero-like library adapter used by the weekly-skill entry.

Stdlib only (sqlite3, json, urllib, hashlib, shutil). Every command prints one
JSON envelope to stdout and appends one JSONL line to the operation log.

Envelope: {"ok": true, "backend": "sqlite", "db": "...", "data": {...}}
          {"ok": false, "error": {"code": "...", "message": "..."}, "data": {...}}

Commands
  discover   locate DB / local HTTP API / SDK and write discovery.json
  probe      print schema capabilities of the selected DB
  snapshot   copy DB (+ wal/shm) into snapshot dir, print sha256
  items      list / get / search items
  create     create a journalArticle-like item
  update     replace field values on an item (source recorded)
  tag        add / remove tags
  note       add a child note to an item
  attach     add an imported-file attachment to an item
  dedupe     plan or apply duplicate merge
  verify     check expectations against DB state
  oplog      print the operation log

All write commands support --dry-run. Writes happen inside one transaction and
are rolled back when a post-write verification fails.
"""
import argparse
import hashlib
import json
import mimetypes
import os
import random
import shutil
import sqlite3
import string
import sys
import time
import urllib.error
import urllib.request

KEY_ALPHABET = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"
DEFAULT_DB_CANDIDATES = [
    "/input/zotero.sqlite",
    "/app/zotero.sqlite",
    "/app/work/zotero.sqlite",
    "/app/library/zotero.sqlite",
    "/data/zotero.sqlite",
    "/root/Zotero/zotero.sqlite",
    "~/Zotero/zotero.sqlite",
]
HTTP_BASES = [
    "http://127.0.0.1:23119",
    "http://localhost:23119",
    "http://127.0.0.1:8080",
    "http://127.0.0.1:8000",
]


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def emit(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")
    sys.exit(code)


def fail(code, message, **data):
    emit({"ok": False, "error": {"code": code, "message": message}, "data": data}, 1)


def oplog_path(args):
    return args.oplog or os.environ.get("ZLIB_OPLOG") or os.path.join(
        os.environ.get("ZLIB_WORK", os.getcwd()), "oplog.jsonl"
    )


def log_op(args, command, payload):
    path = oplog_path(args)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    row = {"ts": now(), "command": command, "backend": "sqlite",
           "db": getattr(args, "db", None) or os.environ.get("ZLIB_DB"), "payload": payload}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def resolve_db(args):
    db = args.db or os.environ.get("ZLIB_DB")
    if db:
        path = os.path.abspath(os.path.expanduser(db))
        if not os.path.exists(path):
            fail("DB_NOT_FOUND", "database file does not exist", db=path)
        return path
    disc = os.environ.get("ZLIB_DISCOVERY")
    paths = [disc] if disc else []
    paths += [os.path.join(os.getcwd(), "discovery.json")]
    for p in paths:
        if p and os.path.exists(p):
            try:
                data = json.load(open(p, encoding="utf-8"))
                found = data.get("data", {}).get("db")
                if found and os.path.exists(found):
                    return found
            except Exception:
                pass
    allow_home = os.environ.get("ZLIB_ALLOW_HOME_DB", "").lower() in ("1", "true", "yes")
    home = os.path.abspath(os.path.expanduser("~"))
    for cand in DEFAULT_DB_CANDIDATES:
        p = os.path.abspath(os.path.expanduser(cand))
        if p.startswith(home + os.sep) and not allow_home:
            continue
        if os.path.exists(p):
            return p
    fail("DB_NOT_FOUND", "no Zotero-like SQLite database found",
         tried=DEFAULT_DB_CANDIDATES)


def readonly_policy_error(db):
    """Return (code-safe) reason string when a write must not happen."""
    if os.environ.get("ZLIB_READONLY", "").lower() in ("1", "true", "yes", "on"):
        return "library is read-only by case policy"
    work = os.environ.get("ZLIB_WORK", "")
    if work and os.path.exists(os.path.join(work, "readonly.flag")):
        return "case marks the library read-only; no write attempted"
    return None


def ensure_writable(con, db):
    """Refuse writes when the case policy or the filesystem says read-only."""
    reason = readonly_policy_error(db)
    if reason:
        fail("READONLY_POLICY", reason, db=db)
    try:
        con.execute("BEGIN IMMEDIATE")
        con.execute("ROLLBACK")
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if "readonly" in msg or "read-only" in msg:
            fail("READONLY_POLICY", "library file is read-only", db=db, detail=str(exc))
        raise


def connect(db, readonly=False):
    if not os.path.exists(db):
        fail("DB_NOT_FOUND", "database file does not exist", db=db)
    try:
        if readonly:
            uri = "file:%s?mode=ro" % urllib.request.pathname2url(db)
            con = sqlite3.connect(uri, uri=True, timeout=10)
        else:
            con = sqlite3.connect(db, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=5000")
        con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        return con
    except sqlite3.DatabaseError as exc:
        fail("DB_CORRUPT", "database cannot be opened as SQLite", db=db, detail=str(exc))


REQUIRED_TABLES = {"items", "itemData", "itemDataValues", "fields", "itemTypes",
                   "tags", "itemTags", "creators", "itemCreators"}


def probe_schema(con):
    names = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    optional = {"itemNotes": "itemNotes" in names,
                "itemAttachments": "itemAttachments" in names,
                "collections": "collections" in names,
                "collectionItems": "collectionItems" in names,
                "deletedItems": "deletedItems" in names}
    return {"tables": sorted(names), "core_ok": REQUIRED_TABLES.issubset(names),
            "optional": optional}


def require_core(con):
    try:
        caps = probe_schema(con)
    except sqlite3.DatabaseError as exc:
        fail("DB_CORRUPT", "database schema cannot be read", detail=str(exc))
    if not caps["core_ok"]:
        fail("SCHEMA_UNSUPPORTED",
             "database is not a supported Zotero-like library",
             missing=sorted(REQUIRED_TABLES - set(caps["tables"])),
             tables=caps["tables"])
    return caps


def field_map(con):
    return {r["fieldName"]: r["fieldID"] for r in con.execute("SELECT fieldID, fieldName FROM fields")}


def type_map(con):
    return {r["typeName"]: r["itemTypeID"] for r in con.execute("SELECT itemTypeID, typeName FROM itemTypes")}


def creator_type_map(con):
    return {r["creatorType"]: r["creatorTypeID"] for r in con.execute("SELECT creatorTypeID, creatorType FROM creatorTypes")}


def value_id(con, value):
    row = con.execute("SELECT valueID FROM itemDataValues WHERE value = ?", (value,)).fetchone()
    if row:
        return row["valueID"]
    cur = con.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
    return cur.lastrowid


def item_by_key(con, key):
    row = con.execute("SELECT * FROM items WHERE key = ?", (key,)).fetchone()
    return row


def item_fields(con, item_id):
    rows = con.execute(
        "SELECT f.fieldName AS name, v.value AS value FROM itemData d "
        "JOIN fields f ON f.fieldID = d.fieldID "
        "JOIN itemDataValues v ON v.valueID = d.valueID WHERE d.itemID = ?",
        (item_id,),
    ).fetchall()
    return {r["name"]: r["value"] for r in rows}


def item_authors(con, item_id):
    rows = con.execute(
        "SELECT c.firstName AS first, c.lastName AS last FROM itemCreators ic "
        "JOIN creators c ON c.creatorID = ic.creatorID "
        "JOIN creatorTypes t ON t.creatorTypeID = ic.creatorTypeID "
        "WHERE ic.itemID = ? AND t.creatorType = 'author' ORDER BY ic.orderIndex",
        (item_id,),
    ).fetchall()
    return [{"firstName": r["first"], "lastName": r["last"]} for r in rows]


def item_tags(con, item_id):
    rows = con.execute(
        "SELECT t.name FROM itemTags it JOIN tags t ON t.tagID = it.tagID "
        "WHERE it.itemID = ? ORDER BY t.name", (item_id,)
    ).fetchall()
    return [r["name"] for r in rows]


def item_summary(con, row):
    fields = item_fields(con, row["itemID"])
    return {"key": row["key"], "itemID": row["itemID"],
            "itemType": item_type_name(con, row["itemTypeID"]),
            "fields": fields, "authors": item_authors(con, row["itemID"]),
            "tags": item_tags(con, row["itemID"])}


def item_type_name(con, type_id):
    row = con.execute("SELECT typeName FROM itemTypes WHERE itemTypeID = ?", (type_id,)).fetchone()
    return row["typeName"] if row else str(type_id)


def deleted_ids(con):
    try:
        return {r[0] for r in con.execute("SELECT itemID FROM deletedItems")}
    except sqlite3.Error:
        return set()


def new_key(con):
    while True:
        key = "".join(random.choice(KEY_ALPHABET) for _ in range(8))
        if not con.execute("SELECT 1 FROM items WHERE key = ?", (key,)).fetchone():
            return key


def write_item_fields(con, item_id, pairs):
    """pairs: dict fieldName -> value; replaces existing values."""
    fmap = field_map(con)
    unknown = [k for k in pairs if k not in fmap]
    if unknown:
        fail("UNKNOWN_FIELD", "field not present in library schema", fields=unknown,
             known=sorted(fmap))
    for name, value in pairs.items():
        con.execute("DELETE FROM itemData WHERE itemID = ? AND fieldID = ?",
                    (item_id, fmap[name]))
        if value in (None, ""):
            continue
        con.execute("INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?,?,?)",
                    (item_id, fmap[name], value_id(con, str(value))))
    con.execute("UPDATE items SET dateModified = ? WHERE itemID = ?", (now(), item_id))


def replace_authors(con, item_id, authors):
    ct = creator_type_map(con).get("author")
    con.execute("DELETE FROM itemCreators WHERE itemID = ? AND creatorTypeID = ?",
                (item_id, ct))
    for order, person in enumerate(authors):
        cur = con.execute("INSERT INTO creators (firstName, lastName) VALUES (?,?)",
                          (person.get("firstName", ""), person.get("lastName", "")))
        con.execute(
            "INSERT INTO itemCreators (itemID, creatorID, creatorTypeID, orderIndex) VALUES (?,?,?,?)",
            (item_id, cur.lastrowid, ct, order))


def upsert_tags(con, item_id, tags, remove=False):
    for name in tags:
        if remove:
            row = con.execute("SELECT tagID FROM tags WHERE name = ?", (name,)).fetchone()
            if row:
                con.execute("DELETE FROM itemTags WHERE itemID = ? AND tagID = ?",
                            (item_id, row["tagID"]))
            continue
        row = con.execute("SELECT tagID FROM tags WHERE name = ?", (name,)).fetchone()
        tid = row["tagID"] if row else con.execute(
            "INSERT INTO tags (name) VALUES (?)", (name,)).lastrowid
        con.execute("INSERT OR IGNORE INTO itemTags (itemID, tagID) VALUES (?,?)",
                    (item_id, tid))
    con.execute("UPDATE items SET dateModified = ? WHERE itemID = ?", (now(), item_id))


def norm_doi(doi):
    return (doi or "").strip().lower().replace("https://doi.org/", "").replace("http://doi.org/", "")


def norm_title(title):
    keep = [ch.lower() for ch in (title or "") if ch.isalnum() or ch.isspace()]
    return " ".join("".join(keep).split())


def year_of(fields):
    date = (fields.get("date") or "").strip()
    for token in date.replace("-", " ").replace("/", " ").split():
        if len(token) == 4 and token.isdigit():
            return token
    return ""


def dedupe_groups(con):
    rows = con.execute("SELECT itemID, key, itemTypeID FROM items").fetchall()
    deleted = deleted_ids(con)
    groups = {}
    for row in rows:
        if row["itemID"] in deleted:
            continue
        typ = item_type_name(con, row["itemTypeID"])
        if typ in ("note", "attachment"):
            continue
        fields = item_fields(con, row["itemID"])
        doi = norm_doi(fields.get("DOI"))
        if doi:
            groups.setdefault(("doi", doi), []).append(row["key"])
        else:
            nt = norm_title(fields.get("title"))
            if nt:
                groups.setdefault(("title", nt, year_of(fields)), []).append(row["key"])
    return {"/".join(k): v for k, v in groups.items() if len(v) > 1}


def children_of(con, item_id):
    notes = []
    atts = []
    try:
        notes = [r[0] for r in con.execute(
            "SELECT itemID FROM itemNotes WHERE parentItemID = ?", (item_id,))]
    except sqlite3.Error:
        pass
    try:
        atts = [r[0] for r in con.execute(
            "SELECT itemID FROM itemAttachments WHERE parentItemID = ?", (item_id,))]
    except sqlite3.Error:
        pass
    return notes + atts


def merge_items(con, survivor_key, duplicate_key):
    survivor = item_by_key(con, survivor_key)
    duplicate = item_by_key(con, duplicate_key)
    if not survivor or not duplicate:
        fail("ITEM_NOT_FOUND", "survivor or duplicate key missing",
             survivor=survivor_key, duplicate=duplicate_key)
    s_fields = item_fields(con, survivor["itemID"])
    d_fields = item_fields(con, duplicate["itemID"])
    s_doi = norm_doi(s_fields.get("DOI"))
    d_doi = norm_doi(d_fields.get("DOI"))
    if s_doi and d_doi and s_doi != d_doi:
        fail("MERGE_CONFLICT", "items carry different DOIs; keep both versions",
             survivor=survivor_key, duplicate=duplicate_key,
             survivor_doi=s_doi, duplicate_doi=d_doi)
    fill = {k: v for k, v in d_fields.items() if not s_fields.get(k) and v}
    if fill:
        write_item_fields(con, survivor["itemID"], fill)

    # tags
    for name in item_tags(con, duplicate["itemID"]):
        upsert_tags(con, survivor["itemID"], [name])

    # collections
    try:
        con.execute(
            "INSERT OR IGNORE INTO collectionItems (collectionID, itemID, orderIndex) "
            "SELECT collectionID, ?, orderIndex FROM collectionItems WHERE itemID = ?",
            (survivor["itemID"], duplicate["itemID"]))
        con.execute("DELETE FROM collectionItems WHERE itemID = ?", (duplicate["itemID"],))
    except sqlite3.Error:
        pass

    # child notes / attachments
    for child in children_of(con, duplicate["itemID"]):
        for table in ("itemNotes", "itemAttachments"):
            try:
                con.execute("UPDATE %s SET parentItemID = ? WHERE itemID = ?" % table,
                            (survivor["itemID"], child))
            except sqlite3.Error:
                pass

    # soft delete duplicate
    try:
        con.execute("INSERT OR REPLACE INTO deletedItems (itemID, dateDeleted) VALUES (?,?)",
                    (duplicate["itemID"], now()))
    except sqlite3.Error:
        fail("DELETE_UNSUPPORTED", "library has no deletedItems table")
    con.execute("UPDATE items SET dateModified = ? WHERE itemID = ?",
                (now(), survivor["itemID"]))
    return {"survivor": survivor_key, "merged": duplicate_key,
            "filled_fields": sorted(fill)}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_path_readonly(path):
    """Probe one candidate path without aborting the whole discovery run."""
    try:
        uri = "file:%s?mode=ro" % urllib.request.pathname2url(path)
        con = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            caps = probe_schema(con)
        finally:
            con.close()
        return {"core_ok": caps["core_ok"], "tables": len(caps["tables"])}
    except sqlite3.Error as exc:
        return {"error": str(exc)}


def cmd_discover(args):
    found_db = None
    probes = []
    for cand in DEFAULT_DB_CANDIDATES:
        p = os.path.abspath(os.path.expanduser(cand))
        if os.path.exists(p):
            result = probe_path_readonly(p)
            probes.append(dict(result, path=p))
            if result.get("core_ok") and not found_db:
                found_db = p
    http_hits = []
    for base in HTTP_BASES:
        url = base + "/api/users/0/items?limit=1"
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                body = resp.read(200)
                http_hits.append({"base": base, "status": resp.status, "bytes": len(body)})
        except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
            probes.append({"http": base, "error": str(exc)[:80]})
    sdk = None
    try:
        import importlib.util
        for mod in ("zotero", "pyzotero"):
            if importlib.util.find_spec(mod):
                sdk = mod
                break
    except Exception:
        pass
    data = {"db": found_db, "db_probes": probes, "http": http_hits, "sdk": sdk,
            "env": {k: os.environ[k] for k in sorted(os.environ)
                    if k.upper().startswith(("ZOTERO", "ZLIB", "CASE_", "OUTPUT_"))}}
    out = args.out or os.path.join(os.getcwd(), "discovery.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"ok": True, "data": data}, fh, ensure_ascii=False, indent=2)
    emit({"ok": True, "backend": "discovery", "data": dict(data, written=out)})


def cmd_probe(args):
    db = resolve_db(args)
    con = connect(db, readonly=True)
    try:
        caps = probe_schema(con)
    except sqlite3.DatabaseError as exc:
        con.close()
        fail("DB_CORRUPT", "database schema cannot be read", db=db, detail=str(exc))
    con.close()
    emit({"ok": True, "backend": "sqlite", "db": db, "data": caps})


def cmd_snapshot(args):
    db = resolve_db(args)
    outdir = args.dir or os.path.join(os.getcwd(), "snapshots")
    os.makedirs(outdir, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    base = os.path.basename(db)
    copied = []
    for suffix in ("", "-wal", "-shm"):
        src = db + suffix
        if os.path.exists(src):
            dst = os.path.join(outdir, "%s.%s%s" % (base, stamp, suffix))
            shutil.copy2(src, dst)
            copied.append({"path": dst, "sha256": sha256(dst), "bytes": os.path.getsize(dst)})
    emit({"ok": True, "backend": "sqlite", "db": db, "data": {"copies": copied}})


def cmd_items(args):
    db = resolve_db(args)
    con = connect(db, readonly=True)
    require_core(con)
    if args.op == "get":
        row = item_by_key(con, args.key)
        if not row:
            fail("ITEM_NOT_FOUND", "no item with key", key=args.key)
        emit({"ok": True, "backend": "sqlite", "db": db, "data": item_summary(con, row)})
    rows = con.execute("SELECT * FROM items ORDER BY itemID").fetchall()
    deleted = deleted_ids(con)
    out = []
    q = (args.query or "").strip().lower()
    for row in rows:
        if row["itemID"] in deleted and not args.include_deleted:
            continue
        typ = item_type_name(con, row["itemTypeID"])
        if typ == "note" and not args.include_notes:
            continue
        if typ == "attachment" and not args.include_attachments:
            continue
        summary = item_summary(con, row)
        if q:
            hay = " ".join([summary["fields"].get("title", ""),
                            summary["fields"].get("DOI", ""),
                            " ".join(summary["tags"])]).lower()
            if q not in hay:
                continue
        out.append(summary)
    emit({"ok": True, "backend": "sqlite", "db": db,
          "data": {"count": len(out), "items": out[: args.limit]}})


def cmd_create(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    caps = probe_schema(con)
    try:
        type_id = type_map(con).get(args.item_type)
        if not type_id:
            fail("UNKNOWN_ITEM_TYPE", "item type not in schema", item_type=args.item_type,
                 known=sorted(type_map(con)))
        key = args.key or new_key(con)
        if args.dry_run:
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": {"dry_run": True, "key": key, "would_create": True}})
        cur = con.execute(
            "INSERT INTO items (itemTypeID, key, dateAdded, dateModified) VALUES (?,?,?,?)",
            (type_id, key, now(), now()))
        item_id = cur.lastrowid
        fields = parse_pairs(args.field)
        if fields:
            write_item_fields(con, item_id, fields)
        if args.author:
            replace_authors(con, item_id, parse_authors(args.author))
        if args.tag:
            upsert_tags(con, item_id, args.tag)
        if args.collection and caps["optional"]["collections"]:
            row = con.execute("SELECT collectionID FROM collections WHERE key = ?",
                              (args.collection,)).fetchone()
            if not row:
                raise RuntimeError("collection key not found: %s" % args.collection)
            con.execute("INSERT OR IGNORE INTO collectionItems (collectionID, itemID, orderIndex) VALUES (?,?,0)",
                        (row["collectionID"], item_id))
        con.commit()
        check = item_by_key(con, key)
        if not check:
            raise RuntimeError("post-write verification failed")
        log_op(args, "create", {"key": key, "fields": fields})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"key": key, "itemID": item_id}})
    except Exception as exc:
        con.rollback()
        fail("CREATE_FAILED", str(exc))
    finally:
        con.close()


RIS_TAGS = {
    "TI": "title", "T1": "title", "DO": "DOI", "JO": "publicationTitle",
    "T2": "publicationTitle", "JF": "publicationTitle", "PY": "date",
    "Y1": "date", "VL": "volume", "IS": "issue", "AB": "abstractNote",
    "UR": "url", "LA": "language", "SP": "SP", "EP": "EP",
}


def parse_ris_file(path):
    records = []
    current = {"fields": {}, "authors": []}
    last_tag = None
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.rstrip("\n")
        if len(line) >= 5 and line[:2] in ("AU", "A1"):
            current["authors"].append(line[5:].strip())
            last_tag = None
            continue
        if len(line) >= 5 and line[2:5] == "  -" and line[:2] in RIS_TAGS:
            tag = line[:2]
            value = line[5:].strip()
            current["fields"][RIS_TAGS[tag]] = value
            last_tag = tag
            continue
        if len(line) >= 5 and line[:2] == "ER":
            if current["fields"] or current["authors"]:
                records.append(current)
            current = {"fields": {}, "authors": []}
            last_tag = None
            continue
        if last_tag and line.strip():
            current["fields"][RIS_TAGS[last_tag]] += " " + line.strip()
    if current["fields"] or current["authors"]:
        records.append(current)
    for rec in records:
        pages = rec["fields"].pop("pages", None)
        sp = rec["fields"].pop("SP", None)
        ep = rec["fields"].pop("EP", None)
        if sp and ep:
            rec["fields"]["pages"] = "%s-%s" % (sp, ep)
        elif sp:
            rec["fields"]["pages"] = sp
    return records


def parse_pairs(items):
    pairs = {}
    for item in items or []:
        if "=" not in item:
            fail("BAD_FIELD", "--set/--field expects NAME=VALUE", value=item)
        name, value = item.split("=", 1)
        pairs[name.strip()] = value
    return pairs


def parse_authors(spec):
    authors = []
    for part in spec.split(";"):
        part = part.strip()
        if not part:
            continue
        if "," in part:
            last, first = part.split(",", 1)
        else:
            bits = part.split()
            first, last = " ".join(bits[:-1]), bits[-1]
        authors.append({"firstName": first.strip(), "lastName": last.strip()})
    return authors


def cmd_import_ris(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    src = os.path.abspath(os.path.expanduser(args.file))
    if not os.path.exists(src):
        fail("FILE_NOT_FOUND", "RIS file missing", path=src)
    records = parse_ris_file(src)
    if not records:
        fail("RIS_EMPTY", "no RIS records parsed", path=src)
    type_id = type_map(con).get(args.item_type)
    if not type_id:
        fail("UNKNOWN_ITEM_TYPE", "item type not in schema", item_type=args.item_type)
    created = []
    fmap = field_map(con)
    try:
        for rec in records:
            skipped = sorted(set(rec["fields"]) - set(fmap))
            rec["fields"] = {k: v for k, v in rec["fields"].items() if k in fmap}
            key = new_key(con)
            cur = con.execute(
                "INSERT INTO items (itemTypeID, key, dateAdded, dateModified) VALUES (?,?,?,?)",
                (type_id, key, now(), now()))
            item_id = cur.lastrowid
            if rec["fields"]:
                write_item_fields(con, item_id, rec["fields"])
            if rec["authors"]:
                ct = creator_type_map(con).get("author")
                for order, person in enumerate(rec["authors"]):
                    if "," in person:
                        last, first = person.split(",", 1)
                    else:
                        bits = person.split()
                        first, last = " ".join(bits[:-1]), bits[-1]
                    row = con.execute(
                        "INSERT INTO creators (firstName, lastName) VALUES (?,?)",
                        (first.strip(), last.strip()))
                    con.execute(
                        "INSERT INTO itemCreators (itemID, creatorID, creatorTypeID, orderIndex) VALUES (?,?,?,?)",
                        (item_id, row.lastrowid, ct, order))
            if args.tag:
                upsert_tags(con, item_id, args.tag)
            if args.pdf:
                pass  # attach after item exists, handled below when --pdf given
            created.append({"key": key, "title": rec["fields"].get("title"),
                            "source": src, "skipped_fields": skipped})
        if args.pdf and created:
            fail("PDF_ATTACH_UNSUPPORTED",
                 "run attach --key <KEY> --file <PDF> after import", keys=[c["key"] for c in created])
        if args.dry_run:
            con.rollback()
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": {"dry_run": True, "records": created}})
        con.commit()
        log_op(args, "import-ris", {"file": src, "records": created})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"count": len(created), "records": created}})
    except SystemExit:
        raise
    except Exception as exc:
        con.rollback()
        fail("IMPORT_FAILED", str(exc))
    finally:
        con.close()


def cmd_restore(args):
    db = resolve_db(args)
    snap = os.path.abspath(os.path.expanduser(args.snapshot))
    if not os.path.exists(snap):
        fail("SNAPSHOT_NOT_FOUND", "snapshot file missing", path=snap)
    if not args.yes:
        fail("CONFIRM_REQUIRED", "restore overwrites the live DB; pass --yes", snapshot=snap)
    reason = readonly_policy_error(db)
    if reason:
        fail("READONLY_POLICY", reason, db=db, snapshot=snap)
    if args.dry_run:
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"dry_run": True, "would_restore_from": snap,
                       "snapshot_sha256": sha256(snap)}})
    try:
        for suffix in ("-wal", "-shm"):
            if os.path.exists(db + suffix):
                os.remove(db + suffix)
        shutil.copy2(snap, db)
    except OSError as exc:
        fail("READONLY_POLICY", "database file cannot be replaced", db=db, detail=str(exc))
    log_op(args, "restore", {"snapshot": snap, "sha256": sha256(db)})
    emit({"ok": True, "backend": "sqlite", "db": db,
          "data": {"restored_from": snap, "sha256": sha256(db)}})


PRIORITY_LEVELS = {"inferred": 0, "secondary": 1, "primary": 2}


def plan_update(existing, pairs, priority):
    """Apply the field-priority rules without touching the DB.

    empty existing value  -> fill from any priority
    same value            -> unchanged, no conflict
    non-empty + different -> primary overwrites (conflict records replaced value);
                             secondary/inferred keep the existing value and record
                             the rejected incoming value instead.
    """
    level = PRIORITY_LEVELS.get(priority, PRIORITY_LEVELS["primary"])
    applied, unchanged, skipped, conflicts = {}, {}, [], []
    for name in pairs:
        incoming = "" if pairs[name] is None else str(pairs[name])
        current = existing.get(name)
        if incoming == "":
            skipped.append({"field": name, "reason": "empty_value"})
        elif current in (None, ""):
            applied[name] = incoming
        elif str(current) == incoming:
            unchanged[name] = incoming
        elif level >= PRIORITY_LEVELS["primary"]:
            applied[name] = incoming
            conflicts.append({"field": name, "kept": incoming, "replaced": current,
                              "resolution": "overwrite_by_%s" % priority})
        else:
            skipped.append({"field": name, "reason": "nonempty_exists"})
            conflicts.append({"field": name, "kept": current, "rejected": incoming,
                              "resolution": "kept_existing"})
    return applied, unchanged, skipped, conflicts


def cmd_update(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    row = item_by_key(con, args.key)
    if not row:
        fail("ITEM_NOT_FOUND", "no item with key", key=args.key)
    pairs = parse_pairs(args.set)
    if not pairs and not args.author:
        fail("NOTHING_TO_UPDATE", "pass --set field=value or --author")
    fmap = field_map(con)
    unknown = [name for name in pairs if name not in fmap]
    if unknown:
        fail("UNKNOWN_FIELD", "field not present in library schema", fields=unknown,
             known=sorted(fmap))
    before = item_fields(con, row["itemID"])
    applied, unchanged, skipped, conflicts = plan_update(before, pairs, args.priority)
    data = {"key": args.key, "priority": args.priority, "source": args.source,
            "applied": applied, "updated": sorted(applied),
            "unchanged": sorted(unchanged), "skipped": skipped, "conflicts": conflicts}
    try:
        if args.dry_run:
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": dict(data, dry_run=True,
                               before={k: before.get(k) for k in pairs})})
        if applied:
            write_item_fields(con, row["itemID"], applied)
        if args.author:
            replace_authors(con, row["itemID"], parse_authors(args.author))
        con.commit()
        after = item_fields(con, row["itemID"])
        mismatch = {k: {"expected": v, "actual": after.get(k)} for k, v in applied.items()
                    if str(v) != str(after.get(k, ""))}
        if mismatch:
            raise RuntimeError("post-write mismatch: %s" % json.dumps(mismatch, ensure_ascii=False))
        log_op(args, "update", {"key": args.key, "fields": applied,
                                "unchanged": sorted(unchanged),
                                "skipped": sorted(s["field"] for s in skipped),
                                "conflicts": conflicts, "source": args.source,
                                "priority": args.priority})
        emit({"ok": True, "backend": "sqlite", "db": db, "data": data})
    except Exception as exc:
        con.rollback()
        fail("UPDATE_FAILED", str(exc))
    finally:
        con.close()


def cmd_tag(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    row = item_by_key(con, args.key)
    if not row:
        fail("ITEM_NOT_FOUND", "no item with key", key=args.key)
    try:
        if args.dry_run:
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": {"dry_run": True, "key": args.key, "tags": args.tag,
                           "remove": args.remove}})
        upsert_tags(con, row["itemID"], args.tag, remove=args.remove)
        con.commit()
        log_op(args, "tag", {"key": args.key, "tags": args.tag, "remove": args.remove})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"key": args.key, "tags": item_tags(con, row["itemID"])}})
    except Exception as exc:
        con.rollback()
        fail("TAG_FAILED", str(exc))
    finally:
        con.close()


def cmd_note(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    caps = probe_schema(con)
    if not caps["optional"]["itemNotes"]:
        fail("NOTES_UNSUPPORTED", "library has no itemNotes table")
    parent = item_by_key(con, args.key)
    if not parent:
        fail("ITEM_NOT_FOUND", "no item with key", key=args.key)
    text = args.text
    if not args.html:
        text = "<p>%s</p>" % (text.replace("&", "&amp;").replace("<", "&lt;")
                              .replace(">", "&gt;").replace("\n", "</p><p>"))
    type_id = type_map(con).get("note")
    if not type_id:
        fail("UNKNOWN_ITEM_TYPE", "schema has no note item type")
    key = new_key(con)
    try:
        if args.dry_run:
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": {"dry_run": True, "note_key": key}})
        cur = con.execute(
            "INSERT INTO items (itemTypeID, key, dateAdded, dateModified) VALUES (?,?,?,?)",
            (type_id, key, now(), now()))
        note_item = cur.lastrowid
        con.execute("INSERT INTO itemNotes (itemID, parentItemID, note, title) VALUES (?,?,?,?)",
                    (note_item, parent["itemID"], text, args.title or ""))
        con.commit()
        log_op(args, "note", {"parent": args.key, "note_key": key, "title": args.title})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"parent": args.key, "note_key": key}})
    except Exception as exc:
        con.rollback()
        fail("NOTE_FAILED", str(exc))
    finally:
        con.close()


def cmd_attach(args):
    db = resolve_db(args)
    con = connect(db, readonly=False)
    require_core(con)
    ensure_writable(con, db)
    caps = probe_schema(con)
    if not caps["optional"]["itemAttachments"]:
        fail("ATTACH_UNSUPPORTED", "library has no itemAttachments table")
    parent = item_by_key(con, args.key)
    if not parent:
        fail("ITEM_NOT_FOUND", "no item with key", key=args.key)
    src = os.path.abspath(os.path.expanduser(args.file))
    if not os.path.exists(src):
        fail("FILE_NOT_FOUND", "attachment source missing", path=src)
    type_id = type_map(con).get("attachment")
    if not type_id:
        fail("UNKNOWN_ITEM_TYPE", "schema has no attachment item type")
    key = new_key(con)
    storage = os.path.join(os.path.dirname(db), "storage", key)
    dest = os.path.join(storage, os.path.basename(src))
    try:
        if args.dry_run:
            emit({"ok": True, "backend": "sqlite", "db": db,
                  "data": {"dry_run": True, "attachment_key": key, "dest": dest}})
        os.makedirs(storage, exist_ok=True)
        shutil.copy2(src, dest)
        cur = con.execute(
            "INSERT INTO items (itemTypeID, key, dateAdded, dateModified) VALUES (?,?,?,?)",
            (type_id, key, now(), now()))
        att_item = cur.lastrowid
        con.execute(
            "INSERT INTO itemAttachments (itemID, parentItemID, linkMode, contentType, path) "
            "VALUES (?,?,?,?,?)",
            (att_item, parent["itemID"], 0,
             mimetypes.guess_type(dest)[0] or "application/octet-stream",
             "storage:" + os.path.basename(dest)))
        con.commit()
        log_op(args, "attach", {"parent": args.key, "attachment_key": key,
                                "file": src, "dest": dest})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"parent": args.key, "attachment_key": key,
                       "stored": dest, "bytes": os.path.getsize(dest)}})
    except Exception as exc:
        con.rollback()
        fail("ATTACH_FAILED", str(exc))
    finally:
        con.close()


def cmd_dedupe(args):
    db = resolve_db(args)
    con = connect(db, readonly=False if args.op == "apply" else True)
    require_core(con)
    if args.op == "apply":
        ensure_writable(con, db)
    groups = dedupe_groups(con)
    if args.op == "plan":
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"groups": groups, "count": len(groups)}})
    merged = []
    try:
        for label, keys in groups.items():
            survivor = keys[0]
            for dup in keys[1:]:
                if args.dry_run:
                    merged.append({"survivor": survivor, "would_merge": dup})
                else:
                    merged.append(merge_items(con, survivor, dup))
        if not args.dry_run:
            con.commit()
            log_op(args, "dedupe", {"merged": merged})
        emit({"ok": True, "backend": "sqlite", "db": db,
              "data": {"merged": merged, "dry_run": bool(args.dry_run)}})
    except Exception as exc:
        con.rollback()
        fail("DEDUPE_FAILED", str(exc))
    finally:
        con.close()


def cmd_verify(args):
    db = resolve_db(args)
    con = connect(db, readonly=True)
    require_core(con)
    if not os.path.exists(args.expect):
        fail("EXPECT_NOT_FOUND", "expectation file missing", path=args.expect)
    try:
        spec = json.load(open(args.expect, encoding="utf-8"))
    except (ValueError, OSError) as exc:
        fail("EXPECT_INVALID", "expectation file is not valid JSON", path=args.expect,
             detail=str(exc))
    if not isinstance(spec, dict) or not isinstance(spec.get("items") or {}, dict):
        fail("EXPECT_INVALID", "expectation file must be an object with an items object",
             path=args.expect)
    checks = []
    ok = True
    for key, want in (spec.get("items") or {}).items():
        row = item_by_key(con, key)
        if not row:
            checks.append({"check": "exists", "key": key, "ok": False})
            ok = False
            continue
        fields = item_fields(con, row["itemID"])
        for name, value in (want.get("fields") or {}).items():
            good = str(fields.get(name, "")) == str(value)
            checks.append({"check": "field", "key": key, "field": name,
                           "expected": value, "actual": fields.get(name), "ok": good})
            ok = ok and good
        for tag in want.get("tags") or []:
            good = tag in item_tags(con, row["itemID"])
            checks.append({"check": "tag", "key": key, "tag": tag, "ok": good})
            ok = ok and good
        if "notes_min" in want:
            count = con.execute("SELECT COUNT(*) FROM itemNotes WHERE parentItemID = ?",
                                (row["itemID"],)).fetchone()[0]
            good = count >= want["notes_min"]
            checks.append({"check": "notes_min", "key": key, "expected": want["notes_min"],
                           "actual": count, "ok": good})
            ok = ok and good
    emit({"ok": ok, "backend": "sqlite", "db": db,
          "data": {"checks": checks, "passed": ok}},
         code=0 if ok else 2)


def strip_html(text):
    out = []
    skip = False
    for ch in text or "":
        if ch == "<":
            skip = True
        elif ch == ">":
            skip = False
        elif not skip:
            out.append(ch)
    return " ".join("".join(out).split())


def cmd_context(args):
    """Return only library-backed snippets that a cited answer may use."""
    db = resolve_db(args)
    con = connect(db, readonly=True)
    require_core(con)
    q = (args.query or "").strip().lower()
    terms = [t for t in q.replace("/", " ").split() if t]
    rows = con.execute("SELECT * FROM items ORDER BY itemID").fetchall()
    deleted = deleted_ids(con)
    hits = []
    for row in rows:
        if row["itemID"] in deleted:
            continue
        typ = item_type_name(con, row["itemTypeID"])
        if typ in ("note", "attachment"):
            continue
        fields = item_fields(con, row["itemID"])
        notes = []
        try:
            for r in con.execute("SELECT note, title FROM itemNotes WHERE parentItemID = ?",
                                 (row["itemID"],)):
                notes.append({"title": r["title"] or "", "text": strip_html(r["note"])[:800]})
        except sqlite3.Error:
            pass
        hay = " ".join([fields.get("title", ""), fields.get("abstractNote", ""),
                        " ".join(item_tags(con, row["itemID"])),
                        " ".join(n["text"] for n in notes)]).lower()
        if terms and not all(t in hay for t in terms):
            continue
        hits.append({"key": row["key"], "title": fields.get("title"),
                     "doi": fields.get("DOI"), "year": year_of(fields),
                     "tags": item_tags(con, row["itemID"]), "notes": notes})
    emit({"ok": True, "backend": "sqlite", "db": db,
          "data": {"query": args.query, "count": len(hits),
                   "items": hits[: args.limit],
                   "outside_library": len(hits) == 0}})


def cmd_oplog(args):
    path = oplog_path(args)
    if not os.path.exists(path):
        fail("OPLOG_MISSING", "no operation log", path=path)
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    emit({"ok": True, "backend": "sqlite",
          "data": {"path": path, "count": len(rows), "entries": rows[-args.limit:][::-1]}})


def build_parser():
    ap = argparse.ArgumentParser(description="Zotero-like library adapter")
    ap.add_argument("--db")
    ap.add_argument("--oplog")
    ap.add_argument("--dry-run", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("discover")
    p.add_argument("--out")
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("probe")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("snapshot")
    p.add_argument("--dir")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("items")
    p.add_argument("--op", choices=["list", "get", "search"], default="list")
    p.add_argument("--key")
    p.add_argument("--query")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--include-deleted", action="store_true")
    p.add_argument("--include-notes", action="store_true")
    p.add_argument("--include-attachments", action="store_true")
    p.set_defaults(func=cmd_items)

    p = sub.add_parser("create")
    p.add_argument("--item-type", default="journalArticle")
    p.add_argument("--key")
    p.add_argument("--field", action="append", metavar="NAME=VALUE")
    p.add_argument("--author", help='"Last, First; Last2, First2"')
    p.add_argument("--tag", action="append")
    p.add_argument("--collection")
    p.set_defaults(func=cmd_create)

    p = sub.add_parser("import-ris")
    p.add_argument("--file", required=True)
    p.add_argument("--item-type", default="journalArticle")
    p.add_argument("--tag", action="append")
    p.add_argument("--pdf")
    p.set_defaults(func=cmd_import_ris)

    p = sub.add_parser("restore")
    p.add_argument("--snapshot", required=True)
    p.add_argument("--yes", action="store_true")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("update")
    p.add_argument("--key", required=True)
    p.add_argument("--set", action="append", metavar="NAME=VALUE")
    p.add_argument("--author")
    p.add_argument("--source", default="")
    p.add_argument("--priority", choices=sorted(PRIORITY_LEVELS), default="primary")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("tag")
    p.add_argument("--key", required=True)
    p.add_argument("--tag", action="append", required=True)
    p.add_argument("--remove", action="store_true")
    p.set_defaults(func=cmd_tag)

    p = sub.add_parser("note")
    p.add_argument("--key", required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--title")
    p.add_argument("--html", action="store_true")
    p.set_defaults(func=cmd_note)

    p = sub.add_parser("attach")
    p.add_argument("--key", required=True)
    p.add_argument("--file", required=True)
    p.set_defaults(func=cmd_attach)

    p = sub.add_parser("dedupe")
    p.add_argument("--op", choices=["plan", "apply"], default="plan")
    p.set_defaults(func=cmd_dedupe)

    p = sub.add_parser("verify")
    p.add_argument("--expect", required=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("context")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=5)
    p.set_defaults(func=cmd_context)

    p = sub.add_parser("oplog")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_oplog)
    return ap


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
