"""观察提交、执行、取回的边界。仅在单机上比较进程间的单调时钟。"""
import os
import time

import ray


@ray.remote(num_cpus=1)
def run(index: int, cost: float) -> tuple:
    begin = time.monotonic()
    time.sleep(cost)  # 让执行区间容易观察，不用于评估计算性能。
    return index, os.getpid(), begin, time.monotonic()


def trace(costs: list[float], serial: bool) -> None:
    start = time.monotonic()
    if serial:
        # 反例对照组：每次拿到结果才提交下一次。
        rows = [ray.get(run.remote(i, cost)) for i, cost in enumerate(costs)]
    else:
        refs = [run.remote(i, cost) for i, cost in enumerate(costs)]
        print(f"提交完毕 +{time.monotonic() - start:.3f}s，返回类型 {type(refs[0]).__name__}")
        rows = ray.get(refs)
    print(f"共耗时 {time.monotonic() - start:.3f}s")
    for i, pid, begin, end in rows:
        print(f"  任务 {i}  进程 {pid}  [{begin-start:.3f}, {end-start:.3f}]")
    assert [row[0] for row in rows] == list(range(len(costs)))


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=2, include_dashboard=False):
        # 把进程启动成本移出对照实验。
        ray.get([run.remote(-1, 0.1) for _ in range(2)])
        for serial in (True, False):
            print("逐个等待" if serial else "先提交再等待")
            trace([0.6, 0.2, 0.2, 0.2], serial)
