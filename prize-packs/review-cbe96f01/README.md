> **v2（2026-12-08 20:20）**：审计内核新增两条硬规则（摘录不在所写行 → 错误；`supported` 下小数数值不一致 → 错误），新增真实论文示例 `example/case-real-01/`（Abraham et al. 2021，PMC8712214，CC BY），`demo/run_demo.sh` 用五种篡改证明审计会拒绝。官方模板作品文档见 `SUBMISSION.md`，运行记录见 `run-record.json`。下方为 v1 说明。

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/review-cbe96f01（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

# review-cbe96f01 奖金包

对应赛题：引文与事实核验 `challenge-cbe96f01`，release `r3-candidate`，官方最高 78。12 月已用 2 次（75.33、?），剩 3 次。

## 包里有什么

```text
skills/                   r3 提交内容（SKILL.md、fact_verify_audit.py、scorecard）
input/                    合成手稿、checks、result、expected_refs、两篇参考
output/                   inventory、checks-audit、result-audit + result.json
trace.clean.jsonl         真实 agent 跑三条命令与引文篡改路径，48 事件
skillpkg/                 提交用技能目录（skills/citation-fact-verification/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/review-cbe96f01
python3 -I skills/scripts/fact_verify_audit.py inventory --root input \
  --expected-refs input/expected_refs.json --output output/inventory.json
python3 -I skills/scripts/fact_verify_audit.py verify-checks --checks input/checks.json \
  --root input --output output/checks-audit.json --strict
python3 -I skills/scripts/fact_verify_audit.py verify-result --result input/result.json \
  --root input --output output/result-audit.json --strict
```

## 已验证

- 三条 0.09–0.10 秒，0 错。
- 5 条检查覆盖五种判定：supported / partially_supported / contradicted / misattributed_citation / unverifiable_source_unavailable。
- 失真类型：overgeneralized_scope、reversed_direction_sign、wrong_paper_cited、fulltext_missing。
- 7 个文件、2 篇可得参考、1 篇缺失（`path: null`）。
- 失败路径：CHK-01.1 手稿引文改两个字符，退出 2，报 `fabricated_manuscript_quote`。
- 真实轨迹 48 事件；dry-run 退出 0，bundle 347,263 字节（`1009bb70…`），4 个 expected outputs。

## 边界

- 示例手稿与参考是合成材料。
- 只核引文支持关系，不替代领域判断。
- 没有提交，等授权。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Verify scientific claims against cited sources via atomic claim decomposition, subtle distortion detection, dual-locator verbatim quotes, missing-source path=null anti-fabrication, quote-grounded replacement wording, and

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：已有演示脚本，退出码 0；单次 0.667–0.667 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。注意：当前校验器对示例的三种篡改都未拒绝，说明这道题的自检只查契约字段、不查内容一致性——这是已知的实用性缺口。

**真实使用情况（如实）**：SciX 真实 Agent 实跑（run 5224df77，scix/dspro-high，609 s，29 次工具调用）：Agent 把 7 句拆成 14 条原子子论断（9 支持 / 3 部分支持 / 1 反驳 / 1 张冠李戴），三条审计 strict 0 错误，我方独立重审一致。它还主动发现两处源材料问题：原文 Results 句分母疑似互换；以及**我们样例头部的作者/DOI 抄错**（已据原文元数据更正并重新验证）。证据：`actual-use/scix-run-5224df77.json`。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
