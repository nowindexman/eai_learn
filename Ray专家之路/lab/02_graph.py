"""批量产生观测、预处理并汇总，Driver 只取回标量。"""
import argparse
from collections import Counter

import ray


@ray.remote(num_cpus=1)
def observe(seed: int) -> bytes:
    # 生成 1 MiB 模拟观测，固定输入可重算。
    return bytes([seed % 256]) * (1 << 20)


@ray.remote(num_cpus=1)
def classify(frame: bytes, calibration: bytes) -> int:
    # 实验只读取一个像素，实际业务在这里做整帧运算。
    return calibration[frame[0]]


def process(window: int) -> Counter:
    calibration = ray.put(bytes(i % 4 for i in range(256)) * 4096)
    pending = []
    counts = Counter()
    for seed in range(64):
        if len(pending) == window:
            done, pending = ray.wait(pending, num_returns=1)
            counts.update(ray.get(done))
        # 直接传引用，依赖由 Ray 处理。
        frame = observe.remote(seed)
        pending.append(classify.remote(frame, calibration))
    counts.update(ray.get(pending))
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", default=6, type=int)
    args = parser.parse_args()
    if args.window <= 0:
        parser.error("窗口必须大于零")
    with ray.init(address="local", num_cpus=2, include_dashboard=False):
        counts = process(args.window)
        print(sorted(counts.items()))
        assert counts == {0: 16, 1: 16, 2: 16, 3: 16}
