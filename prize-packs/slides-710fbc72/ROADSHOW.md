# 3 分钟路演：组会 deck 发出去前的机械检查

## 0:00–0:30 问题

把 deck 发给导师或合作者前，总有几个问题靠肉眼漏掉：模板占位符没换、页码缺一页、某页数字找不到出处、页脚还挂着内部文件名、图表页文字挤到框外。人工翻一遍五分钟起步，改完还得再翻一遍。

这个技能把检查变成三条命令：结构、证据锚点、交付契约各查一遍，出 JSON 报告。

## 0:30–1:30 演示

```bash
cd prize-packs/slides-710fbc72
python3 -I skills/scripts/slides_audit.py inspect-pptx --pptx input/repaired_deck.pptx \
  --preview-dir input --require-slide-numbers --strict --json-out output/inspect.json
python3 -I skills/scripts/slides_audit.py verify-grounding --pptx input/repaired_deck.pptx \
  --evidence input/evidence.json --strict --json-out output/grounding.json
python3 -I skills/scripts/slides_audit.py verify-result --result input/result.json \
  --base-dir input --strict --json-out output/result-audit.json
```

实测 0.11 / 0.10 / 0.09 秒。5 页 deck：页码 1–5 全在，备注覆盖 5/5，没有溢框、没有低对比、没有占位符泄漏；5 页数字全部锚到 evidence，未锚定 0 条；result.json 引用的 PDF 存在。三条都退出 0。

## 1:30–2:10 失败路径

拿未填充的 3 页模板直接跑：

```text
exit 1，6 个错误
placeholder_text ×3
missing_slide_number ×3
```

模板里的 `{{S1_0}}` 还没换、页码也没加，脚本一次全报出来。这就是“发出去前 10 秒能拦住”的那类问题。

## 2:10–2:40 收益

- 检查项是机械的：页码、备注覆盖、字号下限、对比度、框内溢出、占位符、内部工件名、数字锚点、页脚来源。
- 报告是 JSON，能进 CI；每次改完 deck 重跑，差异可对。
- 不判断审美，只判断“能不能交”。

## 2:40–3:00 边界

- 只查 `.pptx` 结构、文本与预览图；版式好不好看仍要人看。
- 证据锚点要求数字能在 evidence JSON 里找到，且页脚写明章节/页码/表号；找不到就报错，不猜。
- 预览图需要自己渲染（LibreOffice + pdftoppm），脚本不负责渲染。

## 现场问答备料

| 问 | 答 |
|---|---|
| 和 PowerPoint 自带检查器有什么区别 | 自带检查器不管“数字有没有出处”“页脚是不是内部文件名”“页码是否每页都在”；这里把这些写成可复跑的断言 |
| 会不会误报 | 阈值可调（字数、字号、对比度、备注覆盖）；`--strict` 才把 error 变退出码，默认非阻塞 |
| 能不能查别人发来的 deck | 能，只要给 `.pptx` 和可选的 evidence JSON；没有 evidence 时只跑结构检查 |
