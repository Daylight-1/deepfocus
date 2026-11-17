import re
from functools import lru_cache
from pathlib import Path

import tiktoken

from deepfocus.core.contracts import (
    DOCUMENT_CHUNK_HEADING_MAX_LENGTH as HEADING_MAX_LEN,
)
from deepfocus.core.config import RagSettings, get_rag_settings
from deepfocus.services.rag.formats import SLIDE_SUFFIXES

# 实测同样 800 字符：纯中文 628 token，表格密集的只有 238，差 2.6 倍。
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")


@lru_cache
def _get_encoder():
    return tiktoken.get_encoding("cl100k_base")


def count_tokens(text: str) -> int:
    """数 token，cl100k_base 近似。

    实测偏差（scripts/calibrate_tokenizer.py，2026-11-16 对 text-embedding-v3 测得；
    换 v4 后没重测，但同是 Qwen 系分词，量级应该相近）：
        中文散文 +21% / 代码块 -17% / 表格 -8% / 混合全文 +4%
        整批真实 chunk 抽样 25 条合计 +8.8%
    也就是纯中文会被高估、纯代码会被低估，混在一起的块最准——而绝大多数
    块本来就是混合内容，所以这个近似够用。

    DashScope 没有官方 Python tokenizer，硬塞 transformers 加载 Qwen 分词器
    要多下几百 MB，为这点精度不值得。后果记一下：纯代码块按默认 400 切时
    真实可能到 480 token，模型上限 8192，炸不了。
    """
    return len(_get_encoder().encode(text))


def _split_markdown(
    text: str,
    fallback_heading: str,
    min_tokens: int,
    max_tokens: int,
    min_body_budget_tokens: int,
) -> list[dict]:
    """按标题切分，返回 [{heading, content}, ...]。

    四步：按标题切 → 丢空块 → 短块合并（只在同一节内）→ 超长块二次切。

    fallback_heading：整篇没有标题时兜底（PDF 转出来就没有 #），一般传文件名。
    min_tokens：短块合并阈值；PPT 使用独立设置，默认 1 表示不合并。
    """
    raw = _cut_by_heading(text)
    merged = _merge_short(raw, min_tokens)
    fallback = fallback_heading.strip()[:HEADING_MAX_LEN]
    return [
        _to_chunk(piece, fallback)
        for piece in _split_long(
            merged, min_tokens, max_tokens, min_body_budget_tokens
        )
    ]


def split_document(
    text: str, source_name: str, settings: RagSettings | None = None
) -> list[dict]:
    """按来源类型选择切分参数，管道的统一入口。"""
    suffix = Path(source_name).suffix.lower()
    stem = Path(source_name).stem
    rag_settings = settings or get_rag_settings()
    min_tokens = (
        rag_settings.slide_min_chunk_tokens
        if suffix in SLIDE_SUFFIXES
        else rag_settings.min_chunk_tokens
    )
    return _split_markdown(
        text,
        fallback_heading=stem,
        min_tokens=min_tokens,
        max_tokens=rag_settings.max_chunk_tokens,
        min_body_budget_tokens=rag_settings.min_chunk_body_budget_tokens,
    )


def _cut_by_heading(text: str) -> list[dict]:
    """按标题切出原始块，并用路径栈维护 heading。"""
    raw: list[dict] = []
    path: dict[int, str] = {}
    buf: list[str] = []
    heading = ""
    in_code = False

    def flush() -> None:
        nonlocal buf
        body = "\n".join(buf).strip()
        buf = []
        if body:
            raw.append({"heading": heading, "body": body})

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
            buf.append(line)
            continue
        if in_code:
            buf.append(line)
            continue

        match = HEADING_RE.match(line)
        if match:
            flush()
            level = len(match.group(1))
            path[level] = match.group(2).strip()
            for deeper in [lv for lv in path if lv > level]:
                del path[deeper]
            heading = " > ".join(path[lv] for lv in sorted(path))[:HEADING_MAX_LEN]
        else:
            buf.append(line)
    flush()
    return raw


def _common_heading(a: str, b: str) -> str:
    """两个 heading 面包屑的公共前缀。"""
    if not a or not b:
        return ""
    pa = [part.strip() for part in a.split(" > ")]
    pb = [part.strip() for part in b.split(" > ")]
    common: list[str] = []
    for left, right in zip(pa, pb):
        if left != right:
            break
        common.append(left)
    return " > ".join(common)


def _rel_heading(heading: str, common: str) -> str:
    """从完整标题中去掉共同前缀"""
    if not heading or not common or heading == common:
        return ""
    prefix = common + " > "
    return heading[len(prefix) :] if heading.startswith(prefix) else heading


