"""Рендер Markdown и защита от XSS."""

from app.web.markdown import render_markdown


def test_renders_lists_tables_and_code():
    html = render_markdown(
        "| a | b |\n|---|---|\n| 1 | 2 |\n\n- пункт\n\n```python\nprint(1)\n```"
    )

    assert "<table>" in html
    assert "<ul>" in html
    assert "<code" in html


def test_strips_script_tags_and_event_handlers():
    html = render_markdown(
        "<script>alert('x')</script>\n\n"
        "<img src=x onerror=alert(1)>\n\n"
        "[ссылка](javascript:alert(1))"
    )

    assert "<script" not in html
    assert "<img" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert 'href="javascript:' not in html


def test_safe_links_get_rel():
    html = render_markdown("[Ссылка](https://example.com)")

    assert 'href="https://example.com"' in html
    assert 'rel="noopener noreferrer"' in html


def test_empty_text():
    assert render_markdown(None) == ""
    assert render_markdown("") == ""
