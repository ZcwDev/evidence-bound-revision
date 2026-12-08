# 3 分钟路演：一个布尔串检不到的现有技术，拆成七条子查询

## 0:00–0:30 问题

用一条 `sulfide AND ALD AND LiNbO3 AND 2-5 nm AND 4.5 V` 去检索，只要任何同义词或 facet 缺失，就返回 0 条。检索人容易据此下结论“没有现有技术”，其实只是那一条布尔串没命中。

这个技能把主题拆成 facet，每个 facet 与同义词组各发一条独立子查询，先并集再去重，最后按截止日过滤。

## 0:30–1:30 演示

```bash
cd prize-packs/search-ad3e9357
python3 -I skills/scripts/query_plan.py plan --facets input/sample_query_facets.json \
  --out output/query_plan.json
python3 -I skills/scripts/query_plan.py check --plan output/query_plan.json --strict
python3 -I skills/scripts/query_plan.py merge --plan output/query_plan.json \
  --hits input/sample_hits.json --out output/merged.json --strict
python3 -I skills/scripts/patent_audit.py normalize --records input/sample_records.json \
  --out output/normalized.json
python3 -I skills/scripts/patent_audit.py audit --result input/sample_result.json \
  --target-priority-date 2020-06-15 --out output/audit.json --strict
```

五条 0.09–0.10 秒。plan 出 3 个 facet、7 条子查询（3 条分类锚 + 4 条关键词组），每条都带管辖区与 `date_filter`；merge 把 9 条命中并成 6 条唯一、合并 3 条重复、保留 5 条、把 1 条截止日之后的放进 `excluded_post_cutoff`；normalize 把 5 条记录并成 4 条、识别 2 个专利族；audit 状态 `partial`，2 个来源不可得、2 个法律状态未知、3 条不确定性。

## 1:30–2:10 失败路径

把一条现有技术的 `priority_date` 改成 `2021-01-01`（晚于 filing date），再跑 `audit --strict`：

```text
exit 1
date_inversion: filing_date (2019-01-18) precedes priority_date (2021-01-01)
```

日期倒挂直接报；截止日之后的记录也会单独进排除清单，不混进现有技术。

## 2:10–2:40 收益

- facet 覆盖只按 facet 计一次，跨 facet 共用的 CPC 符号不重复加分。
- 同族不同 kind code（A1 与 B1）保持两条记录，不折叠。
- 截止日过滤在并集之后做，排除记录保留召回证据与日期依据。

## 2:40–3:00 边界

- 只审检索计划与已抓回记录，不代替专利库执行。
- 零命中不等于没有现有技术；`zero_hit_guard` 会要求保留分层检索结果。
- 示例是技能包自带的合成专利记录。

## 现场问答备料

| 问 | 答 |
|---|---|
| 为什么不直接用一个布尔串 | 多 facet 串联会把召回压到 0；拆开并集才能看到每个 facet 的贡献 |
| 同族专利算几件 | 按 kind code 分开；族只用于后续分析，不合并记录 |
| 截止日怎么定 | 以目标优先权日为准，严格 `<`；过滤在并集之后 |

## 12 月 quota 提醒

该题 12 月已用 4 次，只剩 1 次；建议只用于路演，不再提交。
