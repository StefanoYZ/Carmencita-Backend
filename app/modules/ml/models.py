from datetime import datetime
from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, JSON, String, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Dataset(Base):
    __tablename__ = "training_datasets"
    dataset_version: Mapped[str] = mapped_column(String(80), primary_key=True)
    content: Mapped[dict] = mapped_column(JSON)
    representative_reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    review_note: Mapped[str | None] = mapped_column(String(500))
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class ModelVersion(Base):
    __tablename__ = "model_versions"
    model_version: Mapped[str] = mapped_column(String(80), primary_key=True)
    dataset_version: Mapped[str] = mapped_column(ForeignKey("training_datasets.dataset_version"))
    parameters: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class Evaluation(Base):
    __tablename__ = "model_evaluations"
    evaluation_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    model_version: Mapped[str] = mapped_column(ForeignKey("model_versions.model_version"))
    dataset_version: Mapped[str] = mapped_column(ForeignKey("training_datasets.dataset_version"))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluated_group_count: Mapped[int] = mapped_column(Integer)
    metrics: Mapped[dict] = mapped_column(JSON)
    result: Mapped[str] = mapped_column(String(15))
    notes: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class ActiveModel(Base):
    __tablename__ = "active_model"
    slot: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("model_evaluations.evaluation_id"))
