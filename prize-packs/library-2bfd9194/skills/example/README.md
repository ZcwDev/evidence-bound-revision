# Minimal Synthetic Example (示例说明)

> **Notice**: All files under `example/` are synthetic interface demonstrations only. They are NOT formal evaluation cases or pre-computed answers.

## Contents

- `source_files/实验记录_v1.txt`: UTF-8 Chinese filename sample (version 1).
- `source_files/实验记录_v2.txt`: UTF-8 Chinese filename sample (version 2, supersedes v1).
- `source_files/alias_copy.txt`: Exact byte-for-byte duplicate of `实验记录_v1.txt` under a different filename.
- `metadata.json`: Synthetic metadata mapping declaring `project`, `type`, `group`, `version`, `supersedes`, and `alias_of`.
- `sample_result.json`: Synthetic final result demonstrating the `verify-result` contract.

## End-to-End Walkthrough

```bash
# 1. Inventory source files (hashes, exact duplicates, filename conflicts)
python3 /skills/weekly-skill/scripts/library_verify.py inventory --root /skills/weekly-skill/example/source_files

# 2. Archive into a new temporary directory
python3 /skills/weekly-skill/archive.py /skills/weekly-skill/example/source_files /tmp/demo_library_archive --metadata /skills/weekly-skill/example/metadata.json

# 3. Verify archive integrity, no silent drops, and acyclic/non-dangling version lineage
python3 /skills/weekly-skill/scripts/library_verify.py verify-archive \
  --manifest /tmp/demo_library_archive/result.json \
  --archive-root /tmp/demo_library_archive \
  --source-root /skills/weekly-skill/example/source_files

# 4. Query archived text
python3 /skills/weekly-skill/handoff.py /tmp/demo_library_archive query --text "校准参数"

# 5. Validate sample result.json schema and honesty rules
python3 /skills/weekly-skill/scripts/library_verify.py verify-result --result /skills/weekly-skill/example/sample_result.json
```
