from datetime import datetime
from sqlalchemy import BigInteger, DateTime, Float, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class ResourceMeasurement(Base):
    __tablename__ = "resource_measurements"
    measurement_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    operation: Mapped[str] = mapped_column(String(24), nullable=False)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    wall_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    process_cpu_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    energy_kwh: Mapped[float | None] = mapped_column(Float)
    emissions_kg: Mapped[float | None] = mapped_column(Float)
    energy_status: Mapped[str] = mapped_column(String(32), nullable=False)
    boundary: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
