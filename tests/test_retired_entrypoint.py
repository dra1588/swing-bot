"""Retirement must hold even when credentials exist and kill switches are absent."""
import subprocess
import sys

import pytest

from swing_bot import paper


def test_retired_entrypoint_fails_before_credentials_or_network(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("retired strategy touched credentials or network")
    monkeypatch.setattr("os.environ.get", forbidden)
    with pytest.raises(SystemExit, match="SWING_H1_RETIRED"):
        paper.main()


def test_module_entrypoint_returns_failure():
    result = subprocess.run([sys.executable, "-m", "swing_bot.paper"], capture_output=True, text=True)
    assert result.returncode != 0
    assert "SWING_H1_RETIRED" in result.stderr


def test_workflow_cannot_receive_secrets_or_write_state():
    from pathlib import Path
    workflow = Path(".github/workflows/swing-daily.yml").read_text()
    assert "secrets." not in workflow
    assert "contents: read" in workflow
    assert "git push" not in workflow
    assert "schedule:" not in workflow


def test_direct_broker_submit_is_also_disabled():
    from swing_bot import execute
    class ForbiddenSession:
        headers = {}
        def request(self, *args, **kwargs):
            pytest.fail("retired broker attempted network request")
    broker = execute.AlpacaPaper("synthetic-key", "synthetic-secret", session=ForbiddenSession())
    with pytest.raises(execute.Halt, match="SWING_H1_RETIRED"):
        broker.submit_order("SPY", 1, "BUY", "synthetic")
