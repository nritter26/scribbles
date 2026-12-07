import logging, os, platform, socket, threading, time
import httpx
from worker.runner import run_job

API_URL = os.environ["API_URL"]
WORKER_ID = os.environ.get("WORKER_ID", socket.gethostname())
HEADERS = {"Authorization": f"Bearer {os.environ.get('WORKER_TOKEN', '')}"}
POLL_S, HEARTBEAT_S = 5, 15

log = logging.getLogger("worker")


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


def main():
    logging.basicConfig(level=logging.INFO)
    with httpx.Client(base_url=API_URL, headers=HEADERS, timeout=10) as c:
        c.post("/workers/register", json={
            "worker_id": WORKER_ID,
            "platform": platform.system().lower(),
            "architecture": platform.machine(),
            "runtime": "docker",
            "agent_version": "0.1",
            "capabilities": {"gpu": {"name": "GTX 1650 SUPER", "vram_mb": 4096}},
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
                code, err = run_job(job, on_metric=sink.add)
                for _ in range(3):  # final flush, a few tries
                    if not sink.buf:
                        break
                    sink.flush()
                if code == 0:
                    c.post(f"/workers/{WORKER_ID}/jobs/{job_id}/complete")
                else:
                    c.post(f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                           json={"error": err[-2000:]})
            except Exception as exc:
                log.exception("job %s crashed", job_id)
                c.post(f"/workers/{WORKER_ID}/jobs/{job_id}/fail",
                       json={"error": str(exc)})


if __name__ == "__main__":
    main()
