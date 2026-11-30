import os

from kubernetes import client

from app.kubernetes.client import get_batch_api


TRAINER_IMAGE = os.getenv(
    "TRAINER_IMAGE",
    "192.168.1.121:5055/trainer:0.1",
)

NAMESPACE = os.getenv("K8S_NAMESPACE", "default")


def build_gpu_job(job_id: int, config: dict) -> client.V1Job:
    if config.get("type") != "gpu_demo":
        raise ValueError(f"Unsupported GPU trainer: {config.get('type')}")

    job_name = f"mallard-job-{job_id}"

    container = client.V1Container(
        name="trainer",
        image=TRAINER_IMAGE,
        image_pull_policy="IfNotPresent",
        env=[
            client.V1EnvVar(name="JOB_NAME", value=job_name),
            client.V1EnvVar(name="EPOCHS", value=str(config["epochs"])),
            client.V1EnvVar(name="BATCH_SIZE", value=str(config["batch_size"])),
            client.V1EnvVar(
                name="STEPS_PER_EPOCH",
                value=str(config["steps_per_epoch"]),
            ),
        ],
        resources=client.V1ResourceRequirements(
            limits={
                "nvidia.com/gpu": "1",
                "memory": "3Gi",
            },
        ),
        volume_mounts=[
            client.V1VolumeMount(
                name="checkpoints",
                mount_path="/ckpt",
            )
        ],
    )

    pod = client.V1PodSpec(
        restart_policy="Never",
        runtime_class_name="nvidia",

        # Keep checkpoint storage on the same node for now.
        node_selector={
            "kubernetes.io/hostname": "mallard-server2",
        },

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
        metadata=client.V1ObjectMeta(
            name=job_name,
            labels={
                "app": "mallard-trainer",
                "mallard.io/job-id": str(job_id),
            },
        ),
        spec=client.V1JobSpec(
            backoff_limit=1,
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(
                    labels={
                        "app": "mallard-trainer",
                        "mallard.io/job-id": str(job_id),
                    }
                ),
                spec=pod,
            ),
        ),
    )


def create_gpu_job(job_id: int, config: dict) -> client.V1Job:
    job = build_gpu_job(job_id, config)

    return get_batch_api().create_namespaced_job(
        namespace=NAMESPACE,
        body=job,
    )
