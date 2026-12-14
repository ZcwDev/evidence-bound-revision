# 输出契约处理

## 三种 output_contract 形态

`case.json` 里的 `output_contract` 可能是：

```json
{"updated_doi": "被更新条目的 DOI", "tags_added": ["..."]}
```

```json
["updated_doi", "tags_added"]
```

```json
[{"name": "updated_doi", "type": "string", "required": true}]
```

`run_case.py init` 会把三种都归一化成字段名列表，写进 `result.json`，值先置 `null`。

## result.json 结构

```json
{
  "case_id": "<来自 case.json>",
  "<契约字段1>": null,
  "<契约字段2>": null,
  "status": "partial",
  "sources": [],
  "uncertainty": [],
  "change_records": [],
  "limits": "",
  "oplog": "/app/work/oplog.jsonl"
}
```

规则：

- 契约字段名原样保留，不改名、不嵌套。
- 每个非空值都要能在 `sources` 或 `change_records` 里找到依据。
- 拿不到就保持 `null`，并在 `uncertainty` 说明原因；不要用猜的值填充。
- `status`：全部契约字段有可靠值且验证通过才是 `ok`；有 `null` 或验证未过是 `partial`；整体不可执行是 `failed`。
- 额外信息放 `notes`，不塞进契约字段。

## 案例标识

`case_id` 依次取 `case_id`、`caseId`、`id`、`meta.case_id`。原样保留字符串，不改大小写。

## 证据字段建议

`sources` 每条：

```json
{"field": "DOI", "value": "10.1000/xyz", "source": "/input/metadata/paper.ris", "item_key": "ABCD1234"}
```

`change_records` 每条：

```json
{"op": "update", "target": "ABCD1234", "before": {"DOI": null}, "after": {"DOI": "10.1000/xyz"}, "snapshot": "/app/work/snapshots/zotero.sqlite.20260101T000000"}
```

`uncertainty` 每条一句话，能指出具体条目和字段，例如：
`ABCD1234 的 pages 在 RIS 与 PDF 首页不一致，保留 RIS 值`。

## 库内问答

问题只依据库内条目时：

1. `context --query` 取命中条目和笔记。
2. 回答里引用 `key`，例如 `（ABCD1234）`。
3. `outside_library=true` 或命中为空：明确写「库内没有可支撑该结论的条目」，不要补外部知识。
