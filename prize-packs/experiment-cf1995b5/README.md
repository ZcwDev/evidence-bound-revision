# experiment-cf1995b5 奖金包

对应赛题：实验方案生成与优化 `challenge-cf1995b5`，release `r4-candidate`，官方最高 81.33。12 月已用 2 次（81.33、79.67），剩 3 次。

## 包里有什么

```text
skills/                   r4 提交内容（SKILL.md、protocol_audit.py、rubric_checklist.md）
input/                    sample_case.json、sample_result.json（3 个 plan）
output/                   inventory/calc/verify 三份审计 + result.json
trace.clean.jsonl         真实 agent 跑三项审计与稀释篡改路径，34 事件
skillpkg/                 提交用技能目录（skills/experimental-protocol-gen-opt/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/experiment-cf1995b5
python3 -I skills/scripts/protocol_audit.py inventory input -o output/inventory.json
python3 -I skills/scripts/protocol_audit.py calc-check input/sample_result.json --strict -o output/calc.json
python3 -I skills/scripts/protocol_audit.py verify input/sample_result.json \
  --contract input/sample_case.json --strict -o output/verify.json
```

## 已验证

- inventory 0.10 秒；calc 20 项检查 0.09 秒；verify 22 项检查 0.10 秒；三条全退出 0。
- 三个方案 v1-screening / v2-balanced-pareto / v3-high-resolution 并排。
- 失败路径：`plans[0].dilutions[0].v2` 从 `1000 uL` 改成 `800 uL`，退出 1，报 `dilution_math_mismatch` 与 `volume_conservation_error`。
- 真实轨迹 34 事件；dry-run 退出 0，bundle 276,796 字节（`50b28606…`），4 个 expected outputs。

## 边界

- 示例是技能包自带的合成方案，不是真实课题。
- 只生成与审计方案，不执行实验、不做下游统计。
- 没有提交，等授权。
