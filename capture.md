# A3 采集操作单 · 把计算、访存与等待分开

**执行版 07**　[单 die 操作单](edge.md) · [容量与在线时间工作台](edge.html) · [设备打点](a2.md)。以下为通用方法，双 rank 示例仅用于 TP2 回归。

[总体方案](README.md) / [映射协议](profiling.md) / [存储操作单](storage.md)

**交付两个时间**。① 同一批次从当前 ID 就绪到第二层第一次需要行的墙钟窗口 W。② 不含 PLE 的主干各段设备执行、独立计算需求及读写量。前者决定 SSD 截止时间，后者用于重建目标窗口。两者都不能用整网耗时除以 40。

## 1　按轮采，始终保留同一批请求的 ID 与边界

|轮次|操作和输出|检查|
|---|---|---|
|R0 无采集|TP2 固定镜像与权重，先复现原配置，再建 MTP 关闭、前缀复用关闭的对照组。预热到图捕获完成。保存 token IDs、实际生成数、请求到达、逐 token 返回、TTFT/TPOT、tok/s、峰值内存|每轮相同调度形状、采样和输出长度。MTP 无法关闭则单列验证批，不能混入单 token|
|R1 时间线|两 rank 采一小段纯 Decode，另采首块、续块及混批。保留 trace_view.json、kernel_details.csv、communication.json、api_statistic.csv、step_trace_time 和 worker 日志|首轮无栈，另抓 1 个有栈片段定位。整图以设备 stream/task 及关联 ID 为准|
|R2 读写|msprof 采设备 HBM 读、写和时间戳，另轮 task-based Memory、L2Cache。同步采进程 CPU、Host DDR、链路|同设备无其他任务。每个指标记录计数域、单位和时间粒度，避免把 L2 访问当 HBM|
|R3 计算|相同形状单独采 ArithmeticUtilization、PipeUtilization，或本机支持的等价指标。分离 Cube、Vector、标量、MTE 与通信|从实际 kernel 确认精度、矩阵尺寸、反量化和融合。各流水可重叠，不把占用率求和|
|R4 单段回放|首层 GDN、超连接、router/专家、PLE gather、反量化分别回放。按 R1 的 shape、stride、dtype、有效专家和地址分布生成输入|在热态和轮换大工作集下对照；独立回放和原图分别报告|
|R5 无采集复验|相同输入交替运行驻留和异步方案，测 CPU/DDR 争用、尾延迟与吞吐|最终 SLA 不使用带 profiler 的延迟|

起步建议 BS 1/4/8，已有上下文 2K/32K，固定生成 256；Prefill 提示 8K/32K，chunk 256/1024/4096。先做 BS1、2K 和 8K 首块，再扩展。计数轮重复 3 次，定位轮只取短段。P99 用独立长跑，按请求聚类给置信区间；样本太少不报 P99.9。

## 2　怎么抓

