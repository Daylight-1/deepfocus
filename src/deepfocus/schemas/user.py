from pydantic import BaseModel, Field

# 用户名上限对齐 df_user.username 的 varchar(32)：
# schema 放 50 而库里只有 32，会出现"校验通过、入库截断/报错"。
USERNAME_MAX = 32
PASSWORD_MIN = 8          # 注册下限；登录不卡（老账号可能更短）
PASSWORD_MAX = 128


class LoginIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=USERNAME_MAX)
    password: str = Field(..., min_length=1, max_length=PASSWORD_MAX)


class RegisterIn(BaseModel):
    """注册请求。

    密码下限 8 位放在 schema 里：走的是 ② 号校验处理器，统一返回 422 INVALID_INPUT，
    不需要在 service 里再手写一遍判断。
    """

    username: str = Field(..., min_length=1, max_length=USERNAME_MAX)
    password: str = Field(..., min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)


class LoginUser(BaseModel):
    id: int
    username: str


class TokenOut(BaseModel):
    """登录和注册返回同一个形状 —— 前端两处可以共用一段处理代码。"""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: LoginUser
