# analysis-a0e888fa 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/analysis-a0e888fa（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：科学数据清洗与处理 `challenge-a0e888fa`，release `r3-candidate`，官方最高 72.67。12 月已用 2 次（72.67、?），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、cleaning_audit.py、scorecard）
input/                    synthetic_raw/cleaned/quarantined、change_log、quality_report、result
output/                   raw-profile、cleaning-audit、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与改值失败路径，50 事件
skillpkg/                 提交用技能目录（skills/scientific-data-cleaning-processing/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/analysis-a0e888fa
python3 -I skills/scripts/cleaning_audit.py profile-raw --csv input/synthetic_raw.csv \
  --key sample_id --strict -o output/raw-profile.json
python3 -I skills/scripts/cleaning_audit.py verify-cleaning --raw input/synthetic_raw.csv \
  --cleaned input/synthetic_cleaned.csv --quarantined input/synthetic_quarantined.csv \
  --log input/synthetic_change_log.jsonl --report input/synthetic_quality_report.json \
  --key sample_id --strict -o output/cleaning-audit.json
python3 -I skills/scripts/cleaning_audit.py verify-result --result input/synthetic_result.json \
  --base-dir input --input-dir input --strict -o output/result-audit.json
```

## 已验证

- 三条各 0.09 秒，0 错。
- profile：6 条数据、1 组近似重复键、1 个 -999 哨兵、1 个真零、1 处 `ug/mL` 变体、最小浓度 -15。
- cleaning：行守恒 6 = 4 保留 + 1 丢弃 + 1 隔离；change log 5 条。
- result：5 个来源、5 个哈希核验通过。
- 失败路径：S-001 浓度 12.5→13.5 且报告不更新，退出 1，报 `report_sha256_mismatch`。
- 真实轨迹 50 事件；dry-run 退出 0，bundle 355,142 字节（`4549f10c…`），4 个 expected outputs。

## 边界

- 示例是技能包自带的合成表；profile 的异常来自原材料，不是脚本改动。
- 只清洗与审计，不做统计建模。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Clean and audit scientific tabular data non-destructively from raw tables, data dictionaries, per-metric unit/QC rules and cleaning workorders, with measurement-scoped missing-value taxonomy, verified unit arithmetic, du

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.06–0.19 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
