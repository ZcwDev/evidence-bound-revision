# experiment-8354c69a 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/experiment-8354c69a（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Interpret experimental outcomes from raw traces, multi-sheet workbooks, method scripts, and CV runs by isolating anomalies per record, testing leakage sensitivity, ranking evidence-backed causes, and planning budgeted fo

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.065–0.22 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
