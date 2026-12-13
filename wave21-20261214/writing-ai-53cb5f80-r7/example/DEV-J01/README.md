# DEV-J01 开发样例（r5）

这是作者自建的开发测试样例，用来复现 r5 的读取、分组和证据源核验流程。它不是官方 P01，不含 C01—C03 原稿、答案或内部评分标签，也不能当作平台 A/B 成绩。

## 文件

| 文件 | 用途 |
| --- | --- |
| `input.json` | 8 个候选、D06 分组、现场输出契约和“自建测试”声明 |
| `input.docx` | 19 段计划性监测研究样例；含黄色高亮、同段序数分组和只读附录。原始 `.docx` 二进制不随 submission 上传（平台只支持文本资源），完整文件与哈希保存在 `judgment/releases/r5-candidate/fixtures/DEV-J01-input.docx` |
| `extracted.json` | `scripts/extract_docx_judgment.py` 的确定性提取结果 |
| `result_archived_r1.json` | r1 的归档开发运行输出 |
| `result_r5.json` | r5 在 ZCode 上的实际运行输出 |
| `run_record_archived_r1.json` | r1 运行记录（模型/随机设置未报告，路径已归一化） |
| `run_record_r5.json` | r5 运行记录（模型、工具、哈希、核验结果） |
| `verify_archived_r1.json` | r1 输出核验报告；D06 有 1 个 error |
| `verify_r5.json` | r5 输出核验报告；0 error，0 warning |

## 复现

```bash
python3 ../../scripts/extract_docx_judgment.py \
  --input input.json \
  --output extracted.json

python3 ../../scripts/verify_judgment_output.py \
  --output result_r5.json \
  --input input.json \
  --extracted extracted.json
```

## 结果

8 个候选的判断：

- 应修改：D03（无依据的价值拔高）、D07（把计划效果写成已证明的普遍结论）。
- 应保留：D01（事件定义）、D02（方法顺序）、D04（未开展/构造示例边界）、D05（适用条件与未验证范围）、D06（两项独立测量及范围限定）、D08（比较边界）。

r1 与 r5 的二元判断 8/8 相同。r5 的八项表述是本次独立重写，不是逐字复制 r1；可核验的字段差异在 D06：r1 把 `input.json` 的 `candidate_groups` 文本写进了 `source_evidence`，核验器判为无依据引文；r5 改为引用 `word/document.xml` P14 的正文原句，核验通过。

## 限制

- 样例只有正文段落，没有表格、原生批注、脚注或尾注；这些分支由提取器和单元测试覆盖，不在本样例中展示。
- 样例是开发材料，不是盲测材料；r1/r5 的判断一致性只证明行为没有因证据源规则发生换轴，不证明官方分数会提高。
- 官方公共 manifest 未提供 Word/P01 材料，本包不声称完成官方 P01 运行。
