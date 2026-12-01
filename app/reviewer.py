"""The review pipeline: the heart of the project.

review_pull_request() runs in the background worker for every PR event:

  1. Claim the (repo, PR, commit) in the DB, so duplicate webhooks are skipped
  2. Fetch the changed files and skip noise (lock files, generated code, etc.)
  3. Parse each diff to get line numbers
  4. Run the linter on changed Python files
  5. Ask the LLM for a structured review
  6. Filter comments: confident, on a real diff line, deduplicated, capped
  7. Post one GitHub review and save everything to the DB
"""

from __future__ import annotations

import logging
from fnmatch import fnmatch

from sqlalchemy.exc import IntegrityError

from app.config import Settings, get_settings
from app.db import Review, ReviewCommentRow, get_sessionmaker, init_db
from app.diff_parser import ParsedPatch, parse_patch
from app.github_client import GitHubClient
from app.llm_reviewer import LLMReviewer, ReviewComment
from app.prompts import PROMPT_VERSION, build_user_prompt
from app.static_analysis import Finding, run_ruff

log = logging.getLogger(__name__)

SKIP_PATTERNS = [
    "*.lock", "package-lock.json", "pnpm-lock.yaml", "go.sum", "*.min.js", "*.min.css",
    "*.map", "*.svg", "*.png", "*.jpg", "*.gif", "*.pdf",
    "*_pb2.py", "*.pb.go", "*.generated.*",
]
SKIP_DIRS = {"dist", "build", "vendor", "node_modules", "__generated__"}
SEVERITY_ORDER = {"critical": 0, "major": 1, "minor": 2}
REVIEW_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


def should_skip(path: str) -> bool:
    *dirs, name = path.split("/")
    if SKIP_DIRS.intersection(dirs):
        return True
    return any(fnmatch(name, p) for p in SKIP_PATTERNS)


def format_comment(c: ReviewComment) -> str:
    body = f"**{c.severity.upper()} · {c.category}**\n\n{c.comment}"
    if c.suggestion:
        body += f"\n\n```suggestion\n{c.suggestion}\n```"
    return body


def select_comments(
    comments: list[ReviewComment], parsed: dict[str, ParsedPatch], settings: Settings
) -> list[ReviewComment]:
    """Keep only comments worth posting. This is where precision is won."""
    kept: dict[tuple[str, int], ReviewComment] = {}
    for c in comments:
        if c.confidence < settings.min_confidence:
            continue
        patch = parsed.get(c.path)
        if patch is None or c.line not in patch.commentable_lines:
            continue  # GitHub would reject it, or the model invented a line
        key = (c.path, c.line)
        if key not in kept or SEVERITY_ORDER[c.severity] < SEVERITY_ORDER[kept[key].severity]:
            kept[key] = c
    ordered = sorted(kept.values(), key=lambda c: (SEVERITY_ORDER[c.severity], -c.confidence))
    return ordered[: settings.max_comments_per_review]


def review_pull_request(
    event: dict,
    gh: GitHubClient | None = None,
    llm: LLMReviewer | None = None,
    settings: Settings | None = None,
) -> str:
    """Entry point called by the worker. Returns a short status string."""
    settings = settings or get_settings()
    init_db()
    SessionLocal = get_sessionmaker()

    owner, repo = event["owner"], event["repo"]
    number, head_sha = event["number"], event["head_sha"]
    full_name = f"{owner}/{repo}"

    # 1. Idempotency: the unique constraint lets only one worker claim this commit
    with SessionLocal() as db:
        review = Review(repo=full_name, pr_number=number, head_sha=head_sha,
                        prompt_version=PROMPT_VERSION)
        db.add(review)
        try:
            db.commit()
        except IntegrityError:
            log.info("Already reviewed %s#%s@%s, skipping", full_name, number, head_sha[:7])
            return "skipped_duplicate"
        review_id = review.id

    gh = gh or GitHubClient(settings, event["installation_id"])
    llm = llm or LLMReviewer(settings)

    try:
        # 2. Changed files, minus noise
        files = [
            f for f in gh.get_pr_files(owner, repo, number)
            if f.get("status") != "removed" and f.get("patch") and not should_skip(f["filename"])
        ][: settings.max_files_per_pr]
        if not files:
            _finish(review_id, "done", "No reviewable changes.")
            return "nothing_to_review"

        # 3 + 4. Parse diffs and lint
        parsed: dict[str, ParsedPatch] = {}
        findings: list[Finding] = []
        patch_blocks: list[str] = []
        budget = settings.max_prompt_patch_chars
        for f in files:
            path = f["filename"]
            p = parse_patch(f["patch"])
            parsed[path] = p
            if path.endswith(".py") and p.added_lines:
                content = gh.get_file_content(owner, repo, path, head_sha)
                if content:
                    findings.extend(run_ruff(path, content, p.added_lines))
            block = f"### {path}\n{p.annotated}\n"
            if len(block) > budget:
                continue  # too big for the remaining budget; skip rather than truncate mid-hunk
            patch_blocks.append(block)
            budget -= len(block)

        # 5. LLM review
        prompt = build_user_prompt(
            title=event.get("title", ""),
            description=event.get("body", ""),
            patches="\n".join(patch_blocks),
            findings="\n".join(fd.as_text() for fd in findings),
        )
        result = llm.review(prompt)

        # 6. Filter
        selected = select_comments(result.comments, parsed, settings)

        # 7. Post and save
        summary = result.summary or "Review complete."
        body = (
            f"### 🤖 AI Code Review\n\n{summary}\n\n"
            f"Found **{len(selected)}** issue(s) worth a look"
            f"{f' and {len(findings)} linter finding(s)' if findings else ''}.\n\n"
            "_React 👍 / 👎 on comments to help improve future reviews._"
        )
        gh.create_review(
            owner, repo, number, head_sha, body,
            [{"path": c.path, "line": c.line, "side": "RIGHT", "body": format_comment(c)}
             for c in selected],
        )
        with SessionLocal() as db:
            for c in selected:
                db.add(ReviewCommentRow(
                    review_id=review_id, path=c.path, line=c.line, severity=c.severity,
                    category=c.category, confidence=c.confidence, body=c.comment,
                ))
            db.commit()
        _finish(review_id, "done", summary)
        return f"posted_{len(selected)}_comments"

    except Exception as exc:  # record the failure, then let the worker log/retry it
        log.exception("Review failed for %s#%s", full_name, number)
        _finish(review_id, "failed", "", error=str(exc)[:2000])
        raise


def _finish(review_id: int, status: str, summary: str, error: str = "") -> None:
    with get_sessionmaker()() as db:
        review = db.get(Review, review_id)
        review.status, review.summary, review.error = status, summary, error
        db.commit()
