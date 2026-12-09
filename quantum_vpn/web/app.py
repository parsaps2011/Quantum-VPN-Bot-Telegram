"""FastAPI application entrypoint for Quantum VPN Mini App + Payment Callbacks."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from quantum_vpn.core.logging_setup import setup_logging
from quantum_vpn.db.session import get_session_factory, init_db
from quantum_vpn.services.settings import seed_initial_data
from quantum_vpn.web.api_admin import router as admin_router
from quantum_vpn.web.api_payments import router as payments_router
from quantum_vpn.web.api_user import router as user_router

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    setup_logging()
    await init_db()
    factory = get_session_factory()
    async with factory() as session:
        await seed_initial_data(session)
        await session.commit()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Quantum VPN Mini App & API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.include_router(user_router)
    app.include_router(admin_router)
    app.include_router(payments_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "quantum-vpn"}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        async def serve_miniapp() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app()
