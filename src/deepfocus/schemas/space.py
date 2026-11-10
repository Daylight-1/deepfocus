from pydantic import BaseModel, ConfigDict
from pydantic import Field
from datetime import datetime

class SpaceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=12, description="空间名，1~12 字；同一用户下唯一")

class SpaceOut(BaseModel):
    id: int = Field(..., description="空间 ID")
    name: str
    created_at: datetime = Field(..., description="创建时间")
    model_config = ConfigDict(from_attributes=True)


