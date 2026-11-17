import logging
from functools import lru_cache
from pathlib import Path

from markitdown import MarkItDown

from deepfocus.services.rag.formats import (
    MD_SUFFIXES,
    OFFICE_SUFFIXES,
    SLIDE_NOISE_RE,
    SUPPORTED_SUFFIXES,
)

logger = logging.getLogger(__name__)


@lru_cache
def get_markitdown() -> MarkItDown:
    """实例复用：内部维护格式识别器与转换器注册表，每次新建都是白费。"""
    return MarkItDown(enable_plugins=False)


def parse_file(path: Path) -> str:
    """把单个文件解析成 markdown 纯文本 —— 格式分派的唯一入口。

    - md：直接读，utf-8-sig 剥掉 Windows 记事本的 BOM
    - pdf/docx/pptx：markitdown 统一转 markdown
    - 其他后缀：抛 ValueError，宁可炸在源头，也不要产出空文本往下传
    """
    suffix = path.suffix.lower()
    if suffix in MD_SUFFIXES:
        return path.read_text(encoding="utf-8-sig")
    if suffix in OFFICE_SUFFIXES:
        text = get_markitdown().convert(str(path)).markdown
        return SLIDE_NOISE_RE.sub("", text)
    raise ValueError(f"不支持的格式：{suffix}（{path.name}）")


def load_documents(root: Path, *, skip_errors: bool = False) -> list[dict]:
    """递归读取 root 下所有受支持的文件。

    skip_errors=True 时，单个文件解析失败只记 warning 并跳过，其余照常返回。
    批量灌库必须开这个：目录里有个损坏的 .docx（或编码错误、权限不足的 .md），
    不该让其余 80 个好文件一篇都进不了库（原来的行为是 parse_file 一抛，整批中止）。

    注意这里挡的是"后缀合法但解析炸了"。不在 SUPPORTED_SUFFIXES 里的文件（如 .txt）
    在解析前就被 continue 跳过，根本不会走到这里。

    默认 False 留给测试：静默跳过会把 fixture 本身的毛病藏起来。
    """
    docs: list[dict] = []
    failed: list[str] = []

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        try:
            content = parse_file(path)
        except Exception as err:
            if not skip_errors:
                raise
            failed.append(path.name)
            logger.warning("跳过 %s：%s", path.name, err)
            continue
        if content.strip():
            docs.append(
                {
                    "source_name": path.relative_to(root).as_posix(),
                    "content": content,
                }
            )

    if failed:
        logger.warning("%d 个文件解析失败已跳过：%s", len(failed), "、".join(failed))
    return docs
