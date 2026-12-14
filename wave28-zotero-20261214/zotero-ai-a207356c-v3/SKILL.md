---
name: zotero-library-ops
description: 在 Zotero 类本地文献库（SQLite）上完成入库、元数据补全、去重、标签、笔记与库内问答，输出可复核的 result.json 与操作日志。当案例提供文献库、RIS/PDF/冻结元数据并要求库内操作可追溯时使用。
---

# 文献库操作技能

只管文献库这一侧：条目如何进库、字段如何按来源补齐、标签与笔记是否落到正确 key、库内问答是否只引用库内条目，以及只读、冲突、重复、失败时如何如实记录。命令速查见 `references/quick-reference.md`。

## 适用与不适用

适用：案例给出 Zotero 类本地库（`zotero.sqlite` 或等价 SQLite）和原始材料（PDF、RIS/BibTeX、DOI 冻结记录、出版商文件），要求入库、补元数据、去重、打标签、写笔记或回答库内问题并给出条目 key。

不适用，遇到时如实说明而不是硬做：文献阅读结论的学术对错、综述写作、领域调研报告；云端/共享账号权限操作（案例说没有真实权限时不要假装同步成功）；只有图片、没有文本层的专利（范围外对照，不编造字段）。

**只读策略**：库被案例标记只读（如 C03）或 `work/readonly.flag` 存在时，只做读取、检索、核对和报告；所有写命令必须先停下，记录 `readonly_policy`，不尝试绕过。

## 硬规则

1. 先发现、后操作：不假设库路径、端口、表结构、字段名，先跑 `discover` 和 `probe`。
2. 以实际文件为准：读 `/input/case.json`、`/input/task.md` 和材料本体，不按文件名或领域标签猜内容。
3. 写前快照、写后核对：每次写入后用 `items --op get` 或 `verify` 复核；不一致就 `restore` 并记 `write_verification_failed`。
4. 不覆盖正确值：空字段可补；非空字段只允许更高优先级来源覆盖，冲突要记录，不静默二选一。
5. 只答库内：问答先跑 `context`，`outside_library=true` 时明确说超出库范围。
6. 不编造：缺数据写 `null` 并进 `uncertainty`；部分完成就交部分结果，`status` 用 `partial`。
7. 预算内完成：案例通常给 64 次模型请求 / 900 秒，批量操作一次脚本跑完，不逐条对话。
8. **Zotero 10.0.7 SDK/SQLite 预置库**：写前记录目标 `itemID/itemKey` 与 `version`；附件/笔记核对 `parentItemID`、标签核对 `itemID` 均精确指向目标 `itemKey`，写后逐项 diff，不匹配即 `restore` 并记 `write_verification_failed`。

## 六步工作流

1. **读契约**：`run_case.py init` 读 `output_contract`（对象、字符串数组、对象数组三种形态都支持），在 `/app/output/result.json` 生成 `case_id`、全部契约字段（先 `null`）和 `status=partial`；再读 `task.md` 写操作清单。
2. **发现**：`discover` 探测库路径、本地 HTTP API 与 SDK；`probe` 打表结构。找到库后 `export ZLIB_DB=<实际路径>`，后续命令复用。
3. **快照**：`snapshot` 复制库到 `/app/work/snapshots` 并打印 sha256，记进计划。
4. **执行**：按 `references/quick-reference.md` 做入库、补字段、标签、笔记、去重；写命令先 `--dry-run` 看计划。字段名以 `probe` 的 `fields` 表为准，未知字段会返回 `UNKNOWN_FIELD`。
5. **验证**：期望写进 `/app/work/expect.json`，跑 `verify`；退出码 0 全过，2 表示有失败项，按 `checks` 逐条修正。
6. **产出**：补齐 `result.json`：契约字段取核对后的库状态，`sources` 指回来源文件与 item key，`change_records` 记 before/after/snapshot，`uncertainty` 写缺字段、冲突、只读、范围外。任何契约字段为空就保持 `null`，`status` 用 `partial`。

```bash
export SKILL_DIR=/skills/weekly-skill
export ZLIB_WORK=/app/work
python3 /skills/weekly-skill/scripts/run_case.py init --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/zlib.py discover --out /app/work/discovery.json
python3 /skills/weekly-skill/scripts/zlib.py probe
python3 /skills/weekly-skill/scripts/zlib.py snapshot --dir /app/work/snapshots
```

## 领域要点

- **字段优先级**（详见 `references/field-priority.md`）：原文/出版商文件 > 库内已核对值 > 库内未核对值 > 推断值；推断值只填空字段并标 `source: inferred`；`update --priority inferred` 遇到非空字段只记录冲突、不覆盖。
- **去重**：先按归一化 DOI 分组，无 DOI 时按「归一化标题 + 年份」；同标题但 DOI 或版本不同的条目不合并，交人判断。合并时标签取并集，子笔记与附件迁到 survivor，重复条目软删除。
- **确定性幂等去重**：固定排序（归一化 DOI → 标题+年份 → itemKey），同一输入重复运行不新增/不改动已合并结果；合并前写 `/app/work/dedup-before.json`，合并后写 `dedup-after.json` 及 survivor/merged/lost key 映射。
- **标签与笔记**：一次一条 key，写前 `items --op get` 确认标题，写后复核 key 与 `parentItemID`，不得落到相邻条目。
- **前后差异快照**：每次写操作生成 `/app/work/before_after_diff.json`（表/字段、旧值、新值、source、snapshot sha256）；空 diff 记 `no-op`，供 `change_records` 复跑。
- **库内问答**：只用 `context` 返回的条目与笔记组织回答，逐条标 key；命中为空就写「库内没有可支撑该结论的条目」。
- **失败码**：`DB_NOT_FOUND`、`DB_CORRUPT`、`SCHEMA_UNSUPPORTED`、`READONLY_POLICY`、`ITEM_NOT_FOUND`、`UNKNOWN_FIELD`、`RIS_EMPTY`、`CONFIRM_REQUIRED`，处置见 `references/failure-codes.md`。

## 自查清单

`result.json` 有 `case_id` 和全部契约字段；每个非空值能指回 `sources` 或 `change_records`；写前有快照、写后 `verify` 通过；问答只引用 `context` 的 key；只读/范围外已记录；`oplog.jsonl` 与 `change_records` 对得上。
