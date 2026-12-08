# 3 分钟路演：检索报告交出去前的对账

## 0:00–0:30 问题

系统检索报告最容易出的问题不是漏一篇，是账对不上：PRISMA 写识别 120、去重 30、纳入 80，中间 10 篇不知道去哪了；同一个 DOI 从三个库抓回来，年份和期刊名各写一个；预印本和正式版被当成两篇一起纳入；429 限流的查询没披露，结论却写“完整”。

这个技能把检索审计拆成五步：跨标识去重、覆盖率复算、逐批身份核验、计划覆盖与 PRISMA 核算、最终交付门禁。

## 0:30–1:30 演示

```bash
cd prize-packs/search-0467f5db
python3 -I skills/scripts/search_audit.py dedup-records --records input/sample_records.json --output output/dedup.json
python3 skills/coverage.py input/sample_coverage_input.json output/coverage.json --strict
python3 skills/batch_identity.py input/sample_batch_input.json output/batch.json --strict
python3 -I skills/scripts/search_audit.py verify-coverage --plan input/sample_plan.json \
  --results input/sample_results.json --strict > output/verify-coverage.json
python3 -I skills/scripts/search_audit.py verify-result --result input/sample_result.json \
  --strict > output/verify-result.json
```

前三条 0.03–0.09 秒（含解释器启动）。示例里 3 条记录去重成 2 条，识别出 3 个元数据冲突（年份 2023/2024、期刊全称/缩写、作者写法），预印本标 Yellow 且 `is_preprint: true`；PRISMA 账 3 → 去重 1 → 筛 2 → 纳入 2，逐项对得上。

## 1:30–2:10 失败路径

把 `status` 从 `partial` 改成 `complete`，再跑 `verify-result --strict`：

```text
exit 1
partial_status_required
Q3 429 rate_limited 仍在 sources/failed_queries/incomplete_queries 里
```

有降级查询却写完整，门禁直接拦。它同时会抓伪造 DOI、PRISMA 计数丢失、超截止期泄漏、预印本+期刊版重复纳入。

## 2:10–2:40 收益

- 每个结论带来源分级（Green/Yellow/Red）与主题排序，不按数据库堆在一起。
- 元数据冲突给 `canonical_value` 与 tie-break 规则（DOI 优先、最早年份、全称优先、正式版优先）。
- 离线核对统一写 `offline_reconciled` + `not_live_verified`，不冒充在线核验。

## 2:40–3:00 边界

- 只审已抓回的记录与查询日志，不代替数据库检索。
- 429/401/403 的查询必须显式披露；不能把“没抓到”写成“没有”。
- 示例记录是合成数据，用于演示对账逻辑。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 PRISMA 流程图工具比有什么区别 | 流程图只画数；这里每个数都能追到记录与查询日志，少一个就报 |
| 三个库的同一篇怎么判 | DOI/PMID/arXiv/标题+年份多键匹配，冲突保留并给裁决规则 |
| 能不能接 EndNote/Zotero 导出 | 能，把导出转成 JSON 记录即可；字段映射在 SKILL.md |
