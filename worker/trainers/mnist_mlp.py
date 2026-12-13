import tempfile
from pathlib import Path

import numpy as np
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

class MLP:
    """A small NumPy-only multilayer perceptron"""

    def __init__(
        self,
        input_size: int = 784,
        hidden_size: int = 128,
        output_size: int = 10,
        seed: int = 42,
    ):
        rng = np.random.default_rng(seed)

        # He initialization for ReLU
        self.w1 = (
            rng.standard_normal((input_size, hidden_size))
            * np.sqrt(2.0 / input_size)
        )
        self.b1 = np.zeros((1, hidden_size))

        self.w2 = (
            rng.standard_normal((hidden_size, output_size))
            * np.sqrt(2.0 / hidden_size)
        )
        self.b2 = np.zeros((1, output_size))

    def forward(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        z1 = x @ self.w1 + self.b1
        a1 = np.maximum(0, z1)

        z2 = a1 @ self.w2 + self.b2

        # Numerically stable softmax
        z2 -= np.max(z2, axis=1, keepdims=True)
        exp = np.exp(z2)
        probabilities = exp / np.sum(exp, axis=1, keepdims=True)

        return a1, probabilities

    def train_batch(
        self,
        x: np.ndarray,
        y: np.ndarray,
        learning_rate: float,
    ) -> None:
        a1, probabilities = self.forward(x)
        batch_size = x.shape[0]

        # Softmax + cross-entropy gradient
        dz2 = probabilities.copy()
        dz2[np.arange(batch_size), y] -= 1
        dz2 /= batch_size

        dw2 = a1.T @ dz2
        db2 = np.sum(dz2, axis=0, keepdims=True)

        da1 = dz2 @ self.w2.T
        dz1 = da1 * (a1 > 0)

        dw1 = x.T @ dz1
        db1 = np.sum(dz1, axis=0, keepdims=True)

        self.w2 -= learning_rate * dw2
        self.b2 -= learning_rate * db2
        self.w1 -= learning_rate * dw1
        self.b1 -= learning_rate * db1

    def predict(self, x: np.ndarray) -> np.ndarray:
        _, probabilities = self.forward(x)
        return np.argmax(probabilities, axis=1)


def train_mlp(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_test: np.ndarray | None = None,
    y_test: np.ndarray | None = None,
    epochs: int = 5,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    hidden_size: int = 128,
    seed: int = 42,
    artifact_path: str | Path | None = None,
) -> list[dict[str, float]]:
    if x_train.ndim != 2 or x_train.shape[1] != 784:
        raise ValueError("x_train must have shape (N, 784)")

    if y_train.ndim != 1 or len(x_train) != len(y_train):
        raise ValueError("x_train and y_train must have matching lengths")

    if len(x_train) == 0:
        raise ValueError("Training dataset cannot be empty")

    if np.any(y_train < 0) or np.any(y_train >= 10):
        raise ValueError("Training labels must be between 0 and 9")

    if (x_test is None) != (y_test is None):
        raise ValueError("x_test and y_test must either both be provided or both be None")

    if x_test is not None and y_test is not None:
        if x_test.ndim != 2 or x_test.shape[1] != 784:
            raise ValueError("x_test must have shape (N, 784)")

        if y_test.ndim != 1 or len(x_test) != len(y_test):
            raise ValueError("x_test and y_test must have matching lengths")

        if len(x_test) == 0:
            raise ValueError("Test dataset cannot be empty")

        if np.any(y_test < 0) or np.any(y_test >= 10):
            raise ValueError("Test labels must be between 0 and 9")

    if epochs <= 0:
        raise ValueError("epochs must be greater than 0")

    if batch_size <= 0:
        raise ValueError("batch_size must be greater than 0")

    if learning_rate <= 0:
        raise ValueError("learning_rate must be greater than 0")

    if hidden_size <= 0:
        raise ValueError("hidden_size must be greater than 0")

    rng = np.random.default_rng(seed)

    model = MLP(
        input_size=784,
        hidden_size=hidden_size,
        output_size=10,
        seed=seed,
    )

    history: list[dict[str, float]] = []

    for epoch in range(1, epochs + 1):
        # Shuffle training samples.
        indices = rng.permutation(len(x_train))
        shuffled_x = x_train[indices]
        shuffled_y = y_train[indices]

        # Train using mini-batches.
        for start in range(0, len(x_train), batch_size):
            end = start + batch_size

            model.train_batch(
                shuffled_x[start:end],
                shuffled_y[start:end],
                learning_rate,
            )

        # Evaluate training dataset.
        _, probabilities = model.forward(x_train)
        predictions = np.argmax(probabilities, axis=1)

        loss = -np.mean(
            np.log(
                np.clip(
                    probabilities[np.arange(len(y_train)), y_train],
                    1e-12,
                    1.0,
                )
            )
        )

        accuracy = np.mean(predictions == y_train)

        metrics = {
            "epoch": float(epoch),
            "loss": float(loss),
            "accuracy": float(accuracy),
        }

        # Evaluate test dataset when provided.
        if x_test is not None and y_test is not None:
            _, test_probabilities = model.forward(x_test)
            test_predictions = np.argmax(test_probabilities, axis=1)

            test_loss = -np.mean(
                np.log(
                    np.clip(
                        test_probabilities[np.arange(len(y_test)), y_test],
                        1e-12,
                        1.0,
                    )
                )
            )

            test_accuracy = np.mean(test_predictions == y_test)

            metrics.update({
                "loss_test": float(test_loss),
                "accuracy_test": float(test_accuracy),
            })

        history.append(metrics)

        if artifact_path is not None:
            np.savez_compressed(
                artifact_path,
                w1=model.w1,
                b1=model.b1,
                w2=model.w2,
                b2=model.b2,
                input_size=np.array(784),
                hidden_size=np.array(hidden_size),
                output_size=np.array(10),
                seed=np.array(seed),
            )

    return history


def trainer() -> None:
    import json
    import sys

    config = json.load(sys.stdin)

    print(
        "Loading MNIST dataset...",
        file=sys.stderr,
        flush=True,
    )

    x_train, y_train, x_test, y_test = load_mnist()

    datasets = build_mnist_dataset_inputs(
        get_data_dir(),
        x_train,
        y_train,
        x_test,
        y_test,
    )

    for dataset in datasets:
        print(
            json.dumps({
                "event": "dataset",
                "dataset": dataset,
            }),
            flush=True,
        )

    # Create a temporary model artifact.
    # ArtifactSink removes it after a successful upload.
    with tempfile.NamedTemporaryFile(
        prefix="scribbles-mnist-",
        suffix=".npz",
        delete=False,
    ) as temp_file:
        artifact_path = Path(temp_file.name)

    history = train_mlp(
        x_train=x_train,
        y_train=y_train,
        x_test=x_test,
        y_test=y_test,
        epochs=config.get("epochs", 5),
        batch_size=config.get("batch_size", 64),
        learning_rate=config.get("learning_rate", 1e-3),
        hidden_size=config.get("hidden_size", 128),
        seed=config.get("seed", 42),
        artifact_path=artifact_path,
    )

    for metrics in history:
        epoch = int(metrics["epoch"])

        for key in (
            "loss",
            "accuracy",
            "loss_test",
            "accuracy_test",
        ):
            if key not in metrics:
                continue

            print(
                json.dumps({
                    "key": key,
                    "step": epoch,
                    "value": metrics[key],
                }),
                flush=True,
            )

    # Tell the worker to upload the model.
    print(
        json.dumps({
            "event": "artifact",
            "artifact": {
                "path": str(artifact_path),
                "name": "mnist-mlp.npz",
                "artifact_type": "model",
                "content_type": "application/octet-stream",
                "remove_after_upload": True,
            },
        }),
        flush=True,
    )


if __name__ == "__main__":
    trainer()
