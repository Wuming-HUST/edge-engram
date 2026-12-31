# Edge Engram 11 · 内网 Agent 操作指南

[48–72 小时排期、分支与停止条件](execution11.md) · [核预算和调度切片](cpu11.md) · [分层目标](tiers.md) · [打点位置](implementation09.md) · [交班](handoff.md)

## 1　直接交给 Agent

> 从 AGENTS.md、execution11.md 和 cpu11.md 开始。按已分配窗口和设备串行上卡，留最后 1 h 排空恢复。第一项核对 T8 的物理拓扑和整套服务 cgroup，先用同预算 D0 对 SAFE。把真实采样后的提前出口、原生 reader 和安全槽按 D/E/F 接通，另测 C 的真实消费截止。不能取得时间界仍可做正确性和无探针配对。根据实测分支做 X、G、H、J。无卡先做 L，不重复旧 SSE 或纯旁路扫描。每两小时写进度和下个决定，每六小时出简报，交班附计划、失败记录、SHA 与恢复证明。任何结果都标明实际 CPU 预算、真实读取和实际模型消费范围。

公共仓库只提供计划、离线工具和采集合同，内网 Agent 负责在隔离副本接入实际 vLLM-Ascend、10 的 tap、原生读池及 09 单槽 gate。**本页命令不启动模型或申请资源**。先按第 2 节自测，正式使用独立的持久 OUT。核表与 CPU 采样命令见 [cpu11.md](cpu11.md)。

### 1.1　只生成计划，按结果选择执行

每个目录绑定一个设备、核表、代码版本、worker 数、提示、缓存状态和计时模式。设置 DEVICE 为实际分配的设备标签。以下为 T8、首个固定提示的候选计划。不要将此循环改成无条件上卡。新标签需同步添加到内网 runner 的白名单和真实路径证明中，禁止仅改名称。扩样、T6 和其他配置另建目录并冻结新 seed。

```bash
mkdir "$OUT/plans"
while read -r base test blocks seed; do
  python3 -B tools/round09.py init "$OUT/plans/$base-$test" \
    --device "${DEVICE:?assigned die}" --case fixed01 --blocks "$blocks" \
    --base "$base" --candidate "$test" --seed "$seed"
done <<'PAIRS'
D0 SAFE 4 101
TAP SHADOW 2 102
SAFE EARLY 2 103
D0 EARLY 2 104
EARLY SSD0 2 105
D0 SSD0 2 106
SSD0 SSD_CACHE 2 107
D0 MIXED 2 108
PAIRS
sha256sum "$OUT"/plans/*/plan.json > "$OUT/plans.sha256"
```

报告用第 4 节的方法，单目录示例为下。plan 只保证行序与参数。将核表、warmup、服务启动与请求时间、代次、实际路径、快照、clocks、提示摘要和失败 attempt 独立归档。扩样不能覆盖原输出。

```bash
sha256sum -c "$OUT/plans.sha256"
python3 -B tools/round09.py report "$OUT/d0-safe.json" --platform proxy --paired "$OUT/plans/D0-SAFE"
```

### 1.2　C 的同设备时钟输入

每个完整固定输出请求对一份 [r11_window.csv](data/r11_window.csv)。配同 Token 序、同图拓扑、同消费依赖，保留两次运行 ID。脚本只接受设备上 t0 之后才执行 entry 的路径。其他依赖拓扑先核查 DAG。各 run 可有不同起点，频标必须一致。

|列|要求|
|---|---|
|step / token_index / forward_index|均为整数，前两者从 0 连续，forward_index 为 i+1。第一张票属于过渡。固定输出 256 对应 255 票|
|ref_id / run_id / status / verified|不同运行标识，全表各自唯一。成功 ok。仅在同票 ID、代次、桶、时钟和数据来源独立核对后填 1。缺失行保留并标失败|
|ref_t0 / ref_entry / ref_pre / ref_post / ref_end|预满足参考的实际设备采样后、入口、第一处必要依赖前后和步末原始 ticks。t0…end 为在线同定义的本次记录|
|release_lo / release_hi|本代真实放行前后夹逼，使用在线设备时钟。不能以 record 返回、reader done 或晚到的单个 stamp 充当精确放行。未知两者留空|
|error|放行夹逼之外的总误差上界，单位 ticks。未知留空，不准以 0 占位|

```bash
python3 -B tools/window11.py "$WINDOW_CSV" "$OUT/window.json" --steps 255
```

