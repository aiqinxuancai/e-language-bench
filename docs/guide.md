# 运行指南

[返回首页](../README.md) · [在线排行榜](https://e-language-bench.apptest.dev/) · [维护指南](maintenance.md)

## 准备环境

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

## 采样与复评

单模型使用本地配置和环境变量 `ELANG_BENCH_API_KEY`。也可从[模型配置](../config/models.v3.json)选取一个模型或运行整批。DeepSeek、智谱、Gemini、MiniMax 分别使用 `.temp/` 下的单行凭据文件 `ds-key.txt`、`glm-key.txt`、`gemini-key.txt`、`minimax-key.txt`。MiniMax 使用[国内官方接口](https://platform.minimax.cn/docs/api-reference/text-openai-api)。

OpenAI GPT 系列和 Kimi 在榜单上按模型品牌展示。请求地址、接口标识和凭据文件名由本机配置 `config/local/routes.json` 提供，该文件不纳入版本控制。凭据保存在 `.temp/` 下，文件名可用 `-key.txt` 或对应的路由名结尾。首次运行时，按实际接口替换以下示例值，同一批次续跑时保留原配置。

```json
{
  "gpt": {
    "base_url": "https://api.example.com/v1",
    "provider": "local-route",
    "key_file": "gpt-key.txt"
  },
  "kimi": {
    "base_url": "https://api.example.com",
    "provider": "local-route",
    "key_file": "gateway-kimi.txt"
  }
}
```

```powershell
# 单模型快速模式，54 个样本
py -3.11 scripts/bench.py --samples 1 --run-id quick

# 仅运行 MiniMax-M4，使用 max 档，首次执行将采集 162 份回答
py -3.11 scripts/bench.py --models config/models.v3.json --model minimax-m4 --samples 3 --run-id cal --workers 12

# 仅运行 Kimi K3.2 Flash，使用 max 档，首次执行将采集 162 份回答
py -3.11 scripts/bench.py --models config/models.v3.json --model kimi-k3.2-flash --samples 3 --run-id cal --workers 10

# 11 个模型新批次，目标 1,782 个样本，会产生 API 费用
py -3.11 scripts/bench.py --models config/models.v3.json --samples 3 --run-id new-batch

# 使用已保存的 Kimi 响应补评，完全离线
py -3.11 scripts/bench.py --models config/models.v3.json --model kimi-k3.2-flash --samples 3 --run-id cal --offline

# 仅按本地记录重算评分和报告
py -3.11 -m elang_bench report cal-deepseek-flash --rescore
```

批量编号会附加模型名。搭配 `--models` 使用时，`--model` 忽略大小写并且必须恰好匹配一个模型，实际请求和目录沿用配置中的原名。`--workers` 控制各模型的请求并发，`parallel_cases` 和 `ide_workers` 控制本地评测和 IDE 编译并发。续跑时会核验题库、工具链、题面、请求参数及样本编号。网络或环境故障需要补测，记录不完整时没有综合分。

## 理解得分

| 程序题分项 | 满分 | 计算方式 |
| --- | ---: | --- |
| 功能 | 70 | 基础、边界、对抗用例权重分别为 1、1.5、2。示例不计分 |
| 结构 | 20 | 检查调用图、参数属性、禁用命令或改动范围。无约束时按功能通过率折算 |
| 工程 | 10 | 首次预检 4 分、往返一致 3 分、修改范围 3 分 |

程序题以 IDE 编译为硬门槛。e-packager 的差分结果只作诊断。4 道输出预测题按逐行精确匹配率评分。契约失败和空答计零，同时报告契约合格样本的能力分。每道题的严格通过率是成功样本数除以采样次数，榜单对各题等权平均，并报告题间均值标准误。

## 运行隔离

评测程序采用 Windows Job Object、每用例独立工作目录、最小环境、单进程、256 MB 内存、5 秒单例时限、单链每题 60 秒、64 KB 输出上限以及静态命令检查。未启用 AppContainer 或虚拟机隔离，Job Object 本身不提供网络和文件系统隔离。没有修改 Defender 设置。
