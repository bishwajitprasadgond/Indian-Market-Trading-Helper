"""Builds the FastAPI app and runs it."""
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from .api.routes import router
from .core import config as C
from .engine import registry

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(_app):
    registry.start_autostart()
    yield
    registry.stop_all()


def create_app() -> FastAPI:
    app = FastAPI(title="NIFTY Desk", lifespan=lifespan)
    app.include_router(router)
    return app


app = create_app()


def main():
    uvicorn.run(app, host=C.HOST, port=C.PORT, log_level="warning")
