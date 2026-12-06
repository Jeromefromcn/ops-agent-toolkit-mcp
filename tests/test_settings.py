import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _import_settings(health_source: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "HEALTH_SOURCE": health_source, "PYTHONPATH": str(ROOT)}
    return subprocess.run(
        [sys.executable, "-c", "import settings"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def test_unrecognized_health_source_warns_on_stderr():
    proc = _import_settings("composee")

    assert proc.returncode == 0
    assert "composee" in proc.stderr
    assert "falling back" in proc.stderr


def test_recognized_health_source_is_silent():
    for value in ("k8s", "compose"):
        proc = _import_settings(value)
        assert proc.returncode == 0
        assert proc.stderr == ""
