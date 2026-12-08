# slides-ppt-710fbc72 奖金包

> **GitHub 公开链接**：https://github.com/ZcwDev/evidence-bound-revision/tree/45cb30616117884d2044f54e6f4d5832a858736d/prize-packs/slides-710fbc72（匿名 200，提交 45cb306，含 2026-12-08 晚全部修复）

> 12 月 8 日 CR 后的冻结包见 [首批提交复核](../../SUBMIT_BATCH_20261208.md)。下文的 dry-run 数据描述历史本地演示包。

对应赛题：学术 PPT `ppt-710fbc72`，release `r6-candidate`，Law-8 盲评 47.5/50（+16.0）。官方最高 75；12 月已用 4 次，**只剩 1 次**。

## 包里有什么

```text
skills/                   r6 提交内容（SKILL.md、slides_audit.py、fill_template.py、fill_placeholders.py、check_render.py）
input/                    5 页 deck、evidence.json、result.json、PDF、5 张 2000×1125 PNG
output/                   交付 deck + PDF + PNG + result.json + 三份审计 JSON
trace.clean.jsonl         真实 agent 跑三条审计与失败路径的会话，35 事件，trace validate 通过
skillpkg/                 提交用技能目录（skills/evidence-mapped-template-slides/）
run-record.json           命令、耗时、哈希、失败路径、未提交声明
ROADSHOW.md               3 分钟路演脚本与问答备料
```

## 复跑

```bash
cd prize-packs/slides-710fbc72
python3 -I skills/scripts/slides_audit.py inspect-pptx --pptx input/repaired_deck.pptx \
  --preview-dir input --require-slide-numbers --strict --json-out output/inspect.json
python3 -I skills/scripts/slides_audit.py verify-grounding --pptx input/repaired_deck.pptx \
  --evidence input/evidence.json --strict --json-out output/grounding.json
python3 -I skills/scripts/slides_audit.py verify-result --result input/result.json \
  --base-dir input --strict --json-out output/result-audit.json
```

## 已验证

- inspect 0.12 秒、grounding 0.11 秒、result 0.11 秒；三条 `--strict` 都退出 0。
- 5 页 deck：页码 1–5 全在，备注覆盖 5/5，无溢框/低对比/占位符泄漏；5 页数字全部锚定，未锚定 0；result 引用 7 个文件都存在。
- 失败路径：未填充的 3 页模板报 6 个错误（`placeholder_text` ×3、`missing_slide_number` ×3），退出 1。
- 真实轨迹 35 事件；`submit --dry-run` 退出 0，bundle 1,891,923 字节（`ddb67196…`），11 个 expected outputs。

## 边界

- 只查结构与文本锚点，审美判断仍要人。
- 预览图需要外部渲染；脚本不负责渲染。
- 没有提交，等授权。该题 12 月只剩 1 次 attempt，提交前要再确认。

## 实用性说明（2026-12-08 按官方作品模板整理）

**解决什么问题**：Adapt academic presentations to a supplied PPTX/POTX template with publication-grade narrative arc, one shared layout grid, visible slide numbers on every editable page, clean source-only footers, native master/layout in

**怎么运行**（无模型、无网络，三条命令内）：
```sh
sh demo/run_demo.sh
```
本机结果：一键通过：示例被接受、篡改被拒绝；单次 0.057–0.184 秒。

**示例与失败路径**：`demo/run_demo.sh` 先让技能自带的校验器接受公开示例，再对一份故意改坏的副本做校验，必须拒绝。

**真实使用情况（如实）**：包内示例为合成公开样例；尚未收集课题组真实用户反馈。平台正式评测在隐藏案例上由 Agent 实际运行。

**边界**：见 `SKILL.md`「Boundaries」与 `SUBMISSION.md` 3.3。

**运行记录**：`run-record.json` → `practical_use_demo`（命令、退出码、耗时）；技能文件哈希在升级前后一致（`skill_files_untouched: true`），本次只增加了演示与说明文件。
**真实科研场景适配（2026-12-09，单调改进）**：文本输入增加编码兜底（UTF-8 优先、失败才试 GB18030/CP1252/Latin-1），中文机构导出的 GB18030 文件不再崩溃或读成乱码；对原本能处理的输入输出逐字节不变，回归：演示退出码与打补丁前一致。
