from datetime import datetime
from decimal import Decimal
from sqlalchemy import BigInteger,Boolean,DateTime,ForeignKey,Integer,Numeric,String,Text,text
from sqlalchemy.orm import Mapped,mapped_column
from app.core.database import Base


class Claim(Base):
    __tablename__="claims"
    claim_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    request_key: Mapped[str]=mapped_column(String(36),unique=True)
    request_fingerprint: Mapped[str]=mapped_column(String(64))
    case_code: Mapped[str]=mapped_column(String(32),unique=True)
    shipment_id: Mapped[int]=mapped_column(ForeignKey("shipments.shipment_id"))
    handling_agency_id: Mapped[int]=mapped_column(ForeignKey("agencies.agency_id"))
    claimant_client_id: Mapped[int]=mapped_column(ForeignKey("clients.client_id"))
    claimant_role: Mapped[str]=mapped_column(String(12))
    source: Mapped[str]=mapped_column(String(12))
    category_code: Mapped[str]=mapped_column(String(40))
    description: Mapped[str]=mapped_column(Text)
    requested_solution: Mapped[str | None]=mapped_column(Text)
    status: Mapped[str]=mapped_column(String(30))
    response_due_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    first_attended_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    privacy_notice_version: Mapped[str]=mapped_column(String(40))
    privacy_notice_accepted_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[int | None]=mapped_column(ForeignKey("internal_users.user_id"))
    upload_token_hash: Mapped[str | None]=mapped_column(String(64))
    upload_token_expires_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    legal_hold: Mapped[bool]=mapped_column(Boolean,default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True))


class ClaimEvent(Base):
    __tablename__="claim_events"
    claim_event_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    claim_id: Mapped[int]=mapped_column(ForeignKey("claims.claim_id",ondelete="CASCADE"))
    actor_user_id: Mapped[int | None]=mapped_column(ForeignKey("internal_users.user_id"))
    event_type: Mapped[str]=mapped_column(String(30))
    from_status: Mapped[str | None]=mapped_column(String(30))
    to_status: Mapped[str | None]=mapped_column(String(30))
    internal_note: Mapped[str | None]=mapped_column(Text)
    occurred_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))


class ClaimResolution(Base):
    __tablename__="claim_resolutions"
    resolution_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    request_key: Mapped[str]=mapped_column(String(36),unique=True)
    request_fingerprint: Mapped[str]=mapped_column(String(64))
    claim_id: Mapped[int]=mapped_column(ForeignKey("claims.claim_id",ondelete="CASCADE"))
    resolution_type: Mapped[str]=mapped_column(String(16))
    description: Mapped[str]=mapped_column(Text)
    amount: Mapped[Decimal | None]=mapped_column(Numeric(10,2))
    currency: Mapped[str | None]=mapped_column(String(3))
    payment_method: Mapped[str | None]=mapped_column(String(30))
    payment_reference: Mapped[str | None]=mapped_column(String(100))
    verification_status: Mapped[str]=mapped_column(String(16))
    recorded_by_user_id: Mapped[int]=mapped_column(ForeignKey("internal_users.user_id"))
    verified_by_user_id: Mapped[int | None]=mapped_column(ForeignKey("internal_users.user_id"))
    verified_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))


class ClaimAttachment(Base):
    __tablename__="claim_attachments"
    attachment_id: Mapped[int]=mapped_column(BigInteger().with_variant(Integer,"sqlite"),primary_key=True)
    claim_id: Mapped[int]=mapped_column(ForeignKey("claims.claim_id",ondelete="CASCADE"))
    resolution_id: Mapped[int | None]=mapped_column(ForeignKey("claim_resolutions.resolution_id",ondelete="CASCADE"))
    uploaded_by_user_id: Mapped[int | None]=mapped_column(ForeignKey("internal_users.user_id"))
    attachment_purpose: Mapped[str]=mapped_column(String(24))
    object_key: Mapped[str]=mapped_column(String(64),unique=True)
    file_name: Mapped[str]=mapped_column(String(180))
    content_type: Mapped[str]=mapped_column(String(80))
    file_size_bytes: Mapped[int]=mapped_column(Integer)
    sha256: Mapped[str]=mapped_column(String(64))
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=text("CURRENT_TIMESTAMP"))
    delete_after: Mapped[datetime | None]=mapped_column(DateTime(timezone=True))