分 transition、steady、all 和逐票输出，delta_wait 扣预满足开销。slack_min/max 为保守余量，正为早。unknown 或失败返回 2，区间跨零 uncertain 仍需解释。退出 0 只表示数据可计算。跨时钟映射与 Host 各段另用下表。无原始设备放行界不生成假数据。

### 1.3　L/H 小缓存扫描

纯 Decode 复核使用独立 D 轨迹和真实 [边界表](data/boundaries.csv)。每个请求从 step 0 起连续、每组 1 token，全写 decode，轨迹每行均为 D。首步只在输出中单列 transition，正常更新缓存。不得把第一张票伪装成 Prefill。连续实测则使用原 first / next / decode 和 P / D 标记，不传 --decode-only。每个调参集合单独建目录。

```bash
python3 -B tools/cache_sweep.py "$D_TRACE" "$D_BOUNDS" "$OUT/short" \
  --decode-only --kib 0 64 128 256 512 1024 4096 --policies row page decode
python3 -B tools/cache_sweep.py "$PD_TRACE" "$PD_BOUNDS" "$OUT/continuous" \
  --kib 0 64 128 256 512 1024 4096 16384 65536 131072 --policies row page decode
# 仅在已有实测切分点、会话及候选预算后生成容量计划。下例要求 sweep 含 100% 档
python3 -B tools/edge_plan.py "$SWEEP" "$SESSIONS" "$OUT/full.csv" \
  --pct 100 --cache-kib 0 256 512 1024 --strategy row --repeats 2
```

[缓存工作台](cache.html) 读取 cache.json。groups.csv 保存逐组应用页数。仅 Decode 缓存策略也计入 transition；连续轨迹按 decode 更新。动态缓存默认跨请求保温，冷启动按单请求单文件执行。预算指有效载荷，元数据另计。--cache-kib、--cache-mib 与十进制 --cache-mb 互斥。按 [分层协议](tiers.md) 生成 SWEEP、双基线独立验收，禁止用回放产生性能值。

### 1.4　D/F 新增采集与到期分析

每个请求和配置一份 [r10_decode.csv](data/r10_decode.csv)。同表只含普通固定长度 Decode，首步 0，随后连续递增。另存请求清单，绑定版本、场景、设备、试验块、槽数、通知方式、worker、实际并发、缓存状态、归档哈希及校准版本。按请求实例、代次和逻辑前向关联，禁止按时间就近拼接。自然停止与取消按实际发起清单单独复核。

|字段|采集位置|
|---|---|
|step、status|成功填 ok。失败与丢弃保留对应行并写原因，未测字段空白。步骤总数来自独立计划|
|ids_ok、code_ok、bf16_ok|按该票 16 个真实行号、Code、实际槽反量化逐项确认，正确填 1。仅旁路的 bf16_ok 留空。私有原始证据另存|
|pages、read_bytes、direct|本票去重后成功读取的 4 KiB 页数与应用字节。O_DIRECT 确认后填 1。重试、预取浪费、进程与设备计数另列|
|trigger_ns、publish_ns、receive_ns|CPU 首次获得当前有效 Token、行号交给通知通道、接收侧实际看到该票。使用同一 Host 单调时钟，保留对齐设备 t0 的独立记录|
|enqueue_ns、begin_ns、done_ns|入队、worker 接单、必要页全部读完且 Host 行序回填完成。必须覆盖全中组。校验和日志放计时区外|
|signal_ns|仅 consumer 模式，真实设备放行映射到同一时间轴。不能用 record 返回值代替。缺证据时保留原始数据，只分析可用的 Host 段|
|deadline_ns、error_ns|同条件独立 Wref + 对齐后的本票 t0，及差值总误差上界。未知时两项都留空。不能用在线 pre 代替参考|

```bash
python3 -B tools/deadline10.py "$SHADOW10" "$OUT/host.json" --steps 255 --platform proxy --mode shadow --require-reads
# 仅在接通真实消费、设备放行与误差校准后运行
python3 -B tools/deadline10.py "$CONSUMER10" "$OUT/device.json" --steps 255 --platform proxy --mode consumer --require-reads --require-bounds
```

