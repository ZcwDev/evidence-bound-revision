# analysis-a0e888fa 奖金包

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
