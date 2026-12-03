"""LLM 裁判：只判“答案质量/幻觉”，程序能判的（工具、状态）不交给它。

为什么用项目里的 `get_judge_model()` 而不是随手拿生成模型：
判分器是“尺子”，换尺子历史分数就不可比。项目已经把 `JUDGE_MODEL` 单独配置，
这里复用同一把尺子（不填会回退到 `LLM_MODEL`）。
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE_DIR / "src"))


class JudgeVerdict(BaseModel):
    """裁判的结构化输出。"""

    score: int = Field(ge=0, le=10, description="0~10 分；6 分以下算不合格")
    correct: bool = Field(description="答案是否在事实上正确/可用")
    hallucination: bool = Field(description="是否出现材料/期望要点里没有的依据（编造）")
    reason: str = Field(max_length=200, description="一句话理由，指出扣分点")


SYSTEM = """你是严格的学习助手评测员。根据【问题】【期望要点】【可用资料】【回答】判断回答质量。

评分标准（0~10）：
- 9~10：覆盖全部期望要点，表述准确，没有编造；
- 6~8：覆盖主要要点，有小遗漏或不够精确；
- 3~5：只覆盖一部分，或表述模糊；
- 0~2：答非所问、明显错误、或大量编造。

关于 `hallucination`：
- 只有“与【可用资料】/【期望要点】**相矛盾**的具体事实”，或“声称引用了资料里**不存在**的章节/原文/数字”，才算 true；
- 工具返回的统计/元数据、当前日期、通用知识（即使资料里没写）都不算幻觉；
- 拿不准时给 false，不要把“补充说明”一律判成编造。

关于**额外补充**：
- 以下不算“不严谨”：由【今天】日期或常识简单推导出的日期/数值；用户没指定时的“默认/建议”参数；
  工具返回的统计/元数据；明确标注为通用知识的解释。
- 只有把资料里没有的**规则/事实**陈述成确定事实（例如“非周日就顺延到下一个周日”），才算不严谨，
  `score` 最高 5。
不要因为回答“简短”或“措辞不同”扣分。只输出结构化结果。"""


async def judge_answer(case: dict, answer: str, source_context: str = "") -> dict:
    """返回 {score, correct, hallucination, reason} 或 {error}；失败不抛出。"""
    points = case.get("expected_points") or []
    if not points:
        return {"error": "case 没有 expected_points，跳过裁判"}

    points_text = "\n".join(f"- {p}" for p in points)
    source_block = (
        f"\n【可用资料】\n{source_context[:6000]}\n" if source_context.strip() else ""
    )
    user = (
        f"【今天】{date.today().isoformat()}\n\n"
        f"【问题】\n{case.get('input') or ' / '.join(case.get('turns') or [])}\n\n"
        f"【期望要点】\n{points_text}\n"
        f"{source_block}\n"
        f"【回答】\n{answer[:4000]}"
    )

    try:
        from deepfocus.agent.llm import get_judge_model

        model = get_judge_model()
        verdict = await model.with_structured_output(JudgeVerdict).ainvoke(
            [SystemMessage(content=SYSTEM), HumanMessage(content=user)]
        )
        return verdict.model_dump()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"[:300]}