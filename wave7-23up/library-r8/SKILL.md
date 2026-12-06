---
name: research-archive
description: Audit, organize, verify, query, and recover local scientific file libraries with SHA-256 provenance, metadata-priority deduplication, unified version/alias lineage, self-contained recovery handoffs, and honest failure reporting. Use for research library repair, transfer manifests, and reproducible archive handoffs.
---

# 科研资料库与文件管理 (Research Archive & Library Repair)

本 Skill 面向科研资料盘点、按约定目录落库、元数据与版本链维护、检索问答及受控恢复，全部工具仅依赖 Python 3.9+ 标准库（`archive.py`、`handoff.py`、`paths.py`、`scripts/library_verify.py`）。

## 1. 读取工单与真实盘点（不静默跳过）

1. 读取 `/input/case.json`、`task.md` 及实际材料目录，逐项列出工单要求的目录规范、元数据字段、权限限制、检索/恢复任务与 `output_contract`。
2. 先运行盘点校验脚本，获取所有真实文件的字节大小、mtime、SHA-256、按哈希分组的精确重复、同名异哈希潜在版本冲突，以及不可读/符号链接异常：
   `python3 scripts/library_verify.py inventory --root SOURCE --output /app/work/inventory.json`
3. 事实边界：仅以实际可读文件、工单说明与用户提供的伴随记录为依据。**严禁**凭文件名猜造元数据，也**严禁**虚构私有 Zotero 账号、未提供的原始 PDF、出版商修订历史或语义金标准答案；缺失或无法证实的字段留空并在 `uncertainties` 中说明。

## 2. 元数据映射、规范文件优选与统一版本链

1. 将经文档、版本注记或工单证实的字段写入 UTF-8 JSON（键为源相对路径，值为字段对象；组织字段 `project`、`type` 默认 `unclassified`；版本字段 `group` 与正整数 `version`；经版本注记或工单确认的规范路径标记 `"canonical": true`，已知别名标记 `"alias_of": "<canonical_path>"`；明确替代关系写 `"supersedes"` 并附字段出处 `metadata_origin`）。
2. 运行归档脚本（`NEW_DEST` 必须在 `SOURCE` 之外且尚不存在，源文件原地保留；当 `NEW_DEST` 末段名为 `archive` 时不产生嵌套 `archive/archive/`）：
   `python3 archive.py SOURCE NEW_DEST --metadata METADATA.json`
   - **规范文件优选与真落盘去重**：`archive.py` 先盘点后优选，每个唯一 SHA-256 仅在磁盘写入 1 份规范文件；元数据/版本注记声明的规范路径（`canonical: true`、`alias_of` 目标、版本注记出处或匹配 `group` 名）**始终优先于任意别名文件**，其余字节相同的别名写入 `deduplicated`（附 `canonical`、`canonical_destination`、`sha256`）与 `versions[].aliases`。
   - **统一版本边词表**：`archive/result.json` 与顶层 `/app/output/result.json` 必须使用完全一致的二元 `relation` 词表——仅当元数据显式声明 `supersedes` 时用 `"supersedes"`，仅凭数字 `version` 顺序推断时用 `"observed_version_order"`，严禁两处清单出现词表漂移，也不得凭版本序号自行推断审批或权限。
   - **独立校验与计数一致**：归档根目录生成标准 `SHA256SUMS.txt`；汇总 `/app/output/result.json` 时直接复用 `NEW_DEST/result.json` 的 `counts`/`files`/`deduplicated` 与版本边 `relation`。
3. 内容与异常判定规则：
   - **仅以字节 SHA-256 完全相同**判为精确重复/别名；同名不同哈希须作为版本冲突或版本链核查，绝不覆盖。
   - 对比版本差异时逐对读取可解析文本并给出依据；无解析能力的二进制文件仅报告哈希与大小不同。`intervening_range` 非空表示中间版本未观察，另查 `unavailable_declarations`。
   - 遇到同版本号异内容、缺失目标、不可读目录/文件或符号链接，必须在 `issues`/`skipped`/`failed` 中记录具体路径、原因与**自包含恢复步骤**。
4. **自包含 `recovery_steps` 规则**：`/app/output/result.json` 中的 `recovery_steps` 及各条目 `recovery`/`recovery_step` 必须面向交付接收方完全自包含——使用标准系统命令（如在归档目录执行 `shasum -a 256 -c SHA256SUMS.txt` 或 `sha256sum -c SHA256SUMS.txt`）与具体文件级核对/移交步骤，**严禁**引用未随 `/app/output/` 一同打包的外部相对脚本路径（如 `scripts/library_verify.py`、`archive.py`、`handoff.py`）。

## 3. 索引检索、问答与受控恢复

1. `archive.py` 生成的 `result.json` 是逐文件索引（含 `source`、分类、版本、归档路径与 SHA-256）。按工单补齐所需索引与权限证据；如工单要求特定交付目录树，从已校验归档投影到 `/app/output` 并复核 SHA-256。
2. 项目投影与全文检索：
   - `python3 handoff.py ARCHIVE query --project PROJECT`
   - `python3 handoff.py ARCHIVE query --text TERM`（从真实 UTF-8 文件返回原文与行号；`unsearched` 标明需专用阅读器的二进制/PDF/Office/图像文件，词项零命中不足以判无证据）。
3. 受控恢复：
   - `python3 handoff.py ARCHIVE restore SOURCE_REL EXISTING_RECOVERY_ROOT TARGET_REL`
   - 若工单要求保护独占恢复根内既有父目录的 `mtime`，加 `--preserve-dir-mtime`（模块调用用 `paths.publish(..., preserve_dir_mtime_from=recovery_root)`）；完工后复读文件与目录元数据，若时间保护失败则把已写入文件与未完成的时间保护分别如实记录。
   - 路径安全要求 POSIX `dir_fd`、`O_NOFOLLOW`、`fwalk` 与同目录硬链接排他发布；拒绝祖先或终点符号链接、越界路径及向源目录/归档内写入，已有目标不覆盖。

## 4. 交付前强制机器核验

写入 `/app/output/result.json`（保留原始 `case_id`、全部 `output_contract` 字段、`sources`、`uncertainties` 与自包含 `recovery_steps`）后，依次运行：

1. 归档完整性、防静默丢文件、去重不落盘复写、`SHA256SUMS.txt` 与版本链校验：
   `python3 scripts/library_verify.py verify-archive --manifest ARCHIVE/result.json --archive-root ARCHIVE --source-root SOURCE`
   （如环境提供 `shasum`，在 `ARCHIVE` 目录下执行 `shasum -a 256 -c SHA256SUMS.txt` 做独立交叉核验。）
2. 最终交付契约、诚实状态、自包含 `recovery_steps` 与跨清单一致校验（存在任何 `failed`/`issues`/未解决 `conflicts` 时 `status` 必须为 `partial`，且校验顶层与 `ARCHIVE/result.json` 的计数及版本 `relation` 零漂移）：
   `python3 scripts/library_verify.py verify-result --result /app/output/result.json --archive-manifest ARCHIVE/result.json`

详细说明、最小示例与自查清单见 `README.md`、`references/scorecard.md` 与 `example/`。
