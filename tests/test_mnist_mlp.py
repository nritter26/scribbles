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


def test_training_returns_test_metrics():
    x_train, y_train = make_synthetic_dataset()

    history = train_mlp(
        x_train=x_train,
        y_train=y_train,
        x_test=x_train,
        y_test=y_train,
        epochs=2,
        batch_size=16,
        learning_rate=0.05,
        hidden_size=32,
        seed=42,
    )

    assert len(history) == 2

    for metrics in history:
        assert "loss_test" in metrics
        assert "accuracy_test" in metrics

        assert np.isfinite(metrics["loss_test"])
        assert np.isfinite(metrics["accuracy_test"])

        assert 0.0 <= metrics["accuracy_test"] <= 1.0


def test_training_exports_model_artifact(tmp_path):
    x, y = make_synthetic_dataset()
    artifact_path = tmp_path / "mnist-model.npz"

    history = train_mlp(
        x_train=x,
        y_train=y,
        epochs=2,
        batch_size=16,
        hidden_size=32,
        seed=42,
        artifact_path=artifact_path,
    )

    assert len(history) == 2
    assert artifact_path.exists()

    with np.load(artifact_path) as model:
        assert model["w1"].shape == (784, 32)
        assert model["b1"].shape == (1, 32)
        assert model["w2"].shape == (32, 10)
        assert model["b2"].shape == (1, 10)
        assert model["input_size"] == 784
        assert model["hidden_size"] == 32
        assert model["output_size"] == 10
