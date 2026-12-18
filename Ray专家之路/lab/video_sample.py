"""实验 09 和 10 共用同一套合成采集、视频转换和标注规则。"""
import json
import subprocess
from pathlib import Path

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


def export_videos(source: Path, folder: Path) -> dict:
    """仅处理本实验生成的 16×16 灰度消息，每路输出一份 MP4 和源时间映射。"""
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


def detect(video: Path) -> dict:
    """本实验每路只有一段亮帧，按秒向外取整得到粗标区间。"""
    frames = active_frames(video)
    interval = [frames[0] // FPS * 1000, (frames[-1] // FPS + 1) * 1000]
    return {"interval_ms": interval, "action": "grasp"}


def refine(video: Path, candidate: dict) -> list[int]:
    """精标规则只在粗标给定的时间窗内逐帧核对原始视频。"""
    start, end = candidate["interval_ms"]
    hits = [i for i in active_frames(video) if start <= i * FRAME_MS < end]
    return [hits[0] * FRAME_MS, (hits[-1] + 1) * FRAME_MS]
