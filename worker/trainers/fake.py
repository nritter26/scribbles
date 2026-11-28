import json
import math
import random
import sys
import time


def load_config() -> dict:
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            return json.load(f)
    return json.load(sys.stdin)


def trainer() -> None:
    config = load_config()
    steps = config.get("steps", 100)
    delay_s = config.get("delay_s", 0.1)

    for step in range(1, steps + 1):
        time.sleep(delay_s)
        loss = round(math.exp(-5 * step / steps) + random.uniform(0, 0.05), 4)
        print(json.dumps({"key": "loss_train", "step": step, "value": loss}), flush=True)


if __name__ == "__main__":
    trainer()
