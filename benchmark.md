# 边端引擎与冷读测试　02

[采集操作单](capture.md) · [回放结果](data/bench.txt) · [实验计划](index.html)

## 1　历史框架调研（已归档，不执行 CPU 整模对照）

A3 的 vLLM-Ascend 用于采集设备时间线、真实 token 和访存数据。边端实验独立验证加载器、ID 可见时刻、异步读和消费者，不把 vLLM 的 TP2、调度和 Host UVA 当作边端前提。

|检查项|llama.cpp|Strata|
|---|---|---|
|固定代码版本|[c0d851d](https://github.com/ggml-org/llama.cpp/tree/c0d851d55b9342d1901bf65512dc97f1d2494f7c)|[464a7bd](https://github.com/Niko1221/Strata/tree/464a7bde8c67caf98a65a971fa8bc9856720941c)|
|Qwen4 接入点|[qwen4exp.cpp](https://github.com/ggml-org/llama.cpp/blob/c0d851d55b9342d1901bf65512dc97f1d2494f7c/src/models/qwen4exp.cpp#L1768-L1786) 生成行号，ggml_get_rows 取行。第 236 行标 TENSOR_READ_LAZY|[q4_main.cpp](https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/q4lite/q4_main.cpp#L711-L759) 按专家后剩余 RAM 决定表的驻留|
|对照组|[--lazy-mode off/on/auto](https://github.com/ggml-org/llama.cpp/blob/c0d851d55b9342d1901bf65512dc97f1d2494f7c/common/arg.cpp#L2795-L2805)，auto 门槛 4 GiB，lazy 依赖映射。固定其他加载配置，记录实际文件驻留与 major faults|专用 q4-lite 的 --ple-io direct/mmap/ram/auto。ram 尝试锁页，失败可能回退。显式选模式并保存日志|
|缓存与 I/O|页缓存由 OS 管理，按需访问未必产生磁盘读。该开关无法指定独立行缓存容量|[PleIoOptions](https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/include/strata/kernels/ngram.hpp#L168-L181) 默认 2²⁰ 行、256 在途上限；[Linux 实现](https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/platform/direct_file.cpp#L301-L357) 用多线程 O_DIRECT + pread，线程实际并发另测|
|适合本项目|做可移植的 GGUF 驻留和 mmap 基线，抓取行号|借鉴独立 reader、行缓存、并发和 [统计点](https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/kernels/ngram.cpp#L1329-L1334)，扩展整组完成时间和截止点|

[通用 generate](https://github.com/Niko1221/Strata/blob/464a7bde8c67caf98a65a971fa8bc9856720941c/engine/src/program/generate.cpp#L4537-L4540) 有 --ple-row-cache、--ple-inflight、--ple-delay-us，所查 q4-lite 参数解析没有同等入口，不能用 direct 代指零缓存。需要在实际二进制确认或通过独立回放控制。llama.cpp 有 ggml-cann 目录，不足以证明 Qwen4 在目标 NPU 上算子完整；Strata 也未在该 SoC 验证。首轮不移植完整引擎。同一框架内做同权重 A/B，跨框架比较归一化行号与字节，不能把 GGUF 和 W4A8C8 的 tok/s 差归因于 SSD。

## 2　已经完成的真实输入实验

输入为 [HumanEval](https://github.com/openai/human-eval/tree/master/data) 的 164 条 prompt 和 [GSM8K](https://github.com/openai/grade-school-math/tree/master/grade_school_math/data) 的 1319 条 test question，按文件顺序，分别空缓存开始。仅分词，不执行评测代码。使用 Eco-Tech tokenizer-compat 和第 9 分片头后 280 B 的乘数、偏移和词表大小，按 [参考寻址](https://github.com/huggingface/transformers/blob/f49b28caecaa62d8ada68f639d06aad8b2aea7b6/src/transformers/models/qwen4_moe/modeling_qwen4_moe.py#L850-L901) 处理 EOS 与历史，未加对话模板。尚需对照内网实际 ngram_ids。

**实验 A　按 token 顺序访问，测复用。** 每行 128 B，scale 常驻，行 LRU 只计 payload。4 KiB 内 32 行，按需只缓存目标行。输入都是提示词，逐 token 是模拟的访问顺序，不代表生成阶段。

|跨请求共享行缓存|HumanEval 行命中 / token 全中|GSM8K 行命中 / token 全中|
|---|---:|---:|
|1 MB|44.07% / 35.14%|18.14% / 8.76%|
|16 MB|59.14% / 49.26%|37.28% / 23.35%|
|128 MB|59.21% / 49.31%|46.33% / 31.66%|
|2 GB|59.21% / 49.31%|46.33% / 31.66%|
|2 GB，每请求清空|27.17% / 20.68%|8.10% / 4.51%|

128 MB 下 23,266 个代码 token 中，7,150 个缺 16 行，4,567 个缺 8 行；80,752 个数学 token 中，30,679 个缺 16 行，22,907 个缺 8 行。两组去重行分别只占 19.44、88.76 MB，所以扩大到 2 GB 没有增益。全组冷读仍占 30.73% 和 37.99%，大小为 8 和 16 的批次要优先测。不要以独立行概率预测尾延迟。

**实验 B　按请求做 Prefill 块内去重。** chunk 上限 4096，不跨请求合块，先查缓存再批量回填。对比每 token 提交的估计唯一 4 KiB 块数。

|负载|无行缓存，块内合并|128 MB 行缓存，块内合并|减少|
|---|---:|---:|---:|
|HumanEval|11.650|6.526|44.0%|
|GSM8K|14.703|8.586|41.6%|

这说明行缓存有减少请求数的潜力。结果未测 SSD、实际系统页缓存、模型计算和端到端时延。两组语料的样本短且同域，无法判定 128 MB 足够。

## 3　实际 SSD 怎么测

**两个实验分开**。先在目标候选 SSD 上测无计算的整组请求服务时间。随后用 [A3 换算窗口](capture.md) 驱动定时回放，并加入 DDR 竞争。以每组最后一个必要块返回作为完成，另测行槽就绪、消费和端到端。

|实验轴|控制方法|应报告|
|---|---|---|
|数据源|上述两组 + 长文档 LongBench 的 Qasper、MultiFieldQA-zh + SWE-bench Verified 的实际仓库上下文与工具返回。后两类待采。另录实际模型输出 token，按请求保持历史|样本数、模板、长度、阶段、去重、前缀复用与跨域切换|
|冷度|新请求清用户缓存；跨请求共享；完全重复热请求；代码→文档→代码；间隔 0/10/100/1000 ms 后首组；另造稀有行 1/8/16 个的控制组|区分首次访问、容量淘汰、OS 页缓存、盘空闲唤醒；direct 只绕过文件页缓存，不能证明 NAND 冷|
|存储|DDR 常驻、mmap、直接读无缓存、直接读+行缓存、直接读+块缓存。行缓存 1/16/128/512/2000 MB，实际 RSS 和索引另计|主机提交、块层请求、读放大、CPU 核秒、页错误、内存峰值|
|并行|Decode 1 token 组，单组 1/2/4/8/16 个缺失块；Prefill 256/1024/4096 token；分别扫 worker 1/4/8/16，另测并发 Prefill 干扰|实际 QD、整组 P50/P95/P99、最后块完成、超窗比例、最大连续超窗、最慢请求|
|验收|同 trace 交替 A/B。每个尾部桶给样本量；目标至少 1 万组再看 P99，独立请求分层复测|按 100/80/60% DDR 和独立 HBM 利用率求暴露，单列首块 TTFT、稳态 Prefill、Decode TPOT|

**决策规则**。先试 direct + 块内合并。若同负载端到端满足评审容差且 SSD 有余量，优先零行缓存。若吞吐受 IOPS 限制，选满足目标的最小缓存。若主要是首次稀有行的尾延迟，增加 LRU 容量无助于消除首次请求，优先测 8/16 路并行、抢占 Prefill 队列、提前发读和空闲唤醒。若 ready 早于 need 但主干变慢，转查 DMA 与 DDR 争用。不得仅凭行命中率判定无损。

## 4　可运行工具

在 edge-engram 目录执行。公网准备仅下载输入、分词器和 280 B 参数，校验 SHA256；可将生成的 trace 拷到隔离 Linux。Python 3.12 + tokenizers 0.22.2 已跑通地址实验。

```bash
python3 -m venv /tmp/ple-env
source /tmp/ple-env/bin/activate
python3 -m pip install tokenizers==0.22.2
bash tools/bench.sh /tmp/ple-data
# 有本地 checkpoint 后，准备新的平铺文件，需额外约 20.48 GB
python3 tools/pack.py "$MODEL_DIR" "$SSD_DIR/ple.i8"
# Linux，表必须实际写满，支持 4 KiB direct
python3 tools/replay.py /tmp/ple-data/he.trace --table "$SSD_DIR/ple.i8" --workers 16 --cache-mb 0 --chunk 4096 > cold.csv
python3 tools/replay.py /tmp/ple-data/he.trace --table "$SSD_DIR/ple.i8" --workers 16 --cache-mb 128 --chunk 4096 > tier.csv
# 实际生成请求 JSONL，每行含 prompt_ids 和 generated_ids 数组，非 MTP，最后采样 token 不再前向
python3 tools/trace.py ids requests.jsonl requests.trace --assets /tmp/ple-data
python3 tools/replay.py requests.trace --table "$SSD_DIR/ple.i8" --workers 8 --cache-mb 128 --chunk 1024 > requests.csv
```

trace 每行是请求序号、P/D、16 个行号。stderr 摘要字段见 [bench.txt](data/bench.txt)，其中 chunk 大小需按命令补录。CSV 的 submit_to_last_us 含 Python 调度和块复制，lookup_us 还含缓存管理，不含 NPU、scale 和传输。工具使用线程池 + preadv，默认 Linux O_DIRECT，--buffered 为页缓存对照。Python 对象额外占内存，worker 数不等于设备 QD。当前是同步逐组回放原型，没有模拟真实到达间隔、混合排队、io_uring 或逐请求计算重叠。正式 SSD 结论还需用块层时间戳、原生实现及同机 DDR 对照复核。打包和 direct 路径尚未在目标盘实测。
