# A3 → SoC 的采集与换算协议

[实验计划](README.md) · [A3 采集操作单](capture.md) · [存储操作单](storage.md)


目标是得到一条可回放的请求时间线。A3 用于定位每段实际访存、计算、依赖和提交开销。限 AI Core 只做计算敏感性测试，HBM 带宽不靠限核模拟，禁止按整段 A3 耗时乘峰值比。

## 1　锁定运行条件

先记录 npu-smi info 与设备映射、每 rank 的 CANN、驱动、torch_npu、vLLM 和 Ascend 插件版本、模型文件哈希、启动参数、绑核/NUMA、图模式、SSD 和文件系统。确认实际加载的 embedding 类、scale 位置、代码路径、TP 分片和是否发生量化重排。官方 TP2、MTP3 作兼容性复现。归因组关闭 MTP 和前缀复用，先验证能跑，再按同设置比较各方案。若必须开启 MTP，单列每步候选数、接受数、废读和每输出 token 字节。

|阶段|样本|比较|
|---|---|---|
|Decode|BS=1，随后 4/8，短长上下文，固定生成长度|每步 ID 可见到 PLE 消费，纯 Decode 与混批分开|
|Prefill|首块和稳态分开，chunk 256/1024/4096/8192，提示 8K/32K/128K|真实 chunk 边界、去重、前块可借时间|
|冷暖与争用|代码、文档、对话，分离训练/验证会话|单请求、连续批、同时 Prefill/Decode，控制 SSD 热态和页缓存|

## 2　采集分轮，避免工具互扰

1. 无 profiler 做固定负载基线，记录实际生成数、端到端指标、物理内存峰值及每次运行的请求顺序。再用 torch_npu profiler 或 vLLM profile 接口抓两 rank 的 CPU/NPU 时间线，保留 trace_view.json、kernel_details.csv、communication.json、api_statistic.csv、step_trace_time 和版本日志。图回放用设备任务关联，必要时另采 eager 定位，不能替代正式图数据。
2. 每个请求/步加关联 ID 和 Host range，配合设备事件标注 id_device、id_host、hash_done、submit、last_complete、pack_done、transfer_done、slot_ready、layer0_start/end、need、consume、lookup_end。need 是消费者排除数据依赖后最早可执行时间，优先在无等待对照或 wait 前的同流事件取值。禁止用阻塞后的消费时间替代。设备与主机时钟做相关校准，保留原始时间和对齐残差。不要逐算子 synchronize。
3. CANN msprof 分轮采同一段，先查本机 msprof --help。按本机支持选择 AI Core Memory、L2Cache、算术利用率与设备 HBM 读写采样。参考 [Ascend 性能调优指南](https://www.hiascend.com/doc_center/source/zh/canncommercial/81RC1/devaids/devtools/profiling/CANN%E5%95%86%E7%94%A8%E7%89%88%208.1.RC1%20%E6%80%A7%E8%83%BD%E8%B0%83%E4%BC%98%E5%B7%A5%E5%85%B7%E7%94%A8%E6%88%B7%E6%8C%87%E5%8D%97%2001.pdf)。记录每列计数域、单位和采样周期。AI Core↔L2、HBM 控制器、分配量和模型静态字节分别存放。缺 HBM 计数就标 unknown，不用分配量或 L2 流量冒充。低频系统采样无法切出百微秒层，独占设备重复回放同形状层组，测空载、冷热 L2 和完整步交叉校验，给出区间。
4. Host 侧另采 CPU 核秒、内存控制器读写、UVA/PCIe、SSD 块层提交完成、QD、实际字节、页缓存和 swap。A3 HBM 看不到全部 Host 访问。统一内存中去掉 A3 专属拷贝，再按真实 DMA、取行、回填和消费者访问补入。异构版按源读、链路、目的写分别记录。
5. 没有 SSD 后端也可先导出真实行号和截止时间，在 Linux 对相同物理布局做时间驱动回放。分阶段从常驻、同步冷读、异步批读、块合并、缓存到跨块预取。保留 miss 分组和最后一个完成事件。先测模拟等待的注入敏感性，再比接入后的原生等待。独立回放不能证明端到端性能。

## 3　分段归因

|段|关心的实际数据|映射到 SoC|
|---|---|---|
|ID → 旁路启动|采样完成、D2H、CPU 排队、hash、地址去重|8 核含 SMT 条件下测开销，留出推理调度线程|
|第 1 层 GDN|各投影、卷积、递归状态和激活读写|Cube、Vec、DDR/HBM 分开|
|第 1 层其余|超连接、门控、选中专家、共享路径、合并|保留依赖和共享权重重用|
|PLE 旁路|code/scale 命中、块读、拷贝、解包、反量化|整批最晚就绪，分离 NPU 与 CPU 开销|
|第 2 层入口|首个真实消费者、等待、融合|检查等待是否移到整图入口|
|其余主干至采样|实际墙钟和总流量|仅用于下个 chunk 窗口、整体吞吐与争用|

按 phase/rank/step 切分，分别报告 Computing、Communication、未重叠 Communication 和 Free。Free 用窗口减计算与通信并集。TP2 跨 rank 时间取依赖最长路径，不能把耗时相加。字节按分片求和、复制按目标实际份数保留，剥离 TP 专用通信和中间拷贝。整图回放不依赖 Python 层名。对照开关 profiler 的扰动，最终性能用无 profiler 样本。

## 4　从字节推到时间

- 计数器有字节则直接用，带宽采样按时间积分。GB/s × µs = 1000 B。区间平均有效带宽 = (读 B + 写 B) / 墙钟 µs / 1000。避免跨流重复累加同一系统采样。把每段原始 A3 流量和映射后的目标流量并排保留。
- 每段 j 计算 DDR 时间 = (读写字节)/(1000 × B_DDR × ηD) µs，HBM 分母为 1000 × B_HBM × ηH。η 独立扫 1/0.8/0.6。有效带宽若已含背景争用就不再扣一次。显式并发模型按时间片约束各流读写之和，分别跑驻留和 SSD 方案。
- 计算时间按真实内核、运算数和可持续算力推导。W4A8C8 描述存储和量化组合，不能直接代入 FP4 峰值；目标 INT8 峰值未知。先分离 Cube、Vec、CPU 和链路，报告计算时间敏感性。A3 限核组复核算法、任务数、频率和访存有无变化。
- 单段可重叠资源先取 max，再与串行情形对照。按图依赖递推 finish(j)=max(前驱完成时间、资源可用时间)+段时长。无需旁路数据时的消费者到达时刻给出 need。Prefill 用实际前块区间，不以整网平均除 40。
- 同步输出每样本 W、ready、need、exposed、主干争用增量、端到端差值。对最短窗口、冷首块和尾部优先归因。先用 A3 的有效带宽在留出样本回推 A3，自校验后再换 SoC 参数。误差大于业务容差时，只给条件区间，不宣称无损。

建议保留 [阶段表头](data/stages.csv) 和 [查表表头](data/lookups.csv)。空白表示待采，不能填零。以同一 request、step、rank 和相位关联时间线。最终用无 profiler 的交替对照和独立会话重复验证。
