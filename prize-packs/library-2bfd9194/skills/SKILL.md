---
name: research-archive
description: Audit, organize, deduplicate, normalize BibTeX/CSL-JSON metadata, verify, query, and recover local scientific file libraries with SHA-256 provenance, metadata-priority canonical selection, cross-version/lifecycle lineage, self-contained recovery handoffs, and honest failure reporting.
---

# 科研资料库与文件管理 (Research Archive & Library Repair)

本 Skill 仅依赖 Python 3.9+ 标准库，安装路径固定为 `/skills/weekly-skill/`（工具：`/skills/weekly-skill/archive.py`、`/skills/weekly-skill/handoff.py`、`/skills/weekly-skill/paths.py`、`/skills/weekly-skill/bibmeta.py`、`/skills/weekly-skill/scripts/library_verify.py`）。

## 1. 盘点输入与严守工单契约

1. 先读取 `/input/case.json`、`task.md` 及实际材料目录，逐项确认目录规范、元数据字段、权限限制、检索/恢复任务，并**原样遵循案例原生 `output_contract` 字段名与结构**（不得用外部自造字段覆盖原契约）。
2. 运行真实盘点，获取全部文件的字节大小、UTC mtime、SHA-256、按哈希分组的精确重复、同名异哈希冲突及不可读/符号链接异常（绝不静默跳过）：
   `python3 /skills/weekly-skill/scripts/library_verify.py inventory --root SOURCE --output /app/work/inventory.json`
3. 事实边界：仅以实际可读文件、工单与伴随注记为依据。**严禁**凭文件名猜造元数据，也**严禁**虚构私有 Zotero 状态、未提供的原始 PDF、出版商修订历史、DOI 或年份；缺失字段留空并在 `uncertainties` 中说明。

## 2. 元数据治理、规范文件优选与跨版本归档

1. 将经真实文件或注记证实的字段写入 UTF-8 JSON（键为源相对路径；组织字段 `project`/`type` 默认 `unclassified`；数值版本写 `group` + 正整数 `version`；学术生命周期写 `stage` ∈ `{draft,preprint,published,erratum,corrigendum,retraction}` 或显式 `published_version_of`/`erratum_of`/`retraction_of`；附件/批注写 `attachment_of`/`annotation_of`/`supplement_of`；规范路径标 `"canonical": true`，别名标 `"alias_of"`，明确替代标 `"supersedes"` 并保留 `metadata_origin`；**凡缺失/不可达文件须将 `missing_or_failed`/`unavailable_declarations` 同步写入 `META.json` 传入 `archive.py`，确保内部 `archive/result.json` 与顶层 `result.json` 状态严格一致，同报 `status: "partial"` 与 `issues >= 1`**）。
2. 如工单涉及文献元数据整理或导出 BibTeX / CSL-JSON，运行规范化与防伪造校验（标准化作者姓名、规范化 DOI/arXiv/PMID、保护标题缩写如 `{DNA}`/`{LLM}`，缺失字段绝不补造）：
   `python3 /skills/weekly-skill/scripts/library_verify.py normalize-meta --input META.json --bibtex /app/output/library.bib --csl /app/output/library.csl.json`
