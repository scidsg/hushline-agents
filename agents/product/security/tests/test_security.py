import plistlib
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("role", "hour"), [("fix", 6), ("review", 8)])
def test_schedule(role: str, hour: int) -> None:
    installer = (ROOT / "install.sh").read_text()
    script = installer.split("<<'PY'\n")[1].split("\nPY\n")[0]
    result = subprocess.run(
        ["/usr/bin/env", "python3", "-", "job", "/example/run.sh", role, str(hour)],
        input=script.encode(),
        capture_output=True,
        check=True,
    )
    job = plistlib.loads(result.stdout)
    assert job["StartCalendarInterval"] == {"Hour": hour, "Minute": 0}
    assert job["ProgramArguments"][-2:] == ["/example/run.sh", role]
    assert job["ProgramArguments"][1].endswith("/with-storage.sh")
    assert "RunAtLoad" not in job


def test_role_isolation() -> None:
    runner = (ROOT / "run.sh").read_text()
    assert "review) options=(--sandbox read-only)" in runner
    assert "fix) options=(--approve-for-me)" in runner
    assert "git clone" in runner
    assert "secret_type,.validity" in runner
    for script in ROOT.glob("*.sh"):
        subprocess.run(["/bin/bash", "-n", str(script)], check=True)
    result = subprocess.run(["/bin/bash", str(ROOT / "run.sh"), "unknown"], check=False)
    assert result.returncode == 64
