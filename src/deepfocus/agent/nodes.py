from langchain_core.messages import SystemMessage
from deepfocus.agent.state import ChatState
from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import SYSTEM_PROMPT, RAG_PROMPT


def _build_system(state: ChatState) -> str:
    chunks = state.get("retrieved") or []
    if not chunks:
        return SYSTEM_PROMPT                      # 没资料就干净地回答
    context = "\n\n".join(
        f"[{i}] 《{c['source_name'].split('/')[-1]}》{c['heading']}\n{c['content']}"
        for i, c in enumerate(chunks, 1)
    )
    return f"{SYSTEM_PROMPT}\n\n{RAG_PROMPT.format(context=context)}"

async def call_model(state:ChatState)->dict:
    msgs = [SystemMessage(content=_build_system(state)), *state["messages"]]
    ai=await get_chat_model().ainvoke(msgs)
    return {"messages":[ai]}
