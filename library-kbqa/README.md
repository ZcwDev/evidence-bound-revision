# Scientific Knowledge Base QA & Library Audit Skill (`scientific-kb-qa-audit`)

A lightweight, deterministic Skill package for **科研知识库问答（科研资料管理：整理文件，也保留版本关系）**. It combines an actionable Agent workflow (`SKILL.md`) with a zero-dependency Python 3 standard-library auditing CLI (`scripts/kb_qa_audit.py`).

## What This Skill Solves

In multi-file scientific knowledge bases (containing mixed formats, UTF-8/Chinese filenames, duplicates, historical versions, aliases, administrative notes, and occasional missing/unreadable files), unguided agents frequently:
- hallucinate or paraphrase citations that do not match the actual file or line range,
- silently overwrite or merge conflicting document versions, or
- guess answers from prior knowledge and report `completed` when key sources are missing.

This Skill enforces deterministic inventory, verbatim quote + locator verification, version/conflict surfacing, and honest `partial` / `insufficient_evidence` status gating.

## Package Layout

```text
submission/
├── SKILL.md                   # Agent instructions & Harbor runtime workflow
├── README.md                  # Usage, CLI reference, boundaries & self-check
├── scripts/
│   └── kb_qa_audit.py         # Pure Python 3 stdlib CLI (index-kb, verify-answers, verify-result)
├── references/
│   └── scorecard.md           # 6-dimension library & QA verification scorecard
└── example/                   # Clearly labeled SYNTHETIC example (not formal test cases)
    ├── README.md
    ├── kb/
    │   ├── protocol_v1.md
    │   ├── protocol_v2.md
    │   └── 实验记录_温度校准.md
    ├── sample_answers.json
    └── sample_result.json
```

## Requirements & Installation

- **Runtime:** Python 3.9+ (standard library only; no `pip install` or network access required).
- **Encoding:** UTF-8 throughout, with full support for Chinese/Unicode filenames and text fallback (`utf-8`, `utf-8-sig`, `gb18030`, `latin-1`).
- **Symlinks:** Skipped by default during indexing to prevent cyclic or out-of-scope traversal and logged honestly in `unreadable_files`.

## CLI Reference (`scripts/kb_qa_audit.py`)

### 1. `index-kb`
Inventories and indexes all files under `--root`, outputting SHA-256 digests, POSIX permissions, directory hierarchy, duplicate groups, version/alias groups, section/line indices, and unreadable/skipped files.

```bash
python3 scripts/kb_qa_audit.py index-kb --root <KB_DIR> --output /app/work/kb_index.json
```

### 2. `verify-answers`
Verifies every cited file exists under `--kb-root`, validates line locators and verbatim quotes against actual file contents, rejects ungrounded answers, enforces gap explanations on `insufficient_evidence` items, and checks that divergent version siblings are explicitly surfaced.

```bash
python3 scripts/kb_qa_audit.py verify-answers \
  --answers /app/work/answers.json \
  --kb-root <KB_DIR> \
  --output /app/work/answers_audit.json
```

### 3. `verify-result`
Validates `/app/output/result.json` for `case_id`, `status`, `sources`, and `uncertainties`, and enforces that `status` cannot be `completed` when any QA item is `partial`/`insufficient_evidence`/`conflict`, any referenced source is missing/unreadable, or any blocking uncertainty is present.

```bash
python3 scripts/kb_qa_audit.py verify-result \
  --result /app/output/result.json \
  --kb-root <KB_DIR> \
  --output /app/work/result_audit.json
```

## Scope, Limitations & Failure Handling

- **Binary files & scanned PDFs:** `kb_qa_audit.py` hashes and records binary files (including `.pdf`, `.docx`, `.xlsx`) without fabricating text. When a PDF is present, the Agent should inspect it with an authorized local parser (e.g., `pdftotext` or `pypdf`) if available; if no extractable text layer exists, log the limitation honestly in `uncertainties` and `recovery_records`.
- **No external credentials or private accounts:** Never invent missing original PDFs, private Zotero accounts, or publisher revisions.
- **Self-check:** Run the synthetic example end-to-end:
  ```bash
  python3 scripts/kb_qa_audit.py index-kb --root example/kb
  python3 scripts/kb_qa_audit.py verify-answers --answers example/sample_answers.json --kb-root example/kb
  python3 scripts/kb_qa_audit.py verify-result --result example/sample_result.json --kb-root example/kb
  ```
