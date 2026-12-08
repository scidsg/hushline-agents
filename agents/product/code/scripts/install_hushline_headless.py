#!/usr/bin/env python3
"""Install user background code/dashboard jobs and a standard-user Colima daemon."""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import pwd
import subprocess
import time
from pathlib import Path
from typing import Any

ACCOUNT = "hushline-agent"
RUNTIME_HOME = Path("/Users/hushline-agent")
PATH_VALUE = (
    str(RUNTIME_HOME / ".local/hushline-runtime/bin")
    + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
)
LABELS = {"org.scidsg.hushline-code-agent", "com.hushline.runner-dashboard"}
COLIMA_LABEL = "com.hushline.colima"


def run(
    args: list[str], check: bool = True, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True, check=False, cwd=cwd)  # noqa: S603 -- argv only.
    if check and result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} failed; private output withheld")
    return result


def as_runner(args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return run(
        [
            "/bin/launchctl",
            "asuser",
            str(pwd.getpwnam(ACCOUNT).pw_uid),
            "/usr/bin/sudo",
            "-H",
            "-u",
            ACCOUNT,
            "/usr/bin/env",
            f"PATH={PATH_VALUE}",
            f"SSH_AUTH_SOCK={RUNTIME_HOME}/.local/state/hushline-headless/ssh-agent.sock",
            *args,
        ],
        check=check,
        cwd=RUNTIME_HOME,
    )


def build_job(source: dict[str, Any], home: Path = RUNTIME_HOME) -> dict[str, Any]:
    if source.get("Label") not in LABELS:
        raise RuntimeError("Only code and dashboard jobs belong in this headless phase")
    allowed = {
        "Label",
        "ProgramArguments",
        "WorkingDirectory",
        "EnvironmentVariables",
        "RunAtLoad",
        "KeepAlive",
        "StartInterval",
        "StartCalendarInterval",
    }
    data = {k: v for k, v in source.items() if k in allowed}
    # user/<uid> bootstrap provides both UID and the unlocked Keychain audit session.
    data["LimitLoadToSessionType"] = "Background"
    data["Umask"] = 0o077
    data["EnvironmentVariables"] = {
        **source.get("EnvironmentVariables", {}),
        "HOME": str(home),
        "PATH": PATH_VALUE,
        "DOCKER_HOST": f"unix://{home}/.colima/default/docker.sock",
        "SSH_AUTH_SOCK": str(home / ".local/state/hushline-headless/ssh-agent.sock"),
    }
    logs = home / ".local/state/hushline-headless"
    for key, suffix in (("StandardOutPath", "stdout"), ("StandardErrorPath", "stderr")):
        data[key] = str(logs / f"{data['Label']}.{suffix}.log")
    # At system boot Colima may still be starting; wait before invoking the code runner.
    if data["Label"] == "org.scidsg.hushline-code-agent":
        # Share refreshed credentials instead of preserving a stale copied profile.
        data["EnvironmentVariables"]["CODEX_HOME"] = str(home / ".codex")
        data["ProgramArguments"] = [
            "/bin/bash",
            str(home / "hushline-agents/agents/product/code/scripts/run_headless_code_agent.sh"),
        ]
    return data


def colima_job(home: Path = RUNTIME_HOME) -> dict[str, Any]:
    return {
        "Label": COLIMA_LABEL,
        "UserName": ACCOUNT,
        "GroupName": "staff",
        "ProgramArguments": ["/opt/homebrew/bin/colima", "start", "-f"],
        "WorkingDirectory": str(home),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "EnvironmentVariables": {"HOME": str(home), "PATH": PATH_VALUE},
        "StandardOutPath": str(home / ".local/state/hushline-headless/colima.stdout.log"),
        "StandardErrorPath": str(home / ".local/state/hushline-headless/colima.stderr.log"),
        "Umask": 0o077,
    }


def ssh_agent_job(home: Path = RUNTIME_HOME) -> dict[str, Any]:
    return {
        "Label": "com.hushline.ssh-agent",
        "LimitLoadToSessionType": "Background",
        "ProgramArguments": ["/usr/bin/ssh-agent", "-l"],
        "Sockets": {
            "Listeners": {
                "SockPathName": str(home / ".local/state/hushline-headless/ssh-agent.sock"),
                "SockPathMode": 0o600,
            }
        },
        "EnableTransactions": True,
        "Umask": 0o077,
    }


def prepare_ssh_agent() -> None:
    identity = pwd.getpwnam(ACCOUNT)
    if os.getuid() != identity.pw_uid:
        raise RuntimeError("Prepare the SSH agent as hushline-agent, without sudo")
    directory = RUNTIME_HOME / "Library/LaunchAgents"
    logs = RUNTIME_HOME / ".local/state/hushline-headless"
    for folder in (directory, logs):
        if folder.is_symlink():
            raise RuntimeError("Refusing a symlink for runner state")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = ssh_agent_job()
    path = directory / "com.hushline.ssh-agent.plist"
    if path.is_symlink():
        raise RuntimeError("Refusing a symlink for SSH agent configuration")
    if path.exists():
        with path.open("rb") as stream:
            if plistlib.load(stream) != data:
                raise RuntimeError("Existing SSH agent configuration differs; inspect it first")
    else:
        with path.open("xb") as stream:
            plistlib.dump(data, stream)
        path.chmod(0o600)
    target_domain = f"user/{identity.pw_uid}"
    if run(["launchctl", "print", f"{target_domain}/{data['Label']}"], check=False).returncode:
        run(["launchctl", "bootstrap", target_domain, str(path)])
    print("Private background SSH agent prepared; unlock/add the signing key over SSH.")


def configure_auto_login_session() -> None:
    """Stage installed jobs for the login session that unlocks login Keychain."""
    if os.getuid() != pwd.getpwnam(ACCOUNT).pw_uid:
        raise RuntimeError("Configure the login session as hushline-agent, without sudo")
    if not (RUNTIME_HOME / "Library/Keychains/login.keychain-db").is_file():
        raise RuntimeError("Create and verify the encrypted login Keychain first")
    directory = RUNTIME_HOME / "Library/LaunchAgents"
    pending = []
    for label in sorted(LABELS | {"com.hushline.ssh-agent"}):
        path = directory / f"{label}.plist"
        if directory.is_symlink() or path.is_symlink():
            raise RuntimeError("Refusing symlinked launchd configuration")
        with path.open("rb") as stream:
            data = plistlib.load(stream)
        if data.get("Label") != label or data.get("LimitLoadToSessionType") not in {
            "Background",
            "Aqua",
        }:
            raise RuntimeError("Unexpected installed service configuration")
        data["LimitLoadToSessionType"] = "Aqua"
        pending.append((path, data))
    for path, data in pending:
        temporary = path.with_suffix(".autologin.tmp")
        with temporary.open("xb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            plistlib.dump(data, stream)
        temporary.replace(path)
    print(
        "Staged code, dashboard, and SSH agent for automatic login; reboot verification required."
    )


def install(source_stopped: bool) -> None:
    if os.getuid() != 0:
        raise RuntimeError("Run this installer with sudo from glennsorrentino")
    if not source_stopped:
        raise RuntimeError(
            "Verify the source code/dashboard jobs are stopped; pass --source-stopped"
        )
    state = json.loads((RUNTIME_HOME / ".hushline-handoff-target.json").read_text())
    if not state.get("headless") or not state.get("quiesced"):
        raise RuntimeError("A completed headless restore and source cutover receipt are required")
    migration = RUNTIME_HOME / "hushline-handoff/hushline_mac_handoff.py"
    print("Checking the background SSH agent...", flush=True)
    as_runner(["/opt/homebrew/bin/python3.13", str(Path(__file__)), "--prepare-ssh-agent"])
    # The doctor is intentionally executed as the standard account, not as root.
    print("Checking credentials and repositories in the runner session...", flush=True)
    preflight = as_runner(["/opt/homebrew/bin/python3.13", str(migration), "doctor"], check=False)
    for line in preflight.stdout.splitlines():
        if line.startswith(("PASS ", "FAIL ", "DEFERRED ")):
            print(line, flush=True)
    if preflight.returncode:
        raise RuntimeError("Runner-session preflight failed; services remain unchanged")
    configs = [colima_job()]
    for job in state["jobs"]:
        if job["label"] not in LABELS or job["disabled"] or not job["loaded"]:
            continue
        with (RUNTIME_HOME / job["path"]).open("rb") as stream:
            configs.append(build_job(plistlib.load(stream)))
    daemon_dir = Path("/Library/LaunchDaemons")
    agent_dir = RUNTIME_HOME / "Library/LaunchAgents"
    if agent_dir.is_symlink():
        raise RuntimeError("Refusing a symlink for LaunchAgents")
    identity = pwd.getpwnam(ACCOUNT)
    if not agent_dir.exists():
        agent_dir.mkdir(parents=True, mode=0o700)
        os.chown(agent_dir, identity.pw_uid, identity.pw_gid)
    for data in configs:
        directory = daemon_dir if data["Label"] == COLIMA_LABEL else agent_dir
        if (directory / f"{data['Label']}.plist").exists():
            raise RuntimeError("An intended launchd job already exists; inspect it before retrying")
    logs = RUNTIME_HOME / ".local/state/hushline-headless"
    identity = pwd.getpwnam(ACCOUNT)
    for part in [RUNTIME_HOME / ".local", RUNTIME_HOME / ".local/state", logs]:
        if part.is_symlink():
            raise RuntimeError("Refusing a symlink in the log directory path")
        if not part.exists():
            part.mkdir(mode=0o700)
            os.chown(part, identity.pw_uid, identity.pw_gid)
    # Adopt the existing VM under launchd. VM/data are retained by colima stop.
    print("Adopting Colima under launchd...", flush=True)
    as_runner(["/opt/homebrew/bin/colima", "stop"])
    for data in configs:
        directory = daemon_dir if data["Label"] == COLIMA_LABEL else agent_dir
        path = directory / f"{data['Label']}.plist"
        with path.open("xb") as stream:
            plistlib.dump(data, stream)
        path.chmod(0o600)
        if directory == agent_dir:
            os.chown(path, identity.pw_uid, identity.pw_gid)
    run(["launchctl", "bootstrap", "system", str(daemon_dir / f"{COLIMA_LABEL}.plist")])
    for _ in range(90):
        if as_runner(["docker", "info"], check=False).returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("Colima startup timed out; code jobs remain unloaded")
    compose = [
        "docker",
        "compose",
        "-p",
        "hushline",
        "-f",
        str(RUNTIME_HOME / "hushline/docker-compose.yaml"),
        "-f",
        str(RUNTIME_HOME / ".config/hushline/handoff-compose.json"),
        "-f",
        str(RUNTIME_HOME / ".config/hushline/handoff-ports.yaml"),
    ]
    as_runner(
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
    as_runner(
        [*compose, "up", "-d", "--no-build", "--pull", "never", "--no-deps", "app", "webpack"]
    )
    for data in configs[1:]:
        target_domain = f"user/{identity.pw_uid}"
        run(["launchctl", "bootstrap", target_domain, str(agent_dir / f"{data['Label']}.plist")])
        run(["launchctl", "print", f"{target_domain}/{data['Label']}"])
        print(f"Loaded {data['Label']} as {ACCOUNT}")
    print("Headless code/dashboard services installed. Mail.app-based jobs were not activated.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-stopped", action="store_true")
    parser.add_argument("--prepare-ssh-agent", action="store_true")
    parser.add_argument("--configure-auto-login-session", action="store_true")
    options = parser.parse_args()
    try:
        if options.configure_auto_login_session:
            configure_auto_login_session()
        elif options.prepare_ssh_agent:
            prepare_ssh_agent()
        else:
            install(options.source_stopped)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from error
