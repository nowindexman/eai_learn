"""真实 MCAP 与 MP4，两个 CPU Actor 用确定性规则演示粗标和精标的依赖。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import ray

from video_sample import FRAME_MS, detect, export_videos, record, refine


@ray.remote(num_cpus=1)
def transcode(source: Path) -> dict:
    # 本地 Core 实验为每次采集创建独立目录。
    return export_videos(source, source.with_suffix(""))


@ray.remote(num_cpus=1)
class CoarseModel:
    def label(self, manifest: dict) -> dict:
        # 每路只有一段亮帧。把动作范围向外取整，输出秒级的半开区间。
        coarse = {}
        for video in manifest["videos"]:
            candidate = detect(video["video_uri"])
            path = video["video_uri"].with_suffix(".coarse.json")
            path.write_text(json.dumps(candidate))
            coarse[video["camera"]] = path
        return coarse


@ray.remote(num_cpus=1)
class FineModel:
    def label(self, manifest: dict, coarse: dict) -> dict:
        results = {}
        for video in manifest["videos"]:
            camera = video["camera"]
            # 同一份采集内按相机名配对，不能按返回先后顺序拼接。
            candidate = json.loads(coarse[camera].read_text())
            interval = refine(video["video_uri"], candidate)
            path = video["video_uri"].with_suffix(".fine.json")
            path.write_text(json.dumps({"coarse_uri": str(coarse[camera]), "interval_ms": interval}))
            results[camera] = path
        return results


def check(manifest: dict, fine: dict, expected_start: int) -> None:
    """核对两路精标，映射回采集时钟。时间重叠本身不等于语义一致。"""
    for video in manifest["videos"]:
        camera = video["camera"]
        result = json.loads(fine[camera].read_text())
        coarse = json.loads(Path(result["coarse_uri"]).read_text())
        # 两次采集的每路粗标应相同，精标起点却应随原片变化。
        assert coarse["interval_ms"] == ([4000, 7000] if camera == "front" else [3000, 7000])
        begin, end = result["interval_ms"]
        timeline = json.loads(video["timeline_uri"].read_text())
        source = [timeline[begin // FRAME_MS], timeline[end // FRAME_MS]]
        assert source == [expected_start, 6800]
        print(manifest["run_id"], camera, "粗标", coarse["interval_ms"],
              "精标", result["interval_ms"], "源时间", source)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, ray.init(address="local", num_cpus=3, include_dashboard=False):
        model1 = CoarseModel.remote()
        model2 = FineModel.remote()
        pending = []
        # 两次采集的粗标相同，实际亮帧起点不同，检验精标是否真的回看视频。
        for run_id, start_ms in (("run_0042", 4200), ("run_0043", 4400)):
            source = Path(tmp) / f"{run_id}.mcap"
            record(source, start_ms)
            manifest_ref = transcode.remote(source)
            coarse_ref = model1.label.remote(manifest_ref)
            fine_ref = model2.label.remote(manifest_ref, coarse_ref)
            pending.append((manifest_ref, fine_ref, start_ms))

        for manifest_ref, fine_ref, start_ms in pending:
            check(ray.get(manifest_ref), ray.get(fine_ref), start_ms)

        # 固定原始视频，缩窄候选窗，验证粗标也会影响精标。
        front = Path(tmp) / "run_0042/front.mp4"
        assert refine(front, {"interval_ms": [5000, 7000]}) == [5000, 6800]
