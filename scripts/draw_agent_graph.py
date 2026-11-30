"""用 Pillow 画 Agent 图（本地没有 graphviz / mermaid 渲染器时用它）。

主图节点/边按 `build_graph().get_graph()` 的拓扑维护；底部单独画**题库子图**
（`agent/subgraphs/quiz/graph.py`）—— 子图是独立编译的，不是聊天图节点，
但图上必须能看到它的 plan → generate_type → validate。
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(r"E:\DeepFocus\docs\agent-graph.png")
FONT = r"C:\Windows\Fonts\msyh.ttc"
FONT_BD = r"C:\Windows\Fonts\msyhbd.ttc"

W, H = 1500, 1250
BG = "#fbfaff"
NODE_FILL = "#f2f0ff"
NODE_LINE = "#7c6cf0"
TEXT = "#1c1b22"
MUTED = "#6b6a78"
ACCENT = "#e8e3ff"

# (节点名, 中心 x, 中心 y, 宽, 高, 说明行)
LAYOUT = [
    ("dispatch", 750, 90, 250, 78, ["入口：校验 context", "清零本轮计数"]),
    ("chat_model", 750, 250, 300, 96, ["决策：结构化一步", "thought + 动作/收工"]),
    ("tools", 380, 430, 260, 92, ["ToolNode", "15 个工具并发"]),
    ("after_tools", 380, 610, 280, 96, ["记账：引用 / 预算", "推 sources / quiz"]),
    ("write_answer", 1120, 430, 280, 96, ["收工写作 / 讲评正文", "真流式（唯一 delta 来源）"]),
    ("fallback", 1120, 610, 240, 82, ["预算用完的兜底话术", ""]),
]

EDGES = [
    ("dispatch", "chat_model", "Command", "straight"),
    ("chat_model", "tools", "要调工具", "curve"),
    ("chat_model", "write_answer", "收工 / 讲评轮", "straight"),
    ("tools", "after_tools", "静态边", "straight"),
    ("after_tools", "chat_model", "继续查", "curve-back"),
    ("after_tools", "fallback", "超预算", "straight"),
]


def load(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def arrow(draw: ImageDraw.ImageDraw, pts, color=NODE_LINE, width=3):
    draw.line(pts, fill=color, width=width, joint="curve")
    # 箭头
    x1, y1 = pts[-2]
    x2, y2 = pts[-1]
    dx, dy = x2 - x1, y2 - y1
    import math

    ang = math.atan2(dy, dx)
    size = 13
    a1 = ang + math.radians(155)
    a2 = ang - math.radians(155)
    draw.polygon(
        [
            (x2, y2),
            (x2 + size * math.cos(a1), y2 + size * math.sin(a1)),
            (x2 + size * math.cos(a2), y2 + size * math.sin(a2)),
        ],
        fill=color,
    )


def center(name):
    for n, x, y, w, h, _ in LAYOUT:
        if n == name:
            return x, y, w, h
    raise KeyError(name)


def main() -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    f_title = load(FONT_BD, 30)
    f_node = load(FONT_BD, 21)
    f_desc = load(FONT, 15)
    f_edge = load(FONT, 15)
    f_note = load(FONT, 15)

    d.text((60, 40), "DeepFocus · Agent 图", font=f_title, fill=TEXT)
    d.text(
        (60, 78),
        "6 个节点 / 10 条边（只有 2 条静态边，其余全走 Command）",
        font=f_desc,
        fill=MUTED,
    )

    # 边
    dx, dy, dw, dh = center("dispatch")
    cx, cy, cw, ch = center("chat_model")
    tx, ty, tw, th = center("tools")
    ax, ay, aw, ah = center("after_tools")
    wx, wy, ww, wh = center("write_answer")
    fx, fy, fw, fh = center("fallback")

    arrow(d, [(dx, dy + dh // 2), (cx, cy - ch // 2)])
    d.text((dx + 12, (dy + dh // 2 + cy - ch // 2) // 2), "Command", font=f_edge, fill=MUTED)

    # chat_model → tools（斜直线，别和回边打架）
    arrow(d, [(cx - cw // 2 + 40, cy + ch // 2), (tx + 30, ty - th // 2)])
    d.text((cx - 430, cy + 60), "要调工具", font=f_edge, fill=MUTED)

    # chat_model → write_answer（右弧）
    arrow(d, [(cx + cw // 2, cy + 20), (cx + 240, cy + 60), (wx - 20, wy - wh // 2)])
    d.text((cx + 250, cy + 46), "收工 / 讲评轮", font=f_edge, fill=MUTED)

    # tools → after_tools（静态边）
    arrow(d, [(tx, ty + th // 2), (ax, ay - ah // 2)], color="#16a34a")
    d.text((tx + 8, (ty + th // 2 + ay - ah // 2) // 2), "静态边", font=f_edge, fill="#16a34a")

    # after_tools → chat_model（回边沿最左侧走，避免穿过 tools）
    arrow(
        d,
        [
            (ax - aw // 2, ay - 10),
            (120, ay - 10),
            (120, cy + 10),
            (cx - cw // 2, cy + 10),
        ],
    )
    d.text((132, (ay + cy) // 2), "继续查", font=f_edge, fill=MUTED)

    # after_tools → fallback
    arrow(d, [(ax + aw // 2, ay), (fx - fw // 2, fy)])
    d.text(((ax + aw // 2 + fx - fw // 2) // 2 - 26, ay - 26), "超预算", font=f_edge, fill=MUTED)

    # 节点
    for name, x, y, w, h, desc in LAYOUT:
        box = [x - w // 2, y - h // 2, x + w // 2, y + h // 2]
        d.rounded_rectangle(box, radius=16, fill=NODE_FILL, outline=NODE_LINE, width=2)
        tw_ = d.textlength(name, font=f_node)
        d.text((x - tw_ / 2, y - h // 2 + 12), name, font=f_node, fill=TEXT)
        for i, line in enumerate(desc):
            if not line:
                continue
            lw = d.textlength(line, font=f_desc)
            d.text((x - lw / 2, y - h // 2 + 42 + i * 19), line, font=f_desc, fill=MUTED)

    # 图例（主图区域）
    legend_y = 870
    d.rounded_rectangle([60, legend_y - 12, W - 60, legend_y + 58], radius=14, fill=ACCENT)
    d.text((84, legend_y), "实线 = 静态边（add_edge）", font=f_note, fill=TEXT)
    d.text((380, legend_y), "虚线/曲线 = Command 动态路由", font=f_note, fill=TEXT)
    d.text(
        (760, legend_y),
        "预算闸：tool_rounds ≥ 8 或 remaining_steps ≤ 2 → fallback",
        font=f_note,
        fill=MUTED,
    )

    # ===== 题库子图（独立编译，不注册进 chat graph）=====
    panel = [60, 950, W - 60, H - 30]
    d.rounded_rectangle(panel, radius=18, fill="#f3f7ff", outline="#2563eb", width=2)
    d.text((84, 966), "题库子图（独立编译，不注册进 chat graph）", font=f_node, fill=TEXT)
    d.text(
        (84, 998),
        "调用链：create_questions 工具 / HTTP → question_service → quiz_graph；"
        "Send 按题型扇出，图里不碰 DB",
        font=f_desc,
        fill=MUTED,
    )

    def sub_node(x, y, w, h, title, desc):
        d.rounded_rectangle(
            [x - w // 2, y - h // 2, x + w // 2, y + h // 2],
            radius=12, fill="#e8f0ff", outline="#2563eb", width=2,
        )
        tw_ = d.textlength(title, font=f_node)
        d.text((x - tw_ / 2, y - 14), title, font=f_node, fill=TEXT)
        if desc:
            dw_ = d.textlength(desc, font=f_desc)
            d.text((x - dw_ / 2, y + 12), desc, font=f_desc, fill=MUTED)

    # START / plan / generate_type / validate / END
    d.rounded_rectangle([90, 1105, 160, 1145], radius=10, fill="#e8f0ff", outline="#2563eb", width=2)
    d.text((104, 1112), "START", font=f_desc, fill=TEXT)
    sub_node(300, 1125, 200, 70, "plan", "拆题型 / 发 Send")
    sub_node(670, 1125, 280, 70, "generate_type", "按 type 出题（一次一批）")
    sub_node(1060, 1125, 220, 70, "validate", "4 选项 / rubric / 去重")
    d.rounded_rectangle([1270, 1105, 1340, 1145], radius=10, fill="#e8f0ff", outline="#2563eb", width=2)
    d.text((1284, 1112), "END", font=f_desc, fill=TEXT)

    # 子图边
    arrow(d, [(160, 1125), (200, 1125)], color="#2563eb")
    arrow(d, [(400, 1125), (530, 1125)], color="#2563eb")
    d.text((428, 1092), "Send（按题型）", font=f_edge, fill="#2563eb")
    arrow(d, [(810, 1125), (950, 1125)], color="#2563eb")
    d.text((848, 1092), "drafts", font=f_edge, fill="#2563eb")
    arrow(d, [(1170, 1125), (1270, 1125)], color="#2563eb")

    img.save(OUT)
    print("saved", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()