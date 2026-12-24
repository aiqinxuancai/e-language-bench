<div align="center">

# E-Language Bench

**易语言模型基准**：让模型写易语言，用真实 IDE 编译、运行并核对答案。

<a href="https://e-language-bench.apptest.dev/"><img src="docs/assets/leaderboard.svg" width="100%" alt="在线排行榜：e-language-bench.apptest.dev"></a>

### [查看在线排行榜 →](https://e-language-bench.apptest.dev/)

[能力矩阵](https://e-language-bench.apptest.dev/#matrix) · [评测方法](https://e-language-bench.apptest.dev/#scoring) · [校准报告](docs/v3-calibration.md) · [运行指南](docs/guide.md)

</div>

## 评测内容

**V3.0 RC** 包含 54 道题，覆盖 8 个维度，每题采样 3 次，以易语言 5.95 IDE 的实际编译和运行结果为准。

核心库语义 · 类型与数据 · 算法与流程 · 面向对象 · 多文件工程 · 系统互操作 · 阅读与修复 · 跨语言迁移

每道题先用参考解、等价解和错误变体校验测试本身，再用来评测模型。

> [!NOTE]
> 当前为校准阶段。强模型已能通过绝大部分题目，数据主要用于定位难度和区分度问题。

## 评分

| 分项 | 满分 | 依据 |
| --- | ---: | --- |
| 功能 | 70 | 隐藏的基础、边界和对抗用例 |
| 结构 | 20 | 调用图、参数属性、禁用命令和改动范围 |
| 工程 | 10 | 预检、往返一致和修改范围 |

程序题必须先通过 IDE 编译才能得分，另有 4 道输出预测题按逐行匹配率评分。[完整规则](docs/guide.md#理解得分)

## 快速开始

需要 Windows、Python 3.11+、易语言 5.95 和[配套工具链](docs/guide.md#准备环境)。评测会执行模型生成的原生程序，建议使用专用、可还原的 Windows 环境。

**1. 配置**：复制模板，在 `config/bench.json` 中填写工具路径、API 地址和模型名。

```powershell
# 会覆盖已有的 config/bench.json，请先备份。
Copy-Item config/bench.v3.example.json config/bench.json
$env:PYTHONPATH = "src"
$env:PYTHONUTF8 = "1"
```

**2. 检查工具链**：首次运行或更换工具链后执行，无需模型密钥。

```powershell
py -3.11 -m elang_bench conformance
py -3.11 -m elang_bench check
py -3.11 -m elang_bench task-verify
```

**3. 评测**：每题采样 1 次，共 54 个样本，会产生 API 费用。

```powershell
$env:ELANG_BENCH_API_KEY = "<api-key>"
py -3.11 scripts/bench.py --samples 1 --run-id quick
```

结果保存在 `results/`。批量评测、续跑和离线复评见[运行指南](docs/guide.md)。

## 文档

| 文档 | 内容 |
| --- | --- |
| [运行指南](docs/guide.md) | 工具链、批量采样、评分细则和运行隔离 |
| [维护指南](docs/maintenance.md) | 耗时与估费口径、题库维护、测试和网站发布 |
| [校准报告](docs/v3-calibration.md) | V3.0 RC 的结果分析与已知限制 |
| [设计文档](docs/v3-deep-benchmark-plan.md) | V3 的设计目标、题库和评测流水线 |

## 许可

[MIT](LICENSE)
