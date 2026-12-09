from fastapi import APIRouter

from app.modules.identity.management_router import permissions_router, roles_router, users_router
from app.modules.identity.router import router as identity_router
from app.modules.agencies.router import router as agencies_router
from app.modules.clients.router import router as clients_router
from app.modules.destinations.router import router as destinations_router
from app.modules.quotes.router import router as quotes_router
from app.modules.shipments.router import router as shipments_router
from app.modules.payments.router import router as payments_router
from app.modules.receipts.router import router as receipts_router
from app.modules.tracking.router import router as tracking_router
from app.modules.loading.router import router as loading_router
from app.modules.ml.router import router as ml_router
from app.modules.reports.router import router as reports_router
from app.modules.pickups.router import router as pickups_router
from app.modules.assistant.router import router as assistant_router
from app.modules.claims.router import router as claims_router


api_router = APIRouter()
api_router.include_router(identity_router)
api_router.include_router(agencies_router)
api_router.include_router(clients_router)
api_router.include_router(destinations_router)
api_router.include_router(quotes_router)
api_router.include_router(shipments_router)
api_router.include_router(payments_router)
api_router.include_router(receipts_router)
api_router.include_router(tracking_router)
api_router.include_router(loading_router)
api_router.include_router(ml_router)
api_router.include_router(reports_router)
api_router.include_router(pickups_router)
api_router.include_router(assistant_router)
api_router.include_router(claims_router)
api_router.include_router(users_router)
api_router.include_router(roles_router)
api_router.include_router(permissions_router)
