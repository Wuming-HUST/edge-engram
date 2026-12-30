# 09 代码改造与采集合同

[计划](execution09.md) · [指南](GUIDE.md) · [09 工作台](round09.html)

**先在隔离副本映射符号。** 下表的内网文件和调用点来自 08 实验方记录，尚未在这个公开仓库核验实际源码。标为“新增”的接口是建议设计。按实际安装版本查找，找不到时记录差异，不按行号盲打补丁。

|位置|改造方法|直接证据|
|---|---|---|
|归档 execution08/o1/a2_o1_runtime.py|在实际 observed、publish、确认、取消、回收处给请求实例和每次前向发唯一票。新增只读 tap，独立维护影子历史|当前 token 来源、提交与作废、16 行、generation、实际执行次数|
|归档 execution08/lead_tools/o1live/a2_o1_bridge.py|在 on_ticket、交付、replay 后 cleanup 周围新增按槽事件池。删除“下一次 D2H 一定保护本槽”的依赖。保留原始同步对照|生产流与消费流、绑定的真实设备地址、事件代次、回收与背压|
|实际 V2 Sampler.__call__、model_runner 输入准备、scheduler/core 的输出处理|找最早可用的本代 token。记录 sample 返回、已有 D2H 发起及完成、CPU 首次读到、下一 replay 输入确认。先记录同一票的发生顺序|区分已提交、已完成、已确认。异步调度下 Host 回调可能晚于下一步 replay|
|worker/v2/aclgraph_utils.py 中 run_fullgraph 或实际回放入口|保留真实图桶，记录 replay 调用前后。事件插在真实使用数据的流，必要时先用图尾保守完成|图命中、stream ID、指针或设备槽索引、wait 与最终读者|
|PLECustom、consume_from_slots 或实际替换位置|保留原 scale、行序、分片和舍入方式。验证原生与替换路径的读次数。旁路不改原生消费|独立读取 16 行、INT8 与 BF16 对照、原生回退次数|
|归档 execution08/lead_tools/run_base_trial.py 和 analyze_base_trial.py|新建 09 适配层，读取 plan.json 并逐项调用单次执行器。实际身份与计划分开采。旧 runner 若只认 D0/D7，需要新增白名单及路径证明|revision、私有文件摘要、实际 argv、热身、设备、已加载代码、原始输出与计数器 delta|

## 1　新增实验臂与开关

建议新建独立模块 `edge09_runtime`，在隔离启动脚本解析 `ENGRAM09_ARM`。未设置时保留原生代码，未知值拒绝启动。只在启动阶段选择分支，禁止 token 热路径反复解析环境变量。以下臂名供新适配层使用，原服务不会识别这些新开关。

|臂|必须执行|不可出现|
|---|---|---|
|D0|原生查表，无实验 hook|任何额外数据通路或逐步审计|
|SYNC|旧全局同步供数，仅必要回归|与关闭框架异步调度混淆|
|SAFE|真实 Host DDR、同步 H2D、设备消费完成后回收|全设备逐步同步，或依赖下一步隐式同步|
|LIFE|原生查表 + 真实 observed 与最小 O1 状态机|搬运和替代消费|
|TAP|原生供数 + 旁路取 Token 和 Hash|SSD 或旁路结果参与模型|
|SHADOW|TAP 加真实旁路 SSD，保持相同 token 来源|模型读取影子结果、主线程等待 I/O|
|EARLY|SAFE 加提前确认本代行号，安全协议相同|预知未来生成、跨代复用未完成数据|
|NATIVE|将当前候选中已定位的 CPU 段下沉原生，其他保持一致|同时换线程数、布局及同步协议|
|DIRECT / MIXED|共享 DDR 直接访问 / 实际冷热拼接|透明回退到完整原表后计作成功|

