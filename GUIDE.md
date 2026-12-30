# Edge Engram 09 · 内网 Agent 操作指南

[分层卸载目标与小缓存扫描](tiers.md) · [最小缓存工作台](cache.html)　固定 NPU 主干。09 验证安全供数、提前量与旁路，07 验收净释放。

[实验计划与判断标准](execution09.md) · [代码改造与打点](implementation09.md) · [本轮工作台](round09.html) · [交班](handoff.md) · [08 工具命令](guide08.md)

## 1　直接交给 Agent

> 先读 AGENTS.md、tiers.md、execution09.md、implementation09.md。无设备窗口时按 tiers.md 使用留出轨迹做缓存回放。核对内网 08 归档、允许使用的设备与新窗口。未经新窗口不启服务。保留原服务。在隔离副本先完成三项最小试验，分别是设备按槽回收小图、在线提前取 Token 和 CPU Hash、原生供数同时真实 SSD 旁路。没有安全供数时仍可跑后两项。没有提前点时按原 observed 发起真实旁路。三项都给证据或具体阻塞后再扩大重复。不得用 synthetic、离线回放或全局同步关闭的旧候选替代。按下列命令生成计划，接入私有 runner 后采集。最后交付成功与失败清单、原始索引、诊断 JSON、代码摘要及恢复结果。

## 2　准备与自测

在新工作树操作，保留 08 内网补丁。Python 3.10+ 标准库、Node 18+、Linux C++17。预生成 HTML 可直接打开。命令均从仓库根目录执行。

```bash
git clone https://github.com/Wuming-HUST/edge-engram.git
cd edge-engram
set -euo pipefail
OUT="$(mktemp -d "${TMPDIR:-/tmp}/edge09.XXXXXXXX")"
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

正式运行把 OUT 改为新建的持久化内网路径，写入 revision。定位内网加载文件。以下 ARCHIVE 指 08 归档根，GRAPH 和 SAMPLER 指实际安装路径。脚本只解析 AST，不导入框架，不安装补丁。

```bash
python3 -B tools/map09.py "$OUT/source_map.json" \
  "$ARCHIVE/execution08/o1/a2_o1_runtime.py" \
  "$ARCHIVE/execution08/lead_tools/o1live/a2_o1_bridge.py" \
  "$ARCHIVE/execution08/lead_tools/run_base_trial.py" "$GRAPH" "$SAMPLER"
```

检查输出每项的实际路径、SHA 和 hits（行号、作用域、调用或定义）。匹配仅提供线索，需人工核对动态绑定、流和图捕获。按 [代码方案](implementation09.md) 修改内网隔离副本。公共脚本不会启动模型，也不会替你修改内网源码。

## 3　优先采集三份证据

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

先做同一冻结提示。各时间块内有两种长度和两臂，4 块共 16 次测量。第一组在 A 通过后运行。若 A 尚未通过，先用 D0/TAP 或 TAP/SHADOW。SAFE/EARLY、D0/LIFE 等使用新目录。正式试验按独立会话另做 [07 配对验收](edge.md)。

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

[09 工作台](round09.html) 多选导入上述各份 JSON。旧 [08 诊断](diagnosis.html) 继续处理 D0–D7、worker/gate 注入与异常步。[时间线及容量](edge.html) 继续使用 edge_report.py 的报告。[计算建模](workbench.html) 单独校准目标芯片。按 [交班模板](handoff.md) 填证据与下一决策。新代码只保留在批准的实验副本及内网归档，检查恢复、服务和未完成票。
