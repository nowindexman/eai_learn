"""本地 POSIX 实验：完成发布后丢失响应，重试仍只产生一个可见结果。"""
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import ray


@ray.remote(num_cpus=1, max_retries=1, retry_exceptions=[TimeoutError])
def render(directory: str, key: str) -> str:
    target = Path(directory) / key
    content = b"score=97"
    with NamedTemporaryFile(dir=directory) as candidate:
        candidate.write(content)
        candidate.flush()
        try:
            # 同一文件系统内的硬链接创建具有排他性，读者只访问最终名称。
            os.link(candidate.name, target)
        except FileExistsError:
            if target.read_bytes() != content:
                raise ValueError("业务键冲突")
            return "复用已发布结果"
    # 故意在发布成功后、返回给调用方前失败。
    raise TimeoutError("模拟响应丢失")


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=2, include_dashboard=False), TemporaryDirectory() as tmp:
        refs = [render.remote(tmp, "scene-42-policy-v3") for _ in range(2)]
        print(ray.get(refs))
        files = list(Path(tmp).iterdir())
        assert len(files) == 1 and files[0].read_bytes() == b"score=97"
        print("最终文件数", len(files))
