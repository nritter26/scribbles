import os
from typing import Literal

from kubernetes import client
from kubernetes.client.rest import ApiException
from pydantic import BaseModel, Field

from app.kubernetes.client import get_batch_api


TRAINER_IMAGE = os.getenv(
    "TRAINER_IMAGE",
    "192.168.1.121:5055/trainer:0.1",
)

NAMESPACE = os.getenv("K8S_NAMESPACE", "default")

# Keep finished Jobs long enough for the reconciler to record the outcome
FINISHED_TTL_S = int(os.getenv("JOB_FINISHED_TTL_S", str(24 * 3600)))

class KubernetesSubmissionUnknown(RuntimeError):
    """Kubernetes may have created the Job, but its outcome is unconfirmed."""

class GpuDemoConfig(BaseModel):
    """Validated trainer config. pydantic's ValidationError is a ValueError,
    so malformed configs are treated as permanent failures by the dispatcher."""

    type: Literal["gpu_demo"]
    epochs: int = Field(gt=0)
    batch_size: int = Field(gt=0)
    steps_per_epoch: int = Field(gt=0)


def k8s_job_name(job_id: int, attempt: int) -> str:
    return f"mallard-job-{job_id}-a{attempt}"


def build_gpu_job(job_id: int, config: dict, attempt: int = 1) -> client.V1Job:
    cfg = GpuDemoConfig.model_validate(config)  # raises ValueError if invalid

    job_name = k8s_job_name(job_id, attempt)
    run_name = f"mallard-job-{job_id}"  # stable across attempts (checkpoint key)

    labels = {
        "app": "mallard-trainer",
        "mallard.io/job-id": str(job_id),
    }

    container = client.V1Container(
        name="trainer",
        image=TRAINER_IMAGE,
        image_pull_policy="IfNotPresent",
        env=[
            client.V1EnvVar(name="JOB_NAME", value=run_name),
            client.V1EnvVar(name="EPOCHS", value=str(cfg.epochs)),
            client.V1EnvVar(name="BATCH_SIZE", value=str(cfg.batch_size)),
            client.V1EnvVar(name="STEPS_PER_EPOCH", value=str(cfg.steps_per_epoch)),
        ],
        resources=client.V1ResourceRequirements(
            limits={
                "nvidia.com/gpu": "1",
                "memory": "3Gi",
            },
        ),
        volume_mounts=[
            client.V1VolumeMount(name="checkpoints", mount_path="/ckpt")
        ],
    )

    pod = client.V1PodSpec(
        restart_policy="Never",
        runtime_class_name="nvidia",
        # keep checkpoint storage on the same node for now
        node_selector={"kubernetes.io/hostname": "mallard-server2"},
        containers=[container],
        volumes=[
            client.V1Volume(
                name="checkpoints",
                host_path=client.V1HostPathVolumeSource(
                    path="/srv/trainer-ckpt",
                    type="DirectoryOrCreate",
                ),
            )
        ],
    )

    return client.V1Job(
        api_version="batch/v1",
        kind="Job",
        metadata=client.V1ObjectMeta(name=job_name, labels=labels),
        spec=client.V1JobSpec(
            # Retries are owned by the DB attempt counter, not Kubernetes
            backoff_limit=0,
            ttl_seconds_after_finished=FINISHED_TTL_S,
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels=labels),
                spec=pod,
            ),
        ),
    )


def create_gpu_job(job_id: int, config: dict, attempt: int = 1) -> client.V1Job:
    job = build_gpu_job(job_id, config, attempt)
    api = get_batch_api()

    try:
        return api.create_namespaced_job(
            namespace=NAMESPACE,
            body=job,
        )

    except ApiException as exc:
        if exc.status == 409:
            # The same attempt was already submitted
            # Reuse the existing Kubernetes Job
            try:
                return api.read_namespaced_job(
                    name=job.metadata.name,
                    namespace=NAMESPACE,
                )
            except Exception as read_exc:
                raise KubernetesSubmissionUnknown(
                    f"Could not confirm existing Job {job.metadata.name}"
                ) from read_exc

        # These responses may leave the create outcome ambiguous
        # A server error or request timeout does not prove that
        # Kubernetes failed to persist the Job
        if (
            exc.status is not None
            and exc.status != 408
            and not 500 <= exc.status < 600
        ):
            raise

        create_error = exc

    except Exception as exc:
        # Connection errors and timeouts can happen after Kubernetes
        # has already accepted the request
        create_error = exc

    # Check whether Kubernetes accepted the original request
    try:
        existing = api.read_namespaced_job(
            name=job.metadata.name,
            namespace=NAMESPACE,
        )

    except ApiException as read_exc:
        if read_exc.status == 404:
            existing = None
        else:
            raise KubernetesSubmissionUnknown(
                f"Could not determine whether Job {job.metadata.name} exists"
            ) from read_exc

    except Exception as read_exc:
        raise KubernetesSubmissionUnknown(
            f"Could not determine whether Job {job.metadata.name} exists"
        ) from read_exc

    if existing is not None:
        return existing

    # Even a 404 immediately after a timeout is not enough to prove
    # the original create request cannot still complete
    raise KubernetesSubmissionUnknown(
        f"Submission outcome for Job {job.metadata.name} is unknown: "
        f"{create_error}"
    ) from create_error


def delete_gpu_job(job_id: int, attempt: int) -> None:
    """Delete a Job and its pods. Missing Job is fine"""
    try:
        get_batch_api().delete_namespaced_job(
            name=k8s_job_name(job_id, attempt),
            namespace=NAMESPACE,
            propagation_policy="Background",
        )
    except ApiException as exc:
        if exc.status != 404:
            raise
