from rich.text import Text

from devagent.permission_dialog import InlinePermissionWidget


def test_permission_content_escapes_url_and_bracket_arguments() -> None:
    widget = InlinePermissionWidget(
        "DownloadResource",
        "Download [https://example.com/file] to resources/[source].txt",
    )

    content = widget._build_content()
    rendered = Text.from_markup(content)

    assert "https://example.com/file" in rendered.plain
    assert "resources/[source].txt" in rendered.plain
    assert "This command requires approval" in rendered.plain


def test_permission_content_escapes_markup_in_tool_name() -> None:
    widget = InlinePermissionWidget("Tool[/dim]", "safe")

    rendered = Text.from_markup(widget._build_content())

    assert "Tool[/dim] command" in rendered.plain
