"""Tests for clean_table.py v2 — each named after a platform-review finding or an invariant.

Run:  python3 -m unittest discover -s tests -p 'test_*.py' -v
"""
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SCRIPT = os.path.join(PKG, "scripts", "clean_table.py")
CASE = os.path.join(PKG, "example", "case-01")
RAW, DICT, WO = (os.path.join(CASE, f) for f in ("raw.csv", "dictionary.json", "workorder.md"))


def run(*args, cwd=None):
    p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


class Base(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="cleanv2-")
        self.rc, self.so, self.se = run("clean", "--raw", RAW, "--dictionary", DICT, "--workorder", WO, "--out", self.out)

    def tearDown(self):
        shutil.rmtree(self.out, ignore_errors=True)

    def rows(self):
        with open(os.path.join(self.out, "cleaned.csv"), encoding="utf-8") as fh:
            return list(csv.reader(fh))

    def report(self):
        return json.load(open(os.path.join(self.out, "quality_report.json"), encoding="utf-8"))

    def status_of(self, sample_id):
        hdr, *body = self.rows()
        return {r[0]: r for r in body}[sample_id][hdr.index("conc_status")]


class ReviewFindings(Base):
    """The six findings the platform review listed for v1 (rule-driven-table-cleaning)."""

    def test_R1_header_unit_follows_conversion(self):
        hdr = self.rows()[0]
        self.assertIn("conc (mg/L)", hdr)
        self.assertNotIn("conc (ug/mL)", hdr)
        self.assertIn("unit_after", hdr)

    def test_R2_censored_semantics_not_collapsed(self):
        self.assertEqual(self.status_of("s-005").split("|")[0], "below_lod")
        self.assertEqual(self.status_of("s-006").split("|")[0], "above_limit")
        self.assertEqual(self.status_of("s-009").split("|")[0], "not_detected")
        self.assertEqual(self.status_of("s-003").split("|")[0], "true_zero")
        self.assertEqual(self.status_of("s-004").split("|")[0], "entry_missing")
        body = {r[0]: r for r in self.rows()[1:]}
        self.assertEqual(body["s-005"][3], "<0.05")  # relation + bound preserved verbatim

    def test_R3_qc_runs_after_conversion(self):
        # conc was converted (ug/mL -> mg/L) AND still QC-checked: 2400 > 1000 is flagged
        self.assertIn("qc_violation", self.status_of("s-008"))
        self.assertEqual(self.report()["qc_violations"]["conc"], 1)

    def test_R4_mdy_date_parsed_and_unparsed_flagged(self):
        body = {r[0]: r for r in self.rows()[1:]}
        self.assertEqual(body["s-003"][2], "2024-03-11")
        self.assertEqual(self.report()["dates_unparsed"], 0)

    def test_R5_small_sample_outlier_method_declared(self):
        m = self.report()["outliers"]["conc"]
        self.assertTrue(m["method"].startswith("small_sample"))
        self.assertIn(10, m["flagged"])  # 2400 flagged via physical bound + notes keyword

    def test_R6_selfcheck_catches_each_injected_defect(self):
        self.rc_, self.so_, _ = run("selfcheck", "--raw", RAW, "--dictionary", DICT, "--out", self.out)
        self.assertEqual(self.rc_, 0, self.so_)
        expected = {"header_unit": "header_unit_not_updated", "collapse_censored": "report_mismatch",
                    "skip_qc": "qc_skipped_or_misreported", "date_unflagged": "unparsed_date_unflagged",
                    "report_mismatch": "report_mismatch", "drop_row": "row_conservation"}
        for defect, code in expected.items():
            tgt = os.path.join(self.out, "inj-" + defect)
            run("inject", "--out", self.out, "--defect", defect, "--target", tgt)
            rc, so, _ = run("selfcheck", "--raw", RAW, "--dictionary", DICT, "--out", tgt)
            self.assertEqual(rc, 1, f"{defect} was not caught")
            self.assertIn(code, so, f"{defect}: wrong error code\n{so}")


