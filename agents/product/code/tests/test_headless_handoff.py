"""Headless migration must never run repository code with root privileges."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/install_hushline_headless.py"
if not SCRIPT.exists():
    SCRIPT = Path(__file__).with_name("install_hushline_headless.py")
SPEC = importlib.util.spec_from_file_location("headless_handoff", SCRIPT)
assert SPEC
assert SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


@pytest.mark.parametrize("label", sorted(installer.LABELS))
def test_jobs_force_standard_user_and_private_logs(label: str) -> None:
    source: dict[str, Any] = {
        "Label": label,
        "UserName": "root",
        "RunAtLoad": True,
        "StartInterval": 600,
        "ProgramArguments": ["/original"],
        "EnvironmentVariables": {"CODEX_HOME": "/profile"},
    }
    job = installer.build_job(source)
    assert "UserName" not in job
    assert "GroupName" not in job
    assert job["LimitLoadToSessionType"] == "Background"
    assert job["Umask"] == 0o077
    assert job["StartInterval"] == 600
    expected_codex_home = (
        "/Users/hushline-agent/.codex" if label == "org.scidsg.hushline-code-agent" else "/profile"
    )
    assert job["EnvironmentVariables"]["CODEX_HOME"] == expected_codex_home
    assert job["EnvironmentVariables"]["HOME"] == "/Users/hushline-agent"
    assert "DOCKER_HOST" not in source["EnvironmentVariables"]
    assert job["EnvironmentVariables"]["DOCKER_HOST"].endswith("/.colima/default/docker.sock")


def test_mail_job_cannot_be_installed_headlessly() -> None:
    with pytest.raises(RuntimeError, match="Only code and dashboard"):
        installer.build_job({"Label": "com.hushline.mail-command-agent"})


def test_colima_runs_as_standard_user_at_system_boot() -> None:
    job = installer.colima_job()
    assert job["UserName"] == "hushline-agent"
    assert job["RunAtLoad"] is True
    assert job["ProgramArguments"] == ["/opt/homebrew/bin/colima", "start", "-f"]
    assert "LimitLoadToSessionType" not in job


def test_root_install_requires_source_cutover(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(installer.os, "getuid", lambda: 0)
    with pytest.raises(RuntimeError, match="source-stopped"):
        installer.install(False)


def test_install_requires_administrator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(installer.os, "getuid", lambda: 502)
    with pytest.raises(RuntimeError, match="sudo"):
        installer.install(True)


def test_code_runner_waits_for_docker() -> None:
    job = installer.build_job({"Label": "org.scidsg.hushline-code-agent"})
    assert job["ProgramArguments"][0] == "/bin/bash"
    assert job["ProgramArguments"][1].endswith("/run_headless_code_agent.sh")


def fake_runtime_account(_name: str) -> SimpleNamespace:
    return SimpleNamespace(pw_uid=502)


def test_runner_checks_use_user_audit_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    monkeypatch.setattr("pwd.getpwnam", fake_runtime_account)
    monkeypatch.setattr(installer, "run", lambda args, **_: calls.append(args))
    installer.as_runner(["gh", "api", "user"])
    assert calls[0][:3] == ["/bin/launchctl", "asuser", "502"]
    assert calls[0][3:8] == ["/usr/bin/sudo", "-H", "-u", "hushline-agent", "/usr/bin/env"]


@pytest.mark.parametrize(
    ("identity", "key_status", "expected"),
    [("hushline-dev", 0, 0), ("wrong-account", 0, 75), ("", 0, 75), ("hushline-dev", 1, 75)],
)
def test_wrapper_requires_bot_identity_and_signing_key(
    tmp_path: Path, identity: str, key_status: int, expected: int
) -> None:
    tools = tmp_path / ".local/hushline-runtime/bin"
    tools.mkdir(parents=True)
    scripts = {
        "gh": f"#!/bin/bash\nprintf '%s\\n' '{identity}'\n",
        "ssh-add": f"#!/bin/bash\nexit {key_status}\n",
        "docker": '#!/bin/bash\nprintf "%s\\n" "$*" >> "$HOME/docker-calls"\nexit 0\n',
        "sleep": "#!/bin/bash\nexit 0\n",
    }
    for name, contents in scripts.items():
        path = tools / name
        path.write_text(contents)
        path.chmod(0o700)
    runner = tmp_path / ".codex/hushline-agents-runner/agents/product/code/scripts/code_agent.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text("#!/bin/bash\necho runner-started\n")
    runner.chmod(0o700)
    wrapper = SCRIPT.with_name("run_headless_code_agent.sh")
    result = subprocess.run(
        ["/bin/bash", str(wrapper)],
        env={"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == expected
    assert ("runner-started" in result.stdout) is (expected == 0)
    if expected == 0:
        calls = (tmp_path / "docker-calls").read_text().splitlines()
        assert len(calls) == 3
        assert calls[0] == "info"
        assert calls[1].endswith(
            "up -d --no-build --pull never --no-deps --wait postgres blob-storage"
        )
        assert calls[2].endswith("up -d --no-build --pull never --no-deps app webpack")


def test_signing_agent_uses_private_launchd_socket() -> None:
    job = installer.ssh_agent_job()
    assert job["LimitLoadToSessionType"] == "Background"
    assert job["Sockets"]["Listeners"]["SockPathMode"] == 0o600
    assert job["ProgramArguments"] == ["/usr/bin/ssh-agent", "-l"]
    assert "UserName" not in job


def test_wrapper_recovers_empty_agent_through_private_askpass(tmp_path: Path) -> None:
    tools = tmp_path / ".local/hushline-runtime/bin"
    tools.mkdir(parents=True)
    programs = {
        "gh": """#!/bin/bash
if [[ ! -f "$HOME/network-ready" ]]; then
  touch "$HOME/network-ready"
  exit 1
fi
echo hushline-dev
""",
        "docker": """#!/bin/bash
if [[ "$1" = compose && ! -f "$HOME/stack-retried" ]]; then
  touch "$HOME/stack-retried"
  exit 1
fi
exit 0
""",
        "sleep": "#!/bin/bash\nexit 0\n",
        "ssh-add": """#!/bin/bash
case "$1" in
 --apple-load-keychain) exit 0 ;;
 -l) test -f "$HOME/loaded" ;;
 *) test "$SSH_ASKPASS_REQUIRE" = force || exit 1
    expected="$HOME/hushline-agents/agents/product/code/scripts/read_signing_passphrase.sh"
    test "$SSH_ASKPASS" = "$expected" || exit 1
    test "$1" = "$HOME/.ssh/id_ed25519" || exit 1
    touch "$HOME/loaded" ;;
esac
""",
    }
    for name, contents in programs.items():
        path = tools / name
        path.write_text(contents)
        path.chmod(0o700)
    runner = tmp_path / ".codex/hushline-agents-runner/agents/product/code/scripts/code_agent.sh"
    runner.parent.mkdir(parents=True)
    runner.write_text("#!/bin/bash\necho runner-started\n")
    runner.chmod(0o700)
    result = subprocess.run(
        ["/bin/bash", str(SCRIPT.with_name("run_headless_code_agent.sh"))],
        env={"HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "runner-started" in result.stdout
    assert (tmp_path / "loaded").exists()
    assert (tmp_path / "network-ready").exists()
    assert (tmp_path / "stack-retried").exists()


def test_preflight_does_not_inherit_admin_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def capture_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(kwargs)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("pwd.getpwnam", fake_runtime_account)
    monkeypatch.setattr(
        installer.subprocess,
        "run",
        capture_run,
    )
    installer.as_runner(["codex", "login", "status"])
    assert calls[0]["cwd"] == Path("/Users/hushline-agent")


def test_login_session_requires_keychain_and_preserves_jobs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(installer, "RUNTIME_HOME", tmp_path)
    monkeypatch.setattr(installer.os, "getuid", lambda: 502)
    monkeypatch.setattr("pwd.getpwnam", fake_runtime_account)
    with pytest.raises(RuntimeError, match="login Keychain"):
        installer.configure_auto_login_session()
    keychain = tmp_path / "Library/Keychains/login.keychain-db"
    keychain.parent.mkdir(parents=True)
    keychain.touch()
    directory = tmp_path / "Library/LaunchAgents"
    directory.mkdir()
    jobs = [installer.ssh_agent_job(tmp_path)] + [
        installer.build_job({"Label": label, "StartInterval": 900}, tmp_path)
        for label in installer.LABELS
    ]
    for job in jobs:
        path = directory / (job["Label"] + ".plist")
        path.write_bytes(installer.plistlib.dumps(job))
    installer.configure_auto_login_session()
    installer.configure_auto_login_session()
    for job in jobs:
        path = directory / (job["Label"] + ".plist")
        actual = installer.plistlib.loads(path.read_bytes())
        assert actual == {**job, "LimitLoadToSessionType": "Aqua"}
        assert path.stat().st_mode & 0o777 == 0o600
