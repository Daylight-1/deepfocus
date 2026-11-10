# from datetime import date
#
# from sqlalchemy import BigInteger, Date
# from sqlalchemy.orm import Mapped, mapped_column
#
# from deepfocus.models.base import Base
# class StudyPlan(Base):
#     __tablename__ = "df_study_plan"
#     id:Mapped[int]=mapped_column(BigInteger,primary_key=True)
#     user_id:Mapped[int]=mapped_column(BigInteger)
#     week_start:Mapped[date]=mapped_column(Date)
