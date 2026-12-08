import numpy as np

from worker.trainers.mnist_mlp import MLP, train_mlp


def make_synthetic_dataset(samples_per_class=10):
    rng = np.random.default_rng(42)

    x = rng.normal(
        0,
        0.01,
        size=(samples_per_class * 10, 784),
    )
    y = np.repeat(np.arange(10), samples_per_class)

    for index, label in enumerate(y):
        x[index, label] = 1.0

    return x, y


def test_forward_returns_probability_distribution():
    model = MLP(input_size=784, hidden_size=32, output_size=10)
    x = np.random.default_rng(42).random((8, 784))

    hidden, probabilities = model.forward(x)

    assert hidden.shape == (8, 32)
    assert probabilities.shape == (8, 10)
    assert np.allclose(probabilities.sum(axis=1), 1.0)
    assert np.all(probabilities >= 0)


def test_predict_returns_class_labels():
    model = MLP(input_size=784, hidden_size=32, output_size=10)
    x = np.random.default_rng(42).random((8, 784))

    predictions = model.predict(x)

    assert predictions.shape == (8,)
    assert np.all((predictions >= 0) & (predictions < 10))


def test_training_reduces_loss():
    x, y = make_synthetic_dataset()

    history = train_mlp(
        x,
        y,
        epochs=15,
        batch_size=16,
        learning_rate=0.05,
        hidden_size=32,
        seed=42,
    )

    assert len(history) == 15
    assert history[-1]["loss"] < history[0]["loss"]
    assert 0 <= history[-1]["accuracy"] <= 1
