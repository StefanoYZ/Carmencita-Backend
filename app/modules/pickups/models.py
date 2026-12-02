from datetime import datetime
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Pickup(Base):
    __tablename__="pickup_requests"
    pickup_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    request_key: Mapped[str]=mapped_column(String(36),unique=True)
    request_fingerprint: Mapped[str]=mapped_column(String(64))
    pickup_code: Mapped[str]=mapped_column(String(30),unique=True)
    origin_agency_id: Mapped[int]=mapped_column(ForeignKey("agencies.agency_id"))
    requester_client_id: Mapped[int]=mapped_column(ForeignKey("clients.client_id"))
    pickup_address: Mapped[str]=mapped_column(String(255))
    contact_phone: Mapped[str]=mapped_column(String(15))
    status: Mapped[str]=mapped_column(String(20))
    cancellation_reason: Mapped[str | None]=mapped_column(String(40))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))


class PickupEvent(Base):
    __tablename__="pickup_events"
    event_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    pickup_id: Mapped[int]=mapped_column(ForeignKey("pickup_requests.pickup_id"))
    from_status: Mapped[str | None]=mapped_column(String(20))
    to_status: Mapped[str]=mapped_column(String(20))
    actor_user_id: Mapped[int]=mapped_column(ForeignKey("internal_users.user_id"))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))