def _tag_subheading(body: str, heading: str, common: str) -> str:
    """合并前把子标题写回正文，避免丢失小节名。"""
    relative = _rel_heading(heading, common)
    if not relative:
        return body
    leaf = relative.split(" > ")[-1]
    return f"**{leaf}**\n\n{body}"


def _merge_short(raw: list[dict], min_tokens: int) -> list[dict]:
    """将同一节内的短块合并，跨节短块保持独立。"""
    out: list[dict] = []
    carry = ""
    carry_head = ""
    for chunk in raw:
        if carry:
            common = _common_heading(carry_head, chunk["heading"])
            if not common:
                out.append({"heading": carry_head, "body": carry})
                carry, carry_head = "", ""
            else:
                merged = (
                    f"{_tag_subheading(carry, carry_head, common)}\n\n"
                    f"{_tag_subheading(chunk['body'], chunk['heading'], common)}"
                )
                chunk["body"] = merged
                chunk["heading"] = common
                carry, carry_head = "", ""

        if count_tokens(chunk["body"]) < min_tokens:
            carry = chunk["body"]
            carry_head = chunk["heading"]
            continue
        out.append(chunk)

    if carry:
        common = _common_heading(out[-1]["heading"], carry_head) if out else ""
        if out and common:
            out[-1]["body"] = (
                f"{_tag_subheading(out[-1]['body'], out[-1]['heading'], common)}"
                f"\n\n{_tag_subheading(carry, carry_head, common)}"
            )
            out[-1]["heading"] = common
        else:
            out.append({"heading": carry_head, "body": carry})
    return out


def _split_long(
    chunks: list[dict],
    min_tokens: int,
    max_tokens: int,
    min_body_budget_tokens: int,
) -> list[dict]:
    """按含标题的 token 预算拆分超长块，并保留原 heading。"""
    out: list[dict] = []
    for chunk in chunks:
        head_tokens = count_tokens(chunk["heading"]) + 2 if chunk["heading"] else 0
        budget = max(max_tokens - head_tokens, min_body_budget_tokens)
        if count_tokens(chunk["body"]) <= budget:
            out.append(chunk)
            continue

        pieces = _split_long_text(chunk["body"], budget)
        fixed: list[str] = []
        for piece in pieces:
            if fixed and count_tokens(piece) < min_tokens:
                fixed[-1] = fixed[-1] + "\n\n" + piece
            else:
                fixed.append(piece)
        if len(fixed) > 1 and count_tokens(fixed[0]) < min_tokens:
            head = fixed.pop(0)
            fixed[0] = head + "\n\n" + fixed[0]
        for piece in fixed:
            out.append({"heading": chunk["heading"], "body": piece})
    return out


def _split_long_text(text: str, max_tokens: int) -> list[str]:
    """空行分段、合并到预算上限；超长段再按句末拆分或硬切。"""
    paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
    pieces: list[str] = []
    buf = ""
    for paragraph in paragraphs:
        if count_tokens(paragraph) > max_tokens:
            if buf:
                pieces.append(buf)
                buf = ""
            pieces.extend(_split_long_para(paragraph, max_tokens))
            continue

        candidate = f"{buf}\n\n{paragraph}" if buf else paragraph
        if buf and count_tokens(candidate) > max_tokens:
            pieces.append(buf)
            buf = paragraph
        else:
            buf = candidate

    if buf:
        pieces.append(buf)
    return pieces


def _split_long_para(para: str, max_tokens: int) -> list[str]:
    """按句末标点拆分，单句仍超长时硬切。"""
    pieces: list[str] = []
    buf = ""
    for sentence in re.split(r"(?<=[。！？；\n])", para):
        if not sentence:
            continue
        if buf and count_tokens(buf + sentence) > max_tokens:
            pieces.append(buf)
            buf = ""
        buf += sentence
        while count_tokens(buf) > max_tokens:
            head, buf = _hard_cut(buf, max_tokens)
            pieces.append(head)
    if buf.strip():
        pieces.append(buf)
    return pieces


def _hard_cut(text: str, max_tokens: int) -> tuple[str, str]:
    """二分查找不超过 token 上限的最长字符前缀。"""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if count_tokens(text[:mid]) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    lo = max(lo, 1)
    return text[:lo], text[lo:]


def _to_chunk(piece: dict, fallback_heading: str = "") -> dict:
    """把 heading 拼入 chunk content，为正文提供上下文。"""
    heading = piece["heading"] or fallback_heading
    body = piece["body"]
    content = f"{heading}\n\n{body}" if heading else body
    return {"heading": heading or None, "content": content}
