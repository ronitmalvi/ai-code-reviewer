"""The web server. GitHub sends webhooks here.

The endpoint must answer GitHub quickly (within 10 seconds), but a review takes
much longer. So the endpoint only verifies the request, trims the payload to what
we need, and puts a job on the Redis queue. The worker does the slow part.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import init_db
from app.reviewer import REVIEW_ACTIONS, review_pull_request
from app.security import verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="AI Code Reviewer", lifespan=lifespan)


def enqueue_review(job: dict, background: BackgroundTasks) -> None:
    settings = get_settings()
    if settings.run_inline:
        background.add_task(review_pull_request, job)
        return
    from redis import Redis
    from rq import Queue

    queue = Queue("reviews", connection=Redis.from_url(settings.redis_url))
    queue.enqueue(review_pull_request, job, job_timeout=600)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/webhook")
async def webhook(
    request: Request,
    background: BackgroundTasks,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
):
    body = await request.body()
    if not verify_signature(body, x_hub_signature_256, get_settings().github_webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid signature")

    if x_github_event == "ping":
        return {"msg": "pong"}
    if x_github_event != "pull_request":
        return {"msg": f"ignored event {x_github_event}"}

    payload = json.loads(body)
    pr = payload["pull_request"]
    if payload.get("action") not in REVIEW_ACTIONS or pr.get("draft"):
        return {"msg": "ignored action"}

    # Only what the worker needs: small jobs, no untrusted blobs in the queue
    job = {
        "installation_id": payload["installation"]["id"],
        "owner": payload["repository"]["owner"]["login"],
        "repo": payload["repository"]["name"],
        "number": pr["number"],
        "head_sha": pr["head"]["sha"],
        "title": pr.get("title") or "",
        "body": (pr.get("body") or "")[:4000],
    }
    enqueue_review(job, background)
    log.info("Queued review for %s/%s#%s", job["owner"], job["repo"], job["number"])
    return JSONResponse({"msg": "queued"}, status_code=202)