路径证明至少含运行前签发的配置、实际安装与导入文件摘要、运行后执行计数、图桶、输出与错误。开关为真不足以证明分支可达。所有实验按服务启动的调度模式、深度、TP、BS、图桶分组。08 的 RELEASE_SYNC=0 仅归档参考。禁用每步另开线程并在已提交图后才 record 的失败方案。

## 2　按槽回收，先证明消费结束

复用 [Slot](native/a2_slot.hpp) 的代次与状态校验。该类只管理 Host 状态，不能产生任何设备完成证明。新增 per-slot 的 Host 缓冲、设备缓冲、ready、producer_done、consumer_done 和隔离状态。先保守使用同步 H2D，避免同时改变传输方式。

```text
reserve(request_epoch, forward_step) -> slot, generation
fill correct rows, verify ticket still live
copy to this slot, confirm transfer, publish ready before replay
submit replay with the same immutable slot identity
enqueue done after the last device reader on the consumer stream
poll outstanding generations without blocking the submitter
if both completion proofs match the ticket and no callbacks can write:
    reclaim this generation
else:
    retain or quarantine it
```

- 捕获图若固定了输入地址，轮换 Python 引用不会改变实际指针。可选固定地址槽池加设备端索引，或每槽独立捕获图。索引也要按本代传入、排序并受到保护。小图用交替行模式和代次标记证明真的切槽。
- 在 replay 返回后向同一执行流排入完成事件，仅当已证明覆盖最后读者才有效。跨流消费者须先汇合，或逐流证明。禁止把 API 返回、record 入队、下一次 observed 或 ticket 数量守恒作为消费已完成。完成事件不能跨代抢先重录。
- 复用前只查询对应槽位，池满允许受控背压并记录等待。超时隔离，拒绝再次分配。有晚到 worker、已排队 DMA 或 cancellation 回调时先封闭提交、排空、再回收。没有访问消费者的故障用例要能证明未提交。不要持有 GIL 或槽锁等待依赖该锁的线程。
- 先做正常和故障小图，隔离进程限时。每种故障都核验“注入确实发生、捕获到预期状态、后续安全复用”。timeout 指被安全处理的预期超时，整进程挂起是失败。图内 done 未获支持时保留有证明的图尾事件。仍无法验证时不接管供数。

## 3　提前取 Token 和 CPU Hash

1. 建立 (request_epoch, sequence, logical_step, generation) → token 来源表。先读现有采样与输出处理链的日志，不能假定 Host sampled_confirm 在下一 replay 之前。如果已有不可变 Host token，复用原副本。若已有 CPU 队列太晚，在隔离小图试已采样设备 ID → 有序的独立拷贝 → 锁页环 → 完成事件 → 持久线程。记录额外拷贝对入口的扰动。
2. 通过单生产者有界队列发布值拷贝。禁止发布下一次 replay 会覆写的张量或指针。消费线程检查请求代次且只处理一次。取消和 lookahead 不得写入下一请求历史。影子路径按真实 forward 驱动。终止时未进入 forward 的末 token 不需读行，已预发的任务另记 wasted。
3. 参考 [trace.py](tools/trace.py) 的 rows 递推，在新 C++ 函数中保留参数顺序、乘法宽度、异或和取模语义。使用原提示有效尾两个 ID，短输入按原算子补齐。当前步使用已有历史，随后按 EOS 规则更新。独立 CPU 重算与设备真实 hash 输出逐个 16 元组比较，覆盖重复 EOS、chunk 边界和长输出。离线生成文件不得作为在线 token 输入。
4. 小批 Decode 每票固定 16 个全局 uint32 行号、2048 B Code，按实际需要预分配对齐缓冲。避免每步创建线程、申请临时 tensor、同步日志或持锁等待。若 profiling 显示 Python 占用高，先只下沉 Hash，再单独下沉状态机与打包。保持原舍入和顺序，做 NATIVE 配对。

## 4　接入真实只读旁路

