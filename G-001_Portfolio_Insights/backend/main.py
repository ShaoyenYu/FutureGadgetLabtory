from contextlib import asynccontextmanager
import faulthandler
import os
import sys
import threading
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from api.fund_data import router as fund_router
from api.fund_holdings import router as fund_holdings_router
from api.fund_info import router as fund_name_router
from api.fund_ledger import router as fund_ledger_router
from clients.common import close_eastmoney_client
from clients.g002_nav import close_pg_pool
from services.ledger_db import close_ledger_pg_pool

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT: dict[int, tuple[float, str]] = {}
_REQ_SEQ = 0


def _watchdog_loop(stop_event: threading.Event) -> None:
    while not stop_event.wait(5.0):
        now = time.monotonic()
        with _INFLIGHT_LOCK:
            slow = [
                (req_id, round(now - started, 1), label)
                for req_id, (started, label) in _INFLIGHT.items()
                if now - started > 8.0
            ]
        if slow:
            print(f"[WATCHDOG] slow requests: {slow}", flush=True)
            faulthandler.dump_traceback(file=sys.stdout, all_threads=True)
            sys.stdout.flush()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    stop_event = threading.Event()
    watchdog = threading.Thread(target=_watchdog_loop, args=(stop_event,), daemon=True)
    watchdog.start()
    try:
        yield
    finally:
        stop_event.set()
        watchdog.join(timeout=1.0)
        await close_eastmoney_client()
        close_pg_pool()
        close_ledger_pg_pool()


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def _request_watchdog_middleware(request: Request, call_next):
    global _REQ_SEQ
    label = f"{request.method} {request.url.path}?{request.url.query}"
    with _INFLIGHT_LOCK:
        _REQ_SEQ += 1
        req_id = _REQ_SEQ
        _INFLIGHT[req_id] = (time.monotonic(), label)
    started = time.monotonic()
    print(f"[REQ START] #{req_id} {label}", flush=True)
    status_code = "ERR"
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        elapsed = round(time.monotonic() - started, 3)
        with _INFLIGHT_LOCK:
            _INFLIGHT.pop(req_id, None)
        print(f"[REQ END] #{req_id} {status_code} {elapsed}s", flush=True)

# Add CORS middleware to allow requests from any origin (useful for development)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.include_router(fund_router)
app.include_router(fund_name_router)
app.include_router(fund_holdings_router)
app.include_router(fund_ledger_router)
frontend_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend-vue", "dist")

if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")
else:
    print(f"Warning: Frontend directory not found at {frontend_path}")

if __name__ == "__main__":
    import uvicorn
    log_config = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logging.json")
    uvicorn.run(app, host="0.0.0.0", port=8000, log_config=log_config, log_level="info")
