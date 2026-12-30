# 工作台使用与限核校准

[分层卸载目标与小缓存扫描](tiers.md) · [最小缓存工作台](cache.html)　固定 NPU 主干。09 验证安全供数、提前量与旁路，07 验收净释放。

**执行版 07**　[单 die 操作单](edge.md) · [容量与在线时间工作台](edge.html) · [设备打点](a2.md)。以下为通用方法，双 rank 示例仅用于 TP2 回归。

[打开离线工作台](workbench.html) · [采集步骤](capture.md) · [阶段空表](data/stages.csv) · [合成示例](data/example.csv)

## 1　先核实核数，再测算力

|组|每逻辑设备 Cube / Vector|启动条件|证据|
|---|---|---|---|
|full|24 / 48 预期|新进程，无额外限核|检查默认资源、每 rank 回读和 profiler|
|limited|4 / 8 申请|另起新进程，同设备、版本、频率、TP 和输入|核对回读、图编译配置、任务分核与算力曲线|

**1:2 是本实验的对照配比。** 物理资源总数、Mix kernel 的局部协作比例、图编译能设置的核数和运行期实际占用是四件事。[Ascend C 子核说明](https://www.hiascend.com/doc_center/source/zh/CANNCommunityEdition/910beta1/API/ascendcopapi/atlasascendc_api_07_0280.html) 同时列出 mix(1,1) 与 mix(1,2)。[TorchAir 控核说明](https://github.com/Ascend/torchair/blob/master/docs/zh/appendix/appendix/core_limit.md) 说明控核由框架启用，实际取决于算子。没有依据将 1:2 推广到所有图或全部硬件。内网自定义算子可能另有 tiling、核间同步和配比约束。

- Eager 使用 [set_device_limit](https://www.hiascend.com/document/detail/en/Pytorch/2610/apiref/customapi/docs/en/custom_APIs/torch_npu/torch_npu-set_device_limit.md) 和 [get_device_limit](https://www.hiascend.com/document/detail/en/Pytorch/2610/apiref/customapi/docs/en/custom_APIs/torch_npu/torch_npu-get_device_limit.md)。每个 worker 先 set_device，再从 tools/core_limit.py 导入 configure，调用一次 configure('limited') 或 configure('full')，发生在模型加载、编译和捕获前。独立脚本设置不会影响另一个服务进程。每个 rank 单独保存回读，任一不匹配均停止使用该档标签。
- [TorchAir GE](https://github.com/Ascend/torchair/blob/master/docs/zh/ascend_ir/features/advanced/limit_cores.md) 在创建 backend 前设置 config.ge_config.aicore_num = "4|8"，检查算子覆盖和 dump 的 _op_aicore_num / _op_vectorcore_num，算子优先于 session。全核用默认值并核验，隔离编译缓存。
- [npugraph_ex](https://github.com/Ascend/torchair/blob/master/docs/zh/npugraph_ex/advanced/limit_cores.md) 文档给出流级 torch.npu.npugraph_ex.scope.limit_core_num(4, 8)，对非 Ascend C 算子不可假设有效。先确认实际是 GE、aclgraph 捕获、npugraph_ex 或 Eager。不要给 vLLM 盲套 GE 配置，尤其检查 Triton、通信、混合调度与图 replay。多流同步风险先在单流最小图验证。
- 用实际 profiler 对齐同形状的纯 Cube、纯 Vector 和 Mix 算子，记录 task type、blockDim、tiling、执行时间和可用的逐核活动。blockDim 是任务划分信息，不能单独证明物理占用。对照 eager、捕获、replay 三段；版本允许时仅在隔离的小图上测非 1:2 组合以定位限制。记录拒绝发生在框架参数校验、编译、tiling 或运行期哪一层，回读成功也不保证每个算子受控。

在装有匹配 torch_npu 的内网环境，从此目录运行。各进程退出后再开下一档。

```bash
python3 tools/core_limit.py full
python3 tools/core_limit.py limited
python3 tools/calibrate.py full --mnk 2048 4096 2048
python3 tools/calibrate.py limited --mnk 2048 4096 2048 --goal "$INT8_GOAL"
```

校准为单设备 Eager INT8 GEMM，先做输出切片校验，再对同步墙钟分组取中位。2MNK / (时长 µs × 10⁶) 为 TOPS。目标仅用于对照；再用真实首层形状、Decode 小 M、Prefill 大 M 和图内实际 kernel 复核。小 M 可能带宽受限。不能按核数线性换算整网，也不能把 TP2 的每 rank 数值当成单设备。目标若指整机，同步窗口内总有效 ops 除以整体墙钟，避免复制工作重复计数。W4A8C8 的不同模块分别建模，Vector 和 BF16 不套 INT8 速率。

## 2　把实测数据送进工作台

1. 先按 [操作单](capture.md) 给每个请求的阶段标界。复制 [阶段表](data/stages.csv)，一行一个互斥语义阶段，禁止同时填汇总层与其内部 kernel。不同分支可以时间重叠。按 run、mode、request、phase、step、rank、chunk 分组。核数配对要求除 run、mode 外其余键相同且对照唯一，换版本或配置用不同 request 标签。默认逐 rank 分析，跨 rank 需要先完成同步和映射。
2. start_ns/end_ns 为同钟整数纳秒，保留字符串精度，最早阶段从 0 绘制。input 从 ID 可用起，embed→gdn→state→hc→moe 是主线，hash→cache→io→ready 是旁路，ple 依赖 moe|ready，随后 rest→head。用 predecessors 的竖线显式写所有依赖，包含同流顺序与必要间隙。没有前驱即从零启动。若截止点与 moe 末端不同，加入标识为 need 的零时长事件并指定主线前驱，ple 改为依赖 need|ready。ready 必须是同表示的就绪点。续块需要把前块可借区间也纳入图。W 与 R 的计算要求存在 input、moe 或 need、ready 三个锚点。
3. stage 为唯一英文标识，kind 为工作台分类。细化第 4 层可用 L4_index、L4_kv，kind 为 qsa，其他可用 gdn、state、hc、moe、comm 等。用逐层链替代 rest 后同步更新 head 前驱。不要以 40 层平均耗时反填。融合核不能精确拆分时保留整体并在 source 中注明。
4. read_B、write_B 是同一计数域的实测字节。counter_domain 标实测域，source 标计数器、回放或估算来源。ops 是实际运算数，unit 选 INT8、BF16、VEC。混合运算应拆段或直接填独立 compute_us。提供对应算力会覆盖 compute_us。固定 CPU、SSD、图外同步等时间记 fixed_us，不能与其他项重复。内存映射后填 ddr_read_B、ddr_write_B、hbm_read_B、hbm_write_B、link_B。不使用的资源显式填 0，未知留空。缺项会阻止相关路径预测，原始时间线仍可读。
5. kernel_scope 填 device 时可通过 prepare.py 将对应导出的 kernel_details.csv 和阶段时间戳对齐，获得区间并集及最长任务。时间戳原点须一致，默认列为 Start Time(us)、Duration(us)，可通过 --start 和 --duration 指定其他微秒列。覆盖包含窗口内该 rank 所有流的任务，不代表归属或纯计算时间。不能可靠识别的阶段需先人工标界。
6. 若只有离散 HBM 采样，按 [采样表](data/hbm.csv) 整理独立回放的非重叠连续区间。同一试次同方向通道先求和，剔除边界采样，使用完整重复数。traffic.py 积分并扣空载后按重复数归一，结果核对 shape 和冷热条件后填阶段表。禁止将系统时间片直接分摊给单个短 kernel。

```bash
python3 tools/traffic.py local-hbm.csv traffic-out.csv
python3 tools/prepare.py local-stages.csv enriched.json --kernel runA 0 kernel_details.csv
node tools/calculate.js enriched.json local-config.json > result.json
node tools/calculate.js data/example.csv > sample-result.json
```

打开工作台导入 local-stages.csv 或 enriched.json。local-config.json 可省略；字段 ddr、hbm、link 为 GB/s，ddrEta、hbmEta 为 (0,1] 效率，int8、bf16、vec 为持续 T/s，io 为整组固定 µs，serial 为布尔值。网页输入仅在内存中，导出文件含当前参数和样本，保留在内网。命令行 result.json 是输出报告，非输入格式。

## 3　识别瓶颈

每段有效带宽为 (读 B + 写 B) / 墙钟 µs / 1000。目标阶段时间为固定项加各独立资源耗时最大值，串行模式改为求和。按前驱最长完成时间推进。此模型不自动推断资源排队、TP 重映射或多流竞争，需显式纳入依赖及实测开销。优先看全核与限核的同阶段时间差，再结合利用率扫描。时间随算力变化明显时检查实际精度与 tiling，随带宽变化明显时核查流量和缓存，二者都不敏感时排查同步、CPU 和 I/O。

鲲鹏侧按 reader 线程采样，先查 perf list 和本机 PMU 支持，按 hash、probe、submit、complete、pack 分别定位。采集前后对照插桩扰动。

```bash
perf stat -t "$READER_TID" -e cycles,instructions,branches,branch-misses,cache-references,cache-misses,context-switches,cpu-migrations -- sleep 10
perf record -g -t "$READER_TID" -o reader.data -- sleep 10
perf report -i reader.data
```

|热点|证据|下一组单变量实验|
|---|---|---|
|Hash 整数运算|cycles/行、IPC、热点反汇编、除法与依赖链|同一批行号比较标量、展开与硬件支持的 SIMD，逐行校验|
|行索引探测|分支 MPKI、L1D/LLC refill、dTLB、访存采样|紧凑元数据、软件预取、分支消除分别测|
|提交与回收|每组系统调用、迁核、IRQ、队列等待|固定 NUMA，先独占物理核再比较 SMT 同胞，分离提交和回收|
|行回填|实际拷贝字节、写带宽、跨 NUMA、缓存行共享|对齐槽位、减少中转、按所有权分区|

通用 cache-misses 不是精确的 L1D/LLC 事件。以设备实际支持的 PMU 为准。任何 CPU 优化必须同时检查整组 P99、主干争用和端到端收益。

## 4　离线再生成

```bash
node tools/calculate.js --build
bash tools/render.sh
node tests/model.js
python3 -B tests/check.py
```

生成页面使用 Node.js、Python 3 与 Pandoc；浏览器直接打开无需服务。--build 会重建空表和合成示例，实测文件请另存。

## 5　实测 SSD 配对

正式 E5 依照 [执行单](next.md) 先独立生成窗口计划与观测，再校验键和 group_digest。原服务采集接口不可用，E2、E6 和限核仅在独立实例或维护窗口执行。不要把演示或缺少 need 锚点的模型时间当作 E2 实测。

```bash
python3 tools/join_windows.py "$OUT/windows.csv" "$OUT/ready.csv" > "$OUT/joined.csv"
node tools/calculate.js --join "$OUT/joined.csv"
```

核验退出码 2 且已输出完整失败行时保留追查，禁止据此验收。工作台第 04 区导入 joined.csv，按实际缺失行数分桶。确定率按 R > W_high，可能率按 R > W_low，分母均为有效组。未知缺失行数单列。中心等待 P99 只用于诊断。连续超窗、积压和 CPU 核秒另按原时间线核算。

**旧表兼容**　仅用于中值排查，不具备计划完整性和区间判定。按 [合流协议](acceptance.md) 归并 rank 后，每消费组填写一条 [join.csv](data/join.csv)。将对应样本计算结果的 projected.W 或实测 observed.W 填入 window_us，分开标注 scenario。status 使用 ok 或具体失败原因。优先使用同钟 ready_relative_us；仅当三个分段串行时留空，回退到 pre_enqueue_us + reader_us + post_reader_us。不要把整批时延重复复制到每一行。工作台第 04 区直接导入该表，或执行 `node tools/calculate.js --join local-join.csv`。重复键拒收，缺时长单列；分位使用最近秩。需另外核查计划请求总数，以发现整行缺失。
