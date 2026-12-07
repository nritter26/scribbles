from unittest.mock import MagicMock

from app.kubernetes import dispatcher
from app.kubernetes.jobs import KubernetesSubmissionUnknown


def test_unknown_submission_does_not_requeue(monkeypatch):
    conn = MagicMock()

    job = {
        "job_id": 123,
        "config": {"type": "gpu_demo"},
        "attempt": 1,
    }

    monkeypatch.setattr(
        dispatcher.repository,
        "claim_job_for_submission",
        lambda conn: job,
    )

    monkeypatch.setattr(
        dispatcher,
        "create_gpu_job",
        MagicMock(
            side_effect=KubernetesSubmissionUnknown("Outcome unknown")
        ),
    )

    requeue = MagicMock()
    mark_failed = MagicMock()

    monkeypatch.setattr(
        dispatcher.repository,
        "requeue_or_fail_job",
        requeue,
    )

    monkeypatch.setattr(
        dispatcher.repository,
        "mark_job_failed",
        mark_failed,
    )

    result = dispatcher.dispatch_once(conn)

    assert result is False
    requeue.assert_not_called()
    mark_failed.assert_not_called()

    # Only the initial claim transaction is committed.
    conn.commit.assert_called_once()


def test_confirmed_submission_error_requeues(monkeypatch):
    conn = MagicMock()

    job = {
        "job_id": 123,
        "config": {"type": "gpu_demo"},
        "attempt": 1,
    }

    monkeypatch.setattr(
        dispatcher.repository,
        "claim_job_for_submission",
        lambda conn: job,
    )

    monkeypatch.setattr(
        dispatcher,
        "create_gpu_job",
        MagicMock(side_effect=RuntimeError("API unavailable")),
    )

    requeue = MagicMock()

    monkeypatch.setattr(
        dispatcher.repository,
        "requeue_or_fail_job",
        requeue,
    )

    result = dispatcher.dispatch_once(conn)

    assert result is False
    requeue.assert_called_once_with(
        conn,
        123,
        "submission failed: API unavailable",
    )
