"""Orbbec SDK 原生 BAG → 标准 MCAP 转换器。

背景：
    Orbbec SDK（Gemini 系列相机）导出的 .bag 虽然是 ROS1 V2.0 容器，但消息体并不标准：
    1. 类型名写成 ROS2 风格的 sensor_msgs/msg/Image，实际按 ROS1 小端序列化；
    2. encoding 字段被写成二进制垃圾值（不是合法字符串），标准反序列化直接失败；
    3. Image 尾部追加了 Orbbec 私有字段（帧号/三种硬件时间戳/metadata）。

    因此本脚本手工按字段偏移解析原始字节，再重建为标准 ROS2 消息写入 MCAP：
    - 彩色流（MJPG 压缩帧）  -> /camera/color/image_raw/compressed  (sensor_msgs/msg/CompressedImage)
    - 深度流（848x480 Y16）   -> /camera/depth/image_raw            (sensor_msgs/msg/Image, mono16)

    产出可直接在 Foxglove 中打开播放，Image 面板即可当作视频看。

时间戳：
    使用消息 header.stamp（等于 bag 记录时间 / timestamp_usec）作为 MCAP logtime。
    实测同一帧彩色/深度的 header.stamp 仅相差 ~146us，与 manifest 中
    多机同步质量统计（均值 ~126us）一致，能完整保留两流对齐关系。

用法：
    uv run python homework/orbbec_bag_to_mcap.py [源.bag] [输出.mcap]
    不带参数时使用默认的 primary 样本。
"""

import json
import logging
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from mcap.writer import Writer
from rosbags.rosbag1 import Reader
from rosbags.typesys import Stores, get_typestore

logger = logging.getLogger(__name__)

# 源 bag 中 Orbbec SDK 的话题命名（sensor_2=彩色 MJPG，sensor_3=深度 Y16）
COLOR_SRC_TOPIC = '/cam/sensor_2/frameType_2'
DEPTH_SRC_TOPIC = '/cam/sensor_3/frameType_3'

# 输出 MCAP 采用 RealSense 风格的语义化话题名，Foxglove 布局更友好
COLOR_DST_TOPIC = '/camera/color/image_raw/compressed'
DEPTH_DST_TOPIC = '/camera/depth/image_raw'
COLOR_FRAME_ID = 'camera_color_optical_frame'
DEPTH_FRAME_ID = 'camera_depth_optical_frame'

DEPTH_ENCODING = 'mono16'
JPEG_SOI = b'\xff\xd8'  # JPEG Start Of Image
JPEG_EOI = b'\xff\xd9'  # JPEG End Of Image

# 进度日志间隔（帧）
LOG_INTERVAL = 500


@dataclass(frozen=True)
class OrbbecImage:
    """从 Orbbec 扩展 Image 消息中解析出的有效字段。"""

    stamp_ns: int
    height: int
    width: int
    step: int
    data: bytes


@dataclass(frozen=True)
class ConvertStats:
    """转换结果统计。"""

    color_count: int = 0
    depth_count: int = 0
    first_stamp_ns: int = 0
    last_stamp_ns: int = 0

    @property
    def total(self) -> int:
        return self.color_count + self.depth_count


def parse_orbbec_image(raw: bytes, topic: str) -> OrbbecImage:
    """手工解析 Orbbec 扩展 Image 的原始字节。

    布局（ROS1 小端，尾部含 Orbbec 私有字段，此处只取到 data 为止）：
        header{seq u32, stamp u32+u32, frame_id u32len+bytes}
        height u32, width u32, encoding u32len+bytes(垃圾值), is_bigendian u8,
        step u32, data u32len+bytes
    """
    try:
        pos = 0
        _seq, sec, nsec = struct.unpack_from('<III', raw, pos)
        pos += 12
        (frame_id_len,) = struct.unpack_from('<I', raw, pos)
        pos += 4 + frame_id_len
        height, width = struct.unpack_from('<II', raw, pos)
        pos += 8
        (encoding_len,) = struct.unpack_from('<I', raw, pos)
        pos += 4 + encoding_len  # 跳过垃圾 encoding
        pos += 1  # is_bigendian
        (step,) = struct.unpack_from('<I', raw, pos)
        pos += 4
        (data_len,) = struct.unpack_from('<I', raw, pos)
        pos += 4
        data = raw[pos : pos + data_len]
    except struct.error as exc:
        raise ValueError(f'{topic}: 消息字段偏移越界，疑似非 Orbbec Image 布局') from exc

    if len(data) != data_len:
        raise ValueError(f'{topic}: data 声明 {data_len} 字节但实际只有 {len(data)}，消息被截断')
    if nsec >= 1_000_000_000:
        raise ValueError(f'{topic}: header.stamp 纳秒非法: {nsec}')
    return OrbbecImage(
        stamp_ns=sec * 1_000_000_000 + nsec,
        height=height,
        width=width,
        step=step,
        data=data,
    )


