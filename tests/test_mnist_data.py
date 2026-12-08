import gzip
import struct

import numpy as np

from worker.trainers.mnist_data import read_images, read_labels


def test_read_images(tmp_path):
    path = tmp_path / "images.gz"

    images = np.array(
        [
            [[0, 255], [128, 64]],
            [[255, 0], [32, 16]],
        ],
        dtype=np.uint8,
    )

    with gzip.open(path, "wb") as file:
        file.write(struct.pack(">IIII", 2051, 2, 2, 2))
        file.write(images.tobytes())

    result = read_images(path)

    assert result.shape == (2, 4)
    assert result[0, 0] == 0.0
    assert result[0, 1] == 1.0
    assert np.isclose(result[0, 2], 128 / 255)


def test_read_labels(tmp_path):
    path = tmp_path / "labels.gz"

    with gzip.open(path, "wb") as file:
        file.write(struct.pack(">II", 2049, 3))
        file.write(bytes([1, 5, 9]))

    result = read_labels(path)

    assert result.tolist() == [1, 5, 9]
