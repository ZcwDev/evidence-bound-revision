# analysis-c0e1e220 奖金包

对应赛题：统计分析与结果解读 `challenge-c0e1e220`，release `r6-candidate`，官方最高 71.33。12 月已用 4 次，**只剩 1 次**。

## 包里有什么

```text
skills/                   r6 提交内容（SKILL.md、stats_audit.py、scorecard）
input/                    synthetic_cohort.csv、report、result
example/                  路径夹具（让 result.json 的相对来源路径可解析）
output/                   profile、stats-audit、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令，45 事件
skillpkg/                 提交用技能目录（skills/statistical-analysis-interpretation/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/analysis-c0e1e220
python3 -I skills/scripts/stats_audit.py profile-data --csv input/synthetic_cohort.csv \
  --group arm -o output/profile.json --strict
python3 -I skills/scripts/stats_audit.py verify-stats --report input/synthetic_report.json \
  --csv input/synthetic_cohort.csv -o output/stats-audit.json --strict
python3 -I skills/scripts/stats_audit.py verify-result --result input/synthetic_result.json \
  --base-dir . -o output/result-audit.json --strict
```

## 已验证

- 三条 0.10–0.11 秒，0 错。
- 12 行 5 列；exposed 6 / unexposed 5 / 单例 1。
- Welch：均值差 4.420、p=6.83e-05、g=5.087；配对 t：11 对、p=0.00812；OLS：斜率 0.876、R²=0.042、p=0.546、DW=0.498。
- 3 个 family 均 Holm 校正；组内残差正态性单独报。
- 失败路径：base-dir 指错报 `missing_source_file`；补夹具后 0 错。
- 真实轨迹 45 事件；dry-run 退出 0，bundle 471,322 字节（`5da6354e…`），4 个 expected outputs。

## 边界

- 示例是技能包自带的合成队列。
- 只重算与约束解释，不替你选检验。
- 该题 12 月只剩 1 次，建议只用于路演，不再提交。
