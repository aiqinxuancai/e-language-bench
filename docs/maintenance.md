# 维护指南

[返回首页](../README.md) · [在线排行榜](https://e-language-bench.apptest.dev/) · [运行指南](guide.md)

## 主榜耗时和估费

[在线排行榜](https://e-language-bench.apptest.dev/) 展示每个模型原有 162 份回答的单次请求耗时中位数，以及三轮回答的含推理估算费用（USD）。耗时包括客户端等待与该次请求内的重试。费用不含失败尝试和其他批次，实际扣费以服务商账单为准。

| 模型 | 本次估算依据 |
| --- | --- |
| Kimi K3.2 Flash | 采用三轮 162 份接口计数和 [Kimi 公开单价](https://www.kimi.com/en/blog/kimi-k3-2-flash)。每百万 token 普通输入 0.30 美元、缓存命中 0.006 美元、含推理输出 1.20 美元。138 份提供缓存明细，其余 24 份按普通输入估算 |
| MiniMax-M4 | 按三轮 162 份回答各自的输入、缓存命中和含推理输出计数计算。采用[国内公开单价](https://platform.minimax.cn/docs/pricing/overview)，每百万 token 普通输入 5 元、缓存读取 0.30 元、输出 20 元 |
| DeepSeek、两款 GLM、三款 GPT | 独立补测一轮 54 题，按接口计数和公开单价计算一轮费用，再乘以 3。保留原榜成绩和耗时 |
| Gemini 4 Carbon | 沿用原有 26 份计数与同模型请求耗时的粗估 |
| Gemini 4 Neon、Hydrogen | 缺少计数，显示「—」 |

每次新评测都要记录请求起始时间、耗时、重试、输入、输出、缓存命中、推理和总 token 数，保留接口未提供的字段为空。流式响应也要收集最终用量。输出计数已含推理，命中缓存的输入单独计价。详见[基准记录要求](v3-deep-benchmark-plan.md#61-用量耗时和估费记录要求)。

原榜单价取自 2026-12-15 的 [DeepSeek](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)、[智谱](https://open.bigmodel.cn/pricing)、[OpenAI](https://developers.openai.com/api/docs/pricing/) 和 [Google](https://ai.google.dev/gemini-api/docs/pricing) 公开定价。2026-12-16 加入 MiniMax-M4。网页和公开快照统一以 USD 计价，所有人民币单价沿用 [2026-12-15 汇率中间价](https://www.xinhuanet.com/20261215/e380a3a2cc304adaac46324a90b024f5/c.html)折算，1 USD 兑 6.7066 CNY。按原始精度计算费用，最后再按显示精度取舍。维护者更新价格时同步核对 `scripts/export_usage.py` 中的原币单价、定价日、汇率和来源。

### 仅统计已有响应

当前榜单使用本地 `meter-v3-` 前缀的独立测量记录。后续报告有完整用量时省略 `--meter-prefix`，直接按评分批次的全部接口计数估价。

已有 `results/` 和对应的 `web/public/v3.json` 时，可直接执行以下步骤。首次准备下载公开词表并校验 SHA-256。统计阶段离线运行，无需密钥或 IDE，不会采样、执行回答或重算分数。

```powershell
# 首次准备
py -3.11 -m pip install tokenizers==0.23.3
py -3.11 scripts/export_usage.py --prepare

# 读取已有记录，在网页快照中填入汇总值
py -3.11 scripts/export_usage.py --meter-prefix meter-v3-
```

## 开发和发布

- [V3 题库](../benchmarks/v3) 包含题面、测试、初始工程、参考解、等价解和变异体。隐藏用例只对模型隐藏，在仓库中公开。
- `scripts/author_v3.py` 用于维护题库。新增题目的期望值使用 `task-verify --task <题号> --generate-expected` 由 IDE 生成，复核后再跑完整门禁。更改题库时另开版本。运行 `py -3.11 scripts/author_v3.py --seed 20261216` 会在 `.temp/drafts/` 中生成独立草案，为 10 道数值题各增加 3 组带种子的隐藏输入。草案须重新生成期望输出并完整复验。
- `src/elang_bench/` 实现采样、编译、运行、评分和报告。运行明细位于 `results/`，构建缓存位于 `.temp/`，两者均由 Git 忽略。
- `web/public/` 只发布筛选后的报告和聚合数据。网站可以用已提交的数据独立构建，无需 IDE 或任何模型凭据。

更换 AutoLinker 后，依次运行 `conformance`、`check` 和 `task-verify`。重新生成探针报告前，系统会把配套的旧报告和题库验证记录按报告哈希保存到 `results/toolchains/`。续跑仍须使用该批次原有工具链。合并历史成绩时，导出脚本和网站构建会核对每个模型的工具链哈希。只有 AutoLinker 插件版本和探针耗时可以不同，其余工具、探针定义、输出、退出码和状态都须一致。公开的[双链报告](../web/public/conformance.json)包含各版本的实测结果。

```powershell
$env:PYTHONPATH = "src"
py -3.11 -m unittest discover -s tests -q

# 已完成 V3 配置时，启用真实编译集成测试
$env:ELANG_BENCH_V3_INTEGRATION = "1"
py -3.11 -m unittest discover -s tests -p test_v3.py -v

# 维护者使用本地 cal-* 结果生成公开快照
py -3.11 scripts/export_v3.py --public
# 先按[上文说明](#仅统计已有响应)准备词表，每次导出新快照后补入用量
py -3.11 scripts/export_usage.py --meter-prefix meter-v3-

# Node.js 24，在仓库根目录执行
npm ci
npm run web:build
npm run web:preview -- --port 4198
# 在另一个终端执行
npm run web:smoke
```

构建会重新计算 V3 题库哈希，核对每个榜单条目的样本数、工具链身份、分数、耗时覆盖和文本估价公式。推送到 `main` 后，[部署工作流](../.github/workflows/deploy-worker.yml) 通过 Cloudflare Wrangler 发布 Worker。
