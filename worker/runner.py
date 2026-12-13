import json
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from collections.abc import Callable

TRAINERS: dict[str, Path] = {
    "fake": Path(__file__).parent / "trainers" / "fake.py",
    "mnist_mlp": Path(__file__).parent / "trainers" / "mnist_mlp.py",
}

PYTORCH_TRAINERS: dict[str, Path] = {
    "mnist_mlp": Path(__file__).parent / "trainers" / "mnist_pytorch.py",
}

CANCEL_POLL_S = 1.0
TERMINATE_GRACE_S = 5.0


class JobCancelled(Exception):
    """The job was cancelled by the server"""


class JobOwnershipLost(Exception):
    """The worker no longer owns this job"""


def _stop_process(proc: subprocess.Popen, force: bool = False) -> None:
    if proc.poll() is not None:
        return

    if force:
        proc.kill()
    else:
        proc.terminate()

    try:
        proc.wait(timeout=TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_job(
    job: dict[str, Any],
    on_metric: Callable[[dict[str, Any]], None] | None = None,
    check_status: Callable[[], str] | None = None,
    on_dataset: Callable[[dict[str, Any]], None] | None = None,
    on_artifact: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[int, str]:
    """Run one job's trainer, monitoring cancellation and ownership"""
    config: dict[str, Any] = job["config"]
    trainer_type = config["type"]

    if trainer_type not in TRAINERS and trainer_type not in PYTORCH_TRAINERS:
        raise ValueError(f"unknown trainer: {trainer_type}")

    requirements = job.get("requirements") or {}
    accelerator = requirements.get("accelerator", "cpu")

    if accelerator not in {"cpu", "cuda"}:
        raise ValueError(f"unsupported accelerator: {accelerator}")

    if accelerator == "cuda":
        script = PYTORCH_TRAINERS.get(trainer_type)

        if script is None:
            raise ValueError(f"trainer {trainer_type} does not support CUDA")

        config = {**config, "device": "cuda"}
    else:
        script = TRAINERS.get(trainer_type)

    if script is None:
        raise ValueError(
            f"trainer {trainer_type} does not support {accelerator}"
    )

    proc = subprocess.Popen(
        [sys.executable, str(script)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
    assert stdin and stdout and stderr

    stderr_lines: list[str] = []
    stdout_queue: queue.Queue[str | None] = queue.Queue()

    def read_stdout() -> None:
        try:
            for line in stdout:
                stdout_queue.put(line)
        finally:
            stdout_queue.put(None)

    def read_stderr() -> None:
        for line in stderr:
            stderr_lines.append(line)

    stdout_thread = threading.Thread(target=read_stdout, daemon=True)
    stderr_thread = threading.Thread(target=read_stderr, daemon=True)

    stdout_thread.start()
    stderr_thread.start()

    try:
        stdin.write(json.dumps(config) + "\n")
        stdin.close()

        stdout_finished = False

        while not stdout_finished:
            try:
                line = stdout_queue.get(timeout=CANCEL_POLL_S)
            except queue.Empty:
                line = ""

            if line is None:
                stdout_finished = True
                continue

            if line:
                try:
                    event: dict[str, Any] = json.loads(line)
                except json.JSONDecodeError:
                        continue

                event_type = event.get("event", "metric")

                if event_type == "dataset":
                    dataset = event.get("dataset")

                    if not isinstance(dataset, dict):
                        raise ValueError("invalid dataset event")

                    if on_dataset is not None:
                        on_dataset(dataset)
                    else:
                        print(event, flush=True)

                elif event_type == "metric":
                    if on_metric is not None:
                        on_metric(event)
                    else:
                        print(event, flush=True)

                elif event_type == "artifact":
                    artifact = event.get("artifact")

                    if not isinstance(artifact, dict):
                        raise ValueError("invalid trainer artifact event")

                    if on_artifact is not None:
                        on_artifact(artifact)
                    else:
                        print(event, flush=True)
                else:
                    raise ValueError(f"unknown trainer event: {event_type}")

            if check_status is not None and proc.poll() is None:
                status = check_status()

                if status == "CANCELLED":
                    raise JobCancelled(
                        f"job {job['job_id']} was cancelled"
                    )

                if status == "LOST":
                    raise JobOwnershipLost(
                        f"worker lost ownership of job {job['job_id']}"
                    )

        exit_code = proc.wait()
        stderr_thread.join()

        return exit_code, "".join(stderr_lines)

    except BaseException:
        _stop_process(proc)
        raise

    finally:
        if proc.poll() is None:
            _stop_process(proc)

    stdout_thread.join(timeout=2)
    stderr_thread.join(timeout=2)

    if not stdin.closed:
        stdin.close()

    stdout.close()
    stderr.close()
