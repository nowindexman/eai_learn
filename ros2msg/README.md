## 一、交互式消息结构学习工具

### [打开 ROS 2 常用消息结构图解](./ROS2常用消息结构图解.html)

[下载配套 ros2-jazzy-lab.mcap 文件](./ros2-jazzy-lab.mcap)

包含以下内容：

- **12 个常用 Topic**
- **28 种 ROS 2 消息类型**
- 60 条模拟消息，全部经过官方解码器验证
- 原始 `.msg` 定义与解码后的数据对照
- 可展开的嵌套字段树
- 每种消息的中文解释和自测题

可以直接通过浏览器离线学习，也可以将配套文件拖入 Foxglove 查看。

---

# 二、ROS 2 常用消息结构全景图

ROS 2 的消息按照功能划分到不同的 Package 中。

```text
ROS 2 Messages
│
├── builtin_interfaces        内置基础类型
│   ├── Time                  时间戳
│   └── Duration              时间间隔
│
├── std_msgs                  标准消息
│   ├── Header                消息头 ★
│   ├── String
│   ├── Bool
│   └── Float64
│
├── geometry_msgs             几何与空间
│   ├── Point                 空间坐标 ★
│   ├── Vector3               三维向量 ★
│   ├── Quaternion            四元数 ★
│   ├── Pose                  位姿 ★
│   ├── PoseStamped           带时间戳的位姿
│   ├── Twist                 运动速度 ★
│   ├── Transform             坐标变换 ★
│   ├── TransformStamped
│   ├── PoseWithCovariance
│   └── TwistWithCovariance
│
├── sensor_msgs               传感器
│   ├── Image                 原始图像 ★
│   ├── CompressedImage       压缩图像 ★
│   ├── CameraInfo            相机标定参数
│   ├── PointCloud2           点云 ★
│   ├── PointField            点云字段定义 ★
│   ├── Imu                   惯性测量 ★
│   ├── LaserScan             激光扫描
│   ├── NavSatFix             卫星定位 ★
│   └── JointState            关节状态 ★
│
├── nav_msgs                  导航
│   ├── Odometry              里程计 ★
│   ├── Path                  路径
│   └── OccupancyGrid         栅格地图
│
├── tf2_msgs                  坐标系
│   └── TFMessage             坐标变换集合 ★
│
└── visualization_msgs        可视化
    ├── Marker
    └── MarkerArray
```

其中标记 ★ 的是我建议优先掌握的类型。

