import importlib
from pathlib import Path
from typing import Any

import pytest

runner = importlib.import_module("agents.product.documentation.runner")

GUIDE = "getting-started/inbox.md"


@pytest.mark.parametrize(
    "path",
    [
        "../secret.md",
        "blog/item.md",
        "getting-started/../a.md",
        "getting-started/a.mdx",
        ".github/workflows/build.yml",
        "package.json",
        "/outside/example.md",
    ],
)
def test_reject_non_guides(path: str) -> None:
    with pytest.raises(ValueError, match="scope"):
        runner.validate(path, "", "# A guide", [])


@pytest.mark.parametrize(
    "line",
    [
        "<script>",
        "{expression}",
        "import x",
        "[x](https://example.com)",
        "![a](/unknown.png)",
        "[a](javascript:foo)",
        "export const a = 1",
        "![x](/img/screenshots/not-fold.png)",
    ],
)
def test_reject_unsafe_markdown(line: str) -> None:
    with pytest.raises(ValueError, match=".+"):
        runner.validate(GUIDE, "", "# A guide\n" + line, [])


def test_markdown_and_screens() -> None:
    before = "---\nid: stable\n---\nHello"
    after = before + "\nChoose **Settings > Inbox**.\n![Inbox](/img/screenshots/a-fold.png)"
    assert runner.validate(GUIDE, before, after, ["a-fold.png"]) == ["a-fold.png"]
    with pytest.raises(ValueError, match="Metadata"):
        runner.validate(GUIDE, before, after.replace("stable", "changed"), [])


@pytest.mark.parametrize(
    "key",
    [
        "draft",
        "comments",
        "review_comments",
        "head",
        "base",
        "commits",
        "changed_files",
        "user",
        "fork",
    ],
)
def test_hold_other_people_or_changed_commits(key: str) -> None:
    rec = {"base": "b", "head": "h", "branch": "guide-writer/daily"}
    pr: dict[str, Any] = dict(
        user={"login": runner.USER},
        state="open",
        draft=False,
        comments=0,
        review_comments=0,
        commits=1,
        changed_files=1,
    )
    for side, branch in [("base", "main"), ("head", rec["branch"])]:
        pr[side] = {"sha": rec[side], "ref": branch, "repo": {"full_name": runner.REPO}}
    runner.check_pr(pr, rec)
    if key in {"head", "base"}:
        pr[key]["sha"] = "changed"
    elif key == "fork":
        pr["head"]["repo"]["full_name"] = "other/fork"
    elif key == "user":
        pr[key]["login"] = "other"
    else:
        pr[key] = 2
    with pytest.raises(ValueError, match=".+"):
        runner.check_pr(pr, rec)


@pytest.mark.parametrize(
    "case", ["passing", "pending", "failure", "missing", "unsigned", "reviewed"]
)
def test_github_gates(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def respond(path: str) -> Any:
        if path.endswith("/status"):
            return {"total_count": 0}
        if path.endswith("/reviews"):
            return [{}] if case == "reviewed" else []
        if "check-runs" in path:
            checks = [
                {"name": name, "app": {"slug": slug}, "conclusion": "success"}
                for name, slug in [
                    ("CodeQL", "github-advanced-security"),
                    ("GitGuardian Security Checks", "gitguardian"),
                    ("Analyze (javascript-typescript)", "github-actions"),
                ]
            ]
            if case == "missing":
                checks.pop()
            if case in {"failure", "pending"}:
                checks[0]["conclusion"] = case
            return {"total_count": len(checks), "check_runs": checks}
        return {"commit": {"verification": {"verified": case != "unsigned"}}}

    monkeypatch.setattr(runner, "api", respond)
    if case == "passing":
        runner.clear_checks(1, "exact")
    else:
        with pytest.raises(ValueError, match=".+"):
            runner.clear_checks(1, "exact")


def test_check_overlap(tmp_path: Path) -> None:
    (tmp_path / "docs/docs/getting-started").mkdir(parents=True)
    ctx: dict[str, Any] = {
        "excluded": [],
        "open": [{"number": 1, "files": [{"path": "docs/docs/" + GUIDE}]}],
    }
    with pytest.raises(ValueError, match="Another PR"):
        runner.check_path(tmp_path, GUIDE, ctx)
    assert runner.check_path(tmp_path, GUIDE, ctx, 1).name == "inbox.md"
    ctx["excluded"] = [GUIDE]
    with pytest.raises(ValueError, match="Local changes"):
        runner.check_path(tmp_path, GUIDE, ctx, 1)
