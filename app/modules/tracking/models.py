from datetime import datetime
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Delivery(Base):
    __tablename__ = "deliveries"
    delivery_id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    shipment_id: Mapped[int] = mapped_column(ForeignKey("shipments.shipment_id"), unique=True)
    receiver_type: Mapped[str] = mapped_column(String(20))
    receiver_document_type: Mapped[str] = mapped_column(String(10))
    receiver_document_number: Mapped[str] = mapped_column(String(20))
    receiver_name: Mapped[str] = mapped_column(String(100))
    receiver_phone: Mapped[str] = mapped_column(String(15))
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    validated_by_user_id: Mapped[int] = mapped_column(ForeignKey("internal_users.user_id"))
