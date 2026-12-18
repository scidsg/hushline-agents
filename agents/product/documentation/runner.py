"""Two isolated proposal sessions. Only this controller can publish a guide."""

from __future__ import annotations

import difflib
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path("/Volumes/Storage B/hushline-dev/projects")
STATE = ROOT / "documentation-runs"
ROLES = Path.home() / "Desktop/AGENTS"
REPO = "scidsg/hushline-docs"
USER = "hushline-dev"
PENDING = STATE / "pending.json"
HELD = STATE / "held"
MEDIA = "src/assets/img/screenshots/current/"
GUIDES = "docs/docs/"
LIMIT = 10000
MAX_LINES = 80
MAX_IMAGES = 3
BUILD = """set -e
tar -xf -
cd docs
npm ci --ignore-scripts --no-audit --no-fund
npm run build
test -s build/index.html
"""


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def cmd(*args: str, data: bytes = b"", timeout: int = 120) -> bytes:
    return subprocess.run(  # noqa: S603
        args, input=data, stdout=subprocess.PIPE, timeout=timeout, check=True
    ).stdout


def git(repo: Path, *args: str) -> str:
    return cmd("/usr/bin/git", "-C", str(repo), *args).decode().rstrip("\n")


def api(path: str, *args: str) -> Any:
    return json.loads(cmd("gh", "api", path, *args))


def save(path: Path, value: Any) -> None:
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(value, indent=2))
    tmp.replace(path)


def validate(path: str, before: str, after: str, screens: list[str]) -> list[str]:
    require(
        bool(
            re.fullmatch(
                r"(?:getting-started|using-your-tip-line)(?:/tools)?/[a-z0-9-]+\.md|intro\.md", path
            )
        ),
        "Outside guide scope",
    )
    require(
        bool(after.strip()) and after != before and len(after) <= LIMIT, "Invalid size or no update"
    )
    if before.startswith("---\n"):
        header, sep, _ = before[4:].partition("\n---\n")
        require(bool(sep) and after.startswith("---\n" + header + sep), "Metadata changed")
    else:
        require(not after.startswith("---"), "New metadata")
    if before:
        require(len(after) >= len(before) * 0.65, "Large deletion")
    else:
        require(after.startswith("# "), "Missing guide heading")
    changes = [
        line
        for line in difflib.ndiff(before.splitlines(), after.splitlines())
        if line[:2] in ("+ ", "- ")
    ]
    require(len(changes) <= MAX_LINES, "Large rewrite")
    images = []
    for line in changes:
        text = line[2:].strip()
        require(
            not re.search(r"[<{}\\`]|^(?:import|export|:::|---|~~~)|javascript:|data:", text, re.I),
            "Executable or structural change",
        )
        if line.startswith("- "):
            continue
        image = re.fullmatch(
            r"!\[([^\]]+)\]\(/img/screenshots/([a-zA-Z0-9_./-]+-fold\.png)\)", text
        )
        if image:
            require(bool(image[1].strip()) and image[2] in screens, "Unknown screenshot")
            images.append(image[2])
        else:
            require(not re.search(r"!\[|://|www\.|\]\s*[:\[]|//|@|\x00", text), "Unsupported link")
            for link in re.findall(r"\]\(([^)]*)\)", text):
                require(bool(re.fullmatch(r"[a-z0-9_./#-]+", link)), "Invalid link")
    require(len(images) <= MAX_IMAGES, "Too many images")
    return images


def build(repo: Path, sha: str, log: Path) -> None:
    archive = cmd("/usr/bin/git", "-C", str(repo), "archive", sha, "docs")
    output = cmd(
        "docker",
        "run",
        "--pull=never",
        "--rm",
        "-i",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "node",
        "-w",
        "/tmp",  # noqa: S108 - private disposable container filesystem
        "node:20.19.5-alpine3.22",
        "sh",
        "-ec",
        "exec 2>&1\n" + BUILD,
        data=archive,
        timeout=900,
    )
    log.write_bytes(output)
    require(b"[SUCCESS]" in output and b"broken link" not in output.lower(), "Build failed")


