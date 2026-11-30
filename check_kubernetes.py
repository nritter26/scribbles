from app.kubernetes.client import get_core_api


def main():
    api = get_core_api()

    nodes = api.list_node()

    for node in nodes.items:
        name = node.metadata.name
        allocatable = node.status.allocatable or {}

        print(f"Node: {name}")
        print(f"  CPU: {allocatable.get('cpu')}")
        print(f"  Memory: {allocatable.get('memory')}")
        print(f"  GPUs: {allocatable.get('nvidia.com/gpu', '0')}")


if __name__ == "__main__":
    main()
