import os

from kubernetes import client, config

_config_loaded = False


def load_kubernetes_config() -> None:
    global _config_loaded

    if _config_loaded:
        return

    if os.getenv("KUBERNETES_SERVICE_HOST"):
        # Running inside Kubernetes
        config.load_incluster_config()
    else:
        # Running locally on mallardhub
        kubeconfig = os.getenv(
            "KUBECONFIG",
            "/etc/rancher/k3s/k3s.yaml",
        )
        config.load_kube_config(config_file=kubeconfig)

    _config_loaded = True


def get_core_api() -> client.CoreV1Api:
    load_kubernetes_config()
    return client.CoreV1Api()


def get_batch_api() -> client.BatchV1Api:
    load_kubernetes_config()
    return client.BatchV1Api()
