# 08 历史命令与自测

当前任务从 [09 指南](GUIDE.md) 开始。以下仅在复用旧工具和对照时参考。

**本轮先回答一个问题：为什么 DDR Reader 的数据在消费前已就绪，生成却明显变慢？** 先做同设备的两臂对照，定位在哪一步推迟了下一张图。同时准备独立的 SSD 热点页评估，不重复旧的分组对账。

[专项实验设计](execution08.md) · [进度](README.md) · [诊断工作台](diagnosis.html) · [容量与时间线](edge.html) · [07 验收协议](edge.md)

## 1　交给内网 Agent 的指令

> 阅读 AGENTS.md 和执行版 08。在隔离副本固定单 die、TP1、BS1、关闭 MTP 和前缀复用，先验证变长请求的历史状态、输出 ID、开关与图命中。复用 07 已跑通的同步对照。执行 D0/D7 随机反序块，复现差距后执行 D0–D7 消融。分别解释预置固定成本和在线增量，最大的增量须反向移除复测。独立小图通过后再试 O2-v2，切勿直接重试 O2-v1。没有设备窗口时先完成适配、自测和分页准备。每阶段提交证据与失败记录，不用缺失值推测性能。最后分别给出主干和读取两条时间线、首个异常段及下一项能改变决策的实验。

## 2　拉取与自检

在新的工作副本中运行。已有内网补丁时先保留它们，另建工作树对照。以下命令均在仓库根目录运行。只需 Python 3.10+ 标准库、Node 18+ 和 C++17 编译器。打开已有 HTML 无需 Pandoc。

```bash
git clone https://github.com/Wuming-HUST/edge-engram.git
cd edge-engram
set -euo pipefail
OUT="$(mktemp -d "${TMPDIR:-/tmp}/edge08.XXXXXXXX")"
printf '测试输出 %s\n' "$OUT"
git rev-parse HEAD > "$OUT/revision"
python3 -B -m unittest discover -s tests
python3 -B tests/check.py
node tests/model.js
node tests/edge.js
node tests/diagnosis.js
c++ -std=c++17 -Wall -Wextra -Werror -pthread tests/a2_slot.cpp -o "$OUT/slot"
"$OUT/slot"
c++ -std=c++17 -Wall -Wextra -Werror tests/edge_layout.cpp -o "$OUT/layout"
"$OUT/layout"
python3 -B tools/demo08.py "$OUT/demo"
```

本机双击 `diagnosis.html`。默认演示消融、提前阻塞、延迟放行和异常步。可以多选导入 `$OUT/demo` 根目录的 JSON，切换查看。演示数据只用于检查工具。正式实验把 OUT 换成新的持久化内网目录，保留 revision 和启动清单。

## 3　第一次上卡只做最小对照

先执行 [正确性和资源检查](execution08.md)。下列命令生成实验清单与空表，不会启动模型。device 填同一设备的匿名标识，case 绑定提示、权重、采样、热身策略、图桶和资源设置。每次使用新输出目录。

```bash
python3 -B tools/diagnose.py init "$OUT/base" --mode baseline \
  --case short256 --device dieA --blocks 4 --tokens 256 --seed 17
```

按 plan.csv 文件顺序执行。四个块共八次测量。每块内 D0、D7 各一次，下一块用相反顺序。两臂同样预热，另记冷启动。让内网 runner 从运行事实独立填写 results.csv，已有标识也要核实，不能直接复制预期值当证据。

|字段|填写方法|
|---|---|
|run、case、device、arm、delay_us、position|对应 plan.csv 的运行、场景、实际设备、实际路径、计划档位和块内实际顺序。不能换设备后沿用原标签|
|status|成功写 ok。失败写 timeout、bad_ids、wrong_path 等。后续未跑的行可留空|
|ids_ok、path_ok|逐 token ID 正确且长度一致填 1。确认对应补丁、执行次数和消费者生效才将 path_ok 填 1。其他情况填 0|
|probe|无采集基线和消融填 0，单独注入诊断填 1|
|output_tokens、itl_count、itl_sum_ns|实际输出个数、服务端有效间隔数、间隔总和的整数 ns。固定 256 输出须有 255 个间隔。确认仅一个完成请求，计数器未重置，sum 若为秒先乘 10⁹ 后取整|
|signal_error_ns|仅注入填写。该 run 内实际放行相对 t0 的已校准误差上界，取各稳态步上界最大值。无依据不能填 0|

```bash
python3 -B tools/diagnose.py report "$OUT/base.json" --platform proxy \
  --plan "$OUT/base/plan.csv" --results "$OUT/base/results.csv"
```

若完整 D7 退化可复现，进入消融。若不能，先检查设备时段、热身、路径与图桶。四块只用于方向检查，正式结论另做会话级确认。失败或缺失会返回 2，若生成 JSON 则保留原因并禁止输出瀑布图。格式错误时看 stderr。不得覆盖旧结果。

