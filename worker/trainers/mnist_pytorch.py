import json
import sys

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset

try:
    from .mnist_data import (
        load_mnist,
        get_data_dir,
        build_mnist_dataset_inputs,
    )
except ImportError:
    from mnist_data import (
        load_mnist,
        get_data_dir,
        build_mnist_dataset_inputs,
    )


x_train, y_train, x_test, y_test = load_mnist()


def select_device(requested: str = "auto") -> torch.device:
    """Select a device, failing if CUDA was explicitly requested but unavailable"""
    if requested not in {"auto", "cpu", "cuda"}:
        raise ValueError("device must be one of: auto, cpu, cuda")

    if requested == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable to PyTorch")
        return torch.device("cuda")

    if requested == "auto" and torch.cuda.is_available():
        return torch.device("cuda")

    return torch.device("cpu")


class MNISTMLP(nn.Module):
    def __init__(self, hidden_size: int = 128):
        super().__init__()
        self.network = nn.Sequential(
            nn.Linear(784, hidden_size),
            nn.ReLU(),
            nn.Linear(hidden_size, 10),
        )

    def forward(self, inputs: torch.Tensor) -> torch.Tensor:
        return self.network(inputs)


def make_loader(images, labels, batch_size: int, shuffle: bool):
    if images.ndim != 2 or images.shape[1] != 784:
        raise ValueError("images must have shape (N, 784)")
    if labels.ndim != 1 or len(images) != len(labels):
        raise ValueError("images and labels must have matching lengths")
    if len(images) == 0:
        raise ValueError("dataset cannot be empty")
    if np.any(labels < 0) or np.any(labels >= 10):
        raise ValueError("labels must be between 0 and 9")

    dataset = TensorDataset(
        torch.from_numpy(np.asarray(images, dtype=np.float32)),
        torch.from_numpy(np.asarray(labels, dtype=np.int64)),
    )
    return DataLoader(dataset, batch_size=batch_size, shuffle=shuffle)


def train_mlp(
    x_train,
    y_train,
    x_test,
    y_test,
    *,
    epochs: int = 5,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    hidden_size: int = 128,
    seed: int = 42,
    device: str = "auto",
):
    if epochs <= 0:
        raise ValueError("epochs must be greater than 0")
    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")
    if learning_rate <= 0:
        raise ValueError("learning_rate must be greater than 0")
    if hidden_size <= 0:
        raise ValueError("hidden_size must be greater than 0")

    selected_device = select_device(device)

    torch.manual_seed(seed)
    if selected_device.type == "cuda":
        torch.cuda.manual_seed_all(seed)

    train_loader = make_loader(x_train, y_train, batch_size, shuffle=True)
    test_loader = make_loader(x_test, y_test, batch_size, shuffle=False)

    model = MNISTMLP(hidden_size).to(selected_device)
    optimizer = torch.optim.Adam(model.parameters(), lr=learning_rate)
    criterion = nn.CrossEntropyLoss()

    history = []

    def evaluate(loader):
        model.eval()
        total_loss = 0.0
        total_correct = 0
        total_samples = 0

        with torch.no_grad():
            for inputs, labels in loader:
                inputs = inputs.to(selected_device)
                labels = labels.to(selected_device)

                logits = model(inputs)
                loss = criterion(logits, labels)

                count = labels.size(0)
                total_loss += loss.item() * count
                total_correct += (logits.argmax(dim=1) == labels).sum().item()
                total_samples += count

        return total_loss / total_samples, total_correct / total_samples

    for epoch in range(1, epochs + 1):
        model.train()

        for inputs, labels in train_loader:
            inputs = inputs.to(selected_device)
            labels = labels.to(selected_device)

            optimizer.zero_grad(set_to_none=True)
            loss = criterion(model(inputs), labels)
            loss.backward()
            optimizer.step()

        train_loss, train_accuracy = evaluate(train_loader)
        test_loss, test_accuracy = evaluate(test_loader)

        history.append({
            "epoch": epoch,
            "loss": float(train_loss),
            "accuracy": float(train_accuracy),
            "loss_test": float(test_loss),
            "accuracy_test": float(test_accuracy),
        })

    return history


def trainer():
    config = json.load(sys.stdin)

    print("Loading MNIST dataset...", file=sys.stderr, flush=True)
    x_train, y_train, x_test, y_test = load_mnist()

    requested_device = config.get("device", "auto")
    selected_device = select_device(requested_device)

    if selected_device.type == "cuda":
        print(
            f"Training on {torch.cuda.get_device_name(selected_device)}",
            file=sys.stderr,
            flush=True,
        )
    else:
        print("Training on CPU", file=sys.stderr, flush=True)

    history = train_mlp(
        x_train,
        y_train,
        x_test,
        y_test,
        epochs=config.get("epochs", 5),
        batch_size=config.get("batch_size", 64),
        learning_rate=config.get("learning_rate", 1e-3),
        hidden_size=config.get("hidden_size", 128),
        seed=config.get("seed", 42),
        device=requested_device,
    )

    for metrics in history:
        for key in ("loss", "accuracy", "loss_test", "accuracy_test"):
            print(
                json.dumps({
                    "key": key,
                    "step": metrics["epoch"],
                    "value": metrics[key],
                }),
                flush=True,
            )


if __name__ == "__main__":
    trainer()
