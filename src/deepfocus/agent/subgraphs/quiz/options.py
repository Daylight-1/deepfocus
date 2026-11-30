"""选项清洗：模型有时把「A. 」「B、」写进选项正文，前端又加一遍字母，会变成「A A. …」。"""

import re

_PREFIX = re.compile(r"^[A-Fa-f][\.、,，:：\)]\s*")


def clean_options(options: list) -> list[str]:
    return [_PREFIX.sub("", str(o).strip()) for o in options]