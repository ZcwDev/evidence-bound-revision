# 可编辑产物与预览

先检查现场资源清单和已有工具，只选择本次格式需要的链条。下列为常见调用形式，实际路径、依赖和文件名取自本次任务；不依赖作者本机工具目录。

## Word

有现成模板或修订对象时从副本开始，保留其段落、字体、引用和页面设置。局部替换不要把带不同格式的run、域、链接或公式压成一段纯文本。新建时可用现场提供的 `python-docx`：

```python
from docx import Document
from docx.shared import Pt

doc = Document()
doc.styles['Normal'].font.name = 'Times New Roman'
doc.styles['Normal'].font.size = Pt(12)
# 按已写出的实际文稿添加原生标题、段落和表格；不从本参考抄写研究内容。
doc.add_heading(actual_title, 0)
for heading, paragraphs in actual_sections:
    doc.add_heading(heading, 1)
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
doc.save(actual_output_path)
```

这是接口示意，不是现成答案。中文等语言需为实际使用的样式和run设置环境存在的相应字体；有模板则遵守模板而非上述默认字体。表格使用原生单元格，列名写明单位；应有的脚注/引用/数学结构按要求真实实现。

生成后重新打开DOCX，核对正文、表格及关键值确实写入，保留 `.docx` 为主产物。不要把DOCX当ZIP图片容器来替代可编辑文稿。

常见预览链条是用已有 LibreOffice 转PDF，再用已有 Poppler 渲染各页：

```text
soffice -env:UserInstallation=file:///app/work/unique-lo-profile --headless --convert-to pdf --outdir /app/output /app/output/manuscript.docx
pdftoppm -png /app/output/manuscript.pdf /app/output/manuscript-page
```

使用本轮独立的实际临时profile目录，避免其他进程锁；不要改变用户全局配置。检查命令返回码、实际PDF和PNG、页数与内容；工具警告需要结合真实文件判断。预览成功不代表事实正确，仍需与材料对照。

## Markdown、LaTeX和其他指定格式

Markdown须含完整正文及必要引用、表格和章节；任务只允许Markdown时不强制额外创建Word。LaTeX任务交真实源码和依赖，使用现场编译器及指定模板，核对引用收敛、公式和表格溢出，再交PDF及源码。编译器、宏包或字体缺失时记真实错误，不能伪造成功日志。

若任务允许结构化主结果，保留完整正文字符串、原始契约字段和来源定位；如果要求实际文件，单有路径字符串不构成文件交付。

## 最终文件检查

- 实际输出目录只交明确最终版本，工作中间件放工作区；源文件、PDF和PNG来自同一最终版本。
- 每个约定的可编辑文件可打开，字词、关键数据和引用可搜索；图像预览页数正确且逐页检查。
- JSON结果可以严格序列化，实际路径有效；SHA256等完整性信息来自真实文件计算。
- 任何未完成的渲染、字体、模板、引用或材料项都记录实际影响，不把它们说成已经验证。
