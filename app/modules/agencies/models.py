from datetime import datetime

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Integer, SmallInteger, String, DateTime, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Agency(Base):
    __tablename__ = "agencies"

    agency_id: Mapped[int] = mapped_column(SmallInteger().with_variant(Integer, "sqlite"), primary_key=True)
    agency_code: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    district: Mapped[str] = mapped_column(String(50), nullable=False)
    province: Mapped[str | None] = mapped_column(String(50))
    department: Mapped[str | None] = mapped_column(String(50))
    address: Mapped[str | None] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(15), nullable=False)
    status: Mapped[str] = mapped_column(String(15), default="INACTIVA", server_default="INACTIVA", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)


class AgencyAdminAssignment(Base):
    __tablename__ = "agency_admin_assignments"
    __table_args__ = (
        ForeignKeyConstraint(["user_id", "agency_id"], ["internal_users.user_id", "internal_users.agency_id"], ondelete="RESTRICT"),
    )

    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"), nullable=False)
