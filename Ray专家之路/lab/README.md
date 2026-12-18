# 可选实验

在 `Ray专家之路` 目录执行。使用 uv 管理独立 Python 3.12 环境。01–05 只依赖 Ray Core，06–08 需要额外安装 Data、PyTorch、Train、Serve 等依赖。09 使用 video 依赖组，10 同时使用 data 和 video。两者都需要系统可调用 ffmpeg 命令。全部可以用 CPU 完成。

```bash
# 先选一个文件，首次运行会同步锁定的依赖。
uv run --locked python lab/01_trace.py

# 主线实验自动生成临时 MCAP 和 MP4，无需下载模型。
uv run --locked --extra video python lab/09_video_refs.py

# 相同输入改用 Ray Data，查看执行计划与补跑结果。
uv run --locked --extra data --extra video python lab/10_ray_data.py --plan

# 06–08 加上 workshop。08 读取 07 导出的权重。
uv run --locked --extra workshop python lab/06_data.py
uv run --locked --extra workshop python lab/07_train.py
uv run --locked --extra workshop python lab/08_serve.py
```

| 文件 | 最短判断 |
|---|---|
| [01_trace](01_trace.py) | 先提交的版本出现重叠执行区间，耗时与本机负载有关 |
| [02_graph](02_graph.py) | 64 条观测，4 类各 16 条 |
| [03_actor](03_actor.py) | 两个独立环境 6 步后分别到达 0、1 |
| [04_gang](04_gang.py) | 默认两个包同一节点。追加 `--strategy STRICT_SPREAD --timeout 3` 在单机预期报 GetTimeoutError |
| [05_commit](05_commit.py) | POSIX 本地实验故意触发一次 TimeoutError，最终只有一个可见文件 |
| [06_data](06_data.py) | 临时 Parquet 快照重新读回，3200 行中验证集 640 行 |
| [07_train](07_train.py) | 本地两个训练进程，权重 −0.4998779296875，导出至 `runs/export/policy.pt` |
| [08_serve](08_serve.py) | 八个请求输出约等于输入乘 −0.5，测试后自动关闭服务 |
| [09_video_refs](09_video_refs.py) | 第 42 份两路精标对齐到 4200～6800 毫秒，第 43 份对齐到 4400～6800 毫秒 |
| [10_ray_data](10_ray_data.py) | 首轮四行三条成功，只补 run_0042/wrist，最终四路全部对齐 |

脚本各自启动本地实例，退出后释放。实验 07 在回环地址启用 Dashboard 供 Train 状态查询，需空闲端口。训练与导出产物保留在 `runs/`。实验 06 和 07 分别隔离数据与梯度问题，07 使用固定的两条样本，不读取 06 的临时文件。

## 09 实验里，模型 2 怎么用到两份输入

`record` 生成两路 16×16 的灰度消息，用亮帧模拟动作。`transcode` 读取真实 MCAP，调用 FFmpeg 生成 MP4 和逐帧源时间 JSON。与正文的 Parquet 示例相比，这里用 JSON 便于直接读取。文件均在本机临时目录，退出后清理。

两个 CPU Actor 分别执行两套教学规则，代替真实大模型。模型 1 读 MP4，把候选范围向外取整到秒并写入粗标 JSON。模型 2 **重新解码相同的 MP4，再按粗标范围逐帧核对**，输出毫秒级半开时间区间。实验固定每路只有一段亮帧，不处理真实采集格式或通用语义识别。

改变原片而保持粗标相同，精标起点会改变。固定前视原片 42，将候选窗改成 5000～7000 毫秒，最后一个断言验证精标起点会被限制到 5000 毫秒。[第 09 章](../课程/09-具身智能.md)解释这一取舍。

## 10 同一个案例换成 Ray Data

先看[第 06A 章](../课程/06A-RayData双阶段视频标注.md)，再对照实验 09 的 `.remote()` 和实验 10 的 `flat_map → map_batches → map_batches`。两个实验使用同一份 [video_sample.py](video_sample.py)。实验 10 用真实 Ray Data 算子、Parquet 读写和两套 CPU 规则，不需要 PyTorch、GPU 或外部模型服务。

首轮特意把第 42 份腕部精标地址留空，再从 Parquet 筛出这一行重跑模型 2。`--plan` 额外打印首轮物理计划与统计。补跑后脚本检查原片、映射与粗标地址没有变化，四个视频 ID 各交付一次。所有文件都在临时目录，退出后清理。这里模拟业务缺项，不模拟节点崩溃。

Ray 2.61.0 本地运行时可能打印关于 MapWorker 构造参数和 Actor 重启的提示。它说明若保存在对象存储的构造参数丢失，Actor 重启可能失败。此实验没有触发进程重启。生产部署应把模型和必要配置保存在可重新访问的版本化存储中，另做故障演练。

## 以后有集群时

只把 04 当作放置探针。示例假设已在可信环境配置好 Jobs 地址与令牌，目标集群有两个可用 Worker 节点。先检查提交目录中没有凭据。其余脚本默认本地运行。

```bash
# 只上传实验目录，探测两个不同的 Ray 节点。
uv run --locked --extra workshop ray job submit --address "$RAY_API_SERVER_ADDRESS" --working-dir lab -- python 04_gang.py --cluster --strategy STRICT_SPREAD --timeout 120
```

确认输出中有两个不同的 node ID。这个探针验证逻辑放置。若追加 `--gpu` 则每份包要求一张逻辑 GPU，仍不能验证 CUDA 算子、互联带宽或显存。集群清单只作概念阅读，详见[第 10 章](../课程/10-集群分层.md)。
