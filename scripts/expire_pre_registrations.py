"""Explicit scheduled administrative task; never run at application startup."""
from app.core.database import get_session_factory
from app.modules.shipments.service import expire_pending


if __name__ == "__main__":
    with get_session_factory()() as session:
        count = expire_pending(session)
    print(f"Pre-registros vencidos procesados: {count}")