def trim_color_frame(img: OrbbecImage, topic: str) -> OrbbecImage:
    """彩色流校验并裁剪。

    Orbbec SDK 把 MJPG 缓冲区直出写入 bag，每帧 JPEG EOI 之后带 8~13KB 全零填充
    （实测 500 帧抽样全部如此）。JPEG 解码器虽然会忽略尾部填充，但为了产出标准、
    干净的数据，这里校验填充全零后裁剪到 EOI 为止。
    """
    if not img.data.startswith(JPEG_SOI):
        raise ValueError(f'{topic}: 彩色帧缺少 JPEG SOI 头（首 {img.data[:2].hex()}）')
    eoi_pos = img.data.rfind(JPEG_EOI)
    if eoi_pos < 0:
        raise ValueError(f'{topic}: 彩色帧缺少 JPEG EOI 尾')
    padding = img.data[eoi_pos + 2 :]
    if padding.strip(b'\x00'):
        raise ValueError(f'{topic}: EOI 后存在非零填充 {padding[:8].hex()}，疑似帧损坏')
    return OrbbecImage(
        stamp_ns=img.stamp_ns,
        height=img.height,
        width=img.width,
        step=img.step,
        data=img.data[: eoi_pos + 2],
    )


def validate_depth_frame(img: OrbbecImage, topic: str) -> None:
    """深度流校验：Y16 数据量必须恰好等于 height * step。"""
    expected = img.height * img.step
    if len(img.data) != expected:
        raise ValueError(f'{topic}: 深度帧大小 {len(img.data)} != h*step={expected}')


def load_manifest_summary(bag_path: Path) -> dict[str, str]:
    """读取同目录 manifest.json，抽取设备/任务信息用于 MCAP metadata。"""
    manifest_path = bag_path.with_name(bag_path.name.replace('_primary_', '_').replace('.bag', '_manifest.json'))
    if not manifest_path.exists():
        # 兜底：直接找同前缀的 manifest
        candidates = sorted(bag_path.parent.glob('*_manifest.json'))
        manifest_path = candidates[0] if candidates else manifest_path
    if not manifest_path.exists():
        logger.warning('未找到 manifest.json，metadata 将缺少设备信息')
        return {}

    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    device = next((d['device'] for d in manifest.get('devices', []) if bag_path.name in d.get('bag', {}).get('file', '')), None)
    device = device or (manifest.get('devices') or [{}])[0].get('device', {})
    return {
        'task_id': str(manifest.get('task_id', '')),
        'step_id': str(manifest.get('step_id', '')),
        'attempt_no': str(manifest.get('attempt_no', '')),
        'device_name': str(device.get('name', '')),
        'device_serial': str(device.get('serial_number', '')),
        'firmware': str(device.get('firmware_version', '')),
        'color_profile': f"{device.get('color', {}).get('width')}x{device.get('color', {}).get('height')}@{device.get('color', {}).get('fps')} {device.get('color', {}).get('format')}",
        'depth_profile': f"{device.get('depth', {}).get('width')}x{device.get('depth', {}).get('height')}@{device.get('depth', {}).get('fps')} {device.get('depth', {}).get('format')}",
        'session_started_at': str(manifest.get('started_at', '')),
    }


def build_metadata(bag_path: Path, stats: ConvertStats) -> dict[str, str]:
    """构建 MCAP metadata 记录：话题映射、来源、时间戳语义。"""
    meta = {
        'source_bag': bag_path.name,
        'source_format': 'Orbbec SDK native BAG (ROS1 V2.0 container)',
        'topic_mapping': f'{COLOR_SRC_TOPIC}->{COLOR_DST_TOPIC}; {DEPTH_SRC_TOPIC}->{DEPTH_DST_TOPIC}',
        'color_msg_type': 'sensor_msgs/msg/CompressedImage (jpeg, 原 MJPG 帧直传)',
        'depth_msg_type': f'sensor_msgs/msg/Image ({DEPTH_ENCODING}, 毫米深度, 原始 Y16 直传)',
        'timestamp_note': 'logtime=header.stamp(主机接收时钟); 设备全局时钟与主机相差约1.3s, 仅影响绝对时刻, 不影响流间对齐',
        'color_frames': str(stats.color_count),
        'depth_frames': str(stats.depth_count),
    }
    meta.update(load_manifest_summary(bag_path))
    return meta


