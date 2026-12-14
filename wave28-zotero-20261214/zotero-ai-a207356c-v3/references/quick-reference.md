# 命令速查（zlib.py / run_case.py）

所有命令输出一行 JSON：成功看 `ok=true`，失败看 `error.code`。写命令都支持 `--dry-run`，写入在一个事务里，写后核对失败会回滚。

技能装在 `/skills/weekly-skill`，下文用 `$SKILL_DIR` 指代；平台路径一律写绝对路径，不要依赖当前目录。

## 入口

```bash
export SKILL_DIR=/skills/weekly-skill
export ZLIB_WORK=/app/work
export ZLIB_DB=<discover 找到的库路径>

python3 /skills/weekly-skill/scripts/run_case.py init --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/run_case.py brief --work /app/work
```

## 读取与核对

| 目的 | 命令 |
|---|---|
| 发现库 / API / SDK | `zlib.py discover --out /app/work/discovery.json` |
| 打表结构 | `zlib.py probe` |
| 列条目 | `zlib.py items --limit 100` |
| 取单条 | `zlib.py items --op get --key <KEY>` |
| 关键词检索 | `zlib.py items --op search --query <词>` |
| 带笔记的库内检索 | `zlib.py context --query '<问题词>'` |
| 按期望校验 | `zlib.py verify --expect /app/work/expect.json` |
| 看操作日志 | `zlib.py oplog --limit 50` |

## 快照与恢复

```bash
python3 "$SKILL_DIR/scripts/zlib.py" snapshot --dir /app/work/snapshots
python3 "$SKILL_DIR/scripts/zlib.py" restore --snapshot /app/work/snapshots/zotero.sqlite.<stamp> --yes
```

`restore` 会覆盖现库，必须带 `--yes`；不带返回 `CONFIRM_REQUIRED`。只读策略下 `restore` 同样会被 `READONLY_POLICY` 拒绝。

## 写入

| 目的 | 命令 |
|---|---|
| 新建条目 | `zlib.py create --field 'title=...' --field 'DOI=...' --author 'Last, First; ...' --tag ...` |
| 从 RIS 批量导入 | `zlib.py import-ris --file /input/metadata/x.ris --tag imported` |
| 补/改字段 | `zlib.py update --key <KEY> --set DOI=... --source '/input/metadata/x.ris' [--priority inferred]` |
| 加/删标签 | `zlib.py tag --key <KEY> --tag <TAG> [--remove]` |
| 写子笔记 | `zlib.py note --key <KEY> --text '...' --title '...'` |
| 加附件 | `zlib.py attach --key <KEY> --file <本地文件>` |
| 去重计划 / 执行 | `zlib.py dedupe --op plan` → `zlib.py dedupe --op apply [--dry-run]` |

## update 的字段优先级

`--priority` 三档：`primary`（默认，原文/出版商来源）、`secondary`（库内已核对）、`inferred`（推断）。

- 现有字段为空：任何优先级都可以填。
- 现有值相同：记为 `unchanged`，不产生冲突。
- 现有值非空且不同：
  - `primary`：覆盖，输出 `conflicts[]` 记录 `replaced` 旧值。
  - `secondary` / `inferred`：保留旧值，输出 `conflicts[]` 记录 `rejected` 新值，`skipped` 列出字段。

输出字段：`applied`、`unchanged`、`skipped`、`conflicts`、`updated`（兼容旧字段）。

## RIS 字段映射

| RIS | 库字段 |
|---|---|
| `TI` / `T1` | `title` |
| `DO` | `DOI` |
| `JO` / `T2` / `JF` | `publicationTitle` |
| `PY` / `Y1` | `date` |
| `VL` / `IS` | `volume` / `issue` |
| `SP` + `EP` | `pages`（`SP-EP`） |
| `AB` | `abstractNote` |
| `UR` | `url` |
| `LA` | `language` |
| `AU` / `A1` | 作者（按出现顺序） |

## verify 的 expect.json

```json
{
  "items": {
    "ABCD1234": {"fields": {"DOI": "10.1000/xyz"}, "tags": ["review"], "notes_min": 1}
  }
}
```

退出码 0 表示全过；2 表示有失败项，`data.checks` 里逐条给 `expected` / `actual`。

## 库内问答

```bash
python3 "$SKILL_DIR/scripts/zlib.py" context --query 'GNN 势函数综述'
```

只引用返回的 `key`。`outside_library=true` 或 `count=0` 时明确写「库内没有可支撑该结论的条目」，不补外部知识。
