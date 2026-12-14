# zotero-library-ops

参赛技能包：在真实的 Zotero 类本地文献库上完成入库、元数据补全、去重、标签、笔记和库内问答，产出可复核的 `result.json` 与操作日志。

## 内容

```
SKILL.md                    技能说明与六步工作流（48–56 行，硬规则入口）
references/quick-reference.md  命令速查、RIS 映射、update 优先级、expect.json
references/field-priority.md   字段来源优先级与冲突规则
references/failure-codes.md    错误码与处置
references/output-contract.md  三种 output_contract 形态与 result.json 结构
scripts/zlib.py             库适配器（SQLite 读写、优先级、去重、校验、日志）
scripts/run_case.py         读契约、生成 result.json 骨架
scripts/validate.py         包卫生与语法静态检查
examples/                   示例输入、示例输出、可运行 demo 库
tests/test_zlib.py          stdlib unittest，覆盖异常、优先级、只读、快照、契约
```

只依赖 Python 3 标准库，无网络依赖。

## 快速开始（本地 demo 库）

```bash
export SKILL_DIR=/skills/weekly-skill        # 本地可换成仓库里的 zotero-skill-v2
export ZLIB_DB=/tmp/zlib-demo/zotero.sqlite
export ZLIB_WORK=/tmp/zlib-demo/work

# 1. 造一个 demo 库（仅示例数据，不是正式案例）
python3 "$SKILL_DIR/examples/make_demo_library.py" --out "$ZLIB_DB"

# 2. 发现与快照
python3 "$SKILL_DIR/scripts/zlib.py" discover --out "$ZLIB_WORK/discovery.json"
python3 "$SKILL_DIR/scripts/zlib.py" probe
python3 "$SKILL_DIR/scripts/zlib.py" snapshot --dir "$ZLIB_WORK/snapshots"

# 3. 补字段（空字段可补；--priority inferred 不覆盖非空值）
python3 "$SKILL_DIR/scripts/zlib.py" update --key DEMO0003 \
  --set DOI=10.1063/5.0084567 --source '/input/metadata/q2.ris'

# 4. 核对
python3 "$SKILL_DIR/scripts/zlib.py" items --op get --key DEMO0003
```

本地自测（不会写进包）：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 zotero-skill-v2/tests/test_zlib.py -v
python3 zotero-skill-v2/scripts/validate.py --skill-dir zotero-skill-v2
```

## 平台运行方式

评测把技能装到 `/skills/weekly-skill`，对每个案例：

```bash
export SKILL_DIR=/skills/weekly-skill
export ZLIB_WORK=/app/work
python3 /skills/weekly-skill/scripts/run_case.py init --input /input --work /app/work --output /app/output
python3 /skills/weekly-skill/scripts/zlib.py discover --out /app/work/discovery.json
# 按 SKILL.md 的六步执行；写前 snapshot，写后 verify
python3 /skills/weekly-skill/scripts/zlib.py verify --expect /app/work/expect.json
# 补齐 /app/output/result.json
```

## 能力边界

- 写操作基于 Zotero 核心表：`items`、`itemData`、`itemDataValues`、`fields`、`itemTypes`、`creators`、`itemCreators`、`tags`、`itemTags`，可选 `itemNotes`、`itemAttachments`、`collections`、`collectionItems`、`deletedItems`。
- 不认识的表结构返回 `SCHEMA_UNSUPPORTED`；缺库返回 `DB_NOT_FOUND`；损坏的 SQLite 返回 `DB_CORRUPT`，都不硬写。
- 只读库、无文本层的图片材料、无云端权限：只记录，不假装完成。`restore` 也受只读策略约束。
- 不做文献阅读结论本身的判断，也不替代 Zotero 自身的同步机制。

## 版本

0.2.0。运行时按案例实际库结构探测，字段名以 `probe` 输出为准。
