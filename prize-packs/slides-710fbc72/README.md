# slides-ppt-710fbc72 奖金包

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
