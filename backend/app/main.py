from fastapi import FastAPI

from .api import router
from .db import Base, engine

app = FastAPI(title="BeOnTrack API", version="0.1.0")
app.include_router(router)


@app.on_event("startup")
def _create_tables() -> None:
    Base.metadata.create_all(engine())