[decode_shadow.hpp](native/decode_shadow.hpp) 是 Linux C++17 参考实现，可嵌入内网 worker。使用 [EdgeLayout](native/edge_layout.hpp) 校验一次 rank 排列。页表为小端 uint32，非小端主机先转换。Code 文件必须是原始全局行顺序的平铺 INT8，路径只读，启动时比对原始权重与文件摘要。每 worker 长驻一个 DecodeShadow 实例。禁止每步打开文件、建索引或 mmap 整表进行假读。

```cpp
// Initialization. Ranks and the layout must outlive the worker.
edge_engram::EdgeLayout layout(ranks.data(), ranks.size(), keep_pages);
edge_engram::DecodeShadow reader(code_path);

// Inside the persistent worker. ids and expected are immutable for this ticket.
edge_engram::DecodeShadow::Codes actual{};
auto count = reader.read(layout, ids, expected, actual);
// Timestamp completion before verification.
bool bytes_ok = (actual == expected);
auto application_bytes = count.pages * 4096ULL;
```

keep_pages 从 sweep.json 的 ddr_pages 读取。expected 取自独立常驻原权重或已核验的本步 Code，不能由同一次 SSD 读生成。读之前准备 oracle 的代价算在队列到完成中，另留 pread 纯时长，严禁把未读取的热行算作已核验冷数据。参考实现以 oracle 初始化热行，去重冷页后串行读并按原位置回填，仅用于旁路。对照 TAP 保持相同的 oracle 准备，另列不含 oracle 的开销。错行、短读、未对齐、O_DIRECT 不支持一律失败，不偷偷改 buffered I/O。绑定和校验不得在推理主线程阻塞。受控上盘先只读压测独立文件，记录实际挂载与后台占用。

后续并行版将去重后的页描述符批量提交给持久 worker 池，每个在途页有独立对齐缓冲。完成后按 16 个原行位置散回，代次相符且最后一页完成才能发布。比较 QD1 与实测 QD 分布，检查排队及主干带宽争用。实际 MIXED 需要紧凑热页池和独立冷行数据，不再依赖完整 expected 或原生回退。保留 scale，按原映射反量化。

## 5　Profiling 与低扰动检查

|轮次|采集内容|目的|
|---|---|---|
|无探针|驱动端按请求读取服务指标，输出 ID 全量核验、路径计数和资源快照|主判定。避免逐步写文件，诊断轮不得混入|
|轻量记录|预分配定长二进制环。主线程、worker 各自写入，记录 TID、流、代次、事件类型与单调 ns，请求后批量导出|每个探针做开关配对。溢出、覆盖和时间回退保留错误。逐步 ITL 必须在真实服务统计位置取值|
|定位轮|对同一异常步和正常步各保留前后 16 步。仅在获准隔离范围内用 perf 调度/采样、运行时 profiler、msprof 设备轨迹|区分运行、等 CPU、阻塞、GC、缺页、拷贝提交、图入口和设备争用。保留原始事件并核对采集扰动|

先采同进程 CPU 时间与墙钟。若墙钟大且 CPU 时间小，结合唤醒到运行、锁及设备同步确认。若 CPU 时间同步增加，取样定位 Hash、解释器、内存分配或拷贝。可用时在单独诊断轮执行以下命令，PID 只指向已核准的隔离 worker。工具权限不足时记录缺口，不更改全机配置。

```bash
perf stat -p "$WORKER_PID" -e task-clock,context-switches,cpu-migrations,page-faults -- sleep 15
perf record -p "$WORKER_PID" -F 99 -g -o "$OUT/worker.perf" -- sleep 15
perf report -i "$OUT/worker.perf" --stdio > "$OUT/worker.txt"
```

设备侧按 [A2 合同](a2.md) 采 t0、entry、pre、post、data、signal、end，Host 补 visible、hash、observed、submit、reclaim。通过 ticket 和流绑定原始记录。先按时钟域内差分，再用带误差的映射对齐。工作台的 Host 读完时间不能替代设备放行。若 trace 显示某一段变长，做单开关反向移除，核对入口、步末和无探针 ITL 是否同时改善。
