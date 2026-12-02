from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("document_type", "document_number", name="uq_clients_document"),
        CheckConstraint("document_type IN ('DNI','RUC','CE','PASAPORTE')", name="ck_clients_document_type"),
        CheckConstraint("length(trim(full_name)) > 0", name="ck_clients_name"),
        CheckConstraint("length(trim(phone)) > 0", name="ck_clients_phone"),
        CheckConstraint("email IS NULL OR email LIKE '%@%'", name="ck_clients_email"),
    )

    client_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    document_type: Mapped[str] = mapped_column(String(10), nullable=False)
    document_number: Mapped[str] = mapped_column(String(20), nullable=False)
    full_name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str] = mapped_column(String(15), nullable=False)
    email: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
