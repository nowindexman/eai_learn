"""真实 MCAP 与 MP4，两个 CPU Actor 用确定性规则演示粗标和精标的依赖。"""
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import ray
from mcap.reader import make_reader
from mcap.writer import Writer

FPS = 10
FRAME_MS = 1000 // FPS
PIXELS = 16 * 16


def record(path: Path, start_ms: int) -> None:
    """用亮帧代表动作发生，腕部相机比前视晚启动 600 毫秒。"""
    with path.open("wb") as stream:
        writer = Writer(stream)
        writer.start()
        for camera, offset in (("front", 0), ("wrist", 600)):
            channel = writer.register_channel(camera, "gray8", schema_id=0)
            for ms in range(offset, 8000, FRAME_MS):
                ns = ms * 1_000_000
                frame = bytes([255 if start_ms <= ms < 6800 else 0]) * PIXELS
                writer.add_message(channel, log_time=ns, publish_time=ns, data=frame)
        writer.finish()


@ray.remote(num_cpus=1)
def transcode(source: Path) -> dict:
    """仅处理本实验生成的 16×16 灰度消息，每路输出一份 MP4 和源时间映射。"""
    folder = source.with_suffix("")
    folder.mkdir(exist_ok=True)
    frames = {"front": [], "wrist": []}
    with source.open("rb") as stream:
        for _, channel, msg in make_reader(stream).iter_messages():
            frames[channel.topic].append((msg.log_time // 1_000_000, msg.data))

    videos = []
    for camera, rows in frames.items():
        video = folder / f"{camera}.mp4"
        timeline = folder / f"{camera}.frames.json"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
             "-s", "16x16", "-r", str(FPS), "-i", "pipe:0", "-c:v", "mpeg4", str(video)],
            input=b"".join(frame for _, frame in rows), check=True,
        )
        timeline.write_text(json.dumps([ms for ms, _ in rows]))
        videos.append({"camera": camera, "video_uri": video, "timeline_uri": timeline})
    return {"run_id": source.stem, "videos": videos}


def active_frames(video: Path) -> list[int]:
    """两个阶段各自解码同一份原始 MP4。合成帧内所有像素相同，读取首像素即可。"""
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", str(video), "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    )
    return [i for i, value in enumerate(raw[::PIXELS]) if value > 128]


@ray.remote(num_cpus=1)
class CoarseModel:
    def label(self, manifest: dict) -> dict:
        # 每路只有一段亮帧。把动作范围向外取整，输出秒级的半开区间。
        coarse = {}
        for video in manifest["videos"]:
            frames = active_frames(video["video_uri"])
            interval = [frames[0] // FPS * 1000, (frames[-1] // FPS + 1) * 1000]
            path = video["video_uri"].with_suffix(".coarse.json")
            path.write_text(json.dumps({"interval_ms": interval, "action": "grasp"}))
            coarse[video["camera"]] = path
        return coarse


def refine(video: Path, candidate: dict) -> list[int]:
    """精标规则只在粗标给定的时间窗内逐帧核对原始视频。"""
    start, end = candidate["interval_ms"]
    hits = [i for i in active_frames(video) if start <= i * FRAME_MS < end]
    return [hits[0] * FRAME_MS, (hits[-1] + 1) * FRAME_MS]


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
