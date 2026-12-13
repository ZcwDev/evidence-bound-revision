---
name: research-archive
description: Audit, organize, verify, query, and recover local scientific file libraries with SHA-256 provenance, metadata-priority deduplication, unified version/alias lineage, explicit rollback records, and budget-safe single-pass verification. Use for research library repair, archiving, transfer manifests, and reproducible handoffs.
---

# 科研资料入库、版本管理与归档 (Research Archive & Versioned Library)

本 Skill 仅依赖 Python 3.9+ 标准库（`archive.py`、`handoff.py`、`paths.py`、`scripts/library_verify.py`），强调**64 请求预算安全**与**单遍无损归档**。

## 0. 预算纪律与早落盘检查点（防 64 请求耗尽）

1. **禁止多轮循环盘点或阻塞重试**：单次读取 `/input/case.json`、`task.md` 与源目录，一次性完成盘点与归档。
2. **早落盘检查点（前 50% 预算内）**：完成 `archive.py` 归档与核心索引后，**立即写出**规范的 `/app/output/result.json`（含 `case_id`、`status`、`counts`、`files`、`deduplicated`、`versions`、`change_records`/`recovery_steps`、`sources`、`uncertainties`），再按需做补充检索或微调，确保任何情况下都不会因耗尽预算而缺失最终产物。
3. **单遍非阻塞验收**：交付前最多运行 **1 次** `library_verify.py audit`（默认返回 `0` 并输出结构化 `errors`/`warnings`，仅 `--strict` 返回 `1`），根据输出一次性修正关键问题即可交付。

## 1. 无损盘点与入库（100% 文件守恒）

1. 运行单次盘点获取字节大小、mtime、SHA-256、精确重复、同名异哈希冲突及不可读/符号链接异常：
   `python3 scripts/library_verify.py inventory --root SOURCE --output /app/work/inventory.json`
2. 事实边界：仅依据真实可读文件、工单与伴随注记构建元数据 JSON（`project`/`type` 默认 `unclassified`，`group` 与正整数 `version`，规范件标 `"canonical": true`，已知别名标 `"alias_of"`，显式替代写 `"supersedes"` 并附 `metadata_origin`）。**严禁**凭文件名猜造元数据或虚构未提供文献/审批记录；存疑项留空并写入 `uncertainties`。
3. 运行非破坏性归档（`NEW_DEST` 在 `SOURCE` 之外且尚不存在，源文件原地保留，所有清单路径使用**可移植相对路径**）：
   `python3 archive.py SOURCE NEW_DEST --metadata METADATA.json`
   - **100% 文件守恒与字节级 SHA-256 校验**：每个源文件必归入 `files`、`deduplicated` 或 `issues`/`skipped`/`failed` 之一，绝不静默丢文件；归档根目录生成标准 `SHA256SUMS.txt`。
   - **元数据优先规范件与真落盘去重**：每个唯一 SHA-256 仅落盘 1 份规范文件（`canonical: true` / `alias_of` 目标 / 版本注记出处优先于别名），字节相同别名记入 `deduplicated` 与 `versions[].aliases`，绝不静默删除。

## 2. 确定性版本链、变更回滚与诚实降级

1. **版本谱系（`v1 -> v2 -> canonical`）**：仅凭字节 SHA-256 完全相同判为重复/别名；同名异哈希必须作为版本链或冲突核查，严禁覆盖。`ARCHIVE/result.json` 与 `/app/output/result.json` 的计数及版本边 `relation` 词表必须完全一致：显式声明用 `"supersedes"`，仅凭版本号推断用 `"observed_version_order"`。
2. **显式变更/回滚记录与自包含恢复步骤**：在 `/app/output/result.json` 记录 `change_records`（每条含可移植相对路径与回滚动作）与面向接收方完全自包含的 `recovery_steps`（仅用 `shasum -a 256 -c SHA256SUMS.txt` 等标准系统命令与文件级步骤，**严禁**引用未随 `/app/output/` 打包的 `scripts/library_verify.py`、`archive.py`、`handoff.py`）。
3. **诚实状态上报**：凡存在不可读、损坏、符号链接异常、同名同版本异哈希、缺失目标或任何 `failed`/`issues`/未解决 `conflicts`，`status` 必须诚实标记为 `"partial"`（不得标 `"completed"`），并给出具体路径、原因与恢复步骤。

## 3. 按需检索与受控恢复

- 项目/全文检索：`python3 handoff.py ARCHIVE query --project PROJECT` 或 `--text TERM`（`unsearched` 标明二进制/PDF/图像，零命中不代表无证据）。
- 受控恢复：`python3 handoff.py ARCHIVE restore SOURCE_REL EXISTING_RECOVERY_ROOT TARGET_REL`（需保护父目录 `mtime` 时加 `--preserve-dir-mtime`；严格校验 POSIX `dir_fd`/`O_NOFOLLOW`，拒绝符号链接、越界路径与覆盖已有文件）。

## 4. 交付前单遍非阻塞核验（最多 1 次调用）

写出 `/app/output/result.json` 后，执行单次组合审计（同时校验 100% 文件守恒、SHA-256、版本链、回滚/变更记录、自包含 `recovery_steps`、诚实状态与跨清单零漂移）：

`python3 scripts/library_verify.py audit --result /app/output/result.json --manifest ARCHIVE/result.json --archive-root ARCHIVE --source-root SOURCE`

默认非阻塞退出码 `0`（仅 CI/严格门禁加 `--strict` 返回 `1`）。详细规范、示例与自查清单见 `README.md`、`references/scorecard.md` 与 `example/`。
