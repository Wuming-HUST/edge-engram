# 11 · 推理到底占用多少物理核

[实验排期和分支](execution11.md) · [Agent 指南](GUIDE.md) · [CPU 工具](tools/cpu11.py) · [调度转换](tools/sched11.py)

**目标 SoC 总共 8 个物理核、16 个逻辑 CPU。** 10 的 4 worker 只说明读线程池宽度。未给服务整组 CPU 时间、每线程调度切片或有效核集，历史实际物理核数为 unknown。不要从 workerCPU 的每票中位数乘吞吐，也不要把 16 个任意逻辑 CPU 当作 8 对 SMT。

## 1　先冻结整套服务的预算

使用 Linux 宿主可核验的物理拓扑。A3 只仿照核数和 SMT 形状，不能仿出目标核的 IPC、内存系统和功耗。核表须来自同一台机器、同一次启动。虚机只暴露 vCPU 时标为虚拟拓扑，缺 SMT2 时用 8C8T 降级并标注，不能用 16 个独立核冒充。所有臂用相同物理核、NUMA 内存策略、die、配额、线程池设置和服务参数。

|代号|服务上限|只改变什么|何时执行|
|---|---|---|---|
|T8|8C16T，8 对同核兄弟|CPU 共用同一池，不给 reader 额外配核|所有主对照，从进程启动前就限核|
|T6|6C12T，T8 中固定 6 对|为 OS、Agent 和应用留下 2 个核的情景假设|D0 和最佳安全候选必测。预留不代表真正独占|
|S8|8C8T，原 8 核各留一线程|测 SMT 资源敏感性|T8 有排队、P99 增大或有剩余时间|
|S4|4C8T，原 4 对|找下限|仅 T6 已满足业务条件后选做|
|拆池|仍限 T8 或 T6|将 reader 限同池 1 或 2 个完整核，主干用余下核|只有共池存在可复现争用时。总核数不变，比较共池和拆池|

整组含 API、模板/分词、调度器、引擎、所有 worker、运行时线程、Host Hash、轮询、拷贝、缓存、读盘、sidecar 及其子进程。UI、客户端压测器和纯外部观察器另计，不能把实际服务代码挪出去。若目标也在本机跑客户端，追加同预算共置对照。内核 IRQ、softirq、kworker、系统代理与其他任务在池内外分别采样，未能归属则不给整机结论。试验 cgroup 不能包含旧服务或别人的任务。

### 准备核表

先核验隔离资源清单、cpuset、内存节点和 NPU/NVMe 局部性。以下 POOL 是管理员分配且允许使用的同 NUMA 在线逻辑核交集，不能由空闲率猜。工具只读，不设置或扩展权限。

```bash
lscpu -e=CPU,NODE,SOCKET,CORE,ONLINE > "$OUT/topology.txt"
cat /proc/self/status | grep -E 'Cpus_allowed_list|Mems_allowed_list'
python3 -B tools/cpu11.py plan "$OUT/T8.json" --pool "${POOL:?approved CPU list}" --cores 8 --smt 2
python3 -B tools/cpu11.py plan "$OUT/T6.json" --pool "$POOL" --cores 6 --smt 2
python3 -B tools/cpu11.py plan "$OUT/S8.json" --pool "$POOL" --cores 8 --smt 1
cat "$OUT/T8.json"
```

按 core_cpus_list（兼容 thread_siblings_list）去重，选择排序靠前的完整核组。人工核对 groups、socket、NUMA、在线状态和授权范围。若 POOL 含不完整核组，S8 要改用 T8.json 的 mask 生成，保证物理核完全相同。检查 SMT 同胞上的外部负载。保留拓扑文件、计划 SHA、CPU 频率/温度、OMP/MKL/OpenBLAS 和框架绑核变量。T8 凑不齐时报告可用档位，禁止自行跨 NUMA 拼接。

由内网启动器在**已有授权的隔离环境**中给本试验专用 cgroup v2 配置计划 mask（如隔离容器启动参数 --cpuset-cpus），然后启动整套服务。sidecar 也放入相同的专用父组。不可修改共享容器、全局 SMT 或其他任务。cpu.max 只约束带宽，taskset 可能被框架重绑，均不能单独证明物理范围。记录祖先 cpu.max 和 cpu.stat 差分、cpuset.mems.effective、cpu.pressure、memory.events，若上级另限额、其他负载共享配额或发生节流，另分层。cgroup v1 或缺可见宿主拓扑时可保留诊断，等价约束未经验证就写 unknown。

### 量测和交叉检查

CG 指专用服务组在宿主上的真实路径。核查 /proc/PID/cgroup、所有下级 cgroup.threads 与 /proc/PID/task/TID/status 的 Cpus_allowed_list，进程树和独立 sidecar 清单逐一对账。启动后、请求中、结束时查线程，记录短命线程和新子进程。采样期间监测组迁移、cpuset、配额、设备或拓扑变化。只要有服务线程出组、跨界或不明，标 resources 非 ok，保留失败证据。快照仅核对两端，不证明全程受限或独占。

