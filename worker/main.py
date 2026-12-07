import logging, os, platform, socket, threading, time
import httpx
from worker.runner import run_job, JobCancelled, JobOwnershipLost

API_URL = os.environ["API_URL"]
WORKER_ID = os.environ.get("WORKER_ID", socket.gethostname())
HEADERS = {"Authorization": f"Bearer {os.environ.get('WORKER_TOKEN', '')}"}
POLL_S, HEARTBEAT_S = 5, 15

log = logging.getLogger("worker")


def get_memory_mb() -> int:
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        total_pages = os.sysconf("SC_PHYS_PAGES")
        return (page_size * total_pages) // (1024 * 1024)
    except (ValueError, OSError, AttributeError):
        return 0


def heartbeat_loop():
    with httpx.Client(base_url=API_URL, headers=HEADERS, timeout=10) as c:
        while True:
            try:
                c.post(f"/workers/{WORKER_ID}/heartbeat")
            except httpx.HTTPError:
                log.warning("heartbeat failed")
            time.sleep(HEARTBEAT_S)


class MetricSink:
    def __init__(self, client: httpx.Client, job_id: int,
                 max_batch: int = 50, flush_every: float = 1.0):
        self.client, self.job_id = client, job_id
        self.max_batch, self.flush_every = max_batch, flush_every
        self.buf: list[dict] = []
        self.last = time.monotonic()

    def add(self, m: dict) -> None:
        self.buf.append({"key": m["key"], "step": m["step"], "value": m["value"]})
        if (len(self.buf) >= self.max_batch
                or time.monotonic() - self.last >= self.flush_every):
            self.flush()

    def flush(self) -> None:
        self.last = time.monotonic()
        if not self.buf:
            return
        batch = self.buf[:500]
        try:
            r = self.client.post(
                f"/workers/{WORKER_ID}/jobs/{self.job_id}/metrics",
                json={"metrics": batch},
            )
            if r.status_code in (409, 422):
                log.warning("metrics rejected (%s), dropping %d points",
                            r.status_code, len(batch))
                del self.buf[:len(batch)]
                return
            r.raise_for_status()
            del self.buf[:len(batch)]
        except httpx.HTTPError:
            log.warning("metric flush failed, %d buffered", len(self.buf))
            if len(self.buf) > 5000:  # API down for a long time: drop oldest
                del self.buf[: len(self.buf) - 5000]


def check_job_status(client: httpx.Client, job_id: int) -> str:
    """Return RUNNING, CANCELLED, or LOST"""

    try:
        response = client.get(
            f"/workers/{WORKER_ID}/jobs/{job_id}/status"
        )

        if response.status_code in (404, 409):
            return "LOST"

        response.raise_for_status()

        status = response.json()["job_status"]

        if status == "CANCELLED":
            return "CANCELLED"

        if status != "RUNNING":
            return "LOST"

        return "RUNNING"

    except httpx.HTTPError:
        log.warning(
            "job %s status check failed; retrying",
            job_id,
        )
        return "RUNNING"


def main():
    logging.basicConfig(level=logging.INFO)
    with httpx.Client(base_url=API_URL, headers=HEADERS, timeout=10) as c:
        c.post("/workers/register", json={
            "worker_id": WORKER_ID,
            "platform": platform.system().lower(),
            "architecture": platform.machine().lower(),
            "runtime": "python-subprocess",
            "agent_version": "0.1",
            "capabilities": {
                "job_types": ["fake"],
                "accelerators": ["cpu"],
                "memory_mb": get_memory_mb(),
                "gpu": {
                    "name": "GTX 1650 SUPER",
                    "vram_mb": 4096,
                },
            },
            "metadata": {},
}).raise_for_status()

        threading.Thread(target=heartbeat_loop, daemon=True).start()

        while True:
            try:
                r = c.post(f"/workers/{WORKER_ID}/claim")
                if r.status_code == 204:
                    time.sleep(POLL_S)
                    continue
                r.raise_for_status()
                job = r.json()
            except httpx.HTTPError:
                log.exception("claim failed")
                time.sleep(POLL_S)
                continue

            job_id = job["job_id"]
            sink = MetricSink(c, job_id)

            try:
                code, err = run_job(
                    job,
                    on_metric=sink.add,
                    check_status=lambda: check_job_status(c, job_id),
                )

                for _ in range(3):
                    if not sink.buf:
                        break
                    sink.flush()

                if code == 0:
                    response = c.post(
                        f"/workers/{WORKER_ID}/jobs/{job_id}/complete"
                    )
                else:
                    response = c.post(
                        f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                        json={"error": err[-2000:]},
                    )

                if response.status_code == 409:
                    log.warning(
                        "job %s completion rejected; ownership or state changed",
                        job_id,
                    )
                else:
                    response.raise_for_status()

            except JobCancelled:
                log.info("job %s cancelled; trainer terminated", job_id)

            except JobOwnershipLost:
                log.warning(
                    "job %s ownership lost; trainer terminated",
                    job_id,
                )

            except Exception as exc:
                log.exception("job %s crashed", job_id)

                try:
                    response = c.post(
                        f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                        json={"error": str(exc)},
                    )
                    if response.status_code != 409:
                        response.raise_for_status()
                except httpx.HTTPError:
                    log.exception(
                        "could not report failure for job %s",
                        job_id,
                    )


if __name__ == "__main__":
    main()
