import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from collections.abc import Callable

TRAINERS: dict[str, Path] = {
    "fake": Path(__file__).parent / "trainers" / "fake.py",
    # "mnist_mlp": ... added later
}


def run_job(
    job: dict[str, Any],
    on_metric: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[int, str]:
    """Run one job's trainer. Returns (exit_code, stderr_text)."""
    config: dict[str, Any] = job["config"]
    trainer_type = config["type"]
    script = TRAINERS.get(trainer_type)
    if script is None:
        raise ValueError(f"unknown trainer: {trainer_type}")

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

    def read_stderr() -> None:
        for line in stderr:
            stderr_lines.append(line)

    stderr_thread = threading.Thread(target=read_stderr, daemon=True)
    stderr_thread.start()

    _ = stdin.write(json.dumps(config) + "\n")
    stdin.close()

    try:
        for line in stdout:
            try:
                metric: dict[str, Any] = json.loads(line)
            except json.JSONDecodeError:
                continue
            if on_metric is not None:
                on_metric(metric)
            else:
                print(metric, flush=True)
    except BaseException:
        proc.kill()
        _ = proc.wait()
        raise
    finally:
        stderr_thread.join()

    exit_code = proc.wait()
    return exit_code, "".join(stderr_lines)
