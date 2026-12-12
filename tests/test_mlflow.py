from app.integrations.mlflow import MLflowClient


def test_log_inputs_builds_correct_request(monkeypatch):
    client = MLflowClient(base_url="http://localhost:5000")

    calls = []

    def mock_request(method, endpoint, **kwargs):
        calls.append({
            "method": method,
            "endpoint": endpoint,
            **kwargs,
        })
        return {}

    monkeypatch.setattr(client, "_request", mock_request)

    datasets = [
        {
            "name": "mnist",
            "digest": "a" * 64,
            "source_type": "http",
            "source": '["https://example.com/train-images.gz"]',
            "dataset_schema": '{"features": [784]}',
            "dataset_profile": '{"num_examples": 60000}',
            "context": "training",
        },
        {
            "name": "mnist",
            "digest": "b" * 64,
            "source_type": "http",
            "source": '["https://example.com/test-images.gz"]',
            "dataset_schema": '{"features": [784]}',
            "dataset_profile": '{"num_examples": 10000}',
            "context": "evaluation",
        },
    ]

    client.log_inputs("test-run-id", datasets)

    assert len(calls) == 1

    request = calls[0]

    assert request["method"] == "POST"
    assert request["endpoint"] == "runs/log-inputs"

    body = request["json"]

    assert body["run_id"] == "test-run-id"
    assert len(body["datasets"]) == 2

    training = body["datasets"][0]
    evaluation = body["datasets"][1]

    # Training dataset
    assert training["dataset"]["name"] == "mnist"
    assert training["dataset"]["digest"] == "a" * 36
    assert len(training["dataset"]["digest"]) == 36
    assert training["dataset"]["source_type"] == "http"
    assert training["dataset"]["schema"] == '{"features": [784]}'
    assert training["dataset"]["profile"] == '{"num_examples": 60000}'

    training_tags = {
        tag["key"]: tag["value"]
        for tag in training["tags"]
    }

    assert training_tags["mlflow.data.context"] == "training"
    assert training_tags["scribbles.dataset.sha256"] == "a" * 64

    # Evaluation dataset
    assert evaluation["dataset"]["name"] == "mnist"
    assert evaluation["dataset"]["digest"] == "b" * 36
    assert len(evaluation["dataset"]["digest"]) == 36
    assert evaluation["dataset"]["source_type"] == "http"
    assert evaluation["dataset"]["schema"] == '{"features": [784]}'
    assert evaluation["dataset"]["profile"] == '{"num_examples": 10000}'

    evaluation_tags = {
        tag["key"]: tag["value"]
        for tag in evaluation["tags"]
    }

    assert evaluation_tags["mlflow.data.context"] == "evaluation"
    assert evaluation_tags["scribbles.dataset.sha256"] == "b" * 64


def test_log_inputs_skips_empty_datasets(monkeypatch):
    client = MLflowClient(base_url="http://localhost:5000")

    calls = []

    monkeypatch.setattr(
        client,
        "_request",
        lambda *args, **kwargs: calls.append(args),
    )

    client.log_inputs("test-run-id", [])

    assert calls == []
