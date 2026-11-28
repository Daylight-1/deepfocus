"""错题的并发约束（reviewer #5）。

`answer_question` 以前是"先查再写"，两个并发作答会插两条错题行
（错题本出现重复题、wrong_count/mastery 分裂）。
这里守住"一人一题只有一条记录"的元数据约束 —— 建表/迁移漏了会红。
"""

from deepfocus.models.question import Mistake


def test_mistake_has_unique_user_question_index():
    idx = {i.name: i for i in Mistake.__table__.indexes}
    assert "uq_df_mistake_user_question" in idx, "错题表缺少唯一索引声明"
    assert idx["uq_df_mistake_user_question"].unique is True, "索引必须是 UNIQUE（upsert 依赖它）"
    cols = [c.name for c in idx["uq_df_mistake_user_question"].columns]
    assert cols == ["user_id", "question_id"], f"唯一键列不对：{cols}"