# 🤖 AI Code Reviewer

A self-hosted GitHub App that reviews pull requests. When a PR is opened or updated, it reads the diff, runs static analysis, asks an LLM for a structured review, filters out noise, and posts inline comments with one-click fix suggestions.

## How it works

```mermaid
flowchart LR
    GH[GitHub PR opened] -->|webhook| API[FastAPI /webhook]
    API -->|verify signature, enqueue| Q[(Redis queue)]
    Q --> W[RQ worker]
    W -->|fetch diff + files| GHAPI[GitHub API]
    W --> L[Ruff linter]
    W --> LLM[LLM: structured JSON review]
    W -->|filter: confidence, valid lines, dedupe| P[Post review comments]
    W --> DB[(PostgreSQL)]
```

1. **Webhook**: GitHub calls `/webhook`. We verify the HMAC signature and queue a small job, replying in milliseconds.
2. **Worker**: claims the `(repo, PR, commit)` in the DB, so duplicate webhooks are skipped.
3. **Diff**: fetches changed files, skips lock files and generated code, and parses each patch into real line numbers.
4. **Lint**: runs Ruff (including Bandit security rules) on changed Python files, keeping only findings on added lines.
5. **LLM**: sends diffs plus linter facts with a strict prompt that requires JSON output, then validates every comment with Pydantic.
6. **Filter**: drops low-confidence comments, comments on lines outside the diff, and duplicates; caps the total.
7. **Post**: one GitHub review with a summary and inline comments, saved to the DB for metrics.

## Project structure

| File | What it does |
|---|---|
| `app/main.py` | FastAPI server: `/webhook` and `/health`. Verifies, filters events, enqueues jobs. |
| `app/security.py` | HMAC-SHA256 webhook signature check. |
| `app/github_client.py` | GitHub App auth (JWT → installation token), reading PR files, posting reviews. |
| `app/diff_parser.py` | Parses unified diffs into added lines, commentable lines and a line-numbered view for the LLM. |
| `app/static_analysis.py` | Runs Ruff on changed files and keeps findings on added lines. |
| `app/prompts.py` | System prompt and user prompt template, with a version number. |
| `app/llm_reviewer.py` | Calls Anthropic or OpenAI, extracts and validates the JSON review. |
| `app/reviewer.py` | The pipeline that ties everything together, plus comment filtering. |
| `app/db.py` | `reviews` and `review_comments` tables; unique constraint for idempotency. |
| `app/config.py` | All settings, loaded from `.env`. |
| `tests/` | 20 tests covering every module, with fake GitHub and fake LLM. |

## Setup

### 1. Run the tests locally

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest -q
```

### 2. Get a public URL for webhooks

GitHub must reach your laptop. Go to https://smee.io, click **Start a new channel**, and copy the URL. Then run:

```bash
npx smee-client --url https://smee.io/YOUR_CHANNEL --target http://localhost:8000/webhook
```

### 3. Create the GitHub App

GitHub → Settings → Developer settings → GitHub Apps → **New GitHub App**:

- **Webhook URL**: your smee.io URL
- **Webhook secret**: a long random string (save it for `.env`)
- **Repository permissions**: Pull requests → *Read & write*, Contents → *Read-only*
- **Subscribe to events**: *Pull request*
- Create it, note the **App ID**, then **Generate a private key** and save the `.pem` file as `private-key.pem` in the project root.
- Click **Install App** and install it on a test repository.

### 4. Configure and run

```bash
cp .env.example .env      # fill in App ID, webhook secret, LLM key and model
docker compose up --build
```

### 5. Try it

Open a PR in your test repo with a deliberate bug, for example `eval(user_input)`. Within a minute you should see a review appear.

**Without Docker** (quick dev loop): set `RUN_INLINE=true` and `DATABASE_URL=sqlite:///./reviewer.db` in `.env`, then run `uvicorn app.main:app --reload`.

## Roadmap

- [x] Webhook, queue, diff parsing, linting, LLM review, filtered inline comments
- [ ] **RAG over repo code**: embed functions into pgvector, retrieve callers/definitions for context
- [ ] **Feedback loop**: record 👍/👎 reactions on comments, track acceptance rate per category and prompt version
- [ ] **Evaluation suite**: golden set of PRs with known bugs; measure recall, false positives, cost; run as a CI gate
- [ ] **Dashboard**: PRs reviewed, acceptance rate, cost per PR
- [ ] Large PRs: chunk by file and review in parallel
- [ ] More linters: golangci-lint, ESLint

## Design decisions

- **Queue, not inline**: GitHub times out webhooks after 10 seconds; reviews take longer.
- **Linter before LLM**: cheap, deterministic facts make the LLM more accurate and reduce hallucinations.
- **Line-numbered diffs**: the LLM sees real line numbers, so its comments land on the right line.
- **Precision over recall**: developers ignore noisy bots, so we filter by confidence, validity and count.
- **Idempotency via DB constraint**: GitHub can redeliver webhooks; the unique `(repo, pr, sha)` row makes reviews happen once.
- **Prompt injection**: code is treated as data in the prompt, and output is schema-validated before anything is posted.