## 4　消融、异常步与注入

```bash
python3 -B tools/diagnose.py init "$OUT/ab" --mode ablation \
  --case short256 --device dieA --blocks 4
# 按 execution08.md 的 D0–D7 定义接入并采完 32 次无探针测量后再运行
python3 -B tools/diagnose.py report "$OUT/ab.json" --platform proxy \
  --plan "$OUT/ab/plan.csv" --results "$OUT/ab/results.csv"
```

时间线独立采集。复用 [edge_flow.csv](data/edge_flow.csv) 和 [字段说明](edge.md)。按 run、request、arm、phase、step 去重。每段为同一时域的整数 ns，缺字段留空。只有设备 tick 时先用 07 的标称换算模式，不能直接当 ns 填进 08。以下阈值为 20 ms 的排查示例，按场景预注册。

```bash
python3 -B tools/diagnose.py report "$OUT/tails.json" --platform proxy \
  --flow "${FLOW:?calibrated edge_flow.csv}" --tail-us 20000
python3 -B tools/edge_report.py "$OUT/timeline.json" --platform proxy \
  --flow "$FLOW" --min-sessions 2
```

在诊断页找异常 run 和 step，再在 edge.html 打开 timeline.json 复查同一步。少于三个同请求正常步时不排序可疑段。未采到的字段和缺失步单独登记，工具无法自动证明整条时间线完整。

**仅在小图门禁通过后执行**。worker 与 gate 各用独立 case，单独跑一套 0～1000 µs 计划。每档一次完整请求，按同一设置逐步延迟；先用独立单步试验证明因果。给未跑的档位留失败记录。

```bash
for mode in worker gate; do
  python3 -B tools/diagnose.py init "$OUT/$mode" --mode "$mode" \
    --case "short256-$mode" --device dieA --blocks 4
done
# 采完后，每个目录放一份 events.csv，使用 edge_flow.csv 表头
for mode in worker gate; do
  python3 -B tools/diagnose.py report "$OUT/$mode.json" --platform proxy \
    --plan "$OUT/$mode/plan.csv" --results "$OUT/$mode/results.csv" \
    --flow "$OUT/$mode/events.csv"
done
```

events.csv 的 arm 与 run 和计划对应。首个生成前向即过渡步用 transition/0，稳态用 decode/1…254。每 run 仅一个请求。稳态必须记录 t0、entry、pre、post、data、signal、end。输出 ITL 仍含过渡间隔，交班时另报稳态。实际放行无法界定时只提交时间线和失败原因，不能拿 Host 计划时间代替设备信号。

## 5　独立开展 SSD 页表分析

先准备训练与评估各自的真实有序行号、实际分组和来源清单，见 [分组协议](validation.md)。两个集合按来源会话分离，禁止长文切片泄漏。只有 Prefill 时只运行 control、hot，保留其余策略为待测。

```bash
policies=(control hot decode bundle)  # 只有 Prefill 时改为 (control hot)
sweeps=()
for policy in "${policies[@]}"; do
  python3 -B tools/tier_sweep.py "$TRAIN" "$TRAIN_BOUNDS" "$EVAL" "$EVAL_BOUNDS" \
    "$OUT/$policy" --policy "$policy" --seed 17
  "$OUT/layout" "$OUT/$policy/page_rank.u32le"
  sweeps+=("$OUT/$policy/sweep.json")
done
python3 -B tools/diagnose.py report "$OUT/layouts.json" --platform proxy \
  --sweep "${sweeps[@]}"
```

有训练集的逐组超窗下界后再加 deadline，见 [策略定义](execution08.md)。旧 JSON 缺少摘要，使用新版重算。至少换三组预注册种子，并检查按业务、按请求等权和总量加权是否一致。由同一份布局结果生成 [容量矩阵](edge.md)，不要把预测页数写入实测列。

## 6　报告如何交接

|文件|打开方式|回答的问题|
|---|---|---|
|base、ab、worker、gate、tails、layouts 的 JSON|diagnosis.html|差距在哪里、能否重叠、优先复查哪一步、哪种策略适合上卡|
|timeline.json、07 配对容量报告|edge.html|同一步的执行时间与容量入围档|
|真实阶段 CSV|workbench.html|目标资源映射及敏感性|

每次按以下格式交班，未完成项填 unknown。日志与绝对时延留内网。

- 结论 / 证据范围 / 首个失败条件 / 是否可进入下一阶段。
- 版本、设备、运行顺序、热身、有效与失败分母、命令、原始事件入口。
- D7 相对 D0 的差距、最大相邻增量、反向移除结果、入口和等待如何变化。
- DDR 优化、SSD 读量和容量验收分表报告。注明实机、代理、回放或合成。
- 归档补丁与恢复记录，列出下一项可证伪实验。运行记录模板见 [handoff.md](handoff.md)。
