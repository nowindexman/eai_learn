"""两个 CPU rank 训练一维策略，验证每步梯度均值，导出模型。"""
from pathlib import Path
from tempfile import TemporaryDirectory

import ray
import torch
from ray import train
from ray.train.torch import TorchTrainer, prepare_model


def fit_policy() -> None:
    rank = train.get_context().get_world_rank()
    # 输入幅度不同，各 rank 的局部梯度不同。
    x = torch.tensor([[0.5 + 0.5 * rank]])
    y = -0.5 * x
    model = torch.nn.Linear(1, 1, bias=False)
    torch.nn.init.zeros_(model.weight)
    model = prepare_model(model)
    optimizer = torch.optim.SGD(model.parameters(), lr=0.4)
    for step in range(12):
        optimizer.zero_grad()
        loss = (model(x) - y).square().mean()
        loss.backward()
        optimizer.step()
        weight = next(model.parameters()).item()
        # 梯度均值为 1.25(w+0.5)，每步与最优权重的距离减半。
        expected = -0.5 * (1 - 0.5 ** (step + 1))
        assert abs(weight - expected) < 1e-6
    with TemporaryDirectory() as tmp:
        checkpoint = None
        if rank == 0:
            # 普通 DDP 的每份权重完整，只让一个 rank 写。
            torch.save(model.module.state_dict(), Path(tmp) / "policy.pt")
            checkpoint = train.Checkpoint.from_directory(tmp)
        train.report({"weight": weight}, checkpoint=checkpoint)


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=4, include_dashboard=True, dashboard_host="127.0.0.1"):
        trainer = TorchTrainer(
            train_loop_per_worker=fit_policy,
            scaling_config=train.ScalingConfig(num_workers=2, use_gpu=False),
            run_config=train.RunConfig(storage_path=str(Path("runs/train").resolve())),
        )
        result = trainer.fit()
        print("训练结束", result.metrics["weight"])
        result.checkpoint.to_directory(str(Path("runs/export").resolve()))
