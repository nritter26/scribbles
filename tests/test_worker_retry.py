from unittest.mock import MagicMock

from app.jobs import repository as jobs_repo


def make_connection(returned_row):
    conn = MagicMock()
    conn.execute.return_value.fetchone.return_value = returned_row
    return conn


def test_worker_failure_requeues_job_when_attempts_remain():
    row = {
        "job_id": 41,
        "job_status": "QUEUED",
        "attempt": 1,
        "max_attempts": 3,
    }
    conn = make_connection(row)

    result = jobs_repo.requeue_or_fail_worker_job(
        conn,
        job_id=41,
        worker_id="laptop-test",
        error="trainer exited with code 1",
    )

    assert result == row

    update_sql, params = conn.execute.call_args_list[0].args

    assert "attempt < max_attempts" in update_sql
    assert "retry_after" in update_sql
    assert "job_status = 'RUNNING'" in update_sql
    assert params["job_id"] == 41
    assert params["worker_id"] == "laptop-test"
    assert params["error"] == "trainer exited with code 1"

    # Metrics are cleared when the job is requeued.
    assert conn.execute.call_count == 2
    delete_sql, delete_params = conn.execute.call_args_list[1].args
    assert "DELETE FROM metrics" in delete_sql
    assert delete_params == (41,)


def test_worker_failure_marks_job_failed_after_max_attempts():
    row = {
        "job_id": 42,
        "job_status": "FAILED",
        "attempt": 3,
        "max_attempts": 3,
    }
    conn = make_connection(row)

    result = jobs_repo.requeue_or_fail_worker_job(
        conn,
        job_id=42,
        worker_id="android-worker",
        error="training process crashed",
    )

    assert result == row
    assert conn.execute.call_count == 1

    update_sql, params = conn.execute.call_args.args
    assert "attempt < max_attempts" in update_sql
    assert params["worker_id"] == "android-worker"


def test_worker_failure_rejects_stale_worker():
    conn = make_connection(None)

    result = jobs_repo.requeue_or_fail_worker_job(
        conn,
        job_id=43,
        worker_id="stale-worker",
        error="late failure report",
    )

    assert result is None
    assert conn.execute.call_count == 1

    update_sql, params = conn.execute.call_args.args
    assert "worker_id = %(worker_id)s" in update_sql
    assert params["worker_id"] == "stale-worker"


def test_worker_failure_does_not_overwrite_cancelled_job():
    conn = make_connection(None)

    result = jobs_repo.requeue_or_fail_worker_job(
        conn,
        job_id=44,
        worker_id="laptop-test",
        error="process stopped",
    )

    assert result is None

    update_sql, _ = conn.execute.call_args.args
    assert "job_status IN ('SUBMITTING', 'RUNNING')" in update_sql


def test_infrastructure_failure_keeps_existing_retry_path():
    row = {
        "job_id": 45,
        "job_status": "QUEUED",
        "attempt": 1,
        "max_attempts": 3,
    }
    conn = make_connection(row)

    result = jobs_repo.requeue_or_fail_job(
        conn,
        job_id=45,
        error="Kubernetes API unavailable",
    )

    assert result == row

    update_sql, params = conn.execute.call_args_list[0].args
    assert params["worker_id"] is None
    assert "retry_after" in update_sql
