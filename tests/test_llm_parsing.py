from app.llm_reviewer import parse_review_json


def test_parses_json_wrapped_in_prose_and_fences():
    text = """Here is my review:
```json
{"summary": "Adds login.", "comments": [
  {"path": "a.py", "line": 3, "severity": "major", "category": "bug",
   "comment": "Off by one.", "suggestion": null, "confidence": 0.9}
]}
```"""
    result = parse_review_json(text)
    assert result.summary == "Adds login."
    assert len(result.comments) == 1
    assert result.comments[0].line == 3


def test_invalid_comments_are_dropped_not_fatal():
    text = """{"summary": "x", "comments": [
      {"path": "a.py", "line": 1, "comment": "ok", "confidence": 0.7},
      {"path": "a.py", "line": "not-a-number", "comment": "bad"},
      {"path": "a.py", "line": 2, "comment": "bad severity", "severity": "huge"}
    ]}"""
    result = parse_review_json(text)
    assert [c.line for c in result.comments] == [1]


def test_garbage_returns_empty_review():
    result = parse_review_json("I could not review this.")
    assert result.comments == []
    assert "parsable" in result.summary
