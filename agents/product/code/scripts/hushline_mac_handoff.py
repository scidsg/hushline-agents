#!/usr/bin/env python3
"""Move a Hush Line workstation through an explicit, single-writer cutover.

Payloads contain credentials. Transfer only over verified SSH to a private directory.
Never put a payload, manifest, or command output into Git.
"""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

STATE = ".hushline-handoff-source.json"
TARGET_USER = "hushline-agent"
DEFAULT_HOST = "192.168.1.193"
PRESERVABLE_CONFIG = {
    ".config/gh",
    ".codex/auth.json",
    ".codex/config.toml",
    ".codex/skills",
    ".codex/plugins",
    ".ssh/config",
}
EXCLUDES = [
    "node_modules",
    ".venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".DS_Store",
    "Singleton*",
    "*.sock",
    "thread-writer-locks",
    "ipc",
    ".codex-hushline-agents/tmp",
    ".codex-hushline-weekly-report-agent/tmp",
    "hushline-code-agent.lock",
    "index.lock",
    ".git/gc.pid",
]


def run(
    args: list[str],
    *,
    check: bool = True,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    # Never echo output on failure: commands may return credentials or private records.
    result = subprocess.run(  # noqa: S603 -- argv lists, no shell; local operator controls paths.
        args, cwd=cwd, env=env, text=True, capture_output=True, check=False
    )
    if check and result.returncode:
        raise RuntimeError(
            f"{Path(args[0]).name} failed (exit {result.returncode}); output withheld"
        )
    return result


def save(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
        stream.write("\n")
    temp.chmod(0o600)
    temp.replace(path)


def read(path: Path) -> Any:
    return json.loads(path.read_text())


def domain() -> str:
    return f"gui/{os.getuid()}"


def label_ok(label: str) -> bool:
    return bool(re.fullmatch(r"(?:com\.hushline\.|org\.scidsg\.hushline-)[\w.-]+", label))


def relative(value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise RuntimeError("Unsafe manifest path")
    return path


def jobs(home: Path) -> list[dict[str, Any]]:
    result = []
    disabled = run(["launchctl", "print-disabled", domain()]).stdout
    for path in sorted((home / "Library/LaunchAgents").glob("*.plist")):
        with path.open("rb") as stream:
            data = plistlib.load(stream)
        label = data.get("Label", "")
        if not label_ok(label):
            continue
        loaded = run(["launchctl", "print", f"{domain()}/{label}"], check=False).returncode == 0
        result.append(
            {
                "label": label,
                "path": str(path.relative_to(home)),
                "loaded": loaded,
                "disabled": bool(re.search(r'"' + re.escape(label) + r'"\s*=>\s*true', disabled)),
                "plist": data,
            }
        )
    return result


def inventory(home: Path) -> dict[str, Any]:
    selected = sorted(
        p.name
        for p in home.glob("hushline*")
        if p.is_dir() and not p.name.startswith("hushline-handoff")
    )
    selected += [
        ".codex-hushline-agents",
        ".codex-hushline-weekly-report-agent",
        ".codex/hushline-agents-runner",
        ".codex/config.toml",
        ".codex/auth.json",
        ".codex/skills",
        ".codex/rules",
        ".codex/plugins",
        ".config/gh",
        ".config/git",
        ".config/hushline",
        ".config/hushline-finance",
        ".gitconfig",
        ".ssh/config",
        ".ssh/id_ed25519",
        ".ssh/id_ed25519.pub",
        ".ssh/hushline_docs_launchd_signing",
        ".ssh/hushline_docs_launchd_signing.pub",
        "Library/Application Support/Hush Line Agents",
    ]
    selected = [s for s in selected if (home / s).exists()]
    for entry in selected:
        if (home / entry).is_symlink():
            raise RuntimeError(f"Inventory root is a symlink; review separately: {entry}")
    installed = jobs(home)
    if not installed:
        raise RuntimeError("No Hush Line LaunchAgents found; wrong source account?")
    selected += [j["path"] for j in installed]
    # Historical Hush Line runner helpers are retained, without unrelated personal Codex logs.
    for directory in (home / ".codex/bin", home / ".codex/launchd", home / ".codex/logs"):
        if directory.exists():
            selected += [
                str(p.relative_to(home))
                for p in directory.iterdir()
                if "hushline" in p.name.lower() and p.is_file()
            ]
    ids = run(
        ["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=hushline"]
    ).stdout.split()
    containers = json.loads(run(["docker", "inspect", *ids]).stdout) if ids else []
    volumes: dict[str, dict[str, str]] = {}
    services = []
    for container in containers:
        service = container["Config"]["Labels"]["com.docker.compose.service"]
        services.append(
            {
                "service": service,
                "id": container["Id"],
                "running": container["State"]["Running"],
                "image": container["Image"],
            }
        )
        for mount in container["Mounts"]:
            if mount["Type"] == "volume":
                key = mount["Name"]
                volumes[key] = {
                    "service": service,
                    "target": mount["Destination"],
                    "file": f"volume-{len(volumes)}.tar",
                }
            elif mount["Type"] == "bind" and mount["Source"] != str(home / "hushline"):
                raise RuntimeError(
                    "Unexpected Docker bind mount; include it explicitly before migration"
                )
    if not containers:
        raise RuntimeError(
            "No Hush Line Docker containers found; start Docker and inspect the source"
        )
    cron = run(["crontab", "-l"], check=False)
    if cron.returncode not in (0, 1) or (
        cron.returncode == 1 and "no crontab" not in cron.stderr.lower()
    ):
        raise RuntimeError("Cannot verify crontab; resolve access before migration")
    if "hushline" in cron.stdout.lower():
        raise RuntimeError(
            "Hush Line cron entries need a separate migration; refusing incomplete export"
        )
    return {
        "version": 1,
        "id": str(time.time_ns()),
        "source_home": str(home),
        "paths": selected,
        "jobs": installed,
        "containers": services,
        "volumes": volumes,
        "quiesced": False,
    }


def live(label: str) -> bool:
    result = run(["launchctl", "print", f"{domain()}/{label}"], check=False)
    return result.returncode == 0 and bool(re.search(r"^\s*pid = \d+", result.stdout, re.M))


def quiesce(home: Path) -> dict[str, Any]:
    state_path = home / STATE
    if state_path.exists():
        state = read(state_path)
        if state.get("resumed"):
            raise RuntimeError(
                "Previous handoff was resumed; archive its state before a new cutover"
            )
    else:
        state = inventory(home)
        save(state_path, state)  # Record original enabled/loaded state before any mutation.
    for job in state["jobs"]:
        run(["launchctl", "disable", f"{domain()}/{job['label']}"])
    busy = [
        j["label"]
        for j in state["jobs"]
        if j["label"] != "com.hushline.runner-dashboard" and live(j["label"])
    ]
    if busy:
        raise RuntimeError(
            "Schedules disabled; let these jobs finish and retry: " + ", ".join(busy)
        )
    # Detached workers must finish too. Only process names/paths are examined, never printed.
    processes = run(["ps", "-axo", "pid=,command="]).stdout.splitlines()
    for line in processes:
        if any(
            marker in line for marker in ("codex exec", "code_agent.sh", "daily_social_planner.sh")
        ):
            raise RuntimeError("A worker may still be active. Let it finish before retrying export")
    for job in state["jobs"]:
        service = f"{domain()}/{job['label']}"
        if run(["launchctl", "print", service], check=False).returncode == 0:
            run(["launchctl", "bootout", service])
    running = [c["id"] for c in state["containers"] if c["running"]]
    if running:
        run(["docker", "stop", "--time", "60", *running])
    state["quiesced"] = True
    save(state_path, state)
    return state


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def snapshot_volume(directory: Path, name: str, filename: str, helper: str) -> None:
    """Write directly to a private bind mount; avoid Docker's attached output stream."""
    if Path(filename).name != filename or not filename.endswith(".tar"):
        raise RuntimeError("Unsafe archive filename")
    archive = directory / filename
    if archive.is_symlink():
        raise RuntimeError("Archive must not be a symlink")
    # Pre-create privately: container umask must not make a credential-bearing archive public.
    with archive.open("wb"):
        archive.chmod(0o600)
    run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--entrypoint",
            "tar",
            "--mount",
            f"type=volume,src={name},dst=/payload,readonly",
            "--mount",
            f"type=bind,src={directory.resolve()},dst=/backup",
            helper,
            "cf",
            f"/backup/{filename}",
            "-C",
            "/payload",
            ".",
        ]
    )


def export(home: Path, output: Path) -> None:
    if output.exists():
        raise RuntimeError("Output already exists; use a new private directory")
    # Preflight before disabling any job.
    if not shutil.which("rsync"):
        raise RuntimeError("rsync is required")
    state = quiesce(home)
    output.mkdir(mode=0o700, parents=True)
    payload = output / "home"
    payload.mkdir(mode=0o700)
    for entry in state["paths"]:
        src = home / relative(entry)
        dst = payload / entry
        dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # No --safe-links here: Git worktree links must survive. Restore validates/rebases them.
        args = ["rsync", "-a"]
        for pattern in EXCLUDES:
            args += ["--exclude", pattern]
        run([*args, str(src), str(dst.parent) + "/"])
    docker = output / "docker"
    docker.mkdir(mode=0o700)
    images = sorted({c["image"] for c in state["containers"]})
    run(["docker", "save", "-o", str(docker / "images.tar"), *images])
    helper = next(c["image"] for c in state["containers"] if c["service"] == "postgres")
    state["helper_image"] = helper
    for name, volume in state["volumes"].items():
        snapshot_volume(docker, name, volume["file"], helper)
    shutil.copy2(Path(__file__), output / "hushline_mac_handoff.py")
    state["hashes"] = {
        str(p.relative_to(output)): digest(p)
        for p in sorted(output.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }
    save(output / "manifest.json", state)  # Written last; incomplete exports are not restorable.
    print(f"Export complete: {output}. Source runners remain disabled and Docker stopped.")


def transfer(bundle: Path, host: str, user: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9.-]+", host) or not re.fullmatch(r"[a-z_][a-z0-9_-]*", user):
        raise RuntimeError("Invalid SSH host or username")
    read(bundle / "manifest.json")
    remote = f"{user}@{host}"
    target = f"/Users/{user}/hushline-handoff"
    # Keep SSH host verification enabled; payload ownership belongs to the standard user.
    run(
        [
            "ssh",
            remote,
            "umask 077; test ! -e " + shlex.quote(target) + " && mkdir " + shlex.quote(target),
        ]
    )
    run(["rsync", "-a", "--", str(bundle) + "/", f"{remote}:{target}/"])
    print(f"Transferred to {remote}:{target}; source remains stopped.")


def remap(value: Any, old: str, new: str) -> Any:
    if isinstance(value, str):
        return re.sub(re.escape(old) + r"(?=/|$|[\s\"':])", lambda _: new, value)
    if isinstance(value, list):
        return [remap(v, old, new) for v in value]
    if isinstance(value, dict):
        return {k: remap(v, old, new) for k, v in value.items()}
    return value


def validate(bundle: Path, home: Path, preserve_config: bool = False) -> dict[str, Any]:
    state = read(bundle / "manifest.json")
    if state.get("version") != 1 or not state.get("quiesced"):
        raise RuntimeError("Missing completed cutover manifest")
    if str(home) == state["source_home"]:
        raise RuntimeError("Restore must run on the new account, not the source")
    for entry in state["paths"]:
        path = relative(entry)
        target = home / path
        if target.exists() or target.is_symlink():
            if preserve_config and entry in PRESERVABLE_CONFIG and not target.is_symlink():
                continue
            raise RuntimeError(f"Destination already exists; reconcile before restoring: {entry}")
        if not target.resolve().is_relative_to(home.resolve()):
            raise RuntimeError("Destination parent escapes the target home")
    for entry, expected in state["hashes"].items():
        path = bundle / relative(entry)
        if path.is_symlink() or not path.resolve().is_relative_to(bundle.resolve()):
            raise RuntimeError("Invalid payload file")
        if digest(path) != expected:
            raise RuntimeError(f"Payload checksum mismatch: {entry}")
    for link in (bundle / "home").rglob("*"):
        if not link.is_symlink():
            continue
        value = os.readlink(link)
        if Path(value).is_absolute():
            if not (value.startswith((state["source_home"] + "/", "/opt/homebrew/"))):
                raise RuntimeError("External absolute symlink requires review")
        elif not (link.parent / value).resolve().is_relative_to((bundle / "home").resolve()):
            raise RuntimeError("Relative symlink escapes the payload")
    return state


def rewrite_paths(home: Path, state: dict[str, Any]) -> None:
    old = state["source_home"]
    files: set[Path] = set()
    for entry in state["paths"]:
        root = home / entry
        candidates = root.rglob("*") if root.is_dir() else [root]
        for path in candidates:
            if path.is_symlink():
                value = os.readlink(path)
                updated = remap(value, old, str(home))
                if updated != value:
                    path.unlink()
                    path.symlink_to(updated)
                continue
            if not path.is_file():
                continue
            # Change only path-bearing configuration and Git administrative files, not records/code.
            parts = path.relative_to(home).parts
            git_admin = ".git" in parts and path.name in {"config", "gitdir", "commondir"}
            if (
                git_admin
                or path.name in {".git", ".gitconfig"}
                or path.name.startswith(".env")
                or path.name in {"config.toml", "allowed_signers"}
            ):
                files.add(path)
    for path in files:
        contents = path.read_text()
        updated = remap(contents, old, str(home))
        if path.name == "config.toml" and path.parent.name.startswith(".codex-hushline-"):
            updated = updated.replace('model = "gpt-5.5"', 'model = "gpt-5.6-sol"')
        if updated != contents:
            path.write_text(updated)
    for job in state["jobs"]:
        path = home / job["path"]
        data = remap(job["plist"], old, str(home))
        env = data.setdefault("EnvironmentVariables", {})
        env["HOME"] = str(home)
        if data["Label"] == "com.hushline.runner-dashboard":
            env.pop("HUSHLINE_RUNNER_DASHBOARD_HOST", None)
        env["PATH"] = (
            str(home / ".local/hushline-runtime/bin")
            + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        )
        for key in ("StandardOutPath", "StandardErrorPath"):
            if key in data:
                Path(data[key]).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open("wb") as stream:
            plistlib.dump(data, stream)
        path.chmod(0o600)
    for directory in (home / ".ssh", home / ".config/gh"):
        if directory.exists():
            directory.chmod(0o700)
            for path in directory.rglob("*"):
                if path.is_file() and not path.is_symlink():
                    path.chmod(0o600)


def restore_copy(source: Path, destination: Path) -> None:
    """Clone file data on APFS; keep independent inodes so later edits do not alter the bundle."""
    if sys.platform == "darwin":
        run(["/bin/cp", "-cRp", str(source), str(destination.parent) + "/"])
    else:
        run(["rsync", "-a", str(source), str(destination.parent) + "/"])


def restore(
    bundle: Path, home: Path, headless: bool = False, preserve_config: bool = False
) -> None:
    if os.environ.get("USER") != TARGET_USER or os.getuid() == 0:
        raise RuntimeError("Log in as hushline-agent and run restore without sudo")
    state = validate(bundle, home, preserve_config)
    state["headless"] = headless
    if not headless:
        run(["launchctl", "print", domain()])
    for job in state["jobs"]:
        if not label_ok(job["label"]):
            raise RuntimeError("Invalid LaunchAgent label")
        if not headless:
            run(["launchctl", "disable", f"{domain()}/{job['label']}"])
    jobs_by_path = {j["path"]: j for j in state["jobs"]}
    restored_paths = []
    preserved = []
    for entry in state["paths"]:
        src = bundle / "home" / entry
        dst = home / entry
        if preserve_config and entry in PRESERVABLE_CONFIG and dst.exists():
            preserved.append(entry)
            continue
        if headless and entry in jobs_by_path:
            # These must not auto-run if someone logs in later while old Mail jobs remain active.
            staged = str(Path(".config/hushline/staged-launchagents") / Path(entry).name)
            jobs_by_path[entry]["path"] = staged
            dst = home / staged
        dst.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        restore_copy(src, dst)
        restored_paths.append(str(dst.relative_to(home)))
    state["paths"] = restored_paths
    state["preserved_target_config"] = preserved
    rewrite_paths(home, state)
    save(home / ".hushline-handoff-target.json", state)
    print("Files restored; runners have not been activated. Next: runtime, restore-docker, doctor.")
    for entry in preserved:
        print(f"Kept target configuration: {entry}; source copy remains in the private bundle.")


def runtime(home: Path) -> None:
    state = read(home / ".hushline-handoff-target.json")
    python = "/opt/homebrew/bin/python3.13"
    venv = home / ".local/hushline-runtime"
    run([python, "-m", "venv", str(venv)])
    run([str(venv / "bin/python"), "-m", "pip", "install", "--upgrade", "pip"])
    run(
        [
            str(venv / "bin/pip"),
            "install",
            "-e",
            str(home / "hushline-agents") + "[dev]",
            "playwright",
        ]
    )
    run([str(venv / "bin/python"), "-m", "playwright", "install", "chromium", "webkit"])
    for entry in state["paths"]:
        root = home / entry
        if root.is_dir() and (root / "package-lock.json").exists():
            run(["npm", "ci"], cwd=root)
        social = root / "agents/social"
        if (social / "package-lock.json").exists():
            run(["npm", "ci"], cwd=social)
    print("Shared Python runtime, browser engines, and locked Node dependencies installed.")


def restore_docker(bundle: Path, home: Path) -> None:
    state = read(home / ".hushline-handoff-target.json")
    if state["id"] != read(bundle / "manifest.json")["id"]:
        raise RuntimeError("Bundle does not match restored files")
    existing = run(
        ["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=hushline"]
    ).stdout
    if existing.strip():
        raise RuntimeError("Existing Hush Line containers; refusing to replace target data")
    # Recheck archive checksums immediately before Docker loads/extracts them.
    for entry, expected in state["hashes"].items():
        if entry.startswith("docker/") and digest(bundle / relative(entry)) != expected:
            raise RuntimeError("Docker archive checksum mismatch")
    run(["docker", "load", "-i", str(bundle / "docker/images.tar")])
    override: dict[str, Any] = {"services": {}, "volumes": {}}
    for index, volume in enumerate(state["volumes"].values()):
        name = f"hushline_handoff_{state['id']}_{index}"
        if run(["docker", "volume", "inspect", name], check=False).returncode == 0:
            raise RuntimeError("Target volume exists; refusing to overwrite a previous restore")
        run(["docker", "volume", "create", name])
        archive = bundle / "docker" / volume["file"]
        run(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--entrypoint",
                "tar",
                "--mount",
                f"type=volume,src={name},dst=/payload",
                "--mount",
                f"type=bind,src={archive},dst=/snapshot.tar,readonly",
                state["helper_image"],
                "xf",
                "/snapshot.tar",
                "-C",
                "/payload",
            ]
        )
        override["volumes"][name] = {"external": True, "name": name}
        service = override["services"].setdefault(volume["service"], {})
        service.setdefault("volumes", []).append(
            {"type": "volume", "source": name, "target": volume["target"]}
        )
    for container in state["containers"]:
        tag = f"hushline-handoff/{container['service']}:{state['id']}"
        run(["docker", "tag", container["image"], tag])
        override["services"].setdefault(container["service"], {})["image"] = tag
    config = home / ".config/hushline/handoff-compose.json"
    save(config, override)
    compose = [
        "docker",
        "compose",
        "-p",
        "hushline",
        "-f",
        str(home / "hushline/docker-compose.yaml"),
        "-f",
        str(config),
    ]
    tailnet = run(["tailscale", "ip", "-4"]).stdout.strip()
    ipaddress.IPv4Address(tailnet)
    ports = home / ".config/hushline/handoff-ports.yaml"
    ports.write_text(
        "services:\n  app:\n    ports: !override\n"
        '      - "127.0.0.1:8080:8080"\n'
        + ("" if state.get("headless") else f'      - "{tailnet}:8080:8080"\n')
    )
    compose += ["-f", str(ports)]
    # Never run dev_data: it would replace the database being restored.
    run(
        [
            *compose,
            "up",
            "-d",
            "--no-build",
            "--pull",
            "never",
            "--no-deps",
            "--wait",
            "postgres",
            "blob-storage",
        ]
    )
    run([*compose, "up", "-d", "--no-build", "--pull", "never", "--no-deps", "app", "webpack"])
    if state.get("headless"):
        run(["tailscale", "serve", "--bg", "--tcp=8080", "tcp://127.0.0.1:8080"])
    state["docker_restored"] = True
    save(home / ".hushline-handoff-target.json", state)
    print(f"Docker restored: http://127.0.0.1:8080 and http://{tailnet}:8080")


def doctor(home: Path) -> bool:
    state = read(home / ".hushline-handoff-target.json")
    failures = []

    def check(
        name: str, args: list[str], env: dict[str, str] | None = None, expected: str | None = None
    ) -> None:
        try:
            result = run(args, check=False, env=env)
            ok = result.returncode == 0 and (expected is None or result.stdout.strip() == expected)
        except OSError:
            ok = False
        print(f"{'PASS' if ok else 'FAIL'} {name}")
        if not ok:
            failures.append(name)

    if not state.get("headless"):
        check("GUI session", ["launchctl", "print", domain()])
    for name, args in [
        ("GitHub authentication", ["gh", "api", "user"]),
        ("Docker daemon", ["docker", "info"]),
        ("Tailscale", ["tailscale", "ip", "-4"]),
        (
            "Development app",
            ["curl", "--fail", "--silent", "--max-time", "10", "http://127.0.0.1:8080/"],
        ),
    ]:
        check(name, args)
    check(
        "Code runner GitHub identity",
        ["gh", "api", "user", "--jq", ".login"],
        expected="hushline-dev",
    )
    for entry in state["paths"]:
        root = home / entry
        if (root / ".git").exists():
            check(
                f"Signed commits: {entry}",
                ["git", "-C", str(root), "config", "--bool", "commit.gpgsign"],
                expected="true",
            )
            check(
                f"Git working copy: {entry}",
                ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            )
            check(
                f"Git remote access: {entry}",
                ["git", "-C", str(root), "ls-remote", "origin", "HEAD"],
            )
    for profile in (".codex", ".codex-hushline-agents", ".codex-hushline-weekly-report-agent"):
        if (home / profile).exists():
            check(
                f"Codex authentication: {profile}",
                ["codex", "login", "status"],
                {**os.environ, "CODEX_HOME": str(home / profile)},
            )
    # Exercise both signing keys without creating a commit in any working repository.
    proof = home / ".local/hushline-signing-check.txt"
    proof.parent.mkdir(parents=True, exist_ok=True)
    proof.write_text("Hush Line migration signing check\n")
    try:
        for key in ("id_ed25519", "hushline_docs_launchd_signing"):
            signature = Path(str(proof) + ".sig")
            signature.unlink(missing_ok=True)
            check(
                f"SSH signing: {key}",
                [
                    "ssh-keygen",
                    "-Y",
                    "sign",
                    "-f",
                    str(home / ".ssh" / (key + ".pub")),
                    "-n",
                    "git",
                    str(proof),
                ],
            )
            signature.unlink(missing_ok=True)
    finally:
        proof.unlink(missing_ok=True)
    if state.get("headless"):
        print("DEFERRED Mail.app jobs: not activated in this headless migration phase")
    else:
        check(
            "Mail/automation prerequisites",
            [
                str(home / ".local/hushline-runtime/bin/python"),
                str(
                    home / "Library/Application Support/Hush Line Agents/bin/mail_command_agent.py"
                ),
                "--diagnose",
            ],
            {**os.environ, "CODEX_HOME": str(home / ".codex-hushline-agents")},
        )
    if not state.get("docker_restored"):
        failures.append("Docker restore receipt")
        print("FAIL Docker restore receipt")
    state["doctor_passed"] = not failures
    save(home / ".hushline-handoff-target.json", state)
    return not failures


def activate(home: Path, source_stopped: bool) -> None:
    if not source_stopped:
        raise RuntimeError("Verify the old Mac remains stopped, then pass --source-stopped")
    if not doctor(home):
        raise RuntimeError("Resolve doctor failures before activating runners")
    state = read(home / ".hushline-handoff-target.json")
    if not state["quiesced"]:
        raise RuntimeError("No source cutover receipt")
    if state.get("headless"):
        raise RuntimeError("Headless jobs require a reviewed system LaunchDaemon installation")
    for job in state["jobs"]:
        if job["disabled"] or not job["loaded"]:
            continue
        service = f"{domain()}/{job['label']}"
        run(["launchctl", "enable", service])
        if run(["launchctl", "print", service], check=False).returncode:
            run(["launchctl", "bootstrap", domain(), str(home / job["path"])])
        run(["launchctl", "print", service])
        print(f"Loaded {job['label']}")
    print("Runners registered with their original schedules. Keep this user logged in.")


def deactivate(home: Path) -> None:
    state = read(home / ".hushline-handoff-target.json")
    for job in state["jobs"]:
        run(["launchctl", "disable", f"{domain()}/{job['label']}"])
    busy = [
        j["label"]
        for j in state["jobs"]
        if j["label"] != "com.hushline.runner-dashboard" and live(j["label"])
    ]
    if busy:
        raise RuntimeError(
            "Schedules disabled; let these target jobs finish and retry: " + ", ".join(busy)
        )
    for job in state["jobs"]:
        service = f"{domain()}/{job['label']}"
        if run(["launchctl", "print", service], check=False).returncode == 0:
            run(["launchctl", "bootout", service])
    ids = run(["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=hushline"])
    if ids.stdout.split():
        run(["docker", "stop", "--time", "60", *ids.stdout.split()])
    state["deactivated"] = True
    save(home / ".hushline-handoff-target.json", state)
    print(
        "Target jobs disabled and containers stopped. Check detached work before source rollback."
    )


def resume_source(home: Path, target_stopped: bool) -> None:
    if not target_stopped:
        raise RuntimeError("Stop/disable target runners first, then pass --target-stopped")
    state = read(home / STATE)
    if state["source_home"] != str(home):
        raise RuntimeError("Not the original source account")
    running = [c["id"] for c in state["containers"] if c["running"]]
    if running:
        run(["docker", "start", *running])
    for job in state["jobs"]:
        service = f"{domain()}/{job['label']}"
        if not job["disabled"]:
            run(["launchctl", "enable", service])
        if job["loaded"] and run(["launchctl", "print", service], check=False).returncode:
            run(["launchctl", "bootstrap", domain(), str(home / job["path"])])
    state["resumed"] = True
    save(home / STATE, state)
    print("Source restored to its prior schedules. Discard any old target activation receipt.")


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "inventory",
            "export",
            "transfer",
            "restore",
            "runtime",
            "restore-docker",
            "doctor",
            "activate",
            "resume-source",
            "deactivate",
        ],
    )
    parser.add_argument("--bundle", type=Path, default=Path.home() / "hushline-handoff")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--user", default=TARGET_USER, choices=[TARGET_USER])
    parser.add_argument("--target-stopped", action="store_true")
    parser.add_argument("--source-stopped", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--preserve-existing-config", action="store_true")
    args = parser.parse_args()
    home = Path.home()
    bundle = args.bundle.expanduser().resolve()
    if args.command == "inventory":
        state = inventory(home)
        # Print names/counts only. The full manifest can contain LaunchAgent credentials.
        print("\n".join(state["paths"]))
        print(f"{len(state['jobs'])} jobs; {len(state['volumes'])} Docker volumes")
    elif args.command == "export":
        export(home, bundle)
    elif args.command == "transfer":
        transfer(bundle, args.host, args.user)
    elif args.command == "restore":
        restore(bundle, home, args.headless, args.preserve_existing_config)
    elif args.command == "runtime":
        runtime(home)
    elif args.command == "restore-docker":
        restore_docker(bundle, home)
    elif args.command == "doctor":
        if not doctor(home):
            raise RuntimeError("Some prerequisites need attention")
    elif args.command == "deactivate":
        deactivate(home)
    elif args.command == "activate":
        activate(home, args.source_stopped)
    else:
        resume_source(home, args.target_stopped)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f"Handoff stopped: {error}", file=sys.stderr)
        sys.exit(1)