class Invariants(Base):
    def test_row_conservation(self):
        a = self.report()["row_accounting"]
        self.assertTrue(a["conservation_ok"])
        self.assertEqual(a["raw_rows"], a["kept_rows"] + a["dropped_rows"] + a["quarantined_rows"])

    def test_near_duplicate_dropped_and_conflict_quarantined(self):
        body = {r[0]: r for r in self.rows()[1:]}
        self.assertNotIn("s-001x", body)
        self.assertEqual(body["s-001"][1], "1")            # near-dup (whitespace/case) merged into s-001
        self.assertEqual(body["s-002"][1], "2")            # conflicting dup: larger run_id kept
        q = list(csv.DictReader(open(os.path.join(self.out, "quarantined.csv"), encoding="utf-8")))
        self.assertEqual({x["reason"] for x in q}, {"ragged_record", "duplicate_conflict"})

    def test_report_numbers_rederived_from_tables(self):
        rep = self.report()
        hdr, *body = self.rows()
        si = hdr.index("conc_status")
        self.assertEqual(rep["missing_by_column"]["conc"], sum(r[si].split("|")[0] in ("entry_missing", "not_detected", "invalid_token") for r in body))

    def test_deterministic_outputs(self):
        out2 = tempfile.mkdtemp(prefix="cleanv2-")
        try:
            run("clean", "--raw", RAW, "--dictionary", DICT, "--workorder", WO, "--out", out2)
            for f in ("cleaned.csv", "quarantined.csv", "change_log.jsonl", "rules.json", "quality_report.json"):
                h1 = hashlib.sha256(open(os.path.join(self.out, f), "rb").read()).hexdigest()
                h2 = hashlib.sha256(open(os.path.join(out2, f), "rb").read()).hexdigest()
                self.assertEqual(h1, h2, f)
        finally:
            shutil.rmtree(out2, ignore_errors=True)

    def test_gb18030_input_decoded_and_declared(self):
        res = json.load(open(os.path.join(self.out, "result.json"), encoding="utf-8"))
        body = {r[0]: r for r in self.rows()[1:]}
        self.assertEqual(body["s-010"][5], "正常")  # non-ASCII note survived
        self.assertEqual(res["sources"][0]["sha256"], hashlib.sha256(open(RAW, "rb").read()).hexdigest())

    def test_deliverables_have_no_paths_or_work_refs(self):
        for f in ("quality_report.json", "result.json"):
            t = open(os.path.join(self.out, f), encoding="utf-8").read()
            self.assertNotIn("/app/work", t)
            self.assertNotIn("/Users/", t)

    def test_change_log_is_reversible(self):
        log = [json.loads(l) for l in open(os.path.join(self.out, "change_log.jsonl"), encoding="utf-8") if l.strip()]
        conv = [e for e in log if e["action"] == "convert"]
        self.assertTrue(conv)
        for e in conv:  # before/after/unit rule id present -> reversible
            self.assertTrue(e["before"] and e["after"] and e["rule_id"].startswith("R"))

    def test_source_untouched(self):
        before = hashlib.sha256(open(RAW, "rb").read()).hexdigest()
        run("clean", "--raw", RAW, "--dictionary", DICT, "--workorder", WO, "--out", tempfile.mkdtemp())
        self.assertEqual(hashlib.sha256(open(RAW, "rb").read()).hexdigest(), before)


class Robustness(unittest.TestCase):
    def test_missing_file_is_input_error(self):
        rc, _, se = run("clean", "--raw", "/nonexistent.csv", "--dictionary", DICT, "--workorder", WO, "--out", tempfile.mkdtemp())
        self.assertEqual(rc, 2)
        self.assertIn("input error", se)

    def test_empty_table_completes_with_zero_rows(self):
        d = tempfile.mkdtemp()
        raw = os.path.join(d, "empty.csv")
        open(raw, "w", encoding="utf-8").write("sample_id,run_id,collected_date,conc (ug/mL),temp_C,notes\n")
        out = os.path.join(d, "out")
        rc, so, _ = run("clean", "--raw", raw, "--dictionary", DICT, "--workorder", WO, "--out", out)
        self.assertEqual(rc, 0, so)
        self.assertEqual(json.load(open(os.path.join(out, "result.json")))["row_accounting"]["kept_rows"], 0)


if __name__ == "__main__":
    unittest.main()
