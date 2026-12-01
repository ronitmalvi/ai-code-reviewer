"""Talks to the GitHub API as a GitHub App.

Auth works in two steps:
1. Sign a short-lived JWT with the App's private key (proves "I am this App").
2. Exchange it for an installation token (proves "I may act on this repo").
The installation token is what we use for every API call.
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import jwt

from app.config import Settings


class GitHubError(RuntimeError):
    pass


class GitHubClient:
    def __init__(self, settings: Settings, installation_id: int, http: httpx.Client | None = None):
        self.settings = settings
        self.installation_id = installation_id
        self.http = http or httpx.Client(base_url=settings.github_api_url, timeout=30)
        self._token: str | None = None
        self._token_expires_at = 0.0

    # ---------- auth ----------
    def _app_jwt(self) -> str:
        private_key = Path(self.settings.github_private_key_path).read_text()
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": self.settings.github_app_id}
        return jwt.encode(payload, private_key, algorithm="RS256")

    def _installation_token(self) -> str:
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token
        resp = self.http.post(
            f"/app/installations/{self.installation_id}/access_tokens",
            headers={
                "Authorization": f"Bearer {self._app_jwt()}",
                "Accept": "application/vnd.github+json",
            },
        )
        self._raise_for_status(resp)
        self._token = resp.json()["token"]
        self._token_expires_at = time.time() + 55 * 60  # tokens last 1 hour
        return self._token

    def _headers(self, accept: str = "application/vnd.github+json") -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._installation_token()}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
        }

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        if resp.status_code >= 400:
            raise GitHubError(f"GitHub API {resp.status_code}: {resp.text[:500]}")

    # ---------- reading ----------
    def get_pr_files(self, owner: str, repo: str, number: int) -> list[dict]:
        """Changed files in the PR, each with a unified-diff 'patch' (paginated)."""
        files: list[dict] = []
        page = 1
        while True:
            resp = self.http.get(
                f"/repos/{owner}/{repo}/pulls/{number}/files",
                params={"per_page": 100, "page": page},
                headers=self._headers(),
            )
            self._raise_for_status(resp)
            batch = resp.json()
            files.extend(batch)
            if len(batch) < 100:
                return files
            page += 1

    def get_file_content(self, owner: str, repo: str, path: str, ref: str) -> str | None:
        """Full file text at a commit (needed to run linters on the whole file)."""
        resp = self.http.get(
            f"/repos/{owner}/{repo}/contents/{path}",
            params={"ref": ref},
            headers=self._headers(accept="application/vnd.github.raw+json"),
        )
        if resp.status_code == 404:
            return None
        self._raise_for_status(resp)
        return resp.text

    # ---------- writing ----------
    def create_review(
        self,
        owner: str,
        repo: str,
        number: int,
        commit_id: str,
        body: str,
        comments: list[dict],
    ) -> dict:
        """Post one review with a summary and inline comments.

        If GitHub rejects an inline comment (e.g. a line not in the diff), it
        rejects the whole review with 422. We then retry with the summary only,
        so the PR author still gets feedback.
        """
        url = f"/repos/{owner}/{repo}/pulls/{number}/reviews"
        payload = {"commit_id": commit_id, "body": body, "event": "COMMENT", "comments": comments}
        resp = self.http.post(url, json=payload, headers=self._headers())
        if resp.status_code == 422 and comments:
            fallback = body + "\n\n_(Inline comments could not be placed on the diff.)_"
            resp = self.http.post(
                url,
                json={"commit_id": commit_id, "body": fallback, "event": "COMMENT"},
                headers=self._headers(),
            )
        self._raise_for_status(resp)
        return resp.json()
