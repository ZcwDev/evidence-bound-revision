# 3 分钟路演：五个数据库的检索，先对齐概念再对账

## 0:00–0:30 问题

同一份检索式发到 PubMed、Scopus、Web of Science、IEEE、arXiv，语法各不一样：PubMed 用 MeSH，Scopus 用 TITLE-ABS-KEY，WoS 用 TS=，arXiv 不支持布尔嵌套。概念少写一个、括号不配对、截词写错，都会静默漏检；IEEE 没权限时抓回 0 条，报告里却像“真的没有”。

这个技能把跨库检索拆成三步：查询语法与概念对齐、跨库去重与 PRISMA 对账、最终结果门禁。

## 0:30–1:30 演示

```bash
cd prize-packs/search-5c918ff0
python3 -I skills/scripts/multidb_audit.py audit-queries --queries input/sample_queries.json --strict > output/audit-queries.json
python3 -I skills/scripts/multidb_audit.py dedup --input input/sample_raw_records.json \
  --output output/merged.json --cutoff 2025-12-31 --strict > output/dedup.json
python3 -I skills/scripts/multidb_audit.py verify-result --result input/sample_result.json \
  --queries input/sample_queries.json --strict > output/verify-result.json
```

三条 0.10–0.11 秒。5 个库、5 条查询、7 个概念全部对齐（`missing_by_db` 为空）；5 条记录去重 2 条、剩 3 条，PRISMA `conserved: true`；IEEE 无权限记 `null`，不冒充 0 条。

## 1:30–2:10 失败路径

把 `prisma_flow.total_retrieved` 从 5 改成 6，再跑 `verify-result --strict`：

```text
exit 1
PRISMA_DB_SUM_MISMATCH
PRISMA_CONSERVATION_MISMATCH
```

分库之和与总数对不上、总数减重复不等于唯一数，两条同时报。

## 2:10–2:40 收益

- 概念级对齐：每个库都必须覆盖同一组概念，少一个就报，不靠“检索式看起来差不多”。
- 去重分三层：精确标识、全名合并、无 DOI 模糊仲裁；仲裁不了的进队列，不硬合并。
- 无权限/限流记 `null` 与 degraded，不写成 0。

## 2:40–3:00 边界

- 只审查询式与已抓回记录，不代替数据库执行。
- 模糊匹配的仲裁队列要人来定；脚本只列候选。
- 示例记录是合成数据，用于演示对账逻辑。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和数据库自带的检索历史比有什么区别 | 数据库只管自己；这里跨库对齐概念与语法，再把 PRISMA 账算平 |
| 五个库语法怎么写 | `references/db_syntax_and_mapping.md` 给了每库模板与字段映射 |
| 无权限的库怎么办 | 记 `null` + degraded，最终 status 必须 partial；不能写成 0 条 |