工作台一并导入 09/10 JSON。legacy 与 shadow 只到 Host 完成，consumer 以设备放行为终点。分位仅含有效票。迟到或失败占比的下界为确定迟到加失败，上界为总票数减确定按时，均除以计划票数。无任何时间界时范围为 null。脚本不能证明上传字段的真实性。若有失败或严格选项缺证据，返回 2 并保留诊断 JSON。结构错误看 stderr。全中负对照去掉 --require-reads。退出 0 不代表 SLA 通过。

## 2　准备与自测

在新工作树操作，保留 08 内网补丁。Python 3.10+ 标准库、Node 18+、Linux C++17。预生成 HTML 可直接打开。命令均从仓库根目录执行。

```bash
git clone https://github.com/Wuming-HUST/edge-engram.git
cd edge-engram
set -euo pipefail
OUT="$(mktemp -d "${TMPDIR:-/tmp}/edge11.XXXXXXXX")"
echo "$OUT"
git rev-parse HEAD > "$OUT/revision"
python3 -B -m unittest discover -s tests
python3 -B tests/check.py
node tests/model.js
node tests/cache.js
node tests/edge.js
node tests/diagnosis.js
node tests/round09.js
for name in a2_slot edge_layout; do
  c++ -std=c++17 -Wall -Wextra -Werror -pthread "tests/$name.cpp" -o "$OUT/$name"
  "$OUT/$name"
done
python3 -B tools/demo09.py "$OUT/demo"
```

打开 [round09.html](round09.html)，导入 `$OUT/demo/demo.json`。该文件由 CLI 生成，演示所有视图，不能作为实测。另在支持稀疏文件和 O_DIRECT 的**独立临时目录**验证真实系统调用。测试只新建一个逻辑大小约 19.074 GiB、写入三页的稀疏文件，正常退出自动移除。禁止传入权重文件。

```bash
c++ -std=c++17 -O2 -Wall -Wextra -Werror tests/decode_shadow.cpp -o "$OUT/shadow_test"
"$OUT/shadow_test" "$OUT/fixture.i8"
```

正式运行把 OUT 改为新建的持久化内网路径，写入 revision。定位内网加载文件。以下 ARCHIVE 指 08 归档根，GRAPH 和 SAMPLER 指实际安装路径。另把已核验的 09 gate、在线 sidecar 和运行脚本加入文件列表。脚本只解析 AST，不导入框架，不安装补丁。

```bash
python3 -B tools/map09.py "$OUT/source_map.json" \
  "$ARCHIVE/execution08/o1/a2_o1_runtime.py" \
  "$ARCHIVE/execution08/lead_tools/o1live/a2_o1_bridge.py" \
  "$ARCHIVE/execution08/lead_tools/run_base_trial.py" "$GRAPH" "$SAMPLER"
```

检查输出每项的实际路径、SHA 和 hits（行号、作用域、调用或定义）。匹配仅提供线索，需人工核对动态绑定、流和图捕获。按 [代码方案](implementation09.md) 修改内网隔离副本。公共脚本不会启动模型，也不会替你修改内网源码。

## 3　按需复用 09 采集合同

本节每种 CSV 独立处理。使用 data 中同名模板，表头和列顺序保持一致。报告写入新文件，退出 2 时查看 stderr 或 JSON 的 incomplete，禁止引用上次输出。退出 0 只说明结构及该脚本所检项目通过。每个文件另存服务端请求 ID、版本、设备、实际路径、权重、页表、时钟、原始记录与 CSV 摘要的关联清单。

### A　安全回收小图

[数据模板](data/r09_slots.csv)。每个进程一份，从空池开始，按 reserve 顺序，每张票一行。ticket 全局唯一，slot 为物理槽，generation 从 1 逐代加一。四列 seq 来自同一递增序列器，不能重复。case 分别写 normal、late、cancel、timeout、stale、poison。canary_ok=1 表示验证正确代次与字节，stale_writes 为旧回调实际写入次数。按 09 计划保存额外设备事件与取消证明。TICKETS 从独立调度清单取，不能以已收到行数代替。

```bash
python3 -B tools/round09.py report "$OUT/slots.json" --platform proxy \
  --slots "$OUT/slots.csv" --tickets "${TICKETS:?planned ticket count}"
```

### B / C　提前 Hash 和真实读盘

[数据模板](data/r09_shadow.csv)。一次固定输出请求一份，关联真实 forward 序号，首步 0 为过渡，其后稳态。256 输出常规生成 255 条，512 输出 511 条。先用该固定路径，取消和提前停止另按真实调度清单计数。无有效样本的步也必须保留，status 填 drop、timeout、invalid 等。首步与稳态都参与缺失检查。

