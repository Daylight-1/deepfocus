from fastapi import Header


async def get_current_user_id(x_user_id: int = Header()) -> int:
    return x_user_id
