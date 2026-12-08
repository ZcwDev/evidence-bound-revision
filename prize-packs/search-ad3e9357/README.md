# search-ad3e9357 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/search-ad3e9357（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Reproducible patent and technical literature search with tiered facet-recall query plans, CPC/IPC Boolean sub-queries, multi-jurisdiction identifier/family reconciliation, claim-by-claim element mapping, strict prior-art

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.049–0.181 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
