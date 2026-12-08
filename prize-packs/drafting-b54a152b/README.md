# drafting-b54a152b 奖金包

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