在内网已有的 A3 启动命令追加以下参数，使用每轮独立、各 worker 可写的目录。保留已有模型配置，限制调试端口访问。以下按 [vLLM-Ascend 服务采集指南](https://docs.vllm.ai/projects/ascend/en/main/developer_guide/performance_and_debug/service_profiling_guide.html) 的接口；先核对内网版本。

```bash
--profiler-config '{"profiler":"torch","torch_profiler_dir":"/data/prof/r1","torch_profiler_with_stack":false}'
```

预热完成后在同一运行环境执行。下例是接口烟测，完整批次用固定回放程序替换 curl，结果写到新目录。服务端 trace 位于上面的目录。

```bash
export BASE_URL=http://127.0.0.1:8080
MODEL=$(curl -fsS "$BASE_URL/v1/models" | python3 -c 'import sys,json;print(json.load(sys.stdin)["data"][0]["id"])')
bash tools/profile.sh r1-smoke curl -fsS "$BASE_URL/v1/completions" \
  -H 'Content-Type: application/json' \
  -d "{\"model\":\"$MODEL\",\"prompt\":\"Write a merge sort in Python\",\"temperature\":0,\"max_tokens\":32}"
```

脚本记录设备、版本、存储和开始/结束状态，调用 POST /start_profile，退出时 POST /stop_profile。需要有栈片段时单独使用 POST /start_profile，JSON 为 `{"profiler_kwargs":{"with_stack":true}}`，结束后 POST /stop_profile。确认两 rank 均输出且文件已落盘。不要与 msprof 同时附加。

R2/R3 先用 `npu-smi info` 定位每个 worker 在当前 PID 命名空间中的 PID。仅需设备时间线时可用 `msprof --dynamic=on --pid="$PID" --output="$OUT"`，交互输入 start，运行固定请求，再 stop、quit。若该版本 attach 不支持指定 PMU，使用启动式采集包住前台单段回放进程，不能假定 attach 默认有 HBM。示例中 REPLAY 是内网已准备的前台回放可执行文件，不是本项目提供的模型实现。

```bash
msprof --help | grep -E 'hardware-mem|aic-metrics|aic-mode|ai-core|dynamic'
msprof --output="$OUT/hbm" --sys-hardware-mem=on --sys-hardware-mem-freq=100 "$REPLAY"
for metric in Memory L2Cache ArithmeticUtilization PipeUtilization; do
  msprof --output="$OUT/$metric" --ai-core=on --aic-mode=task-based --aic-metrics="$metric" "$REPLAY"
done
```

仅选本机 help 支持的指标和频率，若要求 --application 则按本机帮助指定同一命令。保留 PROF_* 及导出的 DB/CSV。按 [MindStudio DB 字段说明](https://www.hiascend.com/en-sg/document/detail/en/mindstudio/2620/TITools/msProf/docs/en/user_guide/profile_data_file_references_db.md) 核对 HBM 带宽方向、通道、时间基准和 B/s。可先用 `sqlite3 "$DB" '.tables'` 和 `sqlite3 "$DB" '.schema HBM'` 检查版本。缺表、缺方向或权限不足一律留空。另开终端抓 `pidstat -t -u -w -p "$PID" 1`、`iostat -x 1`、`vmstat 1`，Host DDR 使用本机内存控制器 PMU 的读写字节事件，先核对 perf list 和每事件字节数。RSS、分配峰值、PCIe 吞吐均不能代替 DDR 流量。

## 3　在哪儿打点

|锚点|记录内容|对照算法|
|---|---|---|
|t0|设备生成当前 ID 的完成事件，Prefill 为输入可提交|另记 Host 可见延迟，不能把 D2H 当空闲|
|t1、t2|设备首层首个任务开始、末个必要结果完成|分别报 t2−t1 和分流任务并集，GDN、MoE 分开|
|need|无旁路等待时第 2 层取行或融合的最早可执行点|在消费流 wait 之前记录事件，使用常驻组对齐相同消费语义|
|submit、last、ready|第一个缺失块提交、最后一个必要块完成、行槽可消费|记录 hash、合并、gather、scale、跨池搬运。全命中也打点|
|end|该步最后一次必要同步或输出|识别被转移到 step 开头或结尾的等待|

CPU 用单调时钟，设备用同流 event，跨时钟用 trace 关联并记录误差；整图内部无法打点时在独立对照图标定，标明估算。Host range 只覆盖提交，不代表执行。每条样本写 [stages.csv](data/stages.csv)、[lookups.csv](data/lookups.csv)，使用相同的 run/request/step/rank/chunk 键。

## 4　由读写量复算窗口

1. 100 Hz 每 10 ms 一点，不能切出短于采样周期的单层。让目标段连续回放至少 2 s，记录重复数 N，剔除预热及不完整边界。读和写各按通道积分 `Σ(BW_i × Δt_i)`，扣同长度空载后除 N，负值说明噪声过大。区分全设备汇总和通道，避免重复。对比热态、轮换地址、整步总量；回放无法还原原图的部分标区间。
2. 每段列出 HBM 读/写 MB、L2 命中、Host 读/写、有效 GB/s、形状、实际 ops、Cube/Vec 忙时和墙钟。TP2 分片合并一次、复制按目标映射，剥离 HCCL。保留计算、通信、未重叠通信、空闲四项，使用时间区间并集。
3. 单算子用实际 ops/可持续算力估算计算项，混合精度分开；目标缺对应低精度内核时给上下界。 DDR 时间 µs = (读 MB+写 MB)×1000/(B_DDR×η_D)，HBM 分母改 B_HBM×η_H。按依赖图求最长路径，只有独立资源才能取 max。带宽利用率分别扫描 100/80/60%，两池独立，B 为对应池的峰值 GB/s，仅在内网计算时传入。先做 A3 留出样本回推再换 SoC，不能把 A3 上的 wall 时间直接当纯计算项。
4. 每 token 算 W=need−t0，暴露=max(0,ready−need)。直接在成对样本上取分位；另报竞争导致的主干延长。若误差覆盖 SSD 余量，标为尚不能判断。
