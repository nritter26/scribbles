# check_schemas.py (in the repo root)
from pydantic import ValidationError
from app.jobs.schemas import JobCreate

cases = [
    ("ok fake",   {"config": {"type": "fake", "steps": 5}}),
    ("ok mnist",  {"config": {"type": "mnist_mlp", "epochs": 3, "batch_size": 64}}),
    ("typo",      {"config": {"type": "fake", "stpes": 5}}),
    ("bad type",  {"config": {"type": "nope"}}),
    ("ok gpu", {"config": {"type": "gpu_demo","epochs": 3,"batch_size": 256, "steps_per_epoch": 100}}),
]

for name, payload in cases:
    try:
        JobCreate.model_validate(payload)
        print(f"{name}: accepted")
    except ValidationError as e:
        print(f"{name}: rejected -> {e.errors()[0]['msg']}")
