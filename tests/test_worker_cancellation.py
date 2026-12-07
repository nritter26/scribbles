import sys
import threading
import time
from pathlib import Path

import pytest

from worker.runner import (
    JobCancelled,
    JobOwnershipLost,
    run_job,
)


@pytest.fixture
def trainer_script(tmp_path, monkeypatch):
    """Register a temporary trainer script."""

    import worker.runner as runner

    script = tmp_path / "trainer.py"

    monkeypatch.setitem(runner.TRAINERS, "test", script)

    return script


def make_job():
    return {
        "job_id": 123,
        "config": {
            "type": "test",
        },
    }


def test_trainer_completes_successfully(trainer_script):
    trainer_script.write_text(
        """
import json
import sys

config = json.loads(sys.stdin.readline())
print(json.dumps({
    "key": "loss",
    "step": 1,
    "value": 0.5
}), flush=True)
"""
    )

    metrics = []

    code, err = run_job(
        make_job(),
        on_metric=metrics.append,
    )

    assert code == 0
    assert err == ""
    assert len(metrics) == 1
    assert metrics[0]["key"] == "loss"


def test_cancellation_terminates_trainer(trainer_script):
    trainer_script.write_text(
        """
import json
import sys
import time

json.loads(sys.stdin.readline())

print(json.dumps({
    "key": "started",
    "step": 1,
    "value": 1
}), flush=True)

while True:
    time.sleep(0.1)
"""
    )

    checks = 0

    def check_status():
        nonlocal checks
        checks += 1

        if checks >= 2:
            return "CANCELLED"

        return "RUNNING"

    started = time.monotonic()

    with pytest.raises(JobCancelled):
        run_job(
            make_job(),
            check_status=check_status,
        )

    assert time.monotonic() - started < 10


def test_ownership_loss_terminates_trainer(trainer_script):
    trainer_script.write_text(
        """
import json
import sys
import time

json.loads(sys.stdin.readline())

while True:
    time.sleep(0.1)
"""
    )

    checks = 0

    def check_status():
        nonlocal checks
        checks += 1

        if checks >= 2:
            return "LOST"

        return "RUNNING"

    with pytest.raises(JobOwnershipLost):
        run_job(
            make_job(),
            check_status=check_status,
        )


def test_invalid_trainer_raises_error():
    job = {
        "job_id": 123,
        "config": {
            "type": "does-not-exist",
        },
    }

    with pytest.raises(ValueError, match="unknown trainer"):
        run_job(job)


def test_cancellation_does_not_report_failure(trainer_script):
    """The runner signals cancellation instead of returning a failure code."""

    trainer_script.write_text(
        """
import json
import sys
import time

json.loads(sys.stdin.readline())

while True:
    time.sleep(0.1)
"""
    )

    def check_status():
        return "CANCELLED"

    with pytest.raises(JobCancelled):
        run_job(
            make_job(),
            check_status=check_status,
        )


def test_metrics_continue_streaming(trainer_script):
    trainer_script.write_text(
        """
import json
import sys

json.loads(sys.stdin.readline())

for step in range(3):
    print(json.dumps({
        "key": "loss",
        "step": step,
        "value": 1.0 / (step + 1)
    }), flush=True)
"""
    )

    metrics = []

    code, _ = run_job(
        make_job(),
        on_metric=metrics.append,
    )

    assert code == 0
    assert len(metrics) == 3
    assert [m["step"] for m in metrics] == [0, 1, 2]
