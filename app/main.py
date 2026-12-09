from fastapi import FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import settings
from app.core.errors import register_error_handlers
from app.core.availability import readiness


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Carmencita Express Cargo internal API.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Claim-Capability"],
    expose_headers=["X-Request-ID", "Retry-After"],
)
register_error_handlers(app)

app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/health", tags=["system"], summary="Verificar estado del servicio")
def health_check(response: Response) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ok", "service": settings.app_name}


@app.head("/health", tags=["system"], summary="Comprobar proceso sin dependencias")
def health_head():
    return Response(headers={"Cache-Control": "no-store"})


@app.get("/ready", tags=["system"], summary="Comprobar dependencias operativas")
async def ready():
    from fastapi.responses import JSONResponse
    result = await readiness()
    return JSONResponse(result, status_code=200 if result["status"] == "ready" else 503,
                        headers={"Cache-Control": "no-store"})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="localhost", port=8000, reload=False)
