"""生成离线示范数据，按轨迹划分训练与验证集。"""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import ray
import ray.data


def label(batch: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    # 100 条轨迹，每条 32 帧。按轨迹切分，避免相邻帧泄漏。
    ids = batch["id"]
    episode = ids // 32
    x = ((ids % 32) - 16).astype("float32") / 16
    return {"episode": episode, "step": ids % 32, "x": x, "action": -0.5 * x,
            "validation": episode % 5 == 0}


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=2, include_dashboard=False):
        dataset = ray.data.range(3200, override_num_blocks=8)
        samples = dataset.map_batches(label, batch_format="numpy", batch_size=128, num_cpus=1)
        # 通过独立目录模拟一次不可变快照，验收完自动清理。
        with TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "snapshot")
            samples.write_parquet(path)
            restored = ray.data.read_parquet(path)
            assert restored.count() == 3200
            valid = restored.filter(lambda row: row["validation"])
            assert valid.count() == 640
            print("训练 2560，验证 640", restored.take(2))
