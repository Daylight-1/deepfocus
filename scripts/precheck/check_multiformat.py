"""多格式验收：pdf / pptx 经 markitdown 转 markdown 后的切分效果。

用法：
    cd /e/DeepFocus && .venv/Scripts/python.exe scripts/precheck/check_multiformat.py
    ... scripts/precheck/check_multiformat.py --doc /path/to/lecture.pdf

不传 --doc 就只测自动生成的 pptx 样本（仓库里不放任何本地真实文件路径）。
"""

import argparse
import tempfile
from pathlib import Path

from pptx import Presentation

from deepfocus.services.rag import parse_file, split_document


def make_sample_pptx() -> Path:
    """造一份典型课件：封面 + 两页内容。"""
    tmp = Path(tempfile.gettempdir()) / "_df_course_sample.pptx"
    prs = Presentation()

    s0 = prs.slides.add_slide(prs.slide_layouts[0])
    s0.shapes.title.text = "第 3 章 状态管理"
    s0.placeholders[1].text = "LangGraph 核心概念"

    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "3.1 什么是 State"
    s1.placeholders[1].text = "State 是图的共享数据结构\n它贯穿所有节点\n存消息列表与中间结果"

    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "3.2 三种实现"
    s2.placeholders[1].text = "TypedDict：官方推荐\ndataclass：要默认值\nPydantic：带校验"

    prs.save(tmp)
    return tmp


def report(path: Path) -> None:
    print(f"\n=== {path.name} ===")
    if not path.exists():
        print("  文件不存在，跳过")
        return

    text = parse_file(path)
    n_heading = sum(1 for line in text.splitlines() if line.lstrip().startswith("#"))
    chunks = split_document(text, path.name)

    print(f"  解析后字符数 : {len(text)}")
    print(f"  标题行(#)    : {n_heading}  -> {'有标题层级' if n_heading else '无标题，靠文件名兜底'}")
    print(f"  切成 chunk   : {len(chunks)} 条")
    for i, c in enumerate(chunks[:3]):
        print(f"    [{i}] heading = {c['heading']}")
        print(f"        len={len(c['content'])}  {c['content'][:70]!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description="多格式解析验收")
    parser.add_argument("--doc", type=Path, default=None, help="额外的待测文件（pdf/docx/pptx）")
    args = parser.parse_args()

    if args.doc:
        report(args.doc)
    else:
        print("\n（未传 --doc，跳过外部文件，只测自动生成的 pptx 样本）")
    report(make_sample_pptx())


if __name__ == "__main__":
    main()
