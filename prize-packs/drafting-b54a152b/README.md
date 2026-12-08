# drafting-b54a152b 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/drafting-b54a152b（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

对应赛题：论文讨论起草 `challenge-b54a152b`，release `r7-candidate`，官方最高 76.67。12 月已用 3 次（75.33 最高），剩 2 次。

## 包里有什么

```text
skills/                   r7 提交内容（SKILL.md、drafting_audit.py、scorecard）
input/                    DRF-HO-01 的讨论稿、sources、contract、case
output/                   hedging、attribution、contract + discussion.md
trace.clean.jsonl         真实 agent 跑三条命令与虚构引用路径，28 事件
skillpkg/                 提交用技能目录（skills/evidence-first-discussion/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/drafting-b54a152b
python3 -I skills/scripts/drafting_audit.py check-hedging --draft input/discussion.md \
  --sources input/sources.json --output output/hedging.json --strict
python3 -I skills/scripts/drafting_audit.py verify-attribution --draft input/discussion.md \
  --sources input/sources.json --output output/attribution.json --strict
python3 -I skills/scripts/drafting_audit.py check-contract --draft input/discussion.md \
  --contract input/contract.json --output output/contract.json --strict
```

## 已验证

- 三条各 0.09 秒，0 错。
- 11 句讨论稿，保留 2 处限定（“提示”、阴性结果“未观察到统计学显著差异”）。
- 核 1 条引用；470 个非空白字符、28 词，无重大缺口。
- 失败路径：`Chen et al. (2023)` 改成 `Wang et al. (2024)`，退出 2，报 `unverified_or_fabricated_citation`。
- 真实轨迹 28 事件；dry-run 退出 0，bundle 216,011 字节（`e79bffd4…`），4 个 expected outputs。

## 边界

- 示例是 holdout 材料 DRF-HO-01，不是真实投稿。
- 只审事实与归属，不做语言润色。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：从研究记录与带来源状态的提纲起草完整论文讨论，严格区分已确认事实、未报告状态、待核实问题与未来建议，保留时间归属与多比较来源核验，并以非阻塞确定性审计预防无据防御性表达与归属偏移。

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：冒烟：包内无公开示例结果，只验证入口可加载；单次 0.083–0.083 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。注意：当前校验器对示例的三种篡改都未拒绝，说明这道题的自检只查契约字段、不查内容一致性——这是已知的实用性缺口。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
