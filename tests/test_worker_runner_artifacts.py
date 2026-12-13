import json

import worker.runner as runner


def test_runner_forwards_artifact_event(tmp_path, monkeypatch):
    artifact = {
        "path": str(tmp_path / "model.npz"),
        "name": "model.npz",
        "artifact_type": "model",
        "content_type": "application/octet-stream",
    }

    event = {
        "event": "artifact",
        "artifact": artifact,
    }

    trainer = tmp_path / "trainer.py"
    trainer.write_text(
        "import json\n"
        f"print({json.dumps(json.dumps(event))}, flush=True)\n"
    )

    monkeypatch.setitem(runner.TRAINERS, "fake", trainer)

    received = []

    code, error = runner.run_job(
        {
            "job_id": 42,
            "config": {"type": "fake"},
            "requirements": {"accelerator": "cpu"},
        },
        on_artifact=received.append,
    )

    assert code == 0
    assert error == ""
    assert received == [artifact]
