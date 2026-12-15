# E-Language Bench · 易语言模型基准

[在线排行榜](https://e-language-bench.apptest.dev/) · [评测方法](https://e-language-bench.apptest.dev/#scoring) · [V3 校准报告](docs/v3-calibration.md) · [设计文档](docs/v3-deep-benchmark-plan.md)

V3 评测模型写出的易语言程序能否在真实 IDE 中编译、运行并给出正确答案。每题先用参考解、等价解和错误变体校验测试本身。榜单保留不同版本，跨版本的分数不直接比较。

| 版本 | 题库与采样 | 计分依据 |
| --- | --- | --- |
| **V3.0 RC · 校准** | 54 题，8 个维度，每题 3 次 | 易语言 5.95 IDE 的程序行为、结构约束和工程规范 |
| V2 · 归档 | 20 题，每题 1 次 | e-packager 1.2.7 编译、格式和静态断言 |

> [!IMPORTANT]
> V3 处于校准期。强模型已能通过绝大部分题目，当前数据用于定位难度和区分度问题。新题库将使用独立版本和数据哈希。

## 运行 V3

### 1. 准备环境

使用 Windows、Python 3.11+，Python 端只依赖标准库。建议在专用、可还原的 Windows 环境中评测模型生成的原生程序。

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

单模型使用本地配置和环境变量 `ELANG_BENCH_API_KEY`。批量校准使用 [模型配置](config/models.v3.json) 与 `.temp/` 下的单行凭据文件。按供应商分别使用 `ds-key.txt`、`glm-key.txt`、`aihub-key.txt`、`gemini-key.txt`。凭据文件绑定到对应接口，程序拒绝跨站转发。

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

# Node.js 24，在仓库根目录执行
npm ci
npm run web:build
npm run web:preview -- --port 4198
# 在另一个终端执行
npm run web:smoke
```

构建会重新计算 V3 题库哈希，核对每个榜单条目的样本数、工具链身份和分数。推送到 `main` 后，[部署工作流](.github/workflows/deploy-worker.yml) 通过 Cloudflare Wrangler 发布 Worker。

## 复现 V2

V2 保留 [原配置](config/bench.example.json)、[冻结题库](benchmarks/v2) 和旧评分器。使用 [e-packager v1.2.7](https://github.com/aiqinxuancai/e-packager/releases/tag/v1.2.7)，将配置另存为 `config/local/v2.json` 并填写本机路径，再执行 `py -3.11 scripts/bench.py config/local/v2.json --check` 和 `py -3.11 scripts/bench.py config/local/v2.json`。V2 不执行生成的 EXE。旧版集成测试使用环境变量 `ELANG_BENCH_INTEGRATION=1`，要求默认配置指向 V2。

## 许可

[MIT](LICENSE)
