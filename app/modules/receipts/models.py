from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Integer, JSON, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Receipt(Base):
    __tablename__ = "receipts"
    receipt_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.payment_id"), unique=True, nullable=False)
    receipt_type: Mapped[str] = mapped_column(String(15), nullable=False)
    series: Mapped[str | None] = mapped_column(String(10))
    number: Mapped[int | None] = mapped_column(Integer)
    receipt_status: Mapped[str] = mapped_column(String(15), nullable=False, default="PENDING")
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="PEN")
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    provider_name: Mapped[str | None] = mapped_column(String(30))
    provider_reference: Mapped[str | None] = mapped_column(String(100))
    provider_status_code: Mapped[str | None] = mapped_column(String(30))
    provider_message: Mapped[str | None] = mapped_column(String(255))
    reserved_series: Mapped[str | None] = mapped_column(String(10))
    reserved_number: Mapped[int | None] = mapped_column(Integer)
    provider_payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class ReceiptAttempt(Base):
    __tablename__ = "receipt_attempts"
    __table_args__ = (UniqueConstraint("receipt_id", "request_key"),)
    request_key: Mapped[str] = mapped_column(String(36), primary_key=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.receipt_id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReceiptFile(Base):
    __tablename__ = "receipt_files"
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.receipt_id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(3), primary_key=True)
    object_key: Mapped[str] = mapped_column(String(64), unique=True)
    content_type: Mapped[str] = mapped_column(String(80))
    sha256: Mapped[str] = mapped_column(String(64))


class ReceiptFileVersion(Base):
    __tablename__ = "receipt_file_versions"
    __table_args__ = (
        ForeignKeyConstraint(["receipt_id", "request_key"], ["receipt_attempts.receipt_id", "receipt_attempts.request_key"]),
        UniqueConstraint("request_key", "kind"),
    )
    version_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    receipt_id: Mapped[int] = mapped_column(ForeignKey("receipts.receipt_id"), nullable=False)
    request_key: Mapped[str | None] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(3), nullable=False)
    object_key: Mapped[str] = mapped_column(String(64), nullable=False)
    content_type: Mapped[str] = mapped_column(String(80), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result_status: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_status_code: Mapped[str | None] = mapped_column(String(30))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
