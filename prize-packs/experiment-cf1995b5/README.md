# experiment-cf1995b5 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/experiment-cf1995b5（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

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

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Generate, compare, and iteratively optimize source-grounded, executable, peer-reviewable experimental protocols with exact stoichiometry/dilution and prospective schedule-cost arithmetic, matched controls, biological-vs-

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：示例通过；但对 sha256/case_id/status 三种篡改均未拒绝（自检对示例无牙）；单次 0.055–0.211 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。注意：当前校验器对示例的三种篡改都未拒绝，说明这道题的自检只查契约字段、不查内容一致性——这是已知的实用性缺口。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
