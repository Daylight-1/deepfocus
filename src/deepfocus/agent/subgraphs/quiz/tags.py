"""知识点标签归一化（纯函数，放子图里；service 不再自己实现一份）。"""

import re


def normalize_tags(tags: list[str] | None) -> list[str]:
    """去空白、去重、截断，最多 3 个。

    模型很容易给出「B+树」「B+ 树」「b+树」三种写法；这里统一到"紧凑、可比较"。
    真正的标签词表/合并以后再做，先把同一批题里的噪音压掉。
    """
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags or []:
        s = str(raw or "").replace("\u3000", " ")
        s = re.sub(r"\s+", " ", s).strip()
        if not s:
            continue
        s = s[:20]
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= 3:
            break
    return out