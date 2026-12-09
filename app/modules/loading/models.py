from datetime import datetime
from decimal import Decimal
from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Integer, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Truck(Base):
    __tablename__ = "trucks"
    truck_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    truck_code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    length_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    width_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    height_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    load_capacity_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class LoadOrder(Base):
    __tablename__ = "load_orders"
    load_order_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    load_order_code: Mapped[str] = mapped_column(String(20), unique=True)
    request_key: Mapped[str] = mapped_column(String(36), unique=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    truck_id: Mapped[int] = mapped_column(ForeignKey("trucks.truck_id"))
    driver_user_id: Mapped[int] = mapped_column(ForeignKey("internal_users.user_id"))
    origin_agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.agency_id"))
    status: Mapped[str] = mapped_column(String(15), default="PLANNED")
    flow_mode: Mapped[str] = mapped_column(String(20))
    current_revision: Mapped[int] = mapped_column(Integer, default=0)
    departed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    arrived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class LoadDetail(Base):
    __tablename__ = "load_order_details"
    load_order_id: Mapped[int] = mapped_column(ForeignKey("load_orders.load_order_id"), primary_key=True)
    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.shipment_id"), primary_key=True)
    load_sequence: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))


class Placement(Base):
    __tablename__ = "shipment_placements"
    __table_args__ = (ForeignKeyConstraint(["load_order_id", "shipment_id"], ["load_order_details.load_order_id", "load_order_details.shipment_id"]),)
    placement_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    load_order_id: Mapped[int] = mapped_column(BigInteger)
    shipment_id: Mapped[int] = mapped_column(BigInteger)
    revision: Mapped[int] = mapped_column(Integer)
    placement_source: Mapped[str] = mapped_column(String(25))
    placement_status: Mapped[str] = mapped_column(String(15))
    position_x_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    position_y_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    position_z_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    oriented_length_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    oriented_width_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    oriented_height_cm: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    orientation_code: Mapped[str] = mapped_column(String(30))
    model_version: Mapped[str | None] = mapped_column(String(80))
    correction_context: Mapped[str | None] = mapped_column(String(255))
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP"))
