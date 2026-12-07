from types import SimpleNamespace
from unittest.mock import MagicMock

from app.kubernetes.reconciler import get_job_state
from app.kubernetes import reconciler


def make_job(active=0, conditions=None):
    return SimpleNamespace(
        status=SimpleNamespace(
            active=active,
            conditions=conditions,
        )
    )


def test_job_running():
    job = make_job(active=1)

    assert get_job_state(job) == ("RUNNING", None)


def test_job_succeeded():
    condition = SimpleNamespace(
        type="Complete",
        status="True",
        message=None,
        reason=None,
    )

    job = make_job(conditions=[condition])

    assert get_job_state(job) == ("SUCCEEDED", None)


def test_job_failed():
    condition = SimpleNamespace(
        type="Failed",
        status="True",
        message="Out of memory",
        reason="OOMKilled",
    )

    job = make_job(conditions=[condition])

    state, error = get_job_state(job)

    assert state == "FAILED"
    assert error == "Out of memory"


def test_job_without_known_state():
    job = make_job()

    assert get_job_state(job) == (None, None)


def test_reconcile_running_job(monkeypatch):
    conn = MagicMock()

    db_job = {
        "job_id": 123,
        "job_status": "SUBMITTING",
        "attempt": 1,
    }

    k8s_job = make_job(active=1)

    monkeypatch.setattr(
        reconciler.repository,
        "list_reconcilable_jobs",
        lambda conn: [db_job],
    )

    monkeypatch.setattr(
        reconciler,
        "get_batch_api",
        lambda: MagicMock(
            read_namespaced_job=lambda **kwargs: k8s_job
        ),
    )

    mark_running = MagicMock(return_value={"job_id": 123})

    monkeypatch.setattr(
        reconciler.repository,
        "mark_job_running",
        mark_running,
    )

    reconciler.reconcile_once(conn)

    mark_running.assert_called_once_with(conn, 123)
    assert conn.commit.call_count == 2


def test_reconcile_succeeded_job(monkeypatch):
    conn = MagicMock()

    db_job = {
        "job_id": 123,
        "job_status": "RUNNING",
        "attempt": 1,
    }

    condition = SimpleNamespace(
        type="Complete",
        status="True",
        message=None,
        reason=None,
    )

    k8s_job = make_job(conditions=[condition])

    monkeypatch.setattr(
        reconciler.repository,
        "list_reconcilable_jobs",
        lambda conn: [db_job],
    )

    monkeypatch.setattr(
        reconciler,
        "get_batch_api",
        lambda: MagicMock(
            read_namespaced_job=lambda **kwargs: k8s_job
        ),
    )

    mark_succeeded = MagicMock(return_value={"job_id": 123})

    monkeypatch.setattr(
        reconciler.repository,
        "mark_job_succeeded",
        mark_succeeded,
    )

    reconciler.reconcile_once(conn)

    mark_succeeded.assert_called_once_with(conn, 123)
    assert conn.commit.call_count == 2


def test_recover_stuck_submitting_job(monkeypatch):
    conn = MagicMock()

    db_job = {
        "job_id": 123,
        "job_status": "SUBMITTING",
        "attempt": 2,
        "config": {"type": "gpu_demo"},
    }

    create = MagicMock()
    touch = MagicMock(return_value={"job_id": 123})

    monkeypatch.setattr(reconciler, "_age_s", lambda job: 120)
    monkeypatch.setattr(reconciler, "create_gpu_job", create)
    monkeypatch.setattr(
        reconciler.repository,
        "touch_job_submission",
        touch,
    )

    reconciler._handle_missing(conn, db_job)

    create.assert_called_once_with(
        job_id=123,
        config=db_job["config"],
        attempt=2,
    )
    touch.assert_called_once_with(conn, 123)
    conn.commit.assert_called_once()


def test_unknown_recovery_preserves_submitting(monkeypatch):
    conn = MagicMock()

    db_job = {
        "job_id": 123,
        "job_status": "SUBMITTING",
        "attempt": 2,
        "config": {"type": "gpu_demo"},
    }

    monkeypatch.setattr(reconciler, "_age_s", lambda job: 120)
    monkeypatch.setattr(
        reconciler,
        "create_gpu_job",
        MagicMock(
            side_effect=reconciler.KubernetesSubmissionUnknown(
                "Outcome unknown"
            )
        ),
    )

    touch = MagicMock(return_value={"job_id": 123})
    mark_failed = MagicMock()

    monkeypatch.setattr(
        reconciler.repository,
        "touch_job_submission",
        touch,
    )
    monkeypatch.setattr(
        reconciler.repository,
        "mark_job_failed",
        mark_failed,
    )

    reconciler._handle_missing(conn, db_job)

    touch.assert_called_once_with(conn, 123)
    mark_failed.assert_not_called()
    conn.commit.assert_called_once()


def test_recovery_respects_submission_grace(monkeypatch):
    conn = MagicMock()

    db_job = {
        "job_id": 123,
        "job_status": "SUBMITTING",
        "attempt": 1,
        "config": {"type": "gpu_demo"},
    }

    create = MagicMock()

    monkeypatch.setattr(reconciler, "_age_s", lambda job: 30)
    monkeypatch.setattr(reconciler, "create_gpu_job", create)

    reconciler._handle_missing(conn, db_job)

    create.assert_not_called()
    conn.commit.assert_not_called()
