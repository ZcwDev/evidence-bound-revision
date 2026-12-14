#!/usr/bin/env python3
"""Create a tiny demo library so reviewers can run the skill without materials.

This is example data only; it is not a formal test case.
Usage: python3 examples/make_demo_library.py --out /tmp/demo/zotero.sqlite
"""
import argparse
import os
import sqlite3

SCHEMA = """
CREATE TABLE itemTypes (itemTypeID INTEGER PRIMARY KEY, typeName TEXT UNIQUE);
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT UNIQUE);
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INTEGER, key TEXT UNIQUE,
  dateAdded TEXT, dateModified TEXT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
CREATE TABLE itemData (itemID INTEGER, fieldID INTEGER, valueID INTEGER,
  PRIMARY KEY (itemID, fieldID));
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT);
CREATE TABLE creatorTypes (creatorTypeID INTEGER PRIMARY KEY, creatorType TEXT UNIQUE);
CREATE TABLE itemCreators (itemID INTEGER, creatorID INTEGER, creatorTypeID INTEGER,
  orderIndex INTEGER, PRIMARY KEY (itemID, creatorID, creatorTypeID, orderIndex));
CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE itemTags (itemID INTEGER, tagID INTEGER, PRIMARY KEY (itemID, tagID));
CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, parentItemID INTEGER, note TEXT, title TEXT);
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INTEGER,
  linkMode INTEGER, contentType TEXT, path TEXT);
CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT,
  parentCollectionID INTEGER, key TEXT UNIQUE);
CREATE TABLE collectionItems (collectionID INTEGER, itemID INTEGER, orderIndex INTEGER,
  PRIMARY KEY (collectionID, itemID));
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY, dateDeleted TEXT);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    if os.path.exists(args.out):
        os.remove(args.out)
    con = sqlite3.connect(args.out)
    cur = con.cursor()
    cur.executescript(SCHEMA)
    cur.executemany("INSERT INTO itemTypes VALUES (?,?)",
                    [(1, "journalArticle"), (3, "note"), (4, "attachment")])
    cur.executemany("INSERT INTO fields VALUES (?,?)",
                    [(1, "title"), (2, "DOI"), (3, "date"), (4, "publicationTitle")])
    cur.executemany("INSERT INTO creatorTypes VALUES (?,?)", [(1, "author")])

    def add(key, title, doi=None, journal=None, tag=None):
        cur.execute("INSERT INTO items (itemTypeID,key,dateAdded,dateModified) VALUES (1,?,datetime('now'),datetime('now'))", (key,))
        item = cur.lastrowid
        for fid, value in ((1, title), (2, doi), (4, journal)):
            if value:
                cur.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
                cur.execute("INSERT INTO itemData VALUES (?,?,?)", (item, fid, cur.lastrowid))
        if tag:
            cur.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag,))
            cur.execute("INSERT INTO itemTags (itemID,tagID) VALUES (?,?)",
                        (item, cur.execute("SELECT tagID FROM tags WHERE name=?", (tag,)).fetchone()[0]))
        return item

    add("DEMO0001", "Deep potential molecular dynamics", "10.1103/PhysRevLett.120.145301",
        "Physical Review Letters", "DPA")
    add("DEMO0002", "Deep potential molecular dynamics (duplicate)",
        "10.1103/PhysRevLett.120.145301", "Physical Review Letters", "MD")
    add("DEMO0003", "Machine-learned interatomic potentials", None,
        "npj Computational Materials", "GNN")
    con.commit()
    con.close()
    print(args.out)


if __name__ == "__main__":
    main()
