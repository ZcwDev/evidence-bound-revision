#!/usr/bin/env python3
"""Real-scenario check for a document-reading skill: feed it a lab safety rule exported as .docx and a
GB18030-encoded meeting note — the two input formats reviewers found unsupported in same-topic works —
and require both to come out readable. Exit 0 when both are readable.

Usage: python3 real_scenario_check.py <skill_script> <index_command...>
  e.g. python3 real_scenario_check.py skills/scripts/kb_qa_audit.py index-kb --root {root} --output {out}
The placeholder {root} gets the fixture dir and {out} the index JSON path.
"""
import json, os, subprocess, sys, tempfile, zipfile

DOC = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
       '<w:p><w:r><w:t>实验室安全管理规定</w:t></w:r></w:p>'
       '<w:p><w:r><w:t>离心转速为 13000 rpm。</w:t></w:r></w:p></w:body></w:document>')
CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')


def main():
    script = sys.argv[1]; tmpl = sys.argv[2:]
    root = tempfile.mkdtemp(prefix="real-scenario-"); os.makedirs(f"{root}/corpus")
    with zipfile.ZipFile(f"{root}/corpus/安全规定.docx", "w") as z:
        z.writestr("[Content_Types].xml", CT); z.writestr("word/document.xml", DOC)
    open(f"{root}/corpus/组会记录.txt", "wb").write("LiCl 沉淀改为 2 h。".encode("gb18030"))
    out = f"{root}/index.json"
    cmd = [a.replace("{root}", root).replace("{out}", out) for a in tmpl]
    p = subprocess.run([sys.executable, script] + cmd, capture_output=True, text=True)
    try:
        d = json.load(open(out, encoding="utf-8"))
    except Exception:
        print(f"FAIL  index command produced no JSON (exit {p.returncode}): {p.stderr[-200:]}"); return 1
    files = [x for x in d.get("files", []) if str(x.get("path", "")).startswith("corpus/")]
    def status(x):
        return x.get("status") or ("readable" if x.get("readable_text") else "?")
    rows = [(x.get("path"), status(x)) for x in files]
    for r in rows:
        print("   ", r)
    ok = len(rows) == 2 and all(s == "readable" for _, s in rows)
    print("PASS  .docx and GB18030 .txt both readable" if ok else "FAIL  real-scenario formats not readable")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
