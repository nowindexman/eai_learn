"""用两份独立环境推进轨迹，验证批量调用和状态隔离。"""
import ray


@ray.remote(num_cpus=1, max_restarts=0, max_task_retries=0)
class World:
    def __init__(self, x: int):
        self.x = x
        self.tick = 0

    def rollout(self, target: int, steps: int, version: str) -> dict:
        # 使用固定策略，每一步向目标移动一个单位。
        for _ in range(steps):
            self.x += (target > self.x) - (target < self.x)
            self.tick += 1
        return {"version": version, "tick": self.tick, "x": self.x}


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=2, include_dashboard=False):
        worlds = [World.remote(x) for x in (-5, 7)]
        for _ in range(2):
            # 两个环境之间独立，同一轮等齐后再推进。
            states = ray.get([w.rollout.remote(0, 3, "p1") for w in worlds])
            print(states)
        assert [s["x"] for s in states] == [0, 1]
        assert all(s["tick"] == 6 for s in states)
