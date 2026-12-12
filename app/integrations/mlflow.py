import math
import os
import time
from collections.abc import Iterable, Mapping
from typing import Any

import httpx


class MLflowError(RuntimeError):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_code: str | None = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


class MLflowClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 5.0,
    ):
        self.base_url = (
            base_url
            or os.environ.get("MLFLOW_URL")
            or os.environ.get("MLFLOW_TRACKING_URI")
            or ""
        ).rstrip("/")

        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
    ) -> dict[str, Any]:

        if not self.base_url:
            raise MLflowError("MLFLOW_URL is not configured")

        url = f"{self.base_url}/api/2.0/mlflow/{endpoint.lstrip('/')}"

        try:
            response = httpx.request(
                method,
                url,
                params=params,
                json=json,
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise MLflowError(
                f"MLflow request failed: {exc}"
            ) from exc

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        if not isinstance(payload, dict):
            payload = {}

        if not response.is_success:
            raise MLflowError(
                payload.get("message")
                or response.text
                or f"MLflow returned HTTP {response.status_code}",
                status_code=response.status_code,
                error_code=payload.get("error_code"),
            )

        if payload.get("error_code"):
            raise MLflowError(
                payload.get("message", "MLflow API error"),
                status_code=response.status_code,
                error_code=payload["error_code"],
            )

        return payload

    def get_or_create_experiment(
        self,
        name: str = "Scribbles",
    ) -> str:

        try:
            result = self._request(
                "GET",
                "experiments/get-by-name",
                params={"experiment_name": name},
            )
            return str(result["experiment"]["experiment_id"])

        except MLflowError as exc:
            if (
                exc.status_code != 404
                and exc.error_code != "RESOURCE_DOES_NOT_EXIST"
            ):
                raise

        try:
            result = self._request(
                "POST",
                "experiments/create",
                json={"name": name},
            )
            return str(result["experiment_id"])

        except MLflowError as exc:
            # Another API instance may have created it concurrently.
            if (
                exc.status_code != 409
                and exc.error_code != "RESOURCE_ALREADY_EXISTS"
            ):
                raise

            result = self._request(
                "GET",
                "experiments/get-by-name",
                params={"experiment_name": name},
            )
            return str(result["experiment"]["experiment_id"])

    def create_run(
        self,
        experiment_id: str,
        run_name: str,
        tags: Mapping[str, Any] | None = None,
    ) -> str:

        run_tags = {
            "mlflow.runName": run_name,
            **{
                str(key): str(value)
                for key, value in (tags or {}).items()
            },
        }

        result = self._request(
            "POST",
            "runs/create",
            json={
                "experiment_id": str(experiment_id),
                "start_time": self._now_ms(),
                "tags": [
                    {"key": key, "value": value}
                    for key, value in run_tags.items()
                ],
            },
        )

        return result["run"]["info"]["run_id"]

    def log_batch(
        self,
        run_id: str,
        metrics: Iterable[Mapping[str, Any]] | None = None,
        params: Mapping[str, Any] | None = None,
        tags: Mapping[str, Any] | None = None,
    ) -> None:

        timestamp = self._now_ms()
        metric_items = []

        for metric in metrics or []:
            value = float(metric["value"])

            if not math.isfinite(value):
                raise ValueError(
                    f"Metric {metric['key']} has a non-finite value"
                )

            metric_items.append({
                "key": str(metric["key"]),
                "value": value,
                "timestamp": int(metric.get("timestamp", timestamp)),
                "step": int(metric["step"]),
            })

        body: dict[str, Any] = {"run_id": run_id}

        if metric_items:
            body["metrics"] = metric_items

        if params:
            body["params"] = [
                {"key": str(key), "value": str(value)}
                for key, value in params.items()
            ]

        if tags:
            body["tags"] = [
                {"key": str(key), "value": str(value)}
                for key, value in tags.items()
            ]

        if len(body) == 1:
            return

        self._request(
            "POST",
            "runs/log-batch",
            json=body,
        )

    def log_inputs(
        self,
        run_id: str,
        datasets: Iterable[Mapping[str, Any]],
    ) -> None:
        dataset_inputs = []

        for item in datasets:
            full_digest = str(item["digest"])

            dataset = {
                "name": str(item["name"]),
                "digest": full_digest[:36],
                "source_type": str(item["source_type"]),
                "source": str(item["source"]),
            }

            if item.get("dataset_schema") is not None:
                dataset["schema"] = item["dataset_schema"]

            if item.get("dataset_profile") is not None:
                dataset["profile"] = item["dataset_profile"]

            dataset_inputs.append({
                "dataset": dataset,
                "tags": [
                    {
                        "key": "mlflow.data.context",
                        "value": str(item["context"]),
                    },
                    {
                        "key": "scribbles.dataset.sha256",
                        "value": full_digest,
                    },
                ],
            })

        if not dataset_inputs:
            return

        self._request(
            "POST",
            "runs/log-inputs",
            json={
                "run_id": run_id,
                "datasets": dataset_inputs,
            },
        )

    def set_tags(
        self,
        run_id: str,
        tags: Mapping[str, Any],
    ) -> None:

        if not tags:
            return

        body = {
            "run_id": run_id,
            "tags": [
                {"key": str(key), "value": str(value)}
                for key, value in tags.items()
            ],
        }

        self._request(
            "POST",
            "runs/log-batch",
            json=body,
        )

    def update_run(
        self,
        run_id: str,
        status: str,
    ) -> None:

        status = status.upper()

        allowed = {"FINISHED", "FAILED", "KILLED"}

        if status not in allowed:
            raise ValueError(
                f"Invalid MLflow terminal status: {status}"
            )

        self._request(
            "POST",
            "runs/update",
            json={
                "run_id": run_id,
                "status": status,
                "end_time": self._now_ms(),
            },
        )
