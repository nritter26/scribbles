import gzip
import sys
import os
import struct
import urllib.request
from pathlib import Path

import numpy as np
import hashlib
import json


BASE_URL = "https://storage.googleapis.com/cvdf-datasets/mnist/"

FILES = (
    "train-images-idx3-ubyte.gz",
    "train-labels-idx1-ubyte.gz",
    "t10k-images-idx3-ubyte.gz",
    "t10k-labels-idx1-ubyte.gz",
)


def get_data_dir() -> Path:
    configured = os.getenv("MNIST_DATA_DIR")

    if configured:
        return Path(configured).expanduser()

    return Path.home() / ".cache" / "mallard-cloud" / "mnist"


def download_file(filename: str, data_dir: Path) -> Path:
    destination = data_dir / filename

    if destination.exists():
        return destination

    data_dir.mkdir(parents=True, exist_ok=True)

    temporary = destination.with_suffix(destination.suffix + ".tmp")

    print(f"Downloading {filename}...", file=sys.stderr, flush=True)

    try:
        urllib.request.urlretrieve(BASE_URL + filename, temporary)
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise

    return destination


def read_images(path: Path) -> np.ndarray:
    with gzip.open(path, "rb") as file:
        magic, count, rows, columns = struct.unpack(">IIII", file.read(16))
        data = file.read()

    if magic != 2051:
        raise ValueError(f"Invalid image IDX magic number: {magic}")

    if len(data) != count * rows * columns:
        raise ValueError("Invalid MNIST image data size")

    images = np.frombuffer(data, dtype=np.uint8)
    images = images.reshape(count, rows * columns)

    return images.astype(np.float64) / 255.0


def read_labels(path: Path) -> np.ndarray:
    with gzip.open(path, "rb") as file:
        magic, count = struct.unpack(">II", file.read(8))
        data = file.read()

    if magic != 2049:
        raise ValueError(f"Invalid label IDX magic number: {magic}")

    if len(data) != count:
        raise ValueError("Invalid MNIST label data size")

    return np.frombuffer(data, dtype=np.uint8).astype(np.int64)


def load_mnist(
    data_dir: Path | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    data_dir = data_dir or get_data_dir()

    paths = {
        filename: download_file(filename, data_dir)
        for filename in FILES
    }

    x_train = read_images(paths[FILES[0]])
    y_train = read_labels(paths[FILES[1]])
    x_test = read_images(paths[FILES[2]])
    y_test = read_labels(paths[FILES[3]])

    if len(x_train) != len(y_train):
        raise ValueError("Training images and labels do not match")

    if len(x_test) != len(y_test):
        raise ValueError("Test images and labels do not match")

    return x_train, y_train, x_test, y_test


def sha256_file(path: Path) -> str:
    """Calculate SHA256 without loading the entire file into memory."""
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def build_mnist_dataset_inputs(
    data_dir: Path,
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_test: np.ndarray,
    y_test: np.ndarray,
) -> list[dict]:
    """Build reproducible training and evaluation dataset metadata."""

    splits = {
        "training": (
            FILES[0:2],
            x_train,
            y_train,
        ),
        "evaluation": (
            FILES[2:4],
            x_test,
            y_test,
        ),
    }

    datasets = []

    for context, (filenames, features, targets) in splits.items():

        file_manifest = [
            {
                "filename": filename,
                "sha256": sha256_file(data_dir / filename),
            }
            for filename in filenames
        ]

        manifest = {
            "name": "mnist",
            "files": file_manifest,
        }

        canonical_manifest = json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()

        digest = hashlib.sha256(canonical_manifest).hexdigest()

        schema = {
            "features": {
                "shape": list(features.shape[1:]),
                "dtype": str(features.dtype),
            },
            "targets": {
                "shape": list(targets.shape[1:]),
                "dtype": str(targets.dtype),
            },
        }

        profile = {
            "num_examples": len(features),
            "num_features": int(features.shape[1]),
            "num_classes": int(np.unique(targets).size),
        }

        source = [
            BASE_URL + filename
            for filename in filenames
        ]

        datasets.append({
            "name": "mnist",
            "digest": digest,
            "source_type": "http",
            "source": json.dumps(source),
            "schema": json.dumps(schema, sort_keys=True),
            "profile": json.dumps(profile, sort_keys=True),
            "context": context,
            "files": file_manifest,
        })

    return datasets