3. 运行可逆、无损归档（`NEW_DEST` 必须在 `SOURCE` 之外且尚不存在，源文件原地保留；当 `NEW_DEST` 末段名为 `archive` 时自动避免 `archive/archive/` 嵌套）：
   `python3 /skills/weekly-skill/archive.py SOURCE NEW_DEST --metadata META.json`
   - **真落盘 SHA-256 去重与规范优选**：每个唯一 SHA-256 仅落盘 1 份规范文件，元数据/版本注记声明的规范路径始终优先于别名；其余字节相同别名记入 `deduplicated`（含 `canonical`、`canonical_destination`、`sha256`）与 `versions[].aliases`。**任何具有独立 SHA-256 的附件、补充材料或批注绝不丢失**。
   - **统一版本词表与生命周期链**：`NEW_DEST/result.json` 与 `/app/output/result.json` 的数值版本边统一使用 `"supersedes"`（显式声明）或 `"observed_version_order"`（仅凭序号推断），零词表漂移；学术跨版本关系记录于 `lifecycle_links`，附件/批注记录于 `attachments`。
   - **内容差异与缺口判定**：仅以 SHA-256 相同判精确重复，同名异哈希绝不覆盖；逐对读取可解析文本给出差异依据，二进制仅报哈希与大小差异；`intervening_range` 非空表示中间版本未观察，另查 `unavailable_declarations`，绝不凭版本号推断审批或权限。
   - **独立完整性清单**：归档根目录自动生成标准 `SHA256SUMS.txt`；异常须记录具体路径、原因与自包含恢复步骤。
4. **自包含 `recovery_steps` 规则**：交付结果中的 `recovery_steps` 及各条目 `recovery`/`recovery_step` 必须面向接收方完全自包含（如 `shasum -a 256 -c SHA256SUMS.txt` 或 `sha256sum -c SHA256SUMS.txt` 与文件级移交步骤），**严禁**引用未随 `/app/output/` 打包的 Skill 脚本路径。

## 3. 索引投影、检索问答与受控恢复

1. `NEW_DEST/result.json` 是逐文件索引；按工单补齐权限证据，如要求特定交付目录树则从已校验归档投影到 `/app/output` 并复核 SHA-256。
2. 项目投影与全文检索（结果附已去重 `aliases` 与行号证据；`unsearched` 标明需专用阅读器的二进制/PDF/Office/图像文件，零命中不足以判无证据）：
   - `python3 /skills/weekly-skill/handoff.py ARCHIVE query --project PROJECT`
   - `python3 /skills/weekly-skill/handoff.py ARCHIVE query --text TERM`
3. 受控恢复（POSIX `dir_fd` + `O_NOFOLLOW` + 硬链接排他发布，拒绝符号链接、越界与覆盖；如需保护独占恢复根既有父目录 `mtime`，加 `--preserve-dir-mtime` 并复读验证）：
   - `python3 /skills/weekly-skill/handoff.py ARCHIVE restore SOURCE_REL EXISTING_RECOVERY_ROOT TARGET_REL`

## 4. 交付前核验（默认非阻塞，精准捕捉真错）

写入 `/app/output/result.json`（保留原始 `case_id`、全部原生 `output_contract` 字段、`/input/...` 来源证据、`uncertainties` 与自包含 `recovery_steps`）后，依次运行：

1. 归档完整性、防丢唯一文件、防去重复写、防 `archive/archive/` 嵌套、防伪造 DOI/年份与 `SHA256SUMS.txt` 校验：
   `python3 /skills/weekly-skill/scripts/library_verify.py verify-archive --manifest ARCHIVE/result.json --archive-root ARCHIVE --source-root SOURCE`
   （如环境提供 `shasum`，在 `ARCHIVE` 目录下执行 `shasum -a 256 -c SHA256SUMS.txt` 做独立交叉核验。）
2. 最终交付契约、诚实状态（存在任何 `failed`/`errors`/`issues`/未解决 `conflicts` 时 `status` 必须为 `partial`）、自包含恢复步骤与跨清单一致校验：
   `python3 /skills/weekly-skill/scripts/library_verify.py verify-result --result /app/output/result.json --archive-manifest ARCHIVE/result.json --case /input/case.json`
   （两项核验默认返回退出码 `0` 并在 JSON 中报告 `valid`/`errors`/`warnings`，可加 `--strict` 强制非零退出；若 `errors` 非空，须先修复真错再交付。）

详细说明、自查清单与示例见 `/skills/weekly-skill/README.md`、`/skills/weekly-skill/references/scorecard.md` 与 `/skills/weekly-skill/example/`。
