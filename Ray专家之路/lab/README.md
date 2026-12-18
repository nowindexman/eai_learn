# 可选实验

在 `Ray专家之路` 目录执行。使用 uv 管理独立 Python 3.12 环境。01–05 和 09 只依赖 Ray Core，06–08 需要额外安装 Data、PyTorch、Train、Serve 等依赖。全部可以用 CPU 完成。

```bash
# 先选一个文件，首次运行会同步锁定的依赖。
uv run --locked python lab/01_trace.py

# 主线实验只回放示例清单和标注，无需录制文件或模型。
uv run --locked python lab/09_video_refs.py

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
| [09_video_refs](09_video_refs.py) | 两份采集依次复用同一个标注实例，两路候选时间均映射至 4200～6800 毫秒 |

脚本各自启动本地实例，退出后释放。实验 07 在回环地址启用 Dashboard 供 Train 状态查询，需空闲端口。训练与导出产物保留在 `runs/`。实验 06 和 07 分别隔离数据与梯度问题，07 使用固定的两条样本，不读取 06 的临时文件。

## 以后有集群时

只把 04 当作放置探针。示例假设已在可信环境配置好 Jobs 地址与令牌，目标集群有两个可用 Worker 节点。先检查提交目录中没有凭据。其余脚本默认本地运行。

```bash
# 只上传实验目录，探测两个不同的 Ray 节点。
uv run --locked --extra workshop ray job submit --address "$RAY_API_SERVER_ADDRESS" --working-dir lab -- python 04_gang.py --cluster --strategy STRICT_SPREAD --timeout 120
```

确认输出中有两个不同的 node ID。这个探针验证逻辑放置。若追加 `--gpu` 则每份包要求一张逻辑 GPU，仍不能验证 CUDA 算子、互联带宽或显存。集群清单只作概念阅读，详见[第 10 章](../课程/10-集群分层.md)。
