"""用放置组实测 Ray 节点分布。既可本地运行，也可通过 Ray Jobs 提交。"""
import argparse
import os

import ray
from ray.exceptions import GetTimeoutError
from ray.util.placement_group import placement_group, remove_placement_group
from ray.util.scheduling_strategies import PlacementGroupSchedulingStrategy


@ray.remote(num_cpus=1)
def inspect_rank(rank: int) -> dict:
    ctx = ray.get_runtime_context()
    return {"rank": rank, "node": ctx.get_node_id(), "pid": os.getpid(),
            "devices": ctx.get_accelerator_ids().get("GPU", [])}


def experiment(args: argparse.Namespace) -> None:
    bundle = {"CPU": 1}
    if args.gpu:
        bundle["GPU"] = 1
    print("每个节点的总资源", [n["Resources"] for n in ray.nodes() if n["Alive"]])
    group = placement_group([bundle.copy() for _ in range(args.ranks)], strategy=args.strategy)
    try:
        try:
            ray.get(group.ready(), timeout=args.timeout)
        except GetTimeoutError:
            print("预留超时，当前空闲", ray.available_resources())
            raise
        refs = []
        for rank in range(args.ranks):
            # 显式绑定每个资源包，避免任务在预留之外再次申请资源。
            strategy = PlacementGroupSchedulingStrategy(
                placement_group=group, placement_group_bundle_index=rank
            )
            task = inspect_rank.options(scheduling_strategy=strategy, num_gpus=int(args.gpu))
            refs.append(task.remote(rank))
        rows = ray.get(refs, timeout=args.timeout)
        for row in rows:
            print(row)
        nodes = len({row["node"] for row in rows})
        if args.strategy == "STRICT_SPREAD":
            assert nodes == args.ranks
        if args.strategy == "STRICT_PACK":
            assert nodes == 1
        print("实际使用的 Ray 节点数", nodes)
    finally:
        remove_placement_group(group)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cluster", action="store_true")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--strategy", default="STRICT_PACK",
                        choices=["PACK", "SPREAD", "STRICT_PACK", "STRICT_SPREAD"])
    parser.add_argument("--ranks", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=10)
    args = parser.parse_args()
    # 显式连接，集群不可达时禁止误起本地实例。
    options = {"address": "auto"} if args.cluster else {
        "address": "local", "num_cpus": 2, "include_dashboard": False
    }
    with ray.init(**options):
        experiment(args)
