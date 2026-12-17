import logging

from fastapi import FastAPI

from app.admin import setup_admin
from app.api import auth, tasks, users
from app.core.config import get_settings
from app.middleware import request_logging_middleware

# uvicorn only configures its own loggers; this makes our access log visible too.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Task Manager API", version="0.1.0")
app.middleware("http")(request_logging_middleware)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(tasks.router)


@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    """Liveness check. Docker, Nginx and Kubernetes will all call this later."""
    # Touching settings here makes a missing/invalid config fail loudly at the
    # first request rather than deep inside some later feature.
    get_settings()
    return {"status": "ok"}


setup_admin(app)
