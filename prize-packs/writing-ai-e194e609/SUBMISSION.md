# 作品提交｜张成威-1. 题目介绍-meaning-preserving-passage-rewrite

> **RSI 结论（来自 Antigravity/ZCode 台账）**：R4/R5/R6 独立盲审仅 +1.5~+2，冻结（ledger 第 2 节）；本题剩 2 次。不建议提交：本地多轮 RSI 已证伪增益，且额度不足以试错；本包只为保证该题有奖金包与合规材料。

> 按官方「作品提交模板」填写。AttemptID：12 月赛未提交本版本。本文件由脚本从 release 事实生成，未在本地用模型实跑。

## 作品介绍

- 作品名称：meaning-preserving-passage-rewrite
- 一句话介绍：Use when rewriting designated passages of a scientific or academic manuscript to eliminate AI writing traces while strictly preserving technical facts, numbers, citations, research status, hedging, an
- 所属领域：writing `ai-e194e609`
- 作者：张成威（Playground `zcw`）
- 作品版本：r7-candidate
- 作品链接：待补 GITHUB_URL.txt

# 第一部分｜Must Have

## 一、好任务

### 1.1 解决什么问题？

见题面 task.md。

### 1.2 具体任务是什么？

平台在隐藏的 3 个固定案例上运行本 Skill；每个案例的输入为 `/input/case.json` 与材料，输出为符合案例 `output_contract` 的 `result.json` 与可编辑交付物。调用方式见 `SKILL.md`。预期结果与判断标准即题面评分维度：。

## 二、好作品

### 2.1 实际做出了什么？

`SKILL.md`（meaning-preserving-passage-rewrite）与 `scripts/`（rewrite_audit.py）。运行要求：Python 3.9+ 标准库（如题面另有要求以题面为准）。

### 2.2 有什么好方法？

见 `SKILL.md` 正文；核心是：Agent 先读真实输入，确定性脚本复核 `result.json` 的契约字段、来源哈希与诚实状态，不合格即报错。

## 三、好效果

### 3.1 效果怎么样？

- release 级 `verify-result --strict`：**失败（退出 2）**：ases/r7-candidate/submission/example/tracks/writing/ai-e194e609/releases/r7-candidate/submission/scripts/rewrite_audit.py': [Errno 2] No such file or directory

- 单测：包内无 tests/
- **与不加 Skill 的对照**：未做。平台在隐藏案例上生成；本地无模型调用。

### 3.2 亮点是什么？

以 `SKILL.md` 所述方法为准；本文件不额外声明未实测的收益。

### 3.3 遗憾是什么？

- 本包未在本地端到端实跑（依赖模型产出）；公开样例与失败路径需在正式评测前补齐。
- GitHub 公开链接：缺失或未核验。

# 第二部分｜Nice to Have

## 四、行业研究与见贤思齐

见 `checks/excellent-work-readiness-20261208/feishu-reviews/12月赛57题-周赛点评对照.md` 中本题的周赛点评。

## 五、开发心得与失败尝试

见 release 目录下的迭代记录。

## 六、真实用户反馈

暂无。
