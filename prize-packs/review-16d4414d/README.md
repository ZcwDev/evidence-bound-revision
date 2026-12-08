# review-16d4414d 奖金包

> 12 月 8 日 CR 后的冻结包见 [首批提交复核](../../SUBMIT_BATCH_20261208.md)。下文的 dry-run 数据描述历史本地演示包。

对应赛题：学术审查 `challenge-16d4414d`，release `r4-candidate`，官方最高 87.67，Law-8 盲评 48.8/50（+3.8）。12 月已用 2 次，剩 3 次。

## 包里有什么

```text
skills/                   r4 提交内容（SKILL.md、logic_review_audit.py、rubric_and_taxonomy.md）
input/                    示例手稿、argument_map、result、statistical_checks
output/                   交付 result.json + 四份审计 JSON
trace.clean.jsonl         真实 agent 跑四项审计与引文篡改路径，63 事件，trace validate 通过
skillpkg/                 提交用技能目录（skills/logic-argument-review/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/review-16d4414d
python3 -I skills/scripts/logic_review_audit.py inventory --root input --strict --output output/inventory.json
python3 -I skills/scripts/logic_review_audit.py verify-stats --checks input/statistical-checks.json --strict --output output/stats.json
python3 -I skills/scripts/logic_review_audit.py verify-review --review input/argument_map.json \
  --manuscript input/manuscript.txt --strict --output output/review-audit.json
python3 -I skills/scripts/logic_review_audit.py verify-result --result input/result.json \
  --manuscript input/manuscript.txt --root input --strict --output output/result-audit.json
```

## 已验证

- 四条命令 0.08–0.10 秒，`--strict` 全退出 0。
- argument_map 5 条 finding：1 fatal、2 major、1 minor、1 suggestion；交付 result 只列 3 条 major 及以上。
- 样本量守恒 180 = 52 + 76 + 52；引文、行号、五类缺陷都能对上。
- 失败路径：把 F-01 的 `proves` 改成 `shows`，退出 1，报 `fabricated_or_mismatched_quote`。
- 真实轨迹 63 事件；`submit --dry-run` 退出 0，bundle 338,404 字节（`d82d0240…`），5 个 expected outputs。

## 边界

- 输入是技能包自带的合成手稿（`is_example: true`），演示审稿逻辑，不是真实投稿。
- 领域判断仍要人；技能保证引文可核、统计可复算、结论与证据对齐。
- 没有提交，等授权。
