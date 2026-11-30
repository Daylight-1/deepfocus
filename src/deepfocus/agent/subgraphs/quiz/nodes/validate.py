"""validate 节点：纯函数校验，不调模型、不碰 DB。

只做"能不能落库"的硬校验；题目质量（是否考到重点、干扰项好坏）不在这里判。
以后多题型在这里按 type 分支加规则。
"""

import re

from deepfocus.agent.subgraphs.quiz.options import clean_options
from deepfocus.agent.subgraphs.quiz.state import QuizGenState
from deepfocus.agent.subgraphs.quiz.tags import normalize_tags


def _stem_key(stem: str) -> str:
    return re.sub(r"\s+", " ", (stem or "").strip()).lower()


def validate(state: QuizGenState) -> dict:
    drafts = state.get("drafts") or []
    questions: list[dict] = []
    errors: list[str] = []
    seen: set[str] = set()

    for i, d in enumerate(drafts):
        qtype = d.get("type") or "single"
        stem = (d.get("stem") or "").strip()
        if not stem:
            errors.append(f"第 {i + 1} 题：题干为空")
            continue
        stem_limit = 600 if qtype in ("short", "calc") else 400
        if len(stem) > stem_limit:
            errors.append(f"第 {i + 1} 题：题干超过 {stem_limit} 字")
            continue
        key = _stem_key(stem)
        if key in seen:
            errors.append(f"第 {i + 1} 题：与前面的题重复，已丢弃")
            continue
        seen.add(key)

        options = clean_options(d.get("options") or [])
        base = {
            "type": qtype,
            "stem": stem,
            "options": options,
            "explanation": (d.get("explanation") or "").strip(),
            "source": int(d.get("source") or 0),
            "tags": normalize_tags(d.get("tags")),
        }

        if qtype == "single":
            if len(options) != 4:
                errors.append(f"第 {i + 1} 题：单选必须有 4 个选项，实际 {len(options)}")
                continue
            idx = int((d.get("answer") or {}).get("index", d.get("answer_index", -1)))
            if not 0 <= idx <= 3:
                errors.append(f"第 {i + 1} 题：答案下标越界 {idx}")
                continue
            questions.append({**base, "answer": {"index": idx}, "answer_index": idx})
        elif qtype == "multiple":
            if not 4 <= len(options) <= 6:
                errors.append(f"第 {i + 1} 题：多选选项要 4~6 个，实际 {len(options)}")
                continue
            raw = (d.get("answer") or {}).get("indices") or []
            idx = sorted({int(x) for x in raw})
            if len(idx) < 2 or len(idx) >= len(options):
                errors.append(f"第 {i + 1} 题：多选正确项要 ≥2 且不能全对")
                continue
            if any(x < 0 or x >= len(options) for x in idx):
                errors.append(f"第 {i + 1} 题：多选答案下标越界")
                continue
            questions.append({**base, "answer": {"indices": idx}, "answer_index": None})
        elif qtype == "true_false":
            if len(options) != 2:
                errors.append(f"第 {i + 1} 题：判断题必须有 2 个选项")
                continue
            val = (d.get("answer") or {}).get("value")
            if not isinstance(val, bool):
                errors.append(f"第 {i + 1} 题：判断题答案必须是 true/false")
                continue
            questions.append({**base, "answer": {"value": val}, "answer_index": 0 if val else 1})
        elif qtype == "fill":
            raw = (d.get("answer") or {}).get("blanks") or []
            blanks = []
            for group in raw:
                variants = [str(v).strip() for v in group if str(v).strip()]
                if not variants:
                    blanks = []
                    break
                blanks.append(variants[:4])
            holes = len(re.findall(r"_{2,}", stem))
            if not 1 <= len(blanks) <= 4:
                errors.append(f"第 {i + 1} 题：填空要 1~4 个空")
                continue
            if holes != len(blanks):
                errors.append(f"第 {i + 1} 题：题干 {holes} 个空，答案 {len(blanks)} 个")
                continue
            questions.append({**base, "options": [], "answer": {"blanks": blanks},
                              "answer_index": None})
        elif qtype == "short":
            ans = d.get("answer") or {}
            reference = (ans.get("reference") or "").strip()
            raw = ans.get("rubric") or []
            rubric = []
            for p in raw:
                point = str((p or {}).get("point") or "").strip()
                score = int((p or {}).get("score") or 0)
                if point and 1 <= score <= 3:
                    rubric.append({"point": point, "score": score})
            total = sum(p["score"] for p in rubric)
            if not reference:
                errors.append(f"第 {i + 1} 题：简答题缺参考答案")
                continue
            if not 1 <= len(rubric) <= 4 or total > 10:
                errors.append(f"第 {i + 1} 题：简答题 rubric 不合法（1~4 点、总分≤10）")
                continue
            questions.append({**base, "options": [], "answer": {
                "reference": reference, "rubric": rubric, "max_score": total,
            }, "answer_index": None})
        elif qtype == "calc":
            ans = d.get("answer") or {}
            reference = (ans.get("reference") or "").strip()
            final_answer = (ans.get("final_answer") or "").strip()
            raw = ans.get("rubric") or []
            rubric = []
            for p in raw:
                point = str((p or {}).get("point") or "").strip()
                score = int((p or {}).get("score") or 0)
                if point and 1 <= score <= 3:
                    rubric.append({"point": point, "score": score})
            total = sum(p["score"] for p in rubric)
            if not reference or not final_answer:
                errors.append(f"第 {i + 1} 题：计算题缺参考答案/最终答案")
                continue
            if not 1 <= len(rubric) <= 4 or total > 10:
                errors.append(f"第 {i + 1} 题：计算题 rubric 不合法（1~4 点、总分≤10）")
                continue
            questions.append({**base, "options": [], "answer": {
                "reference": reference, "rubric": rubric, "max_score": total,
                "final_answer": final_answer,
            }, "answer_index": None})
        else:
            errors.append(f"第 {i + 1} 题：暂不支持的题型 {qtype}")

    return {"questions": questions, "errors": errors}