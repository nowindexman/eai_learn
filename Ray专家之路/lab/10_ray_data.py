"""Ray Data 双阶段实验。用真实媒体、合成信号和两套 CPU 规则，演示只补一条精标。"""
import json
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
import ray
import ray.data

from video_sample import FRAME_MS, detect, export_videos, record, refine


def unpack(row: dict) -> list[dict]:
    """每份 MCAP 只扫描一次，按视角展开。重试产生独立目录，避免并发覆盖。"""
    source = Path(row["source_uri"])
    export = export_videos(source, source.parent / uuid4().hex)
    return [
        {"video_id": f"{row['run_id']}/{video['camera']}", "run_id": row["run_id"],
         "camera": video["camera"], "video_uri": str(video["video_uri"]),
         "timeline_uri": str(video["timeline_uri"])}
        for video in export["videos"]
    ]


class CoarseBatch:
    """可调用类交给 Ray Data 管理，真实部署在实例初始化时加载模型 1。"""

    def __init__(self):
        self.predict = detect

    def __call__(self, batch: pa.Table) -> pa.Table:
        paths = []
        for uri in batch.column("video_uri").to_pylist():
            video = Path(uri)
            path = video.with_suffix(f".{uuid4().hex}.coarse.json")
            path.write_text(json.dumps(self.predict(video)))
            paths.append(str(path))
        # 保留原片地址和时间映射，新增同一行的粗标地址。
        return batch.append_column("coarse_uri", pa.array(paths, type=pa.string()))


class FineBatch:
    """模型 2 只处理交给本阶段的行，演示一次可定位的单路失败。"""

    def __init__(self, skip_id: str | None):
        self.predict = refine
        self.skip_id = skip_id

    def __call__(self, batch: pa.Table) -> pa.Table:
        paths = []
        for row in batch.to_pylist():
            if row["video_id"] == self.skip_id:
                # 仅用于故障演示。正常返回“待补”行，保留两份输入。
                paths.append(None)
                continue
            video = Path(row["video_uri"])
            candidate = json.loads(Path(row["coarse_uri"]).read_text())
            interval = self.predict(video, candidate)
            path = video.with_suffix(f".{uuid4().hex}.fine.json")
            path.write_text(json.dumps({"coarse_uri": row["coarse_uri"], "interval_ms": interval}))
            paths.append(str(path))
        # 即使整批都未完成，列类型也保持一致。
        return batch.append_column("fine_uri", pa.array(paths, type=pa.string()))


def annotate(dataset: ray.data.Dataset, skip_id: str | None = None) -> ray.data.Dataset:
    return dataset.map_batches(
        FineBatch, fn_constructor_kwargs={"skip_id": skip_id},
        compute=ray.data.ActorPoolStrategy(size=1),
        batch_format="pyarrow", batch_size=2, num_cpus=1,
    )


def run(root: Path, show_plan: bool) -> None:
    starts = {"run_0042": 4200, "run_0043": 4400}
    sources = []
    for run_id, start in starts.items():
        path = root / f"{run_id}.mcap"
        record(path, start)
        sources.append({"run_id": run_id, "source_uri": str(path)})

    # 先构造执行计划。这里只在本机处理两条源记录。
    inputs = ray.data.from_items(sources, override_num_blocks=2)
    videos = inputs.flat_map(unpack, compute=ray.data.TaskPoolStrategy(size=2), num_cpus=1)
    coarse = videos.map_batches(
        CoarseBatch, compute=ray.data.ActorPoolStrategy(size=1),
        batch_format="pyarrow", batch_size=2, num_cpus=1,
    )
    missing_id = "run_0042/wrist"
    first = annotate(coarse, skip_id=missing_id)
    if show_plan:
        first.explain()
    first.write_parquet(str(root / "first"))
    if show_plan:
        print(first.stats())

    # 从首次写出的清单开始，只补缺失精标，不再接入转码和粗标算子。
    saved = ray.data.read_parquet(str(root / "first"))
    pending = saved.filter(lambda row: row["fine_uri"] is None).drop_columns(["fine_uri"])
    annotate(pending).write_parquet(str(root / "patch"))

    # 只有四行才在本机逐行验收。生产对账应在分布式表里按业务键完成。
    first_rows = pq.read_table(root / "first").to_pylist()
    patch_rows = pq.read_table(root / "patch").to_pylist()
    assert len(first_rows) == 4
    assert [row["video_id"] for row in patch_rows] == [missing_id]
    failed, = [row for row in first_rows if row["fine_uri"] is None]
    for key in ("video_id", "video_uri", "timeline_uri", "coarse_uri"):
        assert failed[key] == patch_rows[0][key]
    completed = [row for row in first_rows if row["fine_uri"] is not None] + patch_rows
    expected = {f"{run}/{camera}" for run in starts for camera in ("front", "wrist")}
    assert len(completed) == len(expected) and {row["video_id"] for row in completed} == expected
    print(f"首轮完成 3/4，仅补 {missing_id}，最终完成 4/4")
    for row in sorted(completed, key=lambda item: item["video_id"]):
        result = json.loads(Path(row["fine_uri"]).read_text())
        assert result["coarse_uri"] == row["coarse_uri"]
        timeline = json.loads(Path(row["timeline_uri"]).read_text())
        interval = [timeline[ms // FRAME_MS] for ms in result["interval_ms"]]
        assert interval == [starts[row["run_id"]], 6800]
        print(row["video_id"], "源时间（毫秒）", interval)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--plan", action="store_true", help="打印首轮执行计划和统计")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, ray.init(address="local", num_cpus=6, include_dashboard=False):
        run(Path(tmp), args.plan)
