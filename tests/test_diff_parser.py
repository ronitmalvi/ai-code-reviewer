from app.diff_parser import parse_patch

PATCH = """@@ -10,4 +10,5 @@ def foo():
     x = 1
-    y = 2
+    y = 3
+    z = 4
     return x
\\ No newline at end of file"""


def test_added_and_commentable_lines():
    p = parse_patch(PATCH)
    assert p.added_lines == {11, 12}
    assert p.commentable_lines == {10, 11, 12, 13}


def test_annotated_has_line_numbers():
    p = parse_patch(PATCH)
    assert "   11 +     y = 3" in p.annotated
    assert "      -     y = 2" in p.annotated


def test_multiple_hunks():
    patch = "@@ -1,1 +1,2 @@\n a\n+b\n@@ -20,1 +21,2 @@\n c\n+d"
    p = parse_patch(patch)
    assert p.added_lines == {2, 22}
