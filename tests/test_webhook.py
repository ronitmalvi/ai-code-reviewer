import hashlib
import hmac
import json

from fastapi.testclient import TestClient

import app.main as main


def signed(payload: dict) -> tuple[bytes, str]:
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"test-secret", body, hashlib.sha256).hexdigest()
    return body, sig


PR_EVENT = {
    "action": "opened",
    "installation": {"id": 42},
    "repository": {"name": "demo", "owner": {"login": "me"}},
    "pull_request": {"number": 7, "head": {"sha": "abc"}, "title": "T", "body": None,
                     "draft": False},
}


def post(client, payload, event="pull_request", sig=None):
    body, good_sig = signed(payload)
    return client.post("/webhook", content=body, headers={
        "X-GitHub-Event": event, "X-Hub-Signature-256": sig or good_sig,
        "Content-Type": "application/json",
    })


def test_rejects_bad_signature():
    with TestClient(main.app) as client:
        assert post(client, PR_EVENT, sig="sha256=nope").status_code == 401


def test_ping():
    with TestClient(main.app) as client:
        assert post(client, {"zen": "hi"}, event="ping").json() == {"msg": "pong"}


def test_pr_opened_is_queued(monkeypatch):
    queued = []
    monkeypatch.setattr(main, "enqueue_review", lambda job, bg: queued.append(job))
    with TestClient(main.app) as client:
        resp = post(client, PR_EVENT)
    assert resp.status_code == 202
    assert queued[0] == {"installation_id": 42, "owner": "me", "repo": "demo", "number": 7,
                         "head_sha": "abc", "title": "T", "body": ""}


def test_draft_and_closed_are_ignored(monkeypatch):
    queued = []
    monkeypatch.setattr(main, "enqueue_review", lambda job, bg: queued.append(job))
    draft = json.loads(json.dumps(PR_EVENT))
    draft["pull_request"]["draft"] = True
    closed = {**PR_EVENT, "action": "closed"}
    with TestClient(main.app) as client:
        post(client, draft)
        post(client, closed)
    assert queued == []
