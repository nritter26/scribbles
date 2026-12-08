import numpy as np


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
    epochs: int = 5,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    hidden_size: int = 128,
    seed: int = 42,
) -> list[dict[str, float]]:
    """Train an MLP and return loss/accuracy metrics per epoch"""

    x_train = np.asarray(x_train, dtype=np.float64)
    y_train = np.asarray(y_train, dtype=np.int64)

    if x_train.ndim != 2 or x_train.shape[1] != 784:
        raise ValueError("x_train must have shape (samples, 784)")

    if y_train.ndim != 1 or len(y_train) != len(x_train):
        raise ValueError("y_train must contain one label per sample")

    if len(x_train) == 0:
        raise ValueError("training dataset cannot be empty")

    if np.any((y_train < 0) | (y_train >= 10)):
        raise ValueError("labels must be between 0 and 9")

    if epochs < 1 or batch_size < 1 or hidden_size < 1:
        raise ValueError("epochs, batch_size and hidden_size must be positive")

    if not 0 < learning_rate <= 1:
        raise ValueError("learning_rate must be between 0 and 1")

    model = MLP(hidden_size=hidden_size, seed=seed)
    rng = np.random.default_rng(seed)
    history = []

    for epoch in range(1, epochs + 1):
        indices = rng.permutation(len(x_train))
        shuffled_x = x_train[indices]
        shuffled_y = y_train[indices]

        for start in range(0, len(x_train), batch_size):
            end = start + batch_size
            model.train_batch(
                shuffled_x[start:end],
                shuffled_y[start:end],
                learning_rate,
            )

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

        history.append({
            "epoch": float(epoch),
            "loss": float(loss),
            "accuracy": float(accuracy),
        })

    return history
