"""加载上节导出的可信本地模型，测试并发请求的批处理与结果对应关系。"""
import asyncio
from pathlib import Path

import ray
import torch
from ray import serve


@serve.deployment(num_replicas=1, ray_actor_options={"num_cpus": 1},
                  max_ongoing_requests=8, max_queued_requests=16)
class Policy:
    def __init__(self, path: str):
        self.model = torch.nn.Linear(1, 1, bias=False)
        self.model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        self.model.eval()

    @serve.batch(max_batch_size=4, batch_wait_timeout_s=0.02)
    async def infer(self, positions: list[float]) -> list[float]:
        # 一次前向推理处理整个批次，按输入次序返回。
        with torch.inference_mode():
            x = torch.tensor(positions).reshape(-1, 1)
            return self.model(x).flatten().tolist()

    async def __call__(self, position: float) -> float:
        return await self.infer(position)


async def check(handle) -> None:
    inputs = [i / 8 for i in range(-4, 4)]
    outputs = await asyncio.gather(*(handle.remote(x) for x in inputs))
    print("动作", outputs)
    assert len(outputs) == len(inputs)
    assert all(abs(y + x * 0.5) < 0.001 for x, y in zip(inputs, outputs))


if __name__ == "__main__":
    weights = Path("runs/export/policy.pt").resolve(strict=True)
    with ray.init(address="local", num_cpus=4, include_dashboard=False):
        # 只使用进程内句柄发请求，不启动 HTTP 代理。
        serve.start(proxy_location="Disabled")
        try:
            handle = serve.run(Policy.bind(str(weights)))
            asyncio.run(check(handle))
        finally:
            serve.shutdown()
