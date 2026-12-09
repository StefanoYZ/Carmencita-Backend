from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class RouteTariff(Base):
    __tablename__ = "route_tariffs"
    __table_args__ = (
        UniqueConstraint("origin_agency_id", "destination_agency_id", "version", name="uq_route_tariff_version"),
        CheckConstraint("origin_agency_id <> destination_agency_id", name="ck_tariff_route"),
        CheckConstraint("base_rate > 0 AND weight_rate >= 0 AND volume_rate >= 0 AND medium_surcharge >= 0 AND high_surcharge >= medium_surcharge", name="ck_tariff_rates"),
        CheckConstraint("igv_rate >= 0 AND igv_rate <= 1", name="ck_tariff_igv"),
        Index("uq_active_route_tariff", "origin_agency_id", "destination_agency_id", unique=True,
              postgresql_where=text("is_active"), sqlite_where=text("is_active = 1")),
    )
    tariff_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    origin_agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"), nullable=False)
    destination_agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    base_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    weight_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    volume_rate: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    medium_surcharge: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    high_surcharge: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    igv_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
