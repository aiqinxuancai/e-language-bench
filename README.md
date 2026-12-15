# E-Language Bench · 易语言模型基准

[在线排行榜](https://e-language-bench.apptest.dev/) · [费用与耗时](https://e-language-bench.apptest.dev/#usage) · [评测方法](https://e-language-bench.apptest.dev/#scoring) · [V3 校准报告](docs/v3-calibration.md) · [设计文档](docs/v3-deep-benchmark-plan.md)

V3 评测模型写出的易语言程序能否在真实 IDE 中编译、运行并给出正确答案。每题先用参考解、等价解和错误变体校验测试本身。网站仅展示当前候选题库的校准结果。

**V3.0 RC** 包含 54 道题，覆盖 8 个维度，每题采样 3 次。评测以易语言 5.95 IDE 的实际编译和运行行为为准。

> [!IMPORTANT]
> 强模型已能通过绝大部分题目，当前数据用于定位难度和区分度问题。新题库将使用独立版本和数据哈希。

## 运行 V3

### 1. 准备环境

使用 Windows、Python 3.11+，评测程序只依赖 Python 标准库。可选的本地文本统计另需分词库。建议在专用、可还原的 Windows 环境中评测模型生成的原生程序。

| 配置项 | 这次校准使用的工具 |
| --- | --- |
| `e_packager`、`template_root` | [e-packager v1.2.31](https://github.com/aiqinxuancai/e-packager/releases/tag/v1.2.31) 和包含 `e-console-exe-new-proj.e` 的模板目录 |
| `blackmoon_x86_dir` | [BlackMoonModernCore](https://github.com/aiqinxuancai/BlackMoonModernCore) v0.0.1 包中的 `adapter` 目录 |
| `eide`、`linker` | 易语言 5.95、核心支持库和静态库、已启用的 AutoLinker 插件、IDE 实际使用的链接器 |
| `autolinker_test` | 支持 `headless-compile` 的 AutoLinkerTest |

本次从 [AutoLinkerP 固定版本](https://github.com/aiqinxuancai/AutoLinkerP/tree/99c51eff75b01f06a1fb761bf5ac933a07348bda) 构建了仅含无头编译入口的启动器。若现有启动器不兼容，可在 Visual Studio x64 开发者 PowerShell 中执行 `py -3.11 scripts/build_headless.py ../AutoLinkerP`。脚本从本地 Git 仓库提取指定版本的两个源文件，生成 `.temp/headless/AutoLinkerTest.exe`，保留原工作树和 IDE 安装。

```powershell
# 首次配置时复制，已有本地配置请先保留。
Copy-Item config/bench.v3.example.json config/bench.json
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
```

编辑本地 `config/bench.json`，填写工具路径。首次运行或更换工具链后执行以下检查，全程无需模型密钥。

```powershell
py -3.11 -m elang_bench conformance
py -3.11 -m elang_bench check
py -3.11 -m elang_bench task-verify
```

`conformance` 生成双链一致性报告。题目的特性必须全部通过相应探针。`check` 会实际编译并运行一个程序。`task-verify` 复验整套题，成功后写入 `results/verified.json`。同一次评测续跑时保留这两份报告及原始响应，避免更换运行身份。

### 2. 采样与复评

单模型使用本地配置和环境变量 `ELANG_BENCH_API_KEY`。批量校准使用 [模型配置](config/models.v3.json) 与 `.temp/` 下的单行凭据文件。DeepSeek、智谱、Gemini 分别使用 `ds-key.txt`、`glm-key.txt`、`gemini-key.txt`。

OpenAI GPT 系列在榜单上按模型品牌展示。请求地址、接口标识和凭据文件名由本机配置 `config/local/routes.json` 提供，该文件不纳入版本控制。首次运行完整批次前，按实际接口替换以下示例值，同一批次续跑时保留原配置。

```json
{
  "gpt": {
    "base_url": "https://api.example.com/v1",
    "provider": "local-route",
    "key_file": "gpt-key.txt"
  }
}
```

```powershell
# 单模型快速模式，54 个样本
py -3.11 scripts/bench.py --samples 1 --run-id quick

# 九个模型完整校准，目标 1,458 个样本，会产生 API 费用
py -3.11 scripts/bench.py --models config/models.v3.json --samples 3 --run-id cal

# 使用已保存的响应补评，完全离线
py -3.11 scripts/bench.py --models config/models.v3.json --samples 3 --run-id cal --offline

# 仅按本地记录重算评分和报告
py -3.11 -m elang_bench report cal-deepseek-flash --rescore
```

批量编号会附加模型名。`--workers` 控制各模型的请求并发，`parallel_cases` 和 `ide_workers` 控制本地评测和 IDE 编译并发。续跑时会核验题库、工具链、题面、请求参数及样本编号。网络或环境故障需要补测，记录不完整时没有综合分。

### 3. 理解得分

| 程序题分项 | 满分 | 计算方式 |
| --- | ---: | --- |
| 功能 | 70 | 基础、边界、对抗用例权重分别为 1、1.5、2。示例不计分 |
| 结构 | 20 | 检查调用图、参数属性、禁用命令或改动范围。无约束时按功能通过率折算 |
| 工程 | 10 | 首次预检 4 分、往返一致 3 分、修改范围 3 分 |

程序题以 IDE 编译为硬门槛。e-packager 的差分结果只作诊断。4 道输出预测题按逐行精确匹配率评分。契约失败和空答计零，同时报告契约合格样本的能力分。每道题的严格通过率是成功样本数除以采样次数，榜单对各题等权平均，并报告题间均值标准误。

**运行隔离**采用 Windows Job Object、每用例独立工作目录、最小环境、单进程、256 MB 内存、5 秒单例时限、单链每题 60 秒、64 KB 输出上限以及静态命令检查。未启用 AppContainer 或虚拟机隔离，Job Object 本身不提供网络和文件系统隔离。没有修改 Defender 设置。

## 费用与耗时

[在线对比](https://e-language-bench.apptest.dev/#usage) 按样本编号分轮展示。每个模型每轮 54 份，三轮合计 162 份。续跑复用的回答只计一次。账户跨批次的消费、失败重试与被覆盖的请求无法分摊到这 1,458 份留存样本。

**整轮费用只对 Gemini 4 Carbon 给出含推理的粗估。** 其他 8 个模型没有可校准的推理用量，九模型总额未知。点击模型可查看仅输入和正文的费用。

| 指标 | 数据来源与计算方式 |
| --- | --- |
| 请求耗时 | 每份保留响应的 `elapsed_ms`，含该请求内的重试与等待。P95 取耗时升序第 ⌈0.95 × 样本数⌉ 个值。累计时长包含并发重叠 |
| 输入与正文 | 重建系统指令和完整题面，对照原请求身份，逐条校验回答摘要并在本地分词。输入和正文分开计数 |
| 文本估价 | 输入和正文各自乘以对应的每百万 token 单价，相加后除以一百万。按未命中缓存计价，DeepSeek 给出闲时和高峰两种结果 |
| 含推理估价 | Carbon 有 26 份回答保留了接口计数，按总量扣除推理和正文得到输入量。另 136 份的输入在本地分词，输出按同模型记录推算 |

Carbon 的输出含推理与正文。对缺少计数且没有重试的 129 份回答，采用 26 份有记录样本的输出速度中位数乘以请求时长，并将结果限制在可见正文量至 16,384 个 token 之间。7 份有重试的回答含等待时间，采用有计数的非空回答的平均输出量。

逐一留出 26 份记录做验证，每次用其余 25 份计算速度中位数，得到单份输出量的平均绝对误差为 691 个 token。样本集中在采样后期，服务速度、网络和请求方式的变化会影响外推，不能用这个误差推断整轮账单的误差范围。

> [!NOTE]
> 实际账单无法从正文还原。详情中的文本估价不含隐藏推理、消息封装、额外请求与折扣。GLM-5.4 借用 GLM-5.3-Flash 词表，GPT 和 Gemini 分别使用 GPT-OSS 20B 与 Gemma 4 E4B 近似计数。DeepSeek 和 GLM-5.3-Flash 使用对应版本的公开词表。

单价取自 2026-12-15 的 [DeepSeek](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、[智谱](https://open.bigmodel.cn/pricing)、[OpenAI](https://developers.openai.com/api/docs/pricing/) 和 [Google](https://ai.google.dev/gemini-api/docs/pricing) 公开定价。网页和公开快照统一以 USD 计价。DeepSeek 和智谱的人民币单价按[当日汇率中间价](https://www.xinhuanet.com/20261215/e380a3a2cc304adaac46324a90b024f5/c.html)折算，1 USD 兑 6.7066 CNY。按原始精度计算费用，最后再按显示精度取舍。维护者更新价格时同步核对 `scripts/export_usage.py` 中的原币单价、定价日、汇率和来源。

### 仅统计已有响应

已有 `results/` 和对应的 `web/public/v3.json` 时，可直接执行以下步骤。首次准备下载公开词表并校验 SHA-256。统计阶段离线运行，无需密钥或 IDE，不会采样、执行回答或重算分数。

```powershell
# 首次准备
py -3.11 -m pip install tokenizers==0.23.3
py -3.11 scripts/export_usage.py --prepare

# 读取已有记录，在网页快照中填入汇总值
py -3.11 scripts/export_usage.py
```

## 开发和发布

- [V3 题库](benchmarks/v3) 包含题面、测试、初始工程、参考解、等价解和变异体。隐藏用例只对模型隐藏，在仓库中公开。
- `scripts/author_v3.py` 用于维护题库。新增题目的期望值使用 `task-verify --task <题号> --generate-expected` 由 IDE 生成，复核后再跑完整门禁。更改题库时另开版本。运行 `py -3.11 scripts/author_v3.py --seed 20261216` 会在 `.temp/drafts/` 中生成独立草案，为 10 道数值题各增加 3 组带种子的隐藏输入。草案须重新生成期望输出并完整复验。
- `src/elang_bench/` 实现采样、编译、运行、评分和报告。运行明细位于 `results/`，构建缓存位于 `.temp/`，两者均由 Git 忽略。
- `web/public/` 只发布筛选后的报告和聚合数据。网站可以用已提交的数据独立构建，无需 IDE 或任何模型凭据。

```powershell
$env:PYTHONPATH = "src"
py -3.11 -m unittest discover -s tests -q

# 已完成 V3 配置时，启用真实编译集成测试
$env:ELANG_BENCH_V3_INTEGRATION = "1"
py -3.11 -m unittest discover -s tests -p test_v3.py -v

# 维护者使用本地 cal-* 结果生成公开快照
py -3.11 scripts/export_v3.py --public
# 先按上节说明准备词表，每次导出新快照后补入用量
py -3.11 scripts/export_usage.py

# Node.js 24，在仓库根目录执行
npm ci
npm run web:build
npm run web:preview -- --port 4198
# 在另一个终端执行
npm run web:smoke
```

构建会重新计算 V3 题库哈希，核对每个榜单条目的样本数、工具链身份、分数、耗时覆盖和文本估价公式。推送到 `main` 后，[部署工作流](.github/workflows/deploy-worker.yml) 通过 Cloudflare Wrangler 发布 Worker。

## 许可

[MIT](LICENSE)
