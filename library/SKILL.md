---
name: research-archive
description: Audit, organize, verify, query, and recover local scientific file libraries with SHA-256 provenance, content-based deduplication, explicit version/alias lineage, and honest failure reporting. Use for research library repair, transfer manifests, and reproducible archive handoffs.
---

# 科研资料库与文件管理 (Research Archive & Library Repair)

本 Skill 面向科研资料盘点、按约定目录落库、元数据与版本链维护、检索问答及受控恢复，全部工具仅依赖 Python 3.9+ 标准库（`archive.py`、`handoff.py`、`paths.py`、`scripts/library_verify.py`）。

## 1. 读取工单与真实盘点（不静默跳过）

1. 读取 `/input/case.json`、`task.md` 及实际材料目录，逐项列出工单要求的目录规范、元数据字段、权限限制、检索/恢复任务与 `output_contract`。
2. 先运行盘点校验脚本，获取所有真实文件的字节大小、mtime、SHA-256、按哈希分组的精确重复、同名异哈希潜在版本冲突，以及不可读/符号链接异常：
   `python3 scripts/library_verify.py inventory --root SOURCE --output /app/work/inventory.json`
3. 事实边界：仅以实际可读文件、工单说明与用户提供的伴随记录为依据。**严禁**凭文件名猜造元数据，也**严禁**虚构私有 Zotero 账号、未提供的原始 PDF、出版商修订历史或语义金标准答案；缺失或无法证实的字段留空并在 `uncertainties` 中说明。

## 2. 元数据映射、归档与版本/别名链

1. 将经文档或工单证实的字段写入 UTF-8 JSON（键为源相对路径，值为字段对象；组织字段 `project`、`type` 默认 `unclassified`；版本字段 `group` 与正整数 `version`；可附 `supersedes`、`alias_of` 及字段出处 `metadata_origin`）。
2. 运行归档脚本（`NEW_DEST` 必须在 `SOURCE` 之外且尚不存在，源文件原地保留；当 `NEW_DEST` 末段名为 `archive` 时不会产生嵌套 `archive/archive/`）：
   `python3 archive.py SOURCE NEW_DEST --metadata METADATA.json`
   - `archive.py` 执行**真正落盘去重**：每个唯一 SHA-256 仅在磁盘写入 1 份规范文件，其余字节完全相同的别名写入 `deduplicated`（附 `canonical`、`canonical_destination`、`sha256`）与 `versions[].aliases`，不再重复落盘。
   - `archive.py` 同时在归档根目录生成标准 `SHA256SUMS.txt`（支持直接执行 `shasum -a 256 -c SHA256SUMS.txt` 或 `sha256sum -c SHA256SUMS.txt`），并在 `NEW_DEST/result.json` 的 `counts` 字段中准确记录 `archived`、`deduplicated`、`issues` 计数。
   - 汇总 `/app/output/result.json` 时，必须直接复用 `NEW_DEST/result.json` 中的 `counts`/`files`/`deduplicated` 计数与路径，严禁出现顶层 `result.json` 与 `archive/result.json` 归档/去重数量矛盾。
3. 内容与版本判定规则：
   - **仅以字节 SHA-256 完全相同**判为精确重复/别名；同名不同哈希须作为版本冲突或版本链核查，绝不覆盖。
   - 版本边依据同项目内明确的 `group` 与 `version`（及行政版本注记/工单声明）建立；`intervening_range` 非空表示中间版本未观察，另查 `unavailable_declarations`，不从版本序号自行推断审批、替代效力或权限。
   - 对比版本差异时逐对读取可解析文本并给出依据；无解析能力的二进制文件仅报告哈希与大小不同。
   - 遇到同版本号异内容、缺失目标、不可读目录/文件或符号链接，必须在 `issues`/`skipped`/`failed` 中记录具体路径、原因与恢复步骤。
4. 如工单要求特定交付目录树，从已校验归档投影到 `/app/output` 并复核 SHA-256，完整记录投影路径。

## 3. 索引检索、问答与受控恢复

1. `archive.py` 生成的 `result.json` 是逐文件索引（含 `source`、分类、版本、归档路径与 SHA-256）。按工单补齐所需索引与权限证据。
2. 项目投影与全文检索：
   - `python3 handoff.py ARCHIVE query --project PROJECT`
   - `python3 handoff.py ARCHIVE query --text TERM`（从真实 UTF-8 文件返回原文与行号；`unsearched` 标明需专用阅读器的二进制/PDF/Office/图像文件，词项零命中不足以判无证据）。
3. 受控恢复：
   - `python3 handoff.py ARCHIVE restore SOURCE_REL EXISTING_RECOVERY_ROOT TARGET_REL`
   - 若工单要求保护独占恢复根内既有父目录的 `mtime`，加 `--preserve-dir-mtime`（模块调用用 `paths.publish(..., preserve_dir_mtime_from=recovery_root)`）；完工后复读文件与目录元数据，若时间保护失败则把已写入文件与未完成的时间保护分别如实记录。
   - 路径安全要求 POSIX `dir_fd`、`O_NOFOLLOW`、`fwalk` 与同目录硬链接排他发布；拒绝祖先或终点符号链接、越界路径及向源目录/归档内写入，已有目标不覆盖。

## 4. 交付前强制机器核验

写入 `/app/output/result.json`（保留原始 `case_id`、全部 `output_contract` 字段、`sources`、`uncertainties` 与变更/恢复记录）后，依次运行：

1. 归档完整性、防静默丢文件、去重不落盘复写、`SHA256SUMS.txt` 校验与版本链无环/无悬空引用校验：
   `python3 scripts/library_verify.py verify-archive --manifest ARCHIVE/result.json --archive-root ARCHIVE --source-root SOURCE`
   （如环境提供 `shasum`，可顺手在 `ARCHIVE` 目录下运行 `shasum -a 256 -c SHA256SUMS.txt` 做独立交叉核验。）
2. 最终交付契约与诚实状态校验（存在任何 `failed`、`issues` 或未解决 `conflicts` 时，`status` 必须为 `partial`，严禁标为 `completed`/`complete`）：
   `python3 scripts/library_verify.py verify-result --result /app/output/result.json`

详细说明、最小示例与自查清单见 `README.md`、`references/scorecard.md` 与 `example/`。