官方源码：[ROS 2 common_interfaces](https://github.com/ros2/common_interfaces/tree/jazzy)

---

# 三、首先掌握 ROS2MSG 的语法

`.msg` 可以理解成一种数据结构定义语言。

## 3.1 基础类型

| ROS 2 类型 | Go 对应类型 | 数据字节数 |
|---|---|---:|
| bool | bool | 1 |
| int8 | int8 | 1 |
| uint8 | uint8 | 1 |
| int16 | int16 | 2 |
| uint16 | uint16 | 2 |
| int32 | int32 | 4 |
| uint32 | uint32 | 4 |
| int64 | int64 | 8 |
| uint64 | uint64 | 8 |
| float32 | float32 | 4 |
| float64 | float64 | 8 |
| string | string | 可变 |
| wstring | 需处理宽字符 | 可变 |

这里的字节数没有计算 CDR 对齐填充。

## 3.2 数组和特殊语法

这些语法在动态解析 Schema 时非常重要。

```text
# 普通字段
float64 speed

# 固定长度数组
float64[9] covariance

# 动态长度数组
float32[] ranges

# 有上限的动态数组
uint8[<=100] data

# 有长度上限的字符串
string<=32 name

# 带默认值的字段
float64 w 1

# 常量定义
uint8 FLOAT32=7

# 嵌套类型
geometry_msgs/Point position

# 嵌套类型数组
geometry_msgs/PoseStamped[] poses
```

尤其注意以下区别：

| 定义 | 含义 | 是否需要读取实际字段数据 |
|---|---|---|
| `float64 w 1` | 默认值为 1 的字段 | 是 |
| `uint8 FLOAT32=7` | 常量 | 否 |
| `float64[9] data` | 固定数组 | 是 |
| `float64[] data` | 动态数组 | 是 |

**常量不占用消息序列化后的数据空间。** 如果把常量当成普通字段进行 CDR 解码，后面的字段偏移就会出错。

[ROS 2 官方消息定义语法](https://design.ros2.org/articles/legacy_interface_definition.html)

---

# 四、最基础的公共结构 Header

这是绝大多数传感器消息都会用到的结构。

## std_msgs/msg/Header

```text
builtin_interfaces/Time stamp
string frame_id
```

其中 `Time` 又是一个嵌套类型。

```text
int32 sec
uint32 nanosec
```

展开以后：

```json
{
  "stamp": {
    "sec": 1797465600,
    "nanosec": 125000000
  },
  "frame_id": "base_link"
}
```

| 字段 | 含义 |
|---|---|
| stamp.sec | 秒 |
| stamp.nanosec | 秒内的纳秒部分 |
| frame_id | 数据所属的参考坐标系 |

### MCAP 中需要特别注意的三个时间

| 时间 | 所在位置 | 含义 |
|---|---|---|
| `header.stamp` | ROS 2 消息内部 | 业务时间，传感器消息通常是采集时间 |
| `publish_time` | MCAP Message | 发布时间 |
| `log_time` | MCAP Message | 记录时间 |

这三个时间可能不同。做多传感器时间同步时，需要确认各自的时间来源、时钟和单位。

---

# 五、几何消息 geometry_msgs

这是后续理解里程计、机器人位姿、坐标变换的基础。

## 5.1 Point —— 空间位置

```text
float64 x
float64 y
float64 z
```

```json
{
  "x": 12.5,
  "y": 3.2,
  "z": 0.0
}
```

表示空间中的一个点。

## 5.2 Vector3 —— 三维向量

```text
float64 x
float64 y
float64 z
```

虽然与 Point 的结构完全一样，但是数学含义不同。

| 类型 | 表示 | 坐标变换 |
|---|---|---|
| Point | 空间位置 | 旋转和平移 |
| Vector3 | 自由向量 | 仅旋转 |

通常用于表示速度、角速度、加速度等。

## 5.3 Quaternion —— 四元数

```text
float64 x 0
float64 y 0
float64 z 0
float64 w 1
```

用于描述三维空间中的旋转姿态。

```json
{
  "x": 0,
  "y": 0,
  "z": 0,
  "w": 1
}
```

这个值表示单位旋转。

注意 ROS 2 的四元数顺序是 **`x, y, z, w`**。

## 5.4 Pose —— 位姿

```text
Point position
Quaternion orientation
```

展开后：

```json
{
  "position": {
    "x": 12.5,
    "y": 1.0,
    "z": 0.0
  },
  "orientation": {
    "x": 0,
    "y": 0,
    "z": 0,
    "w": 1
  }
}
```

可以理解为：

```text
Pose = 位置 + 朝向
```

## 5.5 Twist —— 运动速度

```text
Vector3 linear
Vector3 angular
```

```json
{
  "linear": {
    "x": 2.5,
    "y": 0,
    "z": 0
  },
  "angular": {
    "x": 0,
    "y": 0,
    "z": 0.03
  }
}
```

- linear 表示线速度，单位 m/s。
- angular 表示角速度，单位 rad/s。

[geometry_msgs 官方定义集合](https://github.com/ros2/common_interfaces/tree/jazzy/geometry_msgs/msg)

---

# 六、Odometry —— 最值得研究的嵌套消息

`nav_msgs/msg/Odometry` 是非常典型的多层嵌套结构。

原始定义只有四行。

```text
std_msgs/Header header
string child_frame_id
geometry_msgs/PoseWithCovariance pose
geometry_msgs/TwistWithCovariance twist
```

但完整展开以后：

```text
Odometry
├── header
│   ├── stamp
│   │   ├── sec
│   │   └── nanosec
│   └── frame_id
│
├── child_frame_id
│
├── pose
│   ├── pose
│   │   ├── position
│   │   │   ├── x
│   │   │   ├── y
│   │   │   └── z
│   │   └── orientation
│   │       ├── x
│   │       ├── y
│   │       ├── z
│   │       └── w
│   └── covariance[36]
│
└── twist
    ├── twist
    │   ├── linear
    │   │   ├── x
    │   │   ├── y
    │   │   └── z
    │   └── angular
    │       ├── x
    │       ├── y
    │       └── z
    └── covariance[36]
```

### 为什么存在 pose.pose？

因为外层是 `PoseWithCovariance`。

```text
Pose pose
float64[36] covariance
```

内层才是 `Pose`。

```text
Point position
Quaternion orientation
```

因此实际访问字段时：

| 字段路径 | 业务含义 |
|---|---|
| `header.frame_id` | 位姿参考坐标系 |
| `child_frame_id` | 子坐标系 |
| `pose.pose.position.x` | X 坐标 |
| `pose.pose.orientation.w` | 四元数 W 分量 |
| `twist.twist.linear.x` | X 方向线速度 |
| `twist.twist.angular.z` | Z 轴角速度 |
| `pose.covariance` | 位姿协方差矩阵 |

其中 `covariance[36]` 表示按行展开的 6×6 协方差矩阵，描述位置和旋转估计的不确定性。

[Odometry 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/nav_msgs/msg/Odometry.msg)

---

# 七、sensor_msgs —— 传感器消息重点

## 7.1 Imu 惯性测量

```text
std_msgs/Header header

geometry_msgs/Quaternion orientation
float64[9] orientation_covariance

geometry_msgs/Vector3 angular_velocity
float64[9] angular_velocity_covariance

geometry_msgs/Vector3 linear_acceleration
float64[9] linear_acceleration_covariance
```

| 字段 | 含义 | 单位 |
|---|---|---|
| orientation | 姿态 | 四元数 |
| angular_velocity | 角速度 | rad/s |
| linear_acceleration | 线加速度 | m/s² |
| orientation_covariance | 姿态协方差 | 3×3 |
| angular_velocity_covariance | 角速度协方差 | 3×3 |
| linear_acceleration_covariance | 加速度协方差 | 3×3 |

这里有一个容易忽略的官方约定：

- 协方差矩阵全为 0，表示协方差未知。
- 协方差矩阵第一个元素为 `-1`，表示没有对应的测量估计，应忽略该项。

[Imu 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/sensor_msgs/msg/Imu.msg)

## 7.2 Image 原始图像

```text
std_msgs/Header header
uint32 height
uint32 width
string encoding
uint8 is_bigendian
uint32 step
uint8[] data
```

| 字段 | 示例 | 含义 |
|---|---|---|
| height | 1080 | 图像高度 |
| width | 1920 | 图像宽度 |
| encoding | rgb8 | 像素编码 |
| is_bigendian | 0 | 是否大端序 |
| step | 5760 | 每行实际字节数 |
| data | 字节数组 | 原始像素数据 |

常见像素编码：

| encoding | 含义 |
|---|---|
| rgb8 | RGB 三通道 |
| bgr8 | BGR 三通道 |
| mono8 | 8 位灰度图 |
| rgba8 | 带透明度的 RGB |
| 16UC1 | 单通道 16 位无符号整数 |
| 32FC1 | 单通道 32 位浮点数 |

数据长度计算：

```text
data.length = step × height
```

不能直接假定 `step = width × 每像素字节数`，因为每行可能存在填充。

[Image 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/sensor_msgs/msg/Image.msg)

## 7.3 CompressedImage 压缩图像

```text
std_msgs/Header header
string format
uint8[] data
```

这个结构非常简单。

```text
CompressedImage
├── header
├── format     压缩格式描述
└── data       JPEG / PNG 等压缩数据
```

需要注意，图像的 JPEG、PNG 压缩与 MCAP 的 Zstd、LZ4 压缩属于不同层级。

```text
MCAP 文件
 └── Chunk（Zstd 压缩）
      └── Message（CDR 编码）
           └── CompressedImage
                └── data（JPEG 压缩）
```

这意味着读取图像时可能需要经过多次解码。

## 7.4 PointCloud2 点云 —— 最值得深入学习

这个消息结构非常重要，尤其是自动驾驶和具身智能场景。

```text
std_msgs/Header header

uint32 height
uint32 width

PointField[] fields

bool is_bigendian
uint32 point_step
uint32 row_step

uint8[] data
bool is_dense
```

| 字段 | 含义 |
|---|---|
| height | 点云高度，无组织点云通常为 1 |
| width | 每行点数 |
| fields | 每个点内部的字段布局 |
| is_bigendian | 点数据字节序 |
| point_step | 每个点占用的字节跨度 |
| row_step | 每行占用的字节跨度 |
| data | 点云原始二进制数据 |
| is_dense | 是否不存在无效点 |

### PointField 是什么？

它用于描述一个点内部的数据结构。

```text
string name
uint32 offset
uint8 datatype
uint32 count
```

假设一个点包含 XYZI 四个属性。

| name | offset | datatype | count |
|---|---:|---|---:|
| x | 0 | 7（FLOAT32） | 1 |
| y | 4 | 7（FLOAT32） | 1 |
| z | 8 | 7（FLOAT32） | 1 |
| intensity | 12 | 7（FLOAT32） | 1 |

那么单个点的二进制布局为：

```text
             一个点 16 字节
┌──────────┬──────────┬──────────┬──────────┐
│    x     │    y     │    z     │intensity │
│ float32  │ float32  │ float32  │ float32  │
└──────────┴──────────┴──────────┴──────────┘
0          4          8          12         16
```

如果要读取某个点的某个属性，计算公式为：

```text
offset = row × row_step
       + column × point_step
       + field.offset
```

例如配套文件中第二个点的反射强度：

```text
offset = 0 × 48 + 1 × 16 + 12
       = 28
```

从 `data` 的第 28 字节开始读取 4 个字节。

```text
00 00 28 42
```

按小端 float32 解析得到 `42.0`。

**PointCloud2 的特殊之处在于，它内部还有一套动态数据结构。**

完成 CDR 解码之后，你得到的仍然是 `uint8[] data`，还需要结合 `fields` 进行第二次解析。

[PointCloud2 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/sensor_msgs/msg/PointCloud2.msg) · [PointField 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/sensor_msgs/msg/PointField.msg)

---

# 八、TFMessage —— 坐标系变换

机器人和自动驾驶领域经常会遇到两个 Topic：

```text
/tf
/tf_static
```

常用消息类型都是：

```text
tf2_msgs/msg/TFMessage
```

它的原始定义只有一行。

```text
geometry_msgs/TransformStamped[] transforms
```

展开以后：

```text
TFMessage
└── transforms[]
    ├── header
    │   ├── stamp
    │   └── frame_id
    ├── child_frame_id
    └── transform
        ├── translation
        │   ├── x
        │   ├── y
        │   └── z
        └── rotation
            ├── x
            ├── y
            ├── z
            └── w
```

典型的机器人坐标系树：

```text
map                    全局地图坐标系
 └── odom              里程计坐标系
      └── base_link    车体坐标系
           ├── lidar_link
           ├── camera_link
           │    └── camera_optical_frame
           ├── imu_link
           └── gps_link
```

TF 的作用是描述这些坐标系之间的相对位置和旋转关系。

例如激光雷达采集到一个点，想要将其显示在地图上，就需要结合相应时刻的坐标变换。

[TFMessage 官方定义](https://github.com/ros2/geometry2/blob/jazzy/tf2_msgs/msg/TFMessage.msg) · [TransformStamped 官方定义](https://github.com/ros2/common_interfaces/blob/jazzy/geometry_msgs/msg/TransformStamped.msg)

---

# 九、最后重点理解 ros2msg 在 MCAP 中的存储方式

如果你后续是要开发 MCAP 解析程序，这部分尤其重要。

假设消息类型是：

```text
geometry_msgs/msg/PoseStamped
```

MCAP 中对应的 Schema.data 会包含类似这样的内容：

```text
std_msgs/Header header
Pose pose
================================================================================
MSG: std_msgs/Header
builtin_interfaces/Time stamp
string frame_id
================================================================================
MSG: builtin_interfaces/Time
int32 sec
uint32 nanosec
================================================================================
MSG: geometry_msgs/Pose
Point position
Quaternion orientation
================================================================================
MSG: geometry_msgs/Point
float64 x
float64 y
float64 z
================================================================================
MSG: geometry_msgs/Quaternion
float64 x 0
float64 y 0
float64 z 0
float64 w 1
```

你会发现它包含了根消息定义以及所有依赖的消息定义。

依赖通常使用 **80 个等号加上 `MSG: 类型名称`** 进行分隔。[MCAP ros2msg 官方规范](https://mcap.dev/spec/registry#ros2msg)

通过这些信息，就能够构建完整的类型依赖关系。

```text
PoseStamped
├── Header
│   ├── Time
│   │   ├── int32
│   │   └── uint32
│   └── string
└── Pose
    ├── Point
    │   └── float64 × 3
    └── Quaternion
        └── float64 × 4
```

对于通用解析器，合理的实现思路是：

```text
读取 Schema.data
        ↓
拆分根定义与依赖定义
        ↓
解析字段、数组、常量、默认值
        ↓
解析类型引用关系
        ↓
构建消息类型树
        ↓
缓存类型解析结果
        ↓
根据类型树执行 CDR 反序列化
        ↓
得到结构化数据
```

---

## 十、我建议你的学习优先级

| 优先级 | 消息类型 | 重点掌握 |
|---|---|---|
| P0 | Header、Time | 时间与坐标系 |
| P0 | Point、Vector3、Quaternion | 基础几何结构 |
| P0 | Pose、Twist | 组合类型 |
| P0 | Odometry | 多层嵌套、固定数组 |
| P0 | Imu | 协方差、测量语义 |
| P0 | PointCloud2 | 动态字段、二进制二次解析 |
| P0 | Image、CompressedImage | 字节数组、图像编码 |
| P1 | TFMessage | 嵌套结构体数组、坐标变换 |
| P1 | JointState | 多个数组按下标关联 |
| P1 | NavSatFix | 经纬度、定位状态 |
| P1 | CameraInfo | 相机标定、矩阵 |
| P2 | Path、OccupancyGrid | 路径和地图结构 |

**如果从软件开发和系统架构的角度学习，我最建议你彻底吃透三个消息：`Odometry`、`PointCloud2`、`TFMessage`。**

它们分别覆盖了深层结构体嵌套、动态二进制布局和嵌套结构体数组这三类重要问题。掌握以后，再学习其他 ROS 2 消息会轻松很多。