```bash
python3 -B tools/cpu11.py snap "${CG:?dedicated cgroup}" "$OUT/T8.json" "$OUT/begin.json"
# 内网 runner 同步执行一个完整请求或固定连续负载，结束后服务仍在
python3 -B tools/cpu11.py snap "$CG" "$OUT/T8.json" "$OUT/end.json"
python3 -B tools/cpu11.py report "$OUT/begin.json" "$OUT/end.json" "$OUT/usage.json"
```

以上命令用于预检或长时间段。正式接口在同一常驻采集进程预先导入 tools/cpu11.py，调用 snapshot(Path(CG), layout) 两次并保存，再调 report(begin,end)。禁止逐 token 拉起 Python。分别测启动、热身后空闲、整请求、连续稳态。若有同钟服务端标记，按真实开始、首 token、末 token 切片；客户端首包只作辅证。短 Prefill 可同负载多次累积。报告原始整组 CPU 秒、墙钟和 CPU ms/输出 token，Prefill 另报 CPU ms/千输入 token。空闲轮单列，不擅自扣除轮询成本。

|问题|计算和读法|
|---|---|
|最多允许跑几个核|计划和有效集合都核实，按 sibling 组计数。8C16T 是上限|
|累计用了多少 CPU|Δusage_usec / 1e6 为逻辑 CPU 秒，除以墙钟秒得平均逻辑 CPU 当量。包括子 cgroup，不重复累加父子|
|实际跑过几个核|调度切片中出现的物理核并集 touched_physical，迁移会抬高这个数|
|同时用了几个核|每核把兄弟线程 on-CPU 区间取并集，所有核并集时长之和除以墙钟得 avg_physical。按墙钟加权求 P95/P99、瞬时峰值、满核时间占比。检查 peak_logical、SMT 同时运行时间占比|
|是否吃紧|同时看 runnable 等待、PSI、节流、SMT 竞争、主线程被抢占、服务尾延迟和能耗。核占用不等于算力利用率。只有 1 个繁忙核心也可能卡主线程|

例子：100 ms 内，核 A 的两个兄弟各跑满前 50 ms，核 B 只跑后 50 ms。触达 2 个物理核，峰值和平均都为 1 个物理核，平均逻辑 CPU 当量 1.5。无调度记录时只报预算和逻辑当量，**不能除以 2 推算物理核**。

### 物理占用还原

独立诊断轮使用获准的 sched_switch 采集或平台已有调度导出。限本试验资源与时间范围，禁止为追踪修改全局权限。确认时钟 CLOCK_MONOTONIC、无丢事件、起止边界完整，按实际所属关系和 TID 生命周期过滤。用 [r11_oncpu.csv](data/r11_oncpu.csv) 每行写一段调入至调出区间，含 tid、逻辑 cpu、start_ns、end_ns。跨边界会裁剪。按 TID 区分 engine 主线程、Hash、reader、API 等再归因，不能把各角色物理核数直接相加。

对固定线程的诊断服务，可在开始与结束时各执行一次下列命令，配合线程创建和退出记录核查。若独立进程不在清单内，修正分组并重测。

```bash
find "$CG" -name cgroup.threads -exec cat {} + | sort -nu > "$OUT/tids.begin"
# 诊断窗口结束后写入单独的 tids.end，核对全程成员后设 TIDS 指向清单
```

若已有该池完整的 perf 调度档，且全窗口固定 TID 集合，可用以下转换。用 perf 采集时须选单调钟、仅 sched:sched_switch，采集区间前后留空。TIDS 是本服务所有 TID 的空白分隔清单，从专属组及所有子组导出，验证整个区间无增删和复用。仅在允许记录该核池调度事件时使用，原始档留内网。若动态线程有变化改用按生命周期筛过的 CSV。

```bash
perf script -i "$PERF" --ns -F cpu,time,event,trace > "$OUT/switch.txt"
python3 -B tools/sched11.py "$OUT/begin.json" "$OUT/end.json" "$TIDS" "$OUT/switch.txt" "$OUT/oncpu.csv"
python3 -B tools/cpu11.py report "$OUT/begin.json" "$OUT/end.json" "$OUT/physical.json" --oncpu "$OUT/oncpu.csv"
```

转换器严格要求每个 CPU 都有窗口前后事件，事件连续，拒绝未识别格式。空闲核没有边界时扩展记录或用独立起止调度快照，不能补假行。核对 perf 丢失计数及 stderr。工具检查 CPU/TID 重叠、越界和 trace_minus_accounted_ns。调度逻辑时长与同窗 usage 的差超过 max(总 usage 的 5%, 2 ms) 则 report 写 accounting_alert 并返回 2，先查窗口、漏线程、IRQ 和时钟，暂停引用物理统计。此阈值仅为诊断筛查，差小也需独立完整性证据。未提供切片时 observed_slices 为 null。带追踪轮与无追踪性能轮分开。

内核接口参考：[CPU 拓扑](https://www.kernel.org/doc/Documentation/ABI/stable/sysfs-devices-system-cpu) · [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)
