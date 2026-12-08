# experiment-8354c69a 奖金包

对应赛题：实验结果解释与异常分析 `challenge-8354c69a`，release `r7-candidate`，官方最高 73.67。12 月已用 2 次（73.67、?），剩 3 次。

## 包里有什么

```text
skills/                   r7 提交内容（SKILL.md、experiment_audit.py、control_audit.py、least_squares_call.py）
input/                    sample_endpoints、sample_manifest、sample_cv_predictions、sample_result
output/                   endpoints-audit、cv-audit、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与状态篡改路径，39 事件
skillpkg/                 提交用技能目录（skills/experimental-anomaly-audit/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/experiment-8354c69a
python3 -I skills/scripts/experiment_audit.py reconcile-endpoints input/sample_endpoints.csv \
  --manifest input/sample_manifest.csv -o output/endpoints-audit.json
python3 -I skills/scripts/experiment_audit.py paired-cv input/sample_cv_predictions.csv \
  --metric accuracy -o output/cv-audit.json
python3 -I skills/scripts/experiment_audit.py verify-result input/sample_result.json \
  -o output/result-audit.json --strict
```

## 已验证

- 三条 0.11–0.12 秒，0 错。
- endpoints：5 行、4 行通过、1 条冲突（R03：S2 vs S2_CTRL、时间点 15 vs 10）。
- CV：A 0.85、B 0.95、配对差 +0.10、B 胜 3 / A 胜 1 / 平 1，`leakage_free: true`。
- result：`partial_with_conflicts`，诚实状态，`--strict` 退出 0。
- 失败路径：状态改 `complete`，退出 2，报 `honest_status_required`。
- 真实轨迹 39 事件；dry-run 退出 0，bundle 302,870 字节（`e7291f29…`），4 个 expected outputs。

## 边界

- 示例是技能包自带的合成读数；R03 冲突是样例预置的。
- 只解释读数与定位异常，不替代实验重做。
- 没有提交，等授权。
