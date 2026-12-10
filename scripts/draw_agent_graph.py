"""用 Pillow 画 Agent 图（本机没有 graphviz / mermaid 渲染器时用它）。

⚠️ 这张图是**手绘布局**，不是从 `build_graph()` 自动导出的（机器没装 graphviz）。
    所以加节点/改边时**必须同步改这里**，否则会像 2026-12-08 之前那样：
    代码已经 9 节点，图还停在 6 节点、连 `accept` 都没画。
    Mermaid 版本（`docs/agent-graph.mmd`）与这张图保持同一份结构，改一处要改两处。
    真实节点集合由 `scripts/precheck/check_graph_nodes.py` 钉着（9 个 + 2 条静态边），
    数量对不上时它会红 —— 改图前先跑一遍它。
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# 仓库根相对定位（不写死绝对路径，换机器也能跑）
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "agent-graph.png"
FONT = r"C:\Windows\Fonts\msyh.ttc"
FONT_BD = r"C:\Windows\Fonts\msyhbd.ttc"

W, H = 1560, 1240
BG = "#fbfaff"
NODE_FILL = "#f2f0ff"
NODE_LINE = "#7c6cf0"
OPT_FILL = "#eef7f0"          # 多智能体节点（默认关）用浅绿区分
OPT_LINE = "#3f9a63"
TEXT = "#1c1b22"
MUTED = "#6b6a78"
ACCENT = "#e8e3ff"

# (节点名, 中心 x, 中心 y, 宽, 高, 说明行)
LAYOUT = [
    ("dispatch", 780, 160, 320, 78, ["入口：校验 context / 清零计数", "建 TaskSpec + Todo、历史压缩"]),
    ("planner", 780, 282, 320, 78, ["多智能体（默认关）", "开干前拆 2~4 步 → 注入系统提示"]),
    ("chat_model", 780, 416, 340, 92, ["决策：动态工具目录", "thought + 动作 / 收工"]),
    ("tools", 360, 560, 280, 92, ["ToolNode", "16 个本地工具 + MCP proxy"]),
    ("after_tools", 360, 720, 300, 92, ["记账：引用 / 预算 / supervisor", "推 sources · quiz"]),
    ("write_answer", 1180, 416, 300, 92, ["收工写作 / 讲评正文", "真流式（唯一 delta 来源）"]),
    ("reviewer", 1180, 560, 300, 92, ["多智能体（默认关）", "查四件事，打回最多 1 轮"]),
    ("accept", 1180, 720, 300, 92, ["按 TaskSpec 验收", "失败最多修 1 次"]),
    ("fallback", 780, 880, 320, 82, ["预算用完 / 验收失败 / 中止", "给可解释的一句话，不硬交"]),
]

OPTIONAL = {"planner", "reviewer"}


def load(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def arrow(draw: ImageDraw.ImageDraw, pts, color=NODE_LINE, width=3):
    draw.line(pts, fill=color, width=width, joint="curve")
    import math

    x1, y1 = pts[-2]
    x2, y2 = pts[-1]
    ang = math.atan2(y2 - y1, x2 - x1)
    size = 13
    a1, a2 = ang + math.radians(155), ang - math.radians(155)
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
    f_sub = load(FONT, 15)
    f_node = load(FONT_BD, 21)
    f_desc = load(FONT, 15)
    f_edge = load(FONT, 14)
    f_note = load(FONT, 15)

    d.text((60, 34), "DeepFocus · Agent 图", font=f_title, fill=TEXT)
    d.text(
        (60, 74),
        "9 个节点 · 只有 2 条静态边（START→dispatch、tools→after_tools），其余全走 Command",
        font=f_sub,
        fill=MUTED,
    )
    d.text(
        (60, 98),
        "planner / reviewer 始终注册：AGENT_MULTI_AGENT_ENABLED=false（默认）时只做一次判断就放行，不调模型",
        font=f_sub,
        fill=OPT_LINE,
    )

    x_dispatch, y_dispatch = center("dispatch")[:2]
    x_plan, y_plan = center("planner")[:2]
    x_chat, y_chat = center("chat_model")[:2]
    x_tools, y_tools, w_tools, h_tools = center("tools")
    x_after, y_after, w_after, h_after = center("after_tools")
    x_write, y_write = center("write_answer")[:2]
    x_rev, y_rev = center("reviewer")[:2]
    x_acc, y_acc = center("accept")[:2]
    x_fb, y_fb = center("fallback")[:2]

    # —— 主干（竖直）——
    arrow(d, [(x_dispatch, y_dispatch + 39), (x_plan, y_plan - 39)])
    d.text((x_dispatch + 12, (y_dispatch + y_plan) // 2 - 10), "Command", font=f_edge, fill=MUTED)
    arrow(d, [(x_plan, y_plan + 39), (x_chat, y_chat - 46)], color=OPT_LINE)

    # —— chat_model 分叉 ——
    arrow(d, [(x_chat - 150, y_chat + 46), (x_tools + 40, y_tools - h_tools // 2)])
    d.text((x_chat - 400, y_chat + 62), "要调工具", font=f_edge, fill=MUTED)
    arrow(d, [(x_chat + 150, y_chat + 46), (x_write - 60, y_write - 46)])
    d.text((x_chat + 150, y_chat - 66), "收工 / 讲评轮", font=f_edge, fill=MUTED)

    # —— tools → after_tools（唯一静态边之二）——
    arrow(d, [(x_tools, y_tools + h_tools // 2), (x_after, y_after - h_after // 2)], color="#16a34a")
    d.text((x_tools + 8, (y_tools + y_after) // 2), "静态边", font=f_edge, fill="#16a34a")

    # —— after_tools 回 chat_model（左侧通道）——
    arrow(
        d,
        [
            (x_after - w_after // 2, y_after - 10),
            (150, y_after - 10),
            (150, y_chat + 10),
            (x_chat - 170, y_chat + 10),
        ],
    )
    d.text((160, (y_after + y_chat) // 2), "继续查", font=f_edge, fill=MUTED)

    # —— after_tools → fallback ——
    arrow(d, [(x_after + 40, y_after + h_after // 2), (x_fb - 90, y_fb - 41)])
    d.text((x_after + 60, y_after + 74), "超预算 / 打转", font=f_edge, fill=MUTED)

    # —— write_answer → reviewer → accept ——
    arrow(d, [(x_write, y_write + 46), (x_rev, y_rev - 46)])
    arrow(d, [(x_rev, y_rev + 46), (x_acc, y_acc - 46)], color=OPT_LINE)

    # —— reviewer 打回 / accept 失败：都回 chat_model，共用右侧通道（标注合并）——
    arrow(
        d,
        [
            (x_rev - 150, y_rev - 10),
            (1000, y_rev - 10),
            (1000, y_chat + 10),
            (x_chat + 170, y_chat + 10),
        ],
        color=OPT_LINE,
    )
    d.text((1008, 466), "打回 / 验收失败", font=f_edge, fill=OPT_LINE)
    d.text((1008, 486), "回 chat_model（各 ≤1 次）", font=f_edge, fill=OPT_LINE)

    # —— accept 通过 → END ——
    ex, ey = 1450, y_acc
    d.ellipse([ex - 46, ey - 26, ex + 46, ey + 26], fill="#fdecea", outline="#e57373", width=2)
    d.text((ex - 18, ey - 12), "END", font=f_desc, fill=TEXT)
    arrow(d, [(x_acc + 150, y_acc), (ex - 50, ey)])

    # —— accept 失败 → fallback ——
    arrow(d, [(x_acc - 60, y_acc + 46), (x_fb + 90, y_fb - 41)])
    d.text((x_acc - 200, y_acc + 66), "仍失败", font=f_edge, fill=MUTED)

    # —— fallback → END（右侧绕上去，别横穿整张图）——
    arrow(
        d,
        [(x_fb + 160, y_fb), (1290, y_fb), (1290, ey + 26), (ex - 8, ey + 26)],
    )
    d.text((1180, y_fb - 24), "Command → END", font=f_edge, fill=MUTED)

    # —— 节点 ——
    for name, x, y, w, h, desc in LAYOUT:
        optional = name in OPTIONAL
        d.rounded_rectangle(
            [x - w // 2, y - h // 2, x + w // 2, y + h // 2],
            radius=16,
            fill=OPT_FILL if optional else NODE_FILL,
            outline=OPT_LINE if optional else NODE_LINE,
            width=2,
        )
        tw_ = d.textlength(name, font=f_node)
        d.text((x - tw_ / 2, y - h // 2 + 10), name, font=f_node, fill=TEXT)
        for i, line in enumerate(desc):
            if not line:
                continue
            lw = d.textlength(line, font=f_desc)
            d.text((x - lw / 2, y - h // 2 + 40 + i * 19), line, font=f_desc, fill=MUTED)

    # —— 图例 ——
    legend_y = 970
    d.rounded_rectangle([60, legend_y - 12, W - 60, legend_y + 62], radius=14, fill=ACCENT)
    d.text((84, legend_y), "紫线 = 主链路（Command 路由）", font=f_note, fill=TEXT)
    d.text((400, legend_y), "绿线 = 静态边 / 多智能体节点与边（默认关）", font=f_note, fill=OPT_LINE)
    d.text(
        (860, legend_y),
        "预算闸：tool_rounds ≥ 8 或 remaining_steps ≤ 2 → fallback",
        font=f_note,
        fill=MUTED,
    )

    # ===== 题库子图（独立编译，不注册进 chat graph）=====
    panel = [60, 1055, W - 60, H - 30]
    d.rounded_rectangle(panel, radius=18, fill="#f3f7ff", outline="#2563eb", width=2)
    d.text((84, 1072), "题库子图（独立编译，不注册进 chat graph）", font=f_node, fill=TEXT)
    d.text(
        (84, 1104),
        "调用链：create_questions 工具 / HTTP → question_service → quiz_graph；Send 按题型扇出，图里不碰 DB",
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

    sy = 1185
    d.rounded_rectangle([90, sy - 20, 160, sy + 20], radius=10, fill="#e8f0ff", outline="#2563eb", width=2)
    d.text((104, sy - 12), "START", font=f_desc, fill=TEXT)
    sub_node(300, sy, 200, 70, "plan", "拆题型 / 发 Send")
    sub_node(670, sy, 280, 70, "generate_type", "按 type 出题（一次一批）")
    sub_node(1060, sy, 220, 70, "validate", "4 选项 / rubric / 去重")
    d.rounded_rectangle([1270, sy - 20, 1340, sy + 20], radius=10, fill="#e8f0ff", outline="#2563eb", width=2)
    d.text((1284, sy - 12), "END", font=f_desc, fill=TEXT)

    arrow(d, [(160, sy), (200, sy)], color="#2563eb")
    arrow(d, [(400, sy), (530, sy)], color="#2563eb")
    d.text((428, sy - 33), "Send（按题型）", font=f_edge, fill="#2563eb")
    arrow(d, [(810, sy), (950, sy)], color="#2563eb")
    d.text((848, sy - 33), "drafts", font=f_edge, fill="#2563eb")
    arrow(d, [(1170, sy), (1270, sy)], color="#2563eb")

    img.save(OUT)
    print("saved", OUT, OUT.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()