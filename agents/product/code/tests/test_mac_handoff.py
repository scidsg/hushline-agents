"""Safety and preservation tests; never touch real runners, credentials, or Docker data."""

from __future__ import annotations

import importlib.util
import json
import plistlib
import subprocess
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/hushline_mac_handoff.py"
if not SCRIPT.exists():
    SCRIPT = Path(__file__).with_name("hushline_mac_handoff.py")
SPEC = importlib.util.spec_from_file_location("mac_handoff", SCRIPT)
assert SPEC
assert SPEC.loader
handoff = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(handoff)


def bundle_at(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    bundle = tmp_path / "bundle"
    payload = bundle / "home/hushline/.git"
    payload.mkdir(parents=True)
    (payload / "config").write_text("[user]\n signingkey = /Users/old/.ssh/key.pub\n")
    (payload.parent / "note.txt").write_text("uncommitted work\n")
    home = tmp_path / "target"
    home.mkdir()
    state = {
        "version": 1,
        "id": "123",
        "source_home": "/Users/old",
        "quiesced": True,
        "paths": ["hushline"],
        "jobs": [],
        "containers": [],
        "volumes": {},
    }
    state["hashes"] = {
        str(p.relative_to(bundle)): handoff.digest(p) for p in bundle.rglob("*") if p.is_file()
    }
    handoff.save(bundle / "manifest.json", state)
    return bundle, home, state


def test_payload_preserves_uncommitted_file(tmp_path: Path) -> None:
    bundle, home, _ = bundle_at(tmp_path)
    assert handoff.validate(bundle, home)["quiesced"] is True
    assert (bundle / "home/hushline/note.txt").read_text() == "uncommitted work\n"
    assert (bundle / "manifest.json").stat().st_mode & 0o777 == 0o600


def test_changed_payload_fails_before_restore(tmp_path: Path) -> None:
    bundle, home, _ = bundle_at(tmp_path)
    (bundle / "home/hushline/note.txt").write_text("corrupted")
    with pytest.raises(RuntimeError, match="checksum"):
        handoff.validate(bundle, home)
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("entry", ["../escape", "/absolute", "hushline/../../escape"])
def test_unsafe_manifest_paths_rejected(tmp_path: Path, entry: str) -> None:
    bundle, home, state = bundle_at(tmp_path)
    state["paths"] = [entry]
    handoff.save(bundle / "manifest.json", state)
    with pytest.raises(RuntimeError, match="Unsafe"):
        handoff.validate(bundle, home)


def test_existing_target_is_never_overwritten(tmp_path: Path) -> None:
    bundle, home, _ = bundle_at(tmp_path)
    (home / "hushline").mkdir()
    with pytest.raises(RuntimeError, match="already exists"):
        handoff.validate(bundle, home)


def test_escaping_target_parent_rejected(tmp_path: Path) -> None:
    bundle, home, state = bundle_at(tmp_path)
    (home / "outside").symlink_to(tmp_path)
    state["paths"] = ["outside/new"]
    handoff.save(bundle / "manifest.json", state)
    with pytest.raises(RuntimeError, match="escapes"):
        handoff.validate(bundle, home)


def test_escaping_payload_symlink_rejected(tmp_path: Path) -> None:
    bundle, home, _ = bundle_at(tmp_path)
    (bundle / "home/hushline/link").symlink_to("../../../../outside")
    with pytest.raises(RuntimeError, match="symlink escapes"):
        handoff.validate(bundle, home)


def test_incomplete_cutover_rejected(tmp_path: Path) -> None:
    bundle, home, state = bundle_at(tmp_path)
    state["quiesced"] = False
    handoff.save(bundle / "manifest.json", state)
    with pytest.raises(RuntimeError, match="cutover"):
        handoff.validate(bundle, home)


def test_path_rewrite_preserves_records_and_worktree_relationship(tmp_path: Path) -> None:
    home = tmp_path / "new"
    root = home / "hushline-agents"
    worktree = home / "hushline-agents-fix"
    admin = root / ".git/worktrees/fix"
    admin.mkdir(parents=True)
    worktree.mkdir()
    (worktree / ".git").write_text("gitdir: /Users/old/hushline-agents/.git/worktrees/fix\n")
    (admin / "gitdir").write_text("/Users/old/hushline-agents-fix/.git\n")
    (admin / "commondir").write_text("../..\n")
    (root / "record.txt").write_text("Original record: /Users/old/unchanged\n")
    (root / ".env.launchd").write_text("HOME=/Users/old\nREPO=/Users/old/hushline\n")
    handoff.rewrite_paths(
        home,
        {
            "source_home": "/Users/old",
            "jobs": [],
            "paths": ["hushline-agents", "hushline-agents-fix"],
        },
    )
    assert str(home / "hushline-agents/.git/worktrees/fix") in (worktree / ".git").read_text()
    assert (admin / "gitdir").read_text() == str(worktree / ".git") + "\n"
    assert (admin / "commondir").read_text() == "../..\n"
    assert "/Users/old/unchanged" in (root / "record.txt").read_text()
    assert f"REPO={home}/hushline" in (root / ".env.launchd").read_text()
    assert f"HOME={home}\n" in (root / ".env.launchd").read_text()


def test_launchagent_paths_and_schedule_preserved(tmp_path: Path) -> None:
    home = tmp_path / "target"
    path = home / "Library/LaunchAgents/com.hushline.test.plist"
    path.parent.mkdir(parents=True)
    data = {
        "Label": "com.hushline.test",
        "ProgramArguments": ["/Users/old/hushline/run"],
        "StartCalendarInterval": {"Hour": 4, "Minute": 0},
        "RunAtLoad": False,
        "EnvironmentVariables": {"CODEX_HOME": "/Users/old/.codex-hushline-agents"},
    }
    job = {"path": str(path.relative_to(home)), "plist": data}
    handoff.rewrite_paths(home, {"source_home": "/Users/old", "paths": [], "jobs": [job]})
    with path.open("rb") as stream:
        result = plistlib.load(stream)
    assert result["StartCalendarInterval"] == data["StartCalendarInterval"]
    assert result["RunAtLoad"] is False
    assert result["ProgramArguments"] == [str(home / "hushline/run")]
    assert result["EnvironmentVariables"]["HOME"] == str(home)


def test_busy_source_is_disabled_but_not_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"jobs": [{"label": "org.scidsg.hushline-code-agent"}], "quiesced": False}
    calls = []
    monkeypatch.setattr(handoff, "inventory", lambda _: state)
    monkeypatch.setattr(handoff, "live", lambda _: True)
    monkeypatch.setattr(handoff, "run", lambda args, **_: calls.append(args))
    with pytest.raises(RuntimeError, match="let these jobs finish"):
        handoff.quiesce(tmp_path)
    assert calls[0][1] == "disable"
    assert not any("bootout" in args or "stop" in args for args in calls)
    assert handoff.read(tmp_path / handoff.STATE)["quiesced"] is False


def test_activation_requires_explicit_source_cutover(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="source-stopped"):
        handoff.activate(tmp_path, False)


def test_failed_doctor_blocks_activation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handoff, "doctor", lambda _: False)
    with pytest.raises(RuntimeError, match="doctor"):
        handoff.activate(tmp_path, True)


def test_activation_preserves_disabled_and_unloaded_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = [
        {"label": f"com.hushline.{n}", "path": f"{n}.plist", "disabled": disabled, "loaded": loaded}
        for n, disabled, loaded in [
            ("active", False, True),
            ("disabled", True, True),
            ("unloaded", False, False),
        ]
    ]
    handoff.save(tmp_path / ".hushline-handoff-target.json", {"quiesced": True, "jobs": jobs})
    monkeypatch.setattr(handoff, "doctor", lambda _: True)
    calls = []

    def fake(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(handoff, "run", fake)
    handoff.activate(tmp_path, True)
    assert any("enable" in args for args in calls)
    assert all(
        "disabled" not in " ".join(args) and "unloaded" not in " ".join(args) for args in calls
    )


def test_docker_restore_never_seeds_and_restores_anonymous_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, home, state = bundle_at(tmp_path)
    state.update(
        {
            "helper_image": "sha256:abc",
            "volumes": {
                "anonymous": {
                    "service": "postgres",
                    "target": "/var/lib/postgresql/data",
                    "file": "volume-0.tar",
                }
            },
            "containers": [{"service": "postgres", "image": "sha256:abc"}],
        }
    )
    handoff.save(home / ".hushline-handoff-target.json", state)
    handoff.save(bundle / "manifest.json", state)
    calls = []

    def fake(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        code = 1 if args[:3] == ["docker", "volume", "inspect"] else 0
        out = "100.64.0.2\n" if args[:2] == ["tailscale", "ip"] else ""
        return subprocess.CompletedProcess(args, code, out, "")

    monkeypatch.setattr(handoff, "run", fake)
    handoff.restore_docker(bundle, home)
    compose = [args for args in calls if args[:2] == ["docker", "compose"]]
    assert len(compose) == 2
    assert all("--no-deps" in args and "dev_data" not in args for args in compose)
    config = json.loads((home / ".config/hushline/handoff-compose.json").read_text())
    assert config["services"]["postgres"]["volumes"][0]["target"] == "/var/lib/postgresql/data"
    assert list(config["volumes"].values())[0]["external"] is True
    assert "100.64.0.2:8080:8080" in (home / ".config/hushline/handoff-ports.yaml").read_text()


def test_error_output_does_not_expose_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_, **__: subprocess.CompletedProcess(["tool"], 1, "secret body", "private token"),
    )
    with pytest.raises(RuntimeError, match="output withheld") as raised:
        handoff.run(["tool"])
    assert "secret" not in str(raised.value)
    assert "token" not in str(raised.value)


def test_restore_rejects_administrator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("USER", "glennsorrentino")
    with pytest.raises(RuntimeError, match="hushline-agent"):
        handoff.restore(tmp_path, tmp_path)


def test_transfer_rejects_ssh_option_injection(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Invalid SSH"):
        handoff.transfer(tmp_path, "-oProxyCommand=example", "hushline-agent")


def test_restore_clone_keeps_source_independent(tmp_path: Path) -> None:
    source = tmp_path / "source"
    target = tmp_path / "target"
    source.mkdir()
    target.mkdir()
    original = source / "record.txt"
    original.write_text("before")
    handoff.restore_copy(original, target / original.name)
    (target / original.name).write_text("after")
    assert original.read_text() == "before"
    assert original.stat().st_ino != (target / original.name).stat().st_ino


def test_headless_restore_keeps_plists_out_of_login_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, home, state = bundle_at(tmp_path)
    entry = "Library/LaunchAgents/com.hushline.test.plist"
    payload = bundle / "home" / entry
    payload.parent.mkdir(parents=True)
    data = {
        "Label": "com.hushline.test",
        "ProgramArguments": ["/Users/old/hushline/run"],
        "RunAtLoad": True,
    }
    with payload.open("wb") as stream:
        plistlib.dump(data, stream)
    state["paths"].append(entry)
    state["jobs"] = [{"label": data["Label"], "path": entry, "plist": data}]
    state["hashes"][str(payload.relative_to(bundle))] = handoff.digest(payload)
    handoff.save(bundle / "manifest.json", state)
    monkeypatch.setenv("USER", "hushline-agent")
    # Actual file copy runs; any launchctl call would fail this test.
    original_run = handoff.run

    def checked(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert args[0] != "launchctl"
        return original_run(args, **kwargs)

    monkeypatch.setattr(handoff, "run", checked)
    handoff.restore(bundle, home, headless=True)
    assert not (home / entry).exists()
    assert (home / ".config/hushline/staged-launchagents/com.hushline.test.plist").exists()
    assert handoff.read(home / ".hushline-handoff-target.json")["headless"] is True


def test_preserve_existing_auth_retains_new_mac_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle, home, state = bundle_at(tmp_path)
    entry = ".codex/auth.json"
    payload = bundle / "home" / entry
    payload.parent.mkdir(parents=True)
    payload.write_text('{"fixture": "old"}')
    target = home / entry
    target.parent.mkdir()
    target.write_text('{"fixture": "new"}')
    state["paths"].append(entry)
    state["hashes"][str(payload.relative_to(bundle))] = handoff.digest(payload)
    handoff.save(bundle / "manifest.json", state)
    monkeypatch.setenv("USER", "hushline-agent")
    handoff.restore(bundle, home, headless=True, preserve_config=True)
    assert target.read_text() == '{"fixture": "new"}'
    assert payload.read_text() == '{"fixture": "old"}'
    restored = handoff.read(home / ".hushline-handoff-target.json")
    assert entry in restored["preserved_target_config"]
    assert entry not in restored["paths"]


def test_headless_activation_cannot_start_gui_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handoff.save(
        tmp_path / ".hushline-handoff-target.json", {"quiesced": True, "headless": True, "jobs": []}
    )
    monkeypatch.setattr(handoff, "doctor", lambda _: True)
    with pytest.raises(RuntimeError, match="system LaunchDaemon"):
        handoff.activate(tmp_path, True)


def test_volume_archive_uses_private_direct_write(tmp_path: Path, monkeypatch: Any) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(handoff, "run", calls.append)
    handoff.snapshot_volume(tmp_path, "original-volume", "volume-0.tar", "local-image")
    args = calls[0]
    assert "type=volume,src=original-volume,dst=/payload,readonly" in args
    assert f"type=bind,src={tmp_path},dst=/backup" in args
    assert args[-5:] == ["cf", "/backup/volume-0.tar", "-C", "/payload", "."]
    assert (tmp_path / "volume-0.tar").stat().st_mode & 0o777 == 0o600


def test_volume_archive_rejects_symlink(tmp_path: Path) -> None:
    protected = tmp_path / "original"
    protected.write_text("keep")
    (tmp_path / "volume-0.tar").symlink_to(protected)
    with pytest.raises(RuntimeError, match="symlink"):
        handoff.snapshot_volume(tmp_path, "original-volume", "volume-0.tar", "local-image")
    assert protected.read_text() == "keep"
