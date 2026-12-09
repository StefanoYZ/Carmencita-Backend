"""Explicit retention job. Dry-run by default; no IDs/PII/keys are printed."""
from argparse import ArgumentParser
from datetime import UTC,datetime
import calendar
from sqlalchemy import select
from app.core.database import get_session_factory
from app.core.artifacts import get_artifact_store
from app.modules.claims.models import Claim,ClaimAttachment
from app.modules.claims import router as _registered_models


def purge(session,store=None,*,execute=False,now=None):
    now=now or datetime.now(UTC)
    cutoff=now.replace(year=now.year-2,day=min(now.day,calendar.monthrange(now.year-2,now.month)[1]))
    cases=list(session.scalars(select(Claim).where(Claim.status=="CERRADO",Claim.closed_at<=cutoff,Claim.legal_hold.is_(False))
                              .order_by(Claim.claim_id).limit(100).with_for_update(skip_locked=True)))
    images=0
    for claim in cases:
        attachments=list(session.scalars(select(ClaimAttachment).where(ClaimAttachment.claim_id==claim.claim_id)))
        images+=len(attachments)
        if execute:
            for attachment in attachments:store.delete(attachment.object_key)
            session.delete(claim)
    if execute:session.commit()
    else:session.rollback()
    return {"eligibleCases":len(cases),"eligibleImages":images,"mode":"executed" if execute else "dry-run"}


if __name__=="__main__":
    parser=ArgumentParser(description="Purge up to 100 closed, expired claim files/cases without financial legal hold.")
    parser.add_argument("--execute",action="store_true",help="Actually remove eligible private objects and cases; otherwise inspect counts only.")
    args=parser.parse_args()
    with get_session_factory()() as session:
        print(purge(session,get_artifact_store() if args.execute else None,execute=args.execute))
