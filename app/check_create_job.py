from app.kubernetes.jobs import create_gpu_job


def main():
    job = create_gpu_job(
        job_id=990001,
        config={
            "type": "gpu_demo",
            "epochs": 2,
            "batch_size": 128,
            "steps_per_epoch": 50,
        },
    )

    print(f"Created Kubernetes Job: {job.metadata.name}")


if __name__ == "__main__":
    main()
