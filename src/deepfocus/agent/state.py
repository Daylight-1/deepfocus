from langgraph.graph.message import MessagesState
from langgraph.managed import RemainingSteps


class ChatState(MessagesState):
    # —— 调用方每轮传入 ——
    retrieved: list[dict]  # 只有 RAG_PREPASS=1 的旧路径会填
    # —— 本轮计数：dispatch 清零，after_tools 累加 ——
    tool_rounds: int
    cited_chunks: list[dict]
    # —— 答题反馈（2026-11-28）：用户答完卡片后由系统注入，**不是用户消息** ——
    # {stem, options, choice, answer_index, correct, explanation}
    quiz_feedback: dict
    # 本轮是否已经推过出题卡片：模型可能连续调 create_questions，
    # 不拦就会一轮弹好几张卡（实测 8 次）
    quiz_pushed: bool
    # —— 收工交接：chat_model 写要点，write_answer 读它写正文（2026-11-27）——
    final_outline: str
    # —— 任务合同（2026-12-03）：目标 / 约束 / 交付物 / 验收 / 预算 ——
    # 由 task_init 写入；老会话没有该字段时按 None 处理。
    task_spec: dict | None
    # 验收失败后最多修 1 次；失败原因注入下一轮提示。
    accept_round: int
    accept_failures: list[str]
    # 执行步骤（Todo）：由合同确定性拆解，工具执行后推进。
    task_steps: list[dict]
    # 运行管控（2026-12-03）：工具签名 / 开始时间 / 中止原因
    tool_signatures: list[str]
    task_started_at: float
    supervisor_failures: list[str]
    # —— 跨轮历史压缩（2026-11-30）：旧轮被摘掉后留下的滚动摘要，由系统提示注入 ——
    history_summary: str
    # —— 多智能体最小版（2026-12-08）——
    # planner 的产物（每轮重写）：目标 + 有序步骤；空 = 本轮没规划（flag 关 / 简单问答）
    plan_goal: str
    plan_steps: list[dict]
    # reviewer 打回的理由与次数：修 1 轮后无论结果都交给 accept，避免无限循环
    review_issues: list[str]
    review_hint: str
    review_rounds: int
    # 本轮 `save_plan` 真正写进库的计划 id（0 = 没保存过）。验收按它精确查，
    # 不用"最近一份计划"近似 —— 那可能是另一个科目/更晚的一周（2026-12-09）。
    last_saved_plan_id: int
    # 待审草稿（2026-12-09）：多智能体开着时，`write_answer` 先生成到这里**不流给用户**，
    # reviewer 通过后才变成最终回答并推出去。这样"打回重写"不会让用户先看到废稿。
    # 关着时永远是空串（走原来的真流式路径）。
    answer_draft: str
    # —— 本轮技能（2026-12-08）：名字而不是对象，checkpoint 要能序列化 ——
    # 存 state 而不是放 ctx：resume（确认卡之后）不经过 dispatch，只有它会留下来。
    # 空串 = 没用技能（全量工具）。
    skill: str
    # —— 框架托管（只读）：防撞 recursion_limit ——
    remaining_steps: RemainingSteps


# 2026-11-27 删掉了两个字段：
#   mode            —— "chat | plan" 的分支没通电（全仓只有一处写死 "chat"），
#                      计划能力走的是 save_plan 工具 + 确认卡，不需要模式。
#   revision_round  —— 只服务于"计划改第几版"，随 plan 分支一起下线。