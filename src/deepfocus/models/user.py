from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from deepfocus.models.base import Base


class User(Base):
    """账号：登录后由它签发 JWT，业务表仍然只存 user_id（不加外键）。

    为什么 username 单独加唯一索引：
        业务表都是 `where user_id = :u`，user_id 才是隔离键；
        但登录时要靠 username 找人，没有唯一约束就能注册出两个同名账号。

    为什么不加外键：
        和现有 7 张业务表保持一致（ADR 里定过：靠 user_id 逻辑关联，不建 FK）。
        好处是删用户不用级联，坏处要靠代码保证不出现孤儿数据。

    ⚠️ password_hash 存的是「盐:哈希」，不是明文，也不是裸哈希 ——
       盐必须每个用户独立，否则同一密码算出同一哈希，能被彩虹表反查。
    """

    __tablename__ = "df_user"
    __table_args__ = {"comment": "账号表：登录签发 JWT，业务表用 user_id 做租户隔离"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, comment="主键，即业务表里的 user_id")
    username: Mapped[str] = mapped_column(
        String(32), unique=True, index=True, comment="登录名，全局唯一，1~32 字"
    )
    password_hash: Mapped[str] = mapped_column(
        String(255), comment="密码哈希，格式「盐hex:哈希hex」，scrypt 派生"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default="true", comment="是否启用；停用后登录直接拒绝（已签发的 JWT 到期前仍有效）"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), comment="创建时间"
    )
