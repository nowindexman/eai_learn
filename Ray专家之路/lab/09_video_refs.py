"""串联 Task、Actor 和结果引用。媒体与模型输出均为示例数据，只验证调度和对齐。"""
from pathlib import Path

import ray


@ray.remote(num_cpus=1)
def sample_manifest(source_uri: str) -> dict:
    """模拟转码成功后返回的小清单，示例路径不对应真实文件。"""
    run_id = Path(source_uri).stem
    videos = [
        {"camera": camera, "video_uri": f"{run_id}/{camera}.mp4",
         "timeline_uri": f"{run_id}/{camera}.frames.parquet"}
        for camera in ("front", "wrist")
    ]
    return {"run_id": run_id, "videos": videos}


@ray.remote(num_cpus=1)
class ReplayAnnotator:
    def __init__(self):
        # 让两次调用共用一个进程，模拟常驻模型。时间以毫秒为单位。
        self.calls = 0
        self.segments = {"front": (4200, 6800), "wrist": (3600, 6200)}

    def label(self, manifest: dict) -> dict:
        """回放两路候选标注，返回清单的来源和处理次数。"""
        self.calls += 1
        views = []
        for video in manifest["videos"]:
            begin, end = self.segments[video["camera"]]
            views.append({**video, "begin_ms": begin, "end_ms": end, "action": "提起红杯"})
        return {"run_id": manifest["run_id"], "call": self.calls, "views": views}


@ray.remote(num_cpus=1)
def align(report: dict) -> dict:
    # 仅适用于第 09 章的恒定偏移假设。真实映射需按各路 timeline_uri 查询。
    offsets = {"front": 0, "wrist": 600}
    intervals = {}
    for view in report["views"]:
        camera = view["camera"]
        offset = offsets[camera]
        intervals[camera] = (view["begin_ms"] + offset, view["end_ms"] + offset)
    # 时间重合只能提出复核候选，不能自动认定两个视角拍到了同一次动作。
    return {"run_id": report["run_id"], "call": report["call"], "source_ms": intervals}


if __name__ == "__main__":
    with ray.init(address="local", num_cpus=3, include_dashboard=False):
        annotator = ReplayAnnotator.remote()
        results = []
        # 两份合成采集复用同一套测试数据。三步之间都直接传顶层引用。
        for source in ("run_0042.mcap", "run_0043.mcap"):
            manifest_ref = sample_manifest.remote(source)
            labels_ref = annotator.label.remote(manifest_ref)
            results.append(align.remote(labels_ref))

        reports = ray.get(results)
        assert [row["call"] for row in reports] == [1, 2]
        for row in reports:
            assert row["source_ms"] == {"front": (4200, 6800), "wrist": (4200, 6800)}
            print(row)
