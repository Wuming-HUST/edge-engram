# Edge Engram 10 · 内网 Agent 操作指南

[本轮计划及 09 评审](execution10.md) · [最小 DDR 目标](tiers.md) · [代码改造与打点](implementation09.md) · [逐票工作台](round09.html) · [交班](handoff.md)

## 1　直接交给 Agent

> 读取 AGENTS.md、tiers.md 和 execution10.md。先核对 09 的会话分母与两次旁路首步/稳态，不重跑已完成的单槽冒烟。固定 NPU 主干，停止 CPU 整模对照。新授权窗口内，在隔离实例沿用已核验的单槽 gate，同时安排消费截止校准和提前触发、真实跨槽与 SSD 反量化正确性、原生持久队列对照。无窗口可做复算、开发、自测和缓存回放。缺时钟界仍测每段时延，禁止用整个 ITL 推算可隐藏时间。先交每项最小产物或具体阻塞，按最小 DDR 与业务收益作决策。

### 1.1　旧数据先复算

以下示例统一在仓库根目录运行。首次使用先做第 2 节。正式 OUT 为仓库外新建的内网目录。QD1、QD4 变量指向已有的 [09 格式](data/r09_shadow.csv) 真实旁路记录，若只有 JSON 摘要则回到逐票原始文件。不要从分位数生成假记录。

```bash
python3 -B tools/deadline10.py "$QD1" "$OUT/q1.json" --steps 255 --platform proxy --mode legacy --require-reads
python3 -B tools/deadline10.py "$QD4" "$OUT/q4.json" --steps 255 --platform proxy --mode legacy --require-reads
```

分别记录 all、transition、steady 的有效票数、enqueue_done 分位数和最慢票号。归档中 step 0 属于 Prefill→Decode 过渡。P50 取中位数，P95/P99 使用最近秩。确认每次只有一个被测请求，warmup、重试和掉票按原始清单单列。旧记录缺 publish 到接收的时间，不能反填。

### 1.2　新增采集与到期分析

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

### 1.3　当班产物

独立执行下方第 4 节 D0/SAFE 的正式计划及带探针分段。第 3 节为 09 兼容工具，按新增证据需求使用。原生串行、2 和 4 worker 各冻结 TAP/SHADOW 同条件对照，独立目录。延迟注入命令见 [08 工具](guide08.md)。真实分组回放、缓存策略和最终计划用 [tiers.md](tiers.md)。旧输出不得冒充新测量。

## 2　准备与自测

在新工作树操作，保留 08 内网补丁。Python 3.10+ 标准库、Node 18+、Linux C++17。预生成 HTML 可直接打开。命令均从仓库根目录执行。

```bash
git clone https://github.com/Wuming-HUST/edge-engram.git
cd edge-engram
set -euo pipefail
OUT="$(mktemp -d "${TMPDIR:-/tmp}/edge10.XXXXXXXX")"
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

先做同一冻结提示。各时间块内有两种长度和两臂，4 块共 16 次测量。复核单槽事件和路径后先跑单槽。多槽单设计划。若基线尚未恢复，先用 D0/TAP 或 TAP/SHADOW。SAFE/EARLY、D0/LIFE 等使用新目录。正式试验按独立会话另做 [07 配对验收](edge.md)。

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
