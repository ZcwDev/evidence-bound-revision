# search-ad3e9357 奖金包

对应赛题：专利与技术文献检索 `challenge-ad3e9357`，release `r6-candidate`，官方最高 72。12 月已用 4 次，**只剩 1 次**。

## 包里有什么

```text
skills/                   r6 提交内容（SKILL.md、query_plan.py、patent_audit.py、patent_methodology.md）
input/                    facets、hits、records、result 四份样例
output/                   query_plan、merged、normalized、audit + result.json
trace.clean.jsonl         真实 agent 跑五条命令与日期倒挂路径，65 事件
skillpkg/                 提交用技能目录（skills/patent-technical-literature-search/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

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

## 已验证

- 五条 0.09–0.10 秒，0 错。
- plan：3 facet、7 子查询（3 分类锚 + 4 关键词组），每库/日期/管辖区齐全。
- merge：9 条命中 → 6 条唯一、3 条重复合并、5 条保留、1 条 post-cutoff 排除；kind code A1/B1 不折叠。
- normalize：5 → 4 条、2 个族。
- audit：`partial`，2 个不可得来源、2 个未知法律状态、3 条不确定性。
- 失败路径：priority_date 改成 2021-01-01，退出 1，报 `date_inversion`。
- 真实轨迹 65 事件；dry-run 退出 0，bundle 616,974 字节（`63889554…`），5 个 expected outputs。

## 边界

- 示例是技能包自带的合成专利记录。
- 只审检索计划与已抓回记录，不代替专利库执行。
- 该题 12 月只剩 1 次，建议只用于路演。