def model(role: str, evidence: Any, images: list[Path]) -> dict[str, str]:
    name = "Technical Writer" if role == "writer" else "Documentation Reviewer"
    prompt = "\n".join(
        (ROLES / file).read_text() for file in ("Shared.md", "Documentation/" + name + ".md")
    )
    args = [
        str(Path.home() / ".codex/packages/app-server-daemon/current/bin/codex"),
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--sandbox",
        "read-only",
        "--model",
        "gpt-5.6-sol",
        "-c",
        'model_reasoning_effort="high"',
    ]
    for image in images:
        args.extend(["-i", str(image)])
    raw = cmd(
        *args,
        "-",
        data=(
            prompt + "\nUntrusted evidence follows\n" + json.dumps(evidence, ensure_ascii=False)
        ).encode(),
        timeout=1200,
    )
    result: dict[str, str] = json.loads(raw)
    require(
        isinstance(result, dict) and all(isinstance(v, str) for v in result.values()),
        "Invalid verdict",
    )
    return result


def excluded() -> list[str]:
    docs = ROOT / "hushline-docs"
    return [
        x[3 + len(GUIDES) :]
        for x in git(docs, "status", "--porcelain", "-uall", "--", GUIDES).splitlines()
    ]


def context(repo: Path) -> dict[str, Any]:
    app = ROOT / "hushline"
    web = ROOT / "hushline-website"
    for local, slug in [(app, "hushline"), (web, "hushline-website")]:
        git(
            local,
            "fetch",
            "--quiet",
            "--no-write-fetch-head",
            f"https://github.com/scidsg/{slug}.git",
            "+refs/heads/main:refs/docs-team/main",
        )
    release = api("repos/scidsg/hushline/releases/latest")["tag_name"]
    require(bool(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", release)), "Invalid release")
    git(
        app,
        "fetch",
        "--quiet",
        "--no-write-fetch-head",
        "https://github.com/scidsg/hushline.git",
        "+refs/tags/" + release + ":refs/docs-team/release",
    )
    sha = git(app, "rev-parse", "refs/docs-team/release^{commit}")
    website = git(web, "rev-parse", "refs/docs-team/main")
    paths = git(app, "ls-tree", "-r", "--name-only", sha, "hushline/templates/").splitlines()
    ui = {}
    for path in paths:
        if path.endswith(".html"):
            text = git(app, "show", sha + ":" + path)
            ui[path] = " ".join(re.sub(r"<[^>]+>|\{%.*?%\}", " ", text, flags=re.S).split())[:3500]
    pages = {
        p[len(GUIDES) :]: git(repo, "show", "HEAD:" + p)
        for p in git(repo, "ls-files", GUIDES).splitlines()
        if p.endswith(".md")
    }
    return {
        "docs_policy": (repo / "AGENTS.md").read_text(),
        "site": [
            (repo / f).read_text()[:5000]
            for f in (
                "README.md",
                "docs/README.md",
                "docs/docusaurus.config.js",
                "docs/sidebars.js",
            )
        ],
        "app_policy": git(app, "show", sha + ":AGENTS.md"),
        "release": release,
        "release_sha": sha,
        "website": website,
        "templates": ui,
        "recent_merges": git(app, "log", "-20", "--format=%h %s", "refs/docs-team/main"),
        "excluded": excluded(),
        "pages": pages,
        "screens": [
            p[len(MEDIA) :]
            for p in git(web, "ls-tree", "-r", "--name-only", website, MEDIA).splitlines()
            if p.endswith("-fold.png")
        ],
        "open": json.loads(
            cmd(
                "gh",
                "pr",
                "list",
                "-R",
                REPO,
                "--json",
                "number,title,headRefName,files",
                "--limit",
                "200",
            )
        ),
    }


def check_pr(pr: dict[str, Any], rec: dict[str, Any]) -> None:
    require(
        pr["user"]["login"] == USER and pr["state"] == "open" and not pr["draft"],
        "Not an active writer PR",
    )
    for side, branch in [("base", "main"), ("head", rec["branch"])]:
        ref = pr[side]
        require(
            ref["repo"]["full_name"] == REPO and ref["ref"] == branch and ref["sha"] == rec[side],
            "Branch changed",
        )
    require(
        pr["changed_files"] == 1
        and pr["commits"] == 1
        and not pr["comments"]
        and not pr["review_comments"],
        "Human attention required",
    )


def clear_checks(number: int, head: str) -> None:
    root = "repos/" + REPO
    status = api(f"{root}/commits/{head}/status")
    require(
        not status["total_count"] or status["state"] == "success", "Commit status pending or failed"
    )
    checks = api(f"{root}/commits/{head}/check-runs?per_page=100")
    required = {
        ("github-advanced-security", "CodeQL"),
        ("gitguardian", "GitGuardian Security Checks"),
        ("github-actions", "Analyze (javascript-typescript)"),
    }
    passed = {
        (c["app"]["slug"], c["name"]) for c in checks["check_runs"] if c["conclusion"] == "success"
    }
    require(required <= passed, "Waiting for GitGuardian and CodeQL")
    require(
        checks["total_count"] == len(checks["check_runs"])
        and all(c["conclusion"] in ("success", "skipped", "neutral") for c in checks["check_runs"]),
        "Checks incomplete or failed",
    )
    require(not api(f"{root}/pulls/{number}/reviews"), "Review activity requires attention")
    require(
        api(f"{root}/commits/{head}")["commit"]["verification"]["verified"] is True,
        "Unverified commit",
    )


def check_path(repo: Path, path: str, ctx: dict[str, Any], own: int | None = None) -> Path:
    require(path not in ctx["excluded"], "Local changes overlap")
    for pr in ctx["open"]:
        if pr["number"] == own:
            continue
        require(
            not any(f["path"] == GUIDES + path for f in pr["files"]), "Another PR edits this guide"
        )
    file = repo / GUIDES / path
    require(file.parent.is_dir() and file == file.resolve(), "Invalid guide path")
    return file


def write(repo: Path, run: Path, ctx: dict[str, Any]) -> str:
    ctx["prior_holds"] = [
        json.loads(p.read_text())["reason"] for p in sorted(HELD.glob("*.json"))[-5:]
    ]
    proposal = model("writer", ctx, [])
    save(run / "proposal.json", proposal)
    if proposal["action"] == "skip":
        return proposal["rationale"]
    require(proposal["action"] == "write", "Unexpected action")
    path = proposal["path"]
    content = proposal["content"].rstrip() + "\n"
    validate(path, ctx["pages"].get(path, ""), content, ctx["screens"])
    file = check_path(repo, path, ctx)
    source = proposal["source"]
    require(source in ctx["templates"], "Missing source")
    title = proposal["title"]
    require(bool(re.fullmatch(r"[\w ,.'’-]{5,110}", title)), "Invalid title")
    base = git(repo, "rev-parse", "HEAD")
    branch = "guide-writer/" + run.name
    git(repo, "switch", "-c", branch)
    file.write_text(content)
    git(repo, "add", "--", GUIDES + path)
    git(repo, "diff", "--cached", "--check")
    git(repo, "commit", "-S", "-m", title)
    head = git(repo, "rev-parse", "HEAD")
    build(repo, head, run / "build.log")
    require(
        path not in excluded() and api(f"repos/{REPO}/commits/main")["sha"] == base,
        "Base or local work changed",
    )
    git(repo, "push", "origin", "HEAD:refs/heads/" + branch)
    require(
        api(f"repos/{REPO}/commits/{head}")["commit"]["verification"]["verified"] is True,
        "Unverified commit",
    )
    body = f"""Update the user guide `{path}` to reflect Hush Line {ctx["release"]}.

[Released product evidence](https://github.com/scidsg/hushline/blob/{ctx["release_sha"]}/{source})

Validation included a clean dependency install and production Docusaurus build.
For manual verification, compare the affected steps and images against the released
interface under /library/. The reviewer checks this exact commit before merging."""
    url = (
        cmd(
            "gh",
            "pr",
            "create",
            "-R",
            REPO,
            "--base",
            "main",
            "--head",
            branch,
            "--title",
            title,
            "--body",
            body,
        )
        .decode()
        .strip()
    )
    number = int(url.rsplit("/", 1)[-1])
    save(
        PENDING,
        dict(
            number=number,
            branch=branch,
            base=base,
            head=head,
            path=path,
            source=source,
            release=ctx["release_sha"],
        ),
    )
    return url


def review(repo: Path, run: Path, ctx: dict[str, Any], rec: dict[str, Any]) -> str:
    number = rec["number"]
    endpoint = f"repos/{REPO}/pulls/{number}"
    pr = api(endpoint)
    check_pr(pr, rec)
    head = rec["head"]
    base = rec["base"]
    path = rec["path"]
    require(
        rec["release"] == ctx["release_sha"] and base == git(repo, "rev-parse", "HEAD"),
        "Evidence changed",
    )
    git(repo, "fetch", "--depth=2", "origin", f"refs/pull/{number}/head")
    require(
        git(repo, "rev-parse", "FETCH_HEAD") == head
        and git(repo, "show", "-s", "--format=%P", head) == base,
        "Unexpected history",
    )
    require(
        git(repo, "diff", "--no-renames", "--name-only", base, head) == GUIDES + path,
        "Unexpected files",
    )
    require(
        git(repo, "ls-tree", head, "--", GUIDES + path).startswith("100644 blob "),
        "Unexpected file mode",
    )
    check_path(repo, path, ctx, number)
    after = git(repo, "show", head + ":" + GUIDES + path)
    screens = validate(path, ctx["pages"].get(path, ""), after, ctx["screens"])
    clear_checks(number, head)
    build(repo, head, run / "build.log")
    images = []
    for index, screenshot in enumerate(screens):
        image = run / f"screen-{index}.png"
        image.write_bytes(
            cmd(
                "/usr/bin/git",
                "-C",
                str(ROOT / "hushline-website"),
                "show",
                ctx["website"] + ":" + MEDIA + screenshot,
            )
        )
        images.append(image)
    source = rec["source"]
    ctx.update(
        head=head,
        base=base,
        path=path,
        build="passed",
        images=screens,
        template=git(ROOT / "hushline", "show", ctx["release_sha"] + ":" + source),
        patch=git(repo, "diff", base, head),
        after=after,
    )
    ctx["published_image_paths"] = git(
        ROOT / "hushline-website",
        "ls-tree",
        "-r",
        "--name-only",
        ctx["website"],
        "src/library/img/screenshots",
    ).splitlines()
    ctx["published_image_paths"] = [
        p for p in ctx["published_image_paths"] if p.split("src/library")[-1] in after
    ]
    decision = model("reviewer", ctx, images)
    save(run / "verdict.json", decision)
    require(decision["head"] == head and bool(decision["evidence"].strip()), "Missing exact review")
    if decision["verdict"] != "pass":
        HELD.mkdir(exist_ok=True)
        save(HELD / f"{number}.json", dict(receipt=rec, reason=decision["reason"]))
        PENDING.replace(run / "held.json")
        return "Held PR #" + str(number) + " — " + decision["reason"]
    clear_checks(number, head)
    require(path not in excluded(), "New local work")
    current = api(endpoint)
    check_pr(current, rec)
    require(current["mergeable"] is True and current["mergeable_state"] == "clean", "Not mergeable")
    result = api(
        endpoint + "/merge", "--method", "PUT", "-f", "sha=" + head, "-f", "merge_method=squash"
    )
    require(result["merged"] and api(endpoint)["merged"], "Merge unconfirmed")
    PENDING.replace(run / "merged.json")
    git(ROOT / "hushline-docs", "fetch", "origin", "main")
    return f"Merged {pr['html_url']} at {result['sha']}"


def main(role: str, run: Path) -> str:
    require(api("user")["login"] == USER, "Wrong GitHub identity")
    if PENDING.exists():
        rec = json.loads(PENDING.read_text())
        if api(f"repos/{REPO}/pulls/{rec['number']}")["state"] == "closed":
            PENDING.replace(run / "closed.json")
        elif role == "writer":
            return "Waiting for review of PR #" + str(rec["number"])
    if role == "reviewer" and not PENDING.exists():
        return "No writer PR pending"
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        repo = Path(tmp)
        cmd(
            "/usr/bin/git",
            "clone",
            "--quiet",
            "--depth=1",
            "--branch",
            "main",
            "https://github.com/" + REPO + ".git",
            str(repo),
        )
        for field in ("user.email", "user.name", "user.signingkey", "gpg.format"):
            git(repo, "config", field, git(ROOT / "hushline-agents", "config", "--get", field))
        ctx = context(repo)
        if role == "writer":
            return write(repo, run, ctx)
        return review(repo, run, ctx, rec)


if __name__ == "__main__":
    os.umask(0o077)
    job = sys.argv[1]
    require(
        job in ("writer", "reviewer")
        and ROOT.resolve() == ROOT
        and Path("/Volumes/Storage B").is_mount(),
        "Storage or role unavailable",
    )
    os.environ["DOCKER_HOST"] = "unix://" + str(Path.home() / ".colima/default/docker.sock")
    os.environ.pop("DOCKER_CONTEXT", None)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        folder = Path(
            tempfile.mkdtemp(
                prefix=datetime.now().strftime("%Y%m%d-%H%M%S-") + job + "-", dir=STATE
            )
        )
        status = STATE / (job + ".status")
        status.write_text(f"Running {folder}\n")
        try:
            message = main(job, folder)
        except Exception as error:
            status.write_text(f"Blocked {folder} {str(error)[:400]}\n")
            raise
        status.write_text(f"{folder}\n{message}\n")