def convert(src: Path, dst: Path) -> ConvertStats:
    """执行转换：读取 Orbbec bag，写出标准 MCAP。"""
    typestore = get_typestore(Stores.ROS2_JAZZY)
    types = typestore.types

    # 建构造器闭包，避免循环里重复查类型
    def make_header(stamp_ns: int, frame_id: str):
        sec, nsec = divmod(stamp_ns, 1_000_000_000)
        return types['std_msgs/msg/Header'](
            stamp=types['builtin_interfaces/msg/Time'](sec=sec, nanosec=nsec),
            frame_id=frame_id,
        )

    def make_color_msg(img: OrbbecImage):
        return types['sensor_msgs/msg/CompressedImage'](
            header=make_header(img.stamp_ns, COLOR_FRAME_ID),
            format='jpeg',
            data=np.frombuffer(img.data, dtype=np.uint8),
        )

    def make_depth_msg(img: OrbbecImage):
        return types['sensor_msgs/msg/Image'](
            header=make_header(img.stamp_ns, DEPTH_FRAME_ID),
            height=img.height,
            width=img.width,
            encoding=DEPTH_ENCODING,
            is_bigendian=0,
            step=img.step,
            data=np.frombuffer(img.data, dtype=np.uint8),
        )

    image_msgdef, _ = typestore.generate_msgdef('sensor_msgs/msg/Image')
    compressed_msgdef, _ = typestore.generate_msgdef('sensor_msgs/msg/CompressedImage')

    stats = ConvertStats()
    image_conns = {COLOR_SRC_TOPIC, DEPTH_SRC_TOPIC}

    with Reader(src) as reader, open(dst, 'wb') as stream:
        writer = Writer(stream)  # 默认 zstd chunk 压缩
        writer.start(profile='ros2', library='eai-learn/orbbec_bag_to_mcap')

        compressed_schema = writer.register_schema(
            name='sensor_msgs/msg/CompressedImage', encoding='ros2msg', data=compressed_msgdef.encode()
        )
        image_schema = writer.register_schema(
            name='sensor_msgs/msg/Image', encoding='ros2msg', data=image_msgdef.encode()
        )
        color_channel = writer.register_channel(
            topic=COLOR_DST_TOPIC, message_encoding='cdr', schema_id=compressed_schema
        )
        depth_channel = writer.register_channel(
            topic=DEPTH_DST_TOPIC, message_encoding='cdr', schema_id=image_schema
        )

        for conn, _record_ts, raw in reader.messages():
            if conn.topic not in image_conns:
                continue
            img = parse_orbbec_image(bytes(raw), conn.topic)
            is_color = conn.topic == COLOR_SRC_TOPIC
            if is_color:
                img = trim_color_frame(img, conn.topic)
                msg = make_color_msg(img)
                channel = color_channel
            else:
                validate_depth_frame(img, conn.topic)
                msg = make_depth_msg(img)
                channel = depth_channel

            msgdef_name = 'sensor_msgs/msg/CompressedImage' if is_color else 'sensor_msgs/msg/Image'
            writer.add_message(
                channel_id=channel,
                log_time=img.stamp_ns,
                publish_time=img.stamp_ns,
                data=bytes(typestore.serialize_cdr(msg, msgdef_name)),
            )

            if is_color:
                stats = ConvertStats(
                    color_count=stats.color_count + 1,
                    depth_count=stats.depth_count,
                    first_stamp_ns=stats.first_stamp_ns or img.stamp_ns,
                    last_stamp_ns=img.stamp_ns,
                )
            else:
                stats = ConvertStats(
                    color_count=stats.color_count,
                    depth_count=stats.depth_count + 1,
                    first_stamp_ns=stats.first_stamp_ns or img.stamp_ns,
                    last_stamp_ns=img.stamp_ns,
                )
            if stats.total % LOG_INTERVAL == 0:
                logger.info('已转换 %d 帧 (彩色 %d / 深度 %d)', stats.total, stats.color_count, stats.depth_count)

        writer.add_metadata(name='orbbec_session', data=build_metadata(src, stats))
        writer.finish()

    return stats


def main() -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    project_root = Path(__file__).resolve().parent.parent
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else project_root / '数据采集样本' / 'scene-box-transfer_pick-box_take-003_primary_20260720T115545.119541Z.bag'
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_suffix('.mcap')

    if not src.exists():
        raise SystemExit(f'源文件不存在: {src}')
    if dst.exists():
        raise SystemExit(f'输出文件已存在, 拒绝覆盖: {dst}')

    logger.info('转换开始: %s', src.name)
    stats = convert(src, dst)
    logger.info(
        '转换完成: %s (%.2f GB), 共 %d 帧 (彩色 %d / 深度 %d), 时长 %.1f 秒',
        dst.name,
        dst.stat().st_size / 1024**3,
        stats.total,
        stats.color_count,
        stats.depth_count,
        (stats.last_stamp_ns - stats.first_stamp_ns) / 1e9,
    )


if __name__ == '__main__':
    main()