|字段|来源|
|---|---|
|status、ids_ok|成功填 ok。当前 token、历史、16 行与真值一致填 1|
|visible_ns、hash_ns、observed_ns|同一 Host 单调时钟，分别为提前路径 token 首次可用、CPU 算完行号、原 observed 路径可读。若退到原输入，visible=observed，禁止伪造提前量|
|enqueue_ns、begin_ns、done_ns|旁路入队、worker 接手、Host 冷行读取和回填完成。包括本任务必要的准备。单独记录 pread 时间|
|pages、read_bytes、bytes_ok、direct|组内去重后实际读页数、成功应用读取字节、冷行核验和真实 O_DIRECT 模式标志。成功写 1。保留独立的页号清单、请求数与块层计数|
|deadline_ns、error_ns|映射到 Host 同一时钟的独立截止点绝对值及总误差上界。无界两项均留空。不得直接填写相对 Wref 或在线 pre|

TAP 从 enqueue_ns 起全部留空。SHADOW 最少一次非零直接读。0% 负对照只检查零读，若作为实读报告提交会被标 incomplete。旁路数据绝不参与模型输出。

```bash
for mode in tap shadow; do
  python3 -B tools/round09.py report "$OUT/$mode.json" --platform proxy \
    --trace "$OUT/$mode.csv" --mode "$mode" --steps 255
done
```

只采到一项时单独执行对应命令。报告中的旁路统计为 Host 端结果。早于参考截止点只能进入后续设备消费验证。

## 4　交叉对照和 512 分段

以下作为第 1 节各对照的独立示例，已生成的同一计划不用再跑。先做同一冻结提示。各时间块内有两种长度和两臂，4 块共 16 次测量。复核单槽事件和路径后先跑单槽。多槽单设计划。若基线尚未恢复，先用 D0/TAP 或 TAP/SHADOW。SAFE/EARLY、D0/LIFE 等使用新目录。正式试验按独立会话另做 [07 配对验收](edge.md)。

```bash
python3 -B tools/round09.py init "$OUT/pair" --base D0 --candidate SAFE \
  --device dieA --case fixed01 --blocks 4 --seed 17
python3 -B tools/round09.py init "$OUT/profile" --base D0 --candidate SAFE \
  --device dieA --case fixed01 --blocks 4 --seed 19 --probe
sha256sum "$OUT"/{pair,profile}/plan.json > "$OUT/frozen.sha256"
```

**此处必须由内网执行器上卡。** 按 plan.json 的 rows 顺序逐项执行。表内预填的身份仅是计划，按实际运行事实独立核对并回写。保持同等热身，首轮冷启动单列。禁止跨 die 拼接、删除失败或择优重排。

- [runs.csv](data/r09_runs.csv) 每次一行，记录实际运行顺序、配置与输出数。status=ok、path_ok=1、ids_ok=1 仅在完整验证后写入。probe 为 0 或 1。两列 SHA-256 对完整输出和前 256 个输出 ID 计算，按原顺序小端 uint32 连续打包。独立 D0 golden 要验证整个 512。itl_count=N−1，itl_sum_ns 为该请求服务端间隔总和，确认无并行污染和计数器重置。
- [steps.csv](data/r09_steps.csv) 仅 probe 轮填写。每个 run 的 step 从 1 到 N−1，1 对应第 1→2 个输出。逐项使用同源服务端间隔的整数 ns，合计与 runs 表允许最多 N ns 舍入差。无法采集时仅报无探针结果，禁止用 Prometheus 均值伪造逐步值。
- 文件格式错误会中止处理。原始证据和失败行一律留存。脚本按配对块输出方向和大小，不给单提示签发统计验收。

```bash
sha256sum -c "$OUT/frozen.sha256"
for mode in pair profile; do
  python3 -B tools/round09.py report "$OUT/$mode.json" --platform proxy --paired "$OUT/$mode"
done
```

## 5　交班与后续工具

[09/10 工作台](round09.html) 多选导入上述各份 JSON。旧 [08 诊断](diagnosis.html) 继续处理 D0–D7、worker/gate 注入与异常步。[时间线及容量](edge.html) 继续使用 edge_report.py 的报告。[计算建模](workbench.html) 单独校准目标芯片。按 [交班模板](handoff.md) 填证据与下一决策。新代码只保留在批准的实验副本及内网归档，检查恢复、服务和未完成票。
