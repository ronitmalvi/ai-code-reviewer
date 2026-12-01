"""End-to-end test of the pipeline with fake GitHub and fake LLM."""

from app.config import get_settings
from app.db import Review, ReviewCommentRow, get_sessionmaker
from app.llm_reviewer import ReviewComment, ReviewResult
from app.reviewer import review_pull_request, should_skip

PATCH = "@@ -1,2 +1,4 @@\n import os\n+def f(x):\n+    return eval(x)\n print(1)"

EVENT = {
    "installation_id": 1, "owner": "me", "repo": "demo", "number": 7,
    "head_sha": "abc123", "title": "Add f", "body": "",
}


class FakeGitHub:
    def __init__(self):
        self.reviews = []

    def get_pr_files(self, owner, repo, number):
        return [
            {"filename": "app.py", "status": "modified", "patch": PATCH},
            {"filename": "package-lock.json", "status": "modified", "patch": PATCH},
            {"filename": "old.py", "status": "removed", "patch": PATCH},
        ]

    def get_file_content(self, owner, repo, path, ref):
        return "import os\ndef f(x):\n    return eval(x)\nprint(1)\n"

    def create_review(self, owner, repo, number, commit_id, body, comments):
        self.reviews.append({"body": body, "comments": comments})
        return {"id": 1}


class FakeLLM:
    def __init__(self):
        self.prompts = []

    def review(self, prompt):
        self.prompts.append(prompt)
        return ReviewResult(summary="Adds f().", comments=[
            ReviewComment(path="app.py", line=3, severity="critical", category="security",
                          comment="eval on input is code injection.", confidence=0.95,
                          suggestion="    return ast.literal_eval(x)"),
            ReviewComment(path="app.py", line=3, severity="minor", category="maintainability",
                          comment="duplicate on same line", confidence=0.9),
            ReviewComment(path="app.py", line=2, severity="minor", category="maintainability",
                          comment="low confidence", confidence=0.2),
            ReviewComment(path="app.py", line=99, severity="major", category="bug",
                          comment="invented line", confidence=0.9),
            ReviewComment(path="other.py", line=1, severity="major", category="bug",
                          comment="file not in PR", confidence=0.9),
        ])


def test_full_pipeline_filters_and_posts():
    gh, llm = FakeGitHub(), FakeLLM()
    status = review_pull_request(EVENT, gh=gh, llm=llm, settings=get_settings())

    assert status == "posted_1_comments"
    # noise files never reach the prompt
    assert "package-lock.json" not in llm.prompts[0]
    assert "old.py" not in llm.prompts[0]
    # linter finding is passed to the LLM
    assert "S307" in llm.prompts[0]

    comments = gh.reviews[0]["comments"]
    assert len(comments) == 1
    assert comments[0]["line"] == 3 and comments[0]["side"] == "RIGHT"
    assert "CRITICAL" in comments[0]["body"]
    assert "```suggestion" in comments[0]["body"]

    with get_sessionmaker()() as db:
        review = db.query(Review).one()
        assert review.status == "done"
        assert db.query(ReviewCommentRow).count() == 1


def test_duplicate_webhook_is_skipped():
    gh, llm = FakeGitHub(), FakeLLM()
    review_pull_request(EVENT, gh=gh, llm=llm, settings=get_settings())
    status = review_pull_request(EVENT, gh=gh, llm=llm, settings=get_settings())
    assert status == "skipped_duplicate"
    assert len(gh.reviews) == 1


def test_failure_is_recorded():
    class BrokenLLM:
        def review(self, prompt):
            raise RuntimeError("LLM down")

    try:
        review_pull_request(EVENT, gh=FakeGitHub(), llm=BrokenLLM(), settings=get_settings())
    except RuntimeError:
        pass
    with get_sessionmaker()() as db:
        review = db.query(Review).one()
        assert review.status == "failed"
        assert "LLM down" in review.error


def test_should_skip():
    assert should_skip("package-lock.json")
    assert should_skip("web/dist/bundle.js")
    assert should_skip("assets/app.min.js")
    assert not should_skip("app/main.py")
