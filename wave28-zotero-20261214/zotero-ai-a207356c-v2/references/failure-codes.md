# 错误码与处置

`zlib.py` 失败时返回 `ok=false` 和 `error.code`。按表处理，并把情况写进 `result.json` 的 `uncertainty` 或 `limits`。

| code | 含义 | 处置 |
|---|---|---|
| `DB_NOT_FOUND` | 没找到库，或 `--db`/`ZLIB_DB` 指向的文件不存在 | 先跑 `discover`；确认探测路径；仍没有就按只读材料做完能做的部分 |
| `DB_CORRUPT` | 文件不是可读的 SQLite（损坏、半拷贝、权限异常） | 不要写；用快照恢复或用 `sqlite3 .recover` 另存副本后再探测 |
| `SCHEMA_UNSUPPORTED` | 缺核心表（items/itemData/fields 等） | 不硬写；报告缺哪些表，改用只读导出或说明无法操作 |
| `UNKNOWN_FIELD` | 字段不在库的 fields 表 | 查 `probe` 输出换字段；或把值放 `notes` |
| `UNKNOWN_ITEM_TYPE` | 条目类型不在库中 | 换已有类型，或在 `notes` 说明 |
| `ITEM_NOT_FOUND` | key 不存在 | 先 `items --op search`；不要直接新建重复条目 |
| `NOTES_UNSUPPORTED` / `ATTACH_UNSUPPORTED` | 库没有对应表 | 跳过该能力并在 `limits` 说明 |
| `NOTHING_TO_UPDATE` | 没有给字段 | 检查参数 |
| `BAD_FIELD` | `--set` / `--field` 不是 `NAME=VALUE` | 修正参数 |
| `CREATE_FAILED` / `UPDATE_FAILED` / `TAG_FAILED` / `NOTE_FAILED` / `ATTACH_FAILED` / `DEDUPE_FAILED` | 写入异常，已回滚 | 保留错误原文；必要时用快照恢复后重试一次 |
| `MERGE_CONFLICT` | 两条待合并条目带不同 DOI | 不合并，保留两个版本并在 `uncertainty` 说明 |
| `DELETE_UNSUPPORTED` | 没有 deletedItems 表 | 不删物理行；记录无法软删除 |
| `OPLOG_MISSING` | 还没有操作日志 | 说明尚未执行写操作 |
| `RIS_EMPTY` | RIS 没有解析出记录 | 检查编码与 `TY`/`ER` 标记；不要新建空条目 |
| `EXPECT_NOT_FOUND` / `EXPECT_INVALID` | expect.json 不存在或不是合法 JSON | 修正文件后重跑 `verify` |
| `SNAPSHOT_NOT_FOUND` | 快照文件不存在 | 用 `snapshots/` 下实际文件路径 |
| `CONFIRM_REQUIRED` | 恢复会覆盖现库 | 确认快照后带 `--yes` |
| `PDF_ATTACH_UNSUPPORTED` | 导入时带了 `--pdf` | 先导入，再对返回的 key 跑 `attach` |

## 写后不一致

`UPDATE_FAILED` 里带 `post-write mismatch` 时：

1. 命令已回滚，库应保持原状；用 `items get` 复核。
2. 若库未回滚（极少见），用最近的 `snapshots/` 文件覆盖恢复。
3. 在 `change_records` 记 `write_verification_failed`，并写明期望值与实际值。

## 只读与权限

- 只读库：任何写命令都不要执行；输出 `readonly_policy`，只交读取、检索、核对结果。
- 云端/共享账号：案例说明没有真实权限时，不模拟同步成功；记录 `no_cloud_permission`。

## 超时与预算

- 案例预算通常是 64 次模型请求 / 900 秒。批量操作合并成一次脚本调用。
- 接近预算时先写部分结果（`status=partial`），再继续。
