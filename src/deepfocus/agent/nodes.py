from langchain_core.messages import SystemMessage

from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import NO_RAG_PROMPT, RAG_PROMPT, SYSTEM_PROMPT
from deepfocus.agent.state import ChatState


def _build_system(state: ChatState) -> str:
    chunks = state.get("retrieved") or []
    if not chunks:
        # 没有召回时也必须约束 —— 否则模型会把「笔记里没有的东西」当成通用知识长篇作答，
        # 用户会误以为那是他自己的笔记内容
        return f"{SYSTEM_PROMPT}\n\n{NO_RAG_PROMPT}"
    context = "\n\n".join(
        f"[{i}] 《{c['source_name'].split('/')[-1]}》{c['heading']}\n{c['content']}"
        for i, c in enumerate(chunks, 1)
    )
    return f"{SYSTEM_PROMPT}\n\n{RAG_PROMPT.format(context=context)}"

async def call_model(state:ChatState)->dict:
    msgs = [SystemMessage(content=_build_system(state)), *state["messages"]]
    ai=await get_chat_model().ainvoke(msgs)
    return {"messages":[ai]}
