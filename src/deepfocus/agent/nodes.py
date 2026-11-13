from langchain_core.messages import SystemMessage
from deepfocus.agent.state import ChatState
from deepfocus.agent.llm import get_chat_model
from deepfocus.agent.prompts import SYSTEM_PROMPT


async def call_model(state:ChatState)->dict:
    msgs = [SystemMessage(content=SYSTEM_PROMPT), *state["messages"]]
    ai=await get_chat_model().ainvoke(msgs)
    return {"messages":[ai]}
