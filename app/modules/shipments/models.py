from datetime import datetime
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Computed, DateTime, FetchedValue, ForeignKey, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Shipment(Base):
    __tablename__ = "shipments"

    shipment_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    pre_registration_code: Mapped[str | None] = mapped_column(String(15), unique=True)
    shipment_code: Mapped[str | None] = mapped_column(String(15), unique=True, server_default=FetchedValue(), server_onupdate=FetchedValue())
    shipment_status: Mapped[str] = mapped_column(String(15), nullable=False)
    register_channel: Mapped[str] = mapped_column(String(7), nullable=False)
    collection_mode: Mapped[str] = mapped_column(String(11), nullable=False)
    sender_client_id: Mapped[int] = mapped_column(ForeignKey("clients.client_id"), nullable=False)
    sender_phone: Mapped[str] = mapped_column(String(15), nullable=False)
    receiver_client_id: Mapped[int] = mapped_column(ForeignKey("clients.client_id"), nullable=False)
    receiver_phone: Mapped[str] = mapped_column(String(15), nullable=False)
    origin_agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"), nullable=False)
    destination_agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(25), nullable=False)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=False)
    length_cm: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    width_cm: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    height_cm: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    volume_cm3: Mapped[Decimal] = mapped_column(Numeric(10, 2), Computed("round(length_cm * width_cm * height_cm, 2)", persisted=True))
    fragility: Mapped[str] = mapped_column(String(6), nullable=False)
    security_password: Mapped[str] = mapped_column(String(255), nullable=False)
    base_orientation: Mapped[str | None] = mapped_column(String(30))
    pre_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    preparation_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    in_transit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    at_destination_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    canceled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason_code: Mapped[str | None] = mapped_column(String(40))
    privacy_notice_version: Mapped[str | None] = mapped_column(String(30))
    privacy_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    price: Mapped["ShipmentPrice"] = relationship(uselist=False, cascade="all, delete-orphan", lazy="selectin")


class ShipmentPrice(Base):
    __tablename__ = "shipment_prices"

    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.shipment_id"), primary_key=True)
    tariff_id: Mapped[int] = mapped_column(ForeignKey("route_tariffs.tariff_id"), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    igv: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    is_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ShipmentEvent(Base):
    __tablename__ = "shipment_events"

    event_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.shipment_id"), nullable=False)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(15))
    to_status: Mapped[str] = mapped_column(String(15), nullable=False)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
