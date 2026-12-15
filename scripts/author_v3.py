"""Materialize the public V3 examples, references and fault variants."""

import argparse
import random
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from elang_bench.runner import load_json, write_json
from elang_bench.toolchain import MAIN, header

BASE = ROOT / "benchmarks/v3"
IDS = []
ORIGINAL_SEED = 20261215
SEED = ORIGINAL_SEED
I, T, B = "整数型", "文本型", "字节集"
ANSWER = "src/解答.txt"


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.strip() + "\n", encoding="utf8", newline="\n")


def emit(
    key,
    dim,
    level,
    title,
    kind,
    prompt,
    tests,
    reference,
    mutations,
    features,
    *,
    locals="",
    rules=(),
    seed=None,
    alternate=None,
    commands=(),
):
    IDS.append(key)
    root = BASE / "tasks" / key
    if (root / "tests.json").exists():
        prev = load_json(root / "tests.json")
        for a, b in zip(tests, prev):
            if {k: v for k, v in b.items() if k != "expected"} == a and "expected" in b:
                a["expected"] = b["expected"]
    meta = {
        "id": key,
        "title": title,
        "dimension": dim,
        "difficulty": "L" + str(level),
        "kind": kind,
        "features": features.split(),
        "allowed_files": list(reference),
        "constraints": rules,
    }
    if locals:
        meta["locals"] = locals
    if commands:
        meta["trusted_commands"] = list(commands)
    write_json(root / "task.json", meta)
    write_json(root / "tests.json", tests)
    put(root / "prompt.md", prompt)
    for filename, src in (seed or {}).items():
        put(root / "seed" / filename, src)
    for filename, src in reference.items():
        put(root / "reference" / filename, src)
    if kind == "prediction":
        return
    target = next(iter(reference))
    original = reference[target]
    if alternate is None:
        alternate = original
        for old, new in (
            ("甲", "输入甲"),
            ("乙", "输入乙"),
            ("丙", "输入丙"),
            ("游标", "位置索引"),
            ("结果", "暂存结果"),
        ):
            alternate = alternate.replace(old, new)
    assert alternate != original, key
    for name, src in (reference | {target: alternate}).items():
        put(root / "alternates/1" / name, src)
    assert len(mutations) >= 3
    for idx, (old, new, reason) in enumerate(mutations, 1):
        assert old in original, (key, old)
        mutant = original.replace(old, new, 1)
        assert mutant != original
        for name, src in (reference | {target: mutant}).items():
            put(root / "mutants" / str(idx) / name, src)
        put(root / "mutants" / str(idx) / "reason.md", reason)


def lit(value):
    if isinstance(value, str):
        return "“" + value.replace('"', "” ＋ 字符 (34) ＋ “") + "”"
    return str(value)


def group(i):
    return ("example", "hidden", "edge", "adversarial")[min(i, 3)]


def block(lines):
    depth = 0
    out = []
    for line in lines.splitlines():
        line = line.strip()
        if line.startswith(
            (".如果真结束", ".如果结束", ".否则", ".计次循环尾", ".判断循环尾", ".变量循环尾")
        ):
            depth -= 1
        out.append("    " * depth + line)
        if line.startswith((".如果真 (", ".如果 (", ".否则", ".计次循环首", ".判断循环首", ".变量循环首")):
            depth += 1
    assert depth == 0
    return "\n".join(out)


def no_recursion(sub):
    return {"id": "iterative", "kind": "no_recursion", "sub": sub}


def ref_param(sub, index):
    return {"id": f"ref-{index}", "kind": "param_attr", "sub": sub, "index": index, "attr": "参考"}


def scalar(
    key,
    dim,
    level,
    title,
    name,
    desc,
    types,
    body,
    inputs,
    errors,
    features,
    *,
    kind="implementation",
    variables="",
    seed=None,
    rules=(),
    prefix="",
    setup="",
    class_name=None,
    alt=None,
    buggy=None,
    extra="",
    initial=None,
    supplemental=(),
):
    outtype = types[-1]
    signature = f".子程序 {name}, {outtype}, 公开\n"
    signature += "".join(f".参数 {n}, {t}\n" for n, t in zip("甲乙丙丁", types[:-1]))
    local = "".join(f".局部变量 {s}\n" for s in variables.split(";") if s)
    assembly = (
        ".版本 2\n\n.程序集 " + (class_name + ", <对象>" if class_name else "解答") + "\n" + prefix + "\n"
    )

    def source(text):
        return assembly + signature + local + "\n" + block(text) + "\n" + extra

    file = "src/" + class_name + ".txt" if class_name else ANSWER
    tests = []
    cases = list(inputs)
    rng = random.Random(f"{SEED}:{key}")
    tail = cases[3:]
    rng.shuffle(tail)
    cases[3:] = tail
    cases.extend(supplemental)
    locals = f".局部变量 _评测_对象, {class_name}" if class_name else ""
    for i, args in enumerate(cases):
        if not isinstance(args, tuple):
            args = (args,)
        call = ("_评测_对象." if class_name else "") + name + " (" + ", ".join(map(lit, args)) + ")"
        if setup:
            call = setup.replace("CALL", call).replace("ARG", lit(args[0]))
        if i == 0:
            example = call
        snippet = "_评测_输出 (到文本 (" + call + "))"
        if kind in ("modify", "repair"):
            snippet += "\n_评测_输出 (到文本 (旧版校验 (57)))"
        tests.append({"group": "hidden" if i >= len(inputs) else group(i), "call": snippet})
    owner = (
        "类 " + class_name + "，程序集头为 .程序集 " + class_name + ", <对象>"
        if class_name
        else "普通程序集 解答"
    )
    prompt = f"{title}\n\n{desc}\n\n请提交{owner}，按以下签名实现。可自行命名局部变量，不写启动子程序。\n{signature}\n示例调用：{example}"
    seed = dict(seed or {})
    if buggy:
        seed[file] = source(buggy)
    if initial:
        seed[file] = initial
    emit(
        key,
        dim,
        level,
        title,
        kind,
        prompt,
        tests,
        {file: source(body)},
        errors,
        features,
        rules=rules,
        locals=locals,
        seed=seed,
        alternate=source(alt) if alt else None,
    )


def core_tasks():
    scalar(
        "flow-04",
        "C",
        1,
        "迭代求最大公约数",
        "最大公约数",
        "输入两个非负整数。用欧几里得算法迭代求最大公约数，二者都为零时返回零。禁止递归。",
        [I, I, I],
        """.判断循环首 (乙 ≠ 0)
余数 ＝ 甲 ％ 乙
甲 ＝ 乙
乙 ＝ 余数
.判断循环尾 ()
返回 (甲)""",
        [(48, 18), (81, 27), (0, 0), (0, 13), (17, 0), (35, 64), (100, 24)],
        [
            ("甲 ％ 乙", "甲 \\ 乙", "把余数写成商"),
            ("返回 (甲)", "返回 (乙)", "返回已归零的除数"),
            ("乙 ≠ 0", "乙 ＞ 1", "漏掉余数为一的轮次"),
        ],
        "while mod value",
        variables="余数, 整数型",
        rules=[no_recursion("最大公约数")],
        alt=""".判断循环首 (乙 ＞ 0)
余数 ＝ 甲 % 乙
甲 ＝ 乙
乙 ＝ 余数
.判断循环尾 ()
返回 (甲)""",
    )
    scalar(
        "A-search",
        "A",
        1,
        "首次分隔符的字节位置",
        "定位冒号",
        "返回首个半角冒号之前的字节数，找不到时返回 -1。",
        [T, I],
        "位置 ＝ 寻找文本 (甲, “:”, 1, 假)\n.如果真 (位置 ＝ -1)\n返回 (-1)\n.如果真结束\n返回 (位置 － 1)",
        ["a:b", "中文:x", ":", "无冒号", "ab:c:d", ""],
        [
            ("位置 － 1", "位置", "漏减一"),
            ("返回 (-1)", "返回 (0)", "混淆未命中和首位命中"),
            ("寻找文本", "倒找文本", "从末端搜索"),
        ],
        "find not_found length",
        variables="位置, 整数型",
    )
    scalar(
        "A-suffix",
        "A",
        2,
        "删除最后一层扩展名",
        "去扩展名",
        "输入不含路径分隔符的文件名，去掉最后一个半角点及之后的内容。首字节的点不算扩展名。",
        [T, T],
        "位置 ＝ 倒找文本 (甲, “.”, , 假)\n.如果真 (位置 ≤ 1)\n返回 (甲)\n.如果真结束\n返回 (取文本左边 (甲, 位置 － 1))",
        ["abc.txt", "资料.tar.gz", ".env", "hello", "a.", "a..b"],
        [
            ("倒找文本", "寻找文本", "从首个点截断"),
            ("位置 ≤ 1", "位置 ＜ 1", "误删隐藏文件名"),
            ("位置 － 1", "位置", "保留了点"),
        ],
        "left find length",
        variables="位置, 整数型",
    )
    scalar(
        "A-replace",
        "A",
        1,
        "限定替换次数",
        "替换前两处",
        "仅将前两个半角竖线改为半角逗号，保留其他内容。",
        [T, T],
        "返回 (子文本替换 (甲, “|”, “,”, 1, 2, 假))",
        ["a|b|c", "|末尾", "", "a|||b", "||头|尾|"],
        [("1, 2", "1, 1", "只替换一处"), ("1, 2", "1, 3", "替换过多"), ("1, 2", "2, 2", "跳过第一个字节")],
        "replace",
    )
    scalar(
        "A-normal",
        "A",
        1,
        "规范化登录名",
        "规范登录名",
        "删除首尾半角空格，将 ASCII 字母统一为小写。保留内部空格及中文。",
        [T, T],
        "返回 (到小写 (删首尾空 (甲)))",
        [" ABC ", "Ab中 C", "", "  A B  ", "X "],
        [
            ("到小写", "到大写", "大小写颠倒"),
            ("删首尾空", "删首空", "漏删尾部"),
            ("删首尾空", "删尾空", "漏删首部"),
        ],
        "case trim",
    )
    scalar(
        "A-count",
        "A",
        2,
        "计算重叠命中次数",
        "重叠计数",
        "输入仅含 ASCII。按区分大小写方式统计乙在甲中出现的次数，允许重叠。乙为空则返回零。",
        [T, T, I],
        """位置 ＝ 1
.如果真 (取文本长度 (乙) ＝ 0)
返回 (0)
.如果真结束
.判断循环首 (位置 ≤ 取文本长度 (甲))
位置 ＝ 寻找文本 (甲, 乙, 位置, 假)
.如果真 (位置 ＝ -1)
跳出循环 ()
.如果真结束
结果 ＝ 结果 ＋ 1
位置 ＝ 位置 ＋ 1
.判断循环尾 ()
返回 (结果)""",
        [("abcabc", "bc"), ("abcabd", "ab"), ("abc", ""), ("aaaaa", "aa"), ("aAa", "A"), ("x", "x")],
        [
            ("位置 ＋ 1", "位置 ＋ 取文本长度 (乙)", "漏掉重叠"),
            ("位置 ＝ 1", "位置 ＝ 2", "略过首项"),
            ("返回 (0)", "返回 (1)", "空串算作一次"),
        ],
        "length find while break",
        variables="位置, 整数型;结果, 整数型",
    )
    scalar(
        "A-digits",
        "A",
        2,
        "前导十进制数字",
        "解析前缀",
        "输入 ASCII，读取开头连续的十进制数字并返回其值。不得跳过前导空格。无数字时返回零，数字至多八位。",
        [T, I],
        """.计次循环首 (取文本长度 (甲), 游标)
码 ＝ 取代码 (甲, 游标)
.如果真 (码 ＜ 48 或 码 ＞ 57)
跳出循环 ()
.如果真结束
结果 ＝ 结果 × 10 ＋ 码 － 48
.计次循环尾 ()
返回 (结果)""",
        ["100ok", "0193", "", "9x8", " 1", "90909"],
        [
            ("码 ＞ 57", "码 ≥ 57", "不接受9"),
            ("跳出循环", "到循环尾", "忽略中间非数字"),
            ("× 10", "× 8", "按八进制累加"),
        ],
        "ascii length count_loop break",
        variables="码, 整数型;结果, 整数型;游标, 整数型",
    )
    scalar(
        "A-gbk",
        "A",
        3,
        "按 GBK 字符截取",
        "字符前缀",
        "输入为 ASCII 与 GBK 双字节汉字混排。乙为要保留的字符数，非正数返回空，超过长度返回原文。不得截断汉字。",
        [T, I, T],
        """位置 ＝ 1
数据 ＝ 到字节集 (甲)
.判断循环首 (位置 ≤ 取字节集长度 (数据) 且 乙 ＞ 0)
.如果 (数据 [位置] ＞ 127)
位置 ＝ 位置 ＋ 2
.否则
位置 ＝ 位置 ＋ 1
.如果结束
乙 ＝ 乙 － 1
.判断循环尾 ()
返回 (取文本左边 (甲, 位置 － 1))""",
        [("abc", 2), ("A中国B", 2), ("文", 0), ("中文", 7), ("x中a", 3), ("a", -2)],
        [
            ("位置 ＋ 2", "位置 ＋ 1", "按字节截取"),
            ("乙 ＞ 0", "乙 ≥ 0", "多取一个字符"),
            ("位置 ≤", "位置 ＜", "忽略末位字符"),
        ],
        "left bytes byte_index while",
        variables="位置, 整数型;数据, 字节集",
    )
    scalar(
        "A-mod",
        "A",
        2,
        "数学模",
        "非负余数",
        "甲为有符号整数，乙为正整数。返回数学模，结果必须位于零到乙减一之间。",
        [I, I, I],
        """结果 ＝ 甲 ％ 乙
.如果真 (结果 ＜ 0)
结果 ＝ 结果 ＋ 乙
.如果真结束
返回 (结果)""",
        [(17, 5), (-17, 5), (0, 2), (-15, 5), (-1, 9), (7, 1)],
        [
            ("结果 ＋ 乙", "结果 ＋ 0", "沿用负余数"),
            ("结果 ＜ 0", "结果 ≤ 0", "整除时误加除数"),
            ("甲 ％ 乙", "甲 \\ 乙", "求商"),
        ],
        "mod branch",
        variables="结果, 整数型",
    )


def anchors():
    def source(text):
        return ".版本 2\n\n.程序集 解答\n\n" + block(text)

    ref = source(""".子程序 解析键值, 逻辑型, 公开
.参数 甲, 文本型
.参数 键, 文本型, 参考
.参数 值, 文本型, 参考
.局部变量 位置, 整数型
键 ＝ “”
值 ＝ “”
位置 ＝ 寻找文本 (甲, “=”, 1, 假)
.如果真 (位置 ＝ -1)
返回 (假)
.如果真结束
键 ＝ 删首尾空 (取文本左边 (甲, 位置 － 1))
.如果真 (键 ＝ “”)
返回 (假)
.如果真结束
值 ＝ 删首尾空 (取文本中间 (甲, 位置 ＋ 1, 取文本长度 (甲)))
返回 (真)""")
    tests = [
        {
            "group": group(i),
            "call": f"""甲键 ＝ “x”
甲值 ＝ “y”
.如果 (解析键值 ({lit(value)}, 甲键, 甲值))
    _评测_输出 (“真”)
.否则
    _评测_输出 (“假”)
.如果结束
_评测_输出 (甲键)
_评测_输出 (甲值)""",
        }
        for i, value in enumerate([" name = Alice=admin ", "k=v", "a=", " =x", "none", "  x= y = z "])
    ]
    emit(
        "core-04",
        "A",
        2,
        "键值文本解析",
        "implementation",
        "普通程序集 解答，公开子程序 解析键值 (甲 文本型, 键 文本型参考, 值 文本型参考)，返回逻辑型。按首个半角等号分割，删除两端空格，键为空或无等号则返回假并清空两个输出，否则返回真。值可空或含等号。例： name = Alice=admin 得到 name 与 Alice=admin。",
        tests,
        {ANSWER: ref},
        [
            ("位置 － 1", "位置", "把等号留在键中"),
            ("值 ＝ “”", "值 ＝ “x”", "未清空值"),
            ("位置 ＋ 1", "位置", "值多等号"),
        ],
        "find trim left mid ref",
        locals=".局部变量 甲键, 文本型\n.局部变量 甲值, 文本型",
        rules=[ref_param("解析键值", 1), ref_param("解析键值", 2)],
    )
    ref = source(""".子程序 稳定去重, 整数型, 公开
.参数 甲, 整数型, 数组
.参数 乙, 整数型, 参考 数组
.局部变量 游标, 整数型
.局部变量 位次, 整数型
.局部变量 见过, 逻辑型
清除数组 (乙)
.计次循环首 (取数组成员数 (甲), 游标)
见过 ＝ 假
.计次循环首 (取数组成员数 (乙), 位次)
.如果真 (甲 [游标] ＝ 乙 [位次])
见过 ＝ 真
跳出循环 ()
.如果真结束
.计次循环尾 ()
.如果真 (见过 ＝ 假)
加入成员 (乙, 甲 [游标])
.如果真结束
.计次循环尾 ()
返回 (取数组成员数 (乙))""")
    tests = []
    for i, seq in enumerate([[3, -1, 3, 0, -1, 2], [2, 3, 5], [], [0, 0, 0], [-3, -1, -3, 4, 4, 2]]):
        ins = [f"加入成员 (输入, {v})" for v in seq] + [
            "加入成员 (输出, 777)",
            "_评测_输出 (到文本 (稳定去重 (输入, 输出)))",
        ]
        for name in ["输出", "输入"]:
            ins += [
                f"_评测_输出 (到文本 (取数组成员数 ({name})))",
                f".计次循环首 (取数组成员数 ({name}), i)",
                f"    _评测_输出 (到文本 ({name} [i]))",
                ".计次循环尾 ()",
            ]
        tests.append({"group": group(i), "call": "\n".join(ins)})
    emit(
        "abs-04",
        "B",
        2,
        "整数数组稳定去重",
        "implementation",
        "普通程序集 解答，公开子程序 稳定去重，返回整数型。甲为整数型数组参数，乙为整数型参考数组参数。清空乙后按首次出现顺序写入甲的不重复成员，返回乙的长度。不得修改甲、排序或转文本。例 [3,-1,3,0,-1,2] 得 [3,-1,0,2]。",
        tests,
        {ANSWER: ref},
        [
            ("清除数组 (乙)", "", "忘记清空"),
            ("见过 ＝ 真", "见过 ＝ 假", "保留重复项"),
            ("返回 (取数组成员数 (乙))", "返回 (取数组成员数 (甲))", "返回输入长度"),
        ],
        "array count append ref count_loop",
        locals='.局部变量 输入, 整数型, , "0"\n.局部变量 输出, 整数型, , "0"\n.局部变量 i, 整数型',
        rules=[
            ref_param("稳定去重", 1),
            {"kind": "forbid_command", "id": "no-sort", "sub": "*", "command": "数组排序"},
            {"kind": "forbid_command", "id": "no-text", "sub": "*", "command": "到文本"},
        ],
    )
    ref = source(""".子程序 转换往返, 文本型, 公开
.参数 甲, 文本型
.参数 文本数据, 字节集, 参考
.参数 整数数据, 字节集, 参考
.局部变量 数值, 整数型
文本数据 ＝ 到字节集 (甲)
数值 ＝ 到整数 (甲)
整数数据 ＝ 到字节集 (数值)
返回 (到文本 (到整数 (取字节集数据 (整数数据, #整数型, 1))))""")
    tests = [
        {
            "group": group(i),
            "call": f"""_评测_输出 (转换往返 ({lit(s)}, 文本块, 数字块))
_评测_输出 (到文本 (文本块))
_评测_输出 (到文本 (取字节集长度 (数字块)))
_评测_输出 (到文本 (取字节集数据 (数字块, #整数型, 1)))""",
        }
        for i, s in enumerate(["-00123", "42", "0", "000078", "+123", "-98765"])
    ]
    emit(
        "repair-04",
        "B",
        2,
        "文本整数与字节集往返转换",
        "implementation",
        "普通程序集 解答，公开子程序 转换往返，返回文本型。甲为32位整数的十进制文本，文本数据和整数数据均为字节集参考参数。分别保存原始文本字节和4字节有符号整数的小端表示，再从后者还原并返回规范十进制文本。例 -00123 返回 -123。",
        tests,
        {ANSWER: ref},
        [
            ("到字节集 (甲)", "到字节集 (到文本 (到整数 (甲)))", "丢前导零"),
            ("数值 ＝ 到整数 (甲)", "数值 ＝ 0", "未解析"),
            ("返回 (到文本 (到整数 (取字节集数据 (整数数据, #整数型, 1))))", "返回 (甲)", "未规范化"),
        ],
        "bytes int_bytes ref int",
        locals=".局部变量 文本块, 字节集\n.局部变量 数字块, 字节集",
        rules=[ref_param("转换往返", 1), ref_param("转换往返", 2)],
    )


def generated_inputs(seed, key):
    """Supplement the RC's hand-reviewed boundaries in a new candidate suite."""
    rng = random.Random(f"{seed}:inputs:{key}")

    def pair():
        if key == "B-flag":
            return rng.randrange(65536), rng.randint(1, 16)
        if key == "B-pack":
            return rng.randrange(256), rng.randrange(256)
        if key in ("B-signed", "F-le"):
            return rng.randrange(65536)
        if key == "B-unpack":
            return rng.randrange(2**31), rng.randint(1, 4)
        if key == "B-mask":
            return rng.randrange(2**31), rng.randrange(2**31)
        if key == "F-rgb":
            return rng.randrange(2**24)
        if key == "F-align":
            return rng.randrange(1000000), rng.choice([1, 4, 8, 16, 24, 32])
        if key == "F-coordinate":
            return rng.randint(-(2**31) + 1, 2**31 - 1)
        if key == "H-floor":
            return rng.randint(-1000000, 1000000), rng.randint(1, 32767)
        raise ValueError(f"no seeded generator for {key}")

    return [pair() for _ in range(3)]


def numeric_tasks():
    items = [
        (
            "B-flag",
            "B",
            1,
            "按位开关",
            "切换标记",
            "甲为低16位掩码，乙从一开始编号。只翻转第乙位。",
            "位异或 (甲, 左移 (1, 乙 － 1))",
            [(3, 1), (17, 2), (0, 16), (255, 4), (4, 3)],
            "bit_xor shift_left",
            [("位异或", "位或", "置一而非翻转"), ("乙 － 1", "乙", "零基编号"), ("左移", "右移", "方向错误")],
        ),
        (
            "B-pack",
            "B",
            1,
            "打包两个八位数",
            "组字",
            "甲乙取值均为0至255，甲作高字节，乙作低字节，返回无符号十六位数值。",
            "甲 × 256 ＋ 乙",
            [(1, 2), (255, 128), (0, 0), (0, 255), (255, 255)],
            "value",
            [("256", "255", "乘数少一"), ("256", "16", "按半字节处理"), ("＋ 乙", "＋ 甲", "重复高字节")],
        ),
        (
            "B-signed",
            "B",
            1,
            "符号扩展",
            "扩展短数",
            "甲是无符号十六位整数。将其解释为补码有符号短整数并以整数型返回。",
            "甲 － 右移 (甲, 15) × 65536",
            [65535, 42, 0, 32768, 32767, 65530],
            "shift_right",
            [
                ("15)", "16)", "错取符号位"),
                ("65536", "65535", "负数偏移错误"),
                ("甲 －", "甲 ＋", "扩展方向相反"),
            ],
        ),
        (
            "B-unpack",
            "B",
            2,
            "提取网络序八位段",
            "取指定字节",
            "甲非负，乙为1至4。按32位大端排列，从最高位字节起取第乙个字节。",
            "位与 (右移 (甲, (4 － 乙) × 8), 255)",
            [(16909060, 1), (16909060, 3), (0, 4), (2147483647, 4), (65280, 3)],
            "bit_and shift_right",
            [
                ("4 － 乙", "乙 － 1", "误用小端"),
                ("255", "127", "最高位被截断"),
                ("× 8", "× 4", "半字节偏移"),
            ],
        ),
        (
            "B-mask",
            "B",
            3,
            "保留低位并合并标志",
            "更新低四位",
            "甲和乙均非负。将甲最低四位换成乙最低四位，保留甲所有其余位。",
            "位或 (位与 (甲, -16), 位与 (乙, 15))",
            [(18, 7), (35, 17), (0, 0), (65535, 32), (65536, 255)],
            "bit_and bit_or",
            [
                ("-16", "-8", "保留多一位"),
                ("乙, 15", "乙, 7", "少复制一位"),
                ("甲, -16", "甲, 0", "抹去高位"),
            ],
        ),
        (
            "F-le",
            "F",
            2,
            "小端寄存器解析",
            "交换端序",
            "甲是无符号16位整数，交换其高低字节。",
            "位或 (左移 (位与 (甲, 255), 8), 右移 (甲, 8))",
            [4660, 65280, 0, 255, 32768, 65535],
            "bit_and bit_or shift_left shift_right",
            [
                ("255", "127", "丢失低字节最高位"),
                ("右移 (甲, 8)", "右移 (甲, 7)", "偏移一位"),
                ("255), 8", "255), 4", "仅移动半个字节"),
            ],
        ),
        (
            "F-rgb",
            "F",
            2,
            "COLORREF 转换",
            "交换红蓝",
            "输入甲为24位 0xRRGGBB 数值。按 Win32 COLORREF 的 0x00BBGGRR 排列返回整数。",
            "左移 (位与 (甲, 255), 16) ＋ 位与 (甲, 65280) ＋ 右移 (甲, 16)",
            [1122867, 16711680, 0, 255, 65280, 16777215],
            "shift_left bit_and shift_right",
            [
                ("65280", "0", "忽略绿色"),
                ("255), 16", "255), 8", "蓝色只移8位"),
                ("甲, 16", "甲, 15", "红色偏移错误"),
            ],
        ),
        (
            "F-align",
            "F",
            2,
            "位图扫描行跨度",
            "行跨度",
            "甲为宽度像素数，乙为每像素比特数，乘积小于一亿。返回按四字节对齐的最小行字节数，支持一位图。",
            "((甲 × 乙 ＋ 31) ＼ 32) × 4",
            [(3, 24), (10, 1), (0, 24), (4, 8), (33, 1), (11, 32)],
            "division",
            [
                ("＋ 31", "＋ 32", "已对齐仍补一行"),
                ("＋ 31", "＋ 0", "向下取整"),
                ("× 4", "× 8", "按8字节补齐"),
            ],
        ),
        (
            "F-coordinate",
            "F",
            3,
            "窗口消息坐标解码",
            "横坐标",
            "甲为 Win32 消息参数 LPARAM 的32位有符号值，返回低16位代表的有符号横坐标。",
            "位与 (甲, 65535) － 右移 (位与 (甲, 32768), 15) × 65536",
            [65534, 65538, 0, -1, 32768, 98303],
            "bit_and shift_right",
            [
                ("65535", "32767", "误截符号位"),
                ("× 65536", "× 0", "丢失符号"),
                ("32768", "16384", "判断错误位"),
            ],
        ),
        (
            "H-floor",
            "H",
            2,
            "迁移 Python 地板除法",
            "地板商",
            "等价迁移 Python 表达式 a // b。甲在正负一百万内，乙为正整数。",
            "(甲 － ((甲 ％ 乙 ＋ 乙) ％ 乙)) ＼ 乙",
            [(8, 3), (-8, 3), (0, 2), (-1, 5), (-9, 3), (5, 8)],
            "division mod",
            [("＋ 乙", "＋ 0", "负数截断"), ("甲 －", "甲 ＋", "余数方向反了"), ("＼ 乙", "％ 乙", "求成模")],
        ),
    ]
    for key, dim, level, title, name, desc, expr, inputs, features, errors in items:
        expr = expr.replace("＼", "\\")
        scalar(
            key,
            dim,
            level,
            title,
            name,
            desc,
            [I, I, I] if isinstance(inputs[0], tuple) else [I, I],
            "返回 (" + expr + ")",
            inputs,
            [(a.replace("＼", "\\"), b, c) for a, b, c in errors],
            features,
            kind="migration" if dim == "H" else "implementation",
            supplemental=generated_inputs(SEED, key) if SEED != ORIGINAL_SEED else (),
        )


def algorithms():
    scalar(
        "C-binary",
        "C",
        2,
        "重复元素的首位置",
        "左边界",
        "有序非降序ASCII数字串甲中，查找单个数字字符乙第一次出现的一基位置。未找到返回零。要求非递归二分。",
        [T, T, I],
        """左界 ＝ 1
右界 ＝ 取文本长度 (甲)
.判断循环首 (左界 ≤ 右界)
中点 ＝ (左界 ＋ 右界) \\ 2
.如果 (取代码 (甲, 中点) ＜ 取代码 (乙, 1))
左界 ＝ 中点 ＋ 1
.否则
.如果真 (取代码 (甲, 中点) ＝ 取代码 (乙, 1))
结果 ＝ 中点
.如果真结束
右界 ＝ 中点 － 1
.如果结束
.判断循环尾 ()
返回 (结果)""",
        [("123", "2"), ("122224", "2"), ("", "1"), ("44444", "4"), ("123", "4"), ("158", "8")],
        [
            ("左界 ≤", "左界 ＜", "遗漏单个区间"),
            ("结果 ＝ 中点", "返回 (中点)", "返回任意命中"),
            ("结果 ＝ 中点", "结果 ＝ 中点 － 1", "零基位置"),
        ],
        "ascii length while division",
        variables="左界, 整数型;右界, 整数型;中点, 整数型;结果, 整数型",
        rules=[no_recursion("左边界")],
    )
    scalar(
        "C-window",
        "C",
        3,
        "最长无重复数字段",
        "最长单段",
        "甲只含十进制数字，求不含重复数字的最长连续子串长度，空串返回零。",
        [T, I],
        """.计次循环首 (取文本长度 (甲), 游标)
编号 ＝ 取代码 (甲, 游标) － 47
.如果真 (上次 [编号] ＞ 左端)
左端 ＝ 上次 [编号]
.如果真结束
上次 [编号] ＝ 游标
.如果真 (游标 － 左端 ＞ 结果)
结果 ＝ 游标 － 左端
.如果真结束
.计次循环尾 ()
返回 (结果)""",
        ["12312", "00012", "", "1221", "12334001234", "01", "99"],
        [
            ("上次 [编号] ＞ 左端", "上次 [编号] ≥ 0", "左边界回退"),
            ("结果 ＝ 游标 － 左端", "结果 ＝ 游标 － 左端 ＋ 1", "多算一位"),
            ("上次 [编号] ＝ 游标", "上次 [编号] ＝ 0", "没有记住上次位置"),
        ],
        "count_loop ascii array",
        variables='上次, 整数型, , "10";左端, 整数型;编号, 整数型;游标, 整数型;结果, 整数型',
    )
    scalar(
        "C-brackets",
        "C",
        2,
        "括号配对深度",
        "嵌套深度",
        "输入由半角小括号及英文字母构成。忽略字母，返回最大嵌套深度，不匹配则返回 -1。",
        [T, I],
        """.计次循环首 (取文本长度 (甲), 游标)
码 ＝ 取代码 (甲, 游标)
.如果真 (码 ＝ 40)
层数 ＝ 层数 ＋ 1
.如果真结束
.如果真 (码 ＝ 41)
层数 ＝ 层数 － 1
.如果真结束
.如果真 (层数 ＜ 0)
返回 (-1)
.如果真结束
.如果真 (层数 ＞ 结果)
结果 ＝ 层数
.如果真结束
.计次循环尾 ()
.如果真 (层数 ≠ 0)
返回 (-1)
.如果真结束
返回 (结果)""",
        ["a(b)", "((c)(d))", "", "a()()", "())(", "((a", "a(b(c)d)e"],
        [
            ("层数 ＜ 0", "层数 ＜ -10", "忽略提前闭合"),
            ("层数 ≠ 0", "层数 ＜ 0", "未检查缺失右括号"),
            ("结果 ＝ 层数", "结果 ＝ 层数 ＋ 1", "多计一层"),
        ],
        "count_loop ascii branch",
        variables="码, 整数型;游标, 整数型;结果, 整数型;层数, 整数型",
    )
    scalar(
        "C-dp",
        "C",
        3,
        "不可相邻取数",
        "最大非邻和",
        "输入由十进制数字组成，每位代表一个权重。可选任意多个位置，不能有两处相邻。返回最大总和。",
        [T, I],
        """.计次循环首 (取文本长度 (甲), 游标)
候选 ＝ 前二 ＋ 取代码 (甲, 游标) － 48
前二 ＝ 结果
.如果真 (候选 ＞ 结果)
结果 ＝ 候选
.如果真结束
.计次循环尾 ()
返回 (结果)""",
        ["1231", "91821", "", "111111", "5595", "09", "123456789"],
        [
            ("前二 ＋", "结果 ＋", "允许连选"),
            ("前二 ＝ 结果", "前二 ＝ 0", "只取最大数"),
            ("候选 ＞ 结果", "候选 ≥ 0", "总选末项"),
        ],
        "ascii count_loop branch",
        variables="候选, 整数型;游标, 整数型;结果, 整数型;前二, 整数型",
    )
    scalar(
        "C-csv",
        "C",
        3,
        "带引号的 CSV 列计数",
        "列数",
        "计算一行合法 ASCII CSV 记录的字段数。双引号字符码34，双写表示字段内引号，引号内逗号不分列。保留空字段，空行算一列。",
        [T, I],
        """结果 ＝ 1
.计次循环首 (取文本长度 (甲), 游标)
码 ＝ 取代码 (甲, 游标)
.如果真 (码 ＝ 34)
状态 ＝ 1 － 状态
.如果真结束
.如果真 (码 ＝ 44 且 状态 ＝ 0)
结果 ＝ 结果 ＋ 1
.如果真结束
.计次循环尾 ()
返回 (结果)""",
        ["a,b", "x,,y,", "", '"a,b",c', '"a,""b,c""",x,', "a,,,"],
        [
            ("结果 ＝ 1", "结果 ＝ 0", "只计分隔符"),
            ("且 状态 ＝ 0", "", "误用直接分割"),
            ("状态 ＝ 1 － 状态", "状态 ＝ 1", "从不退出引号"),
        ],
        "ascii count_loop branch",
        variables="游标, 整数型;结果, 整数型;状态, 整数型;码, 整数型",
    )
    scalar(
        "C-backtrack",
        "C",
        3,
        "目标子集计数",
        "方案数",
        "甲为不超过12位的十进制数字串，乙为目标和。统计选取任意位置子集使数字之和为乙的方案数。按位置区分，包含空集。",
        [T, I, I],
        """.如果真 (取文本长度 (甲) ＝ 0)
.如果真 (乙 ＝ 0)
返回 (1)
.如果真结束
返回 (0)
.如果真结束
尾段 ＝ 取文本右边 (甲, 取文本长度 (甲) － 1)
返回 (方案数 (尾段, 乙) ＋ 方案数 (尾段, 乙 － 取代码 (甲, 1) ＋ 48))""",
        [("12", 3), ("111", 2), ("", 0), ("00", 0), ("1515", 6), ("7", 8)],
        [
            ("返回 (1)", "返回 (0)", "漏掉空集"),
            ("乙 － 取代码", "乙 ＋ 取代码", "目标方向错误"),
            ("乙 ＝ 0", "乙 ≤ 0", "超出目标也计入"),
        ],
        "recursion right ascii length",
        variables="尾段, 文本型",
    )
    scalar(
        "C-sort",
        "C",
        3,
        "稳定排序返回原位置",
        "稳定序号",
        "甲为1至9位的数字串，每位为一条记录的键。返回按键升序排列的原始一基序号拼接文本，同键保持原顺序。禁止调用数组排序。",
        [T, T],
        """.变量循环首 (48, 57, 1, 键码)
.计次循环首 (取文本长度 (甲), 游标)
.如果真 (取代码 (甲, 游标) ＝ 键码)
结果 ＝ 结果 ＋ 到文本 (游标)
.如果真结束
.计次循环尾 ()
.变量循环尾 ()
返回 (结果)""",
        ["212", "90099", "0", "111111", "908172635", "321"],
        [
            ("48, 57", "49, 57", "忽略0"),
            ("到文本 (游标)", "到文本 (游标 － 1)", "零基下标"),
            ("48, 57, 1", "57, 48, -1", "降序"),
        ],
        "negative_step count_loop ascii",
        variables="游标, 整数型;键码, 整数型;结果, 文本型",
        rules=[{"kind": "forbid_command", "id": "no-sort", "sub": "*", "command": "数组排序"}],
    )


def objects():
    for key, title, name, desc, expr, inputs, errors in [
        (
            "D-sum",
            "累计计数器",
            "累计",
            "每次调用把甲加到内部计数，返回累计值。",
            "存量 ＋ 甲",
            [3, -2, 0, 11, -7],
            [
                ("存量 ＋ 甲", "甲", "忘记累计"),
                ("存量 ＋ 甲", "存量 － 甲", "增减反向"),
                ("返回 (存量)", "返回 (甲)", "返回参数"),
            ],
        ),
        (
            "D-ledger",
            "非负余额",
            "记账",
            "每次将甲计入余额，余额不能低于零，返回新余额。",
            "存量 ＋ 甲",
            [7, -8, 0, -4, 1],
            [
                ("存量 ＋ 甲", "甲", "忽略历史"),
                ("存量 ＜ 0", "存量 ＜ -100", "允许透支"),
                ("存量 ＝ 0", "存量 ＝ 1", "最小余额错误"),
            ],
        ),
        (
            "D-peak",
            "峰值对象",
            "采样",
            "甲为非负整数，返回自创建以来见过的最大值。",
            "甲",
            [1, 9, 0, 4, 2],
            [
                ("甲 ＞ 存量", "甲 ＜ 存量", "比较反向"),
                ("甲 ＞ 存量", "甲 ≥ 0", "覆盖历史"),
                ("存量 ＝ 甲", "存量 ＝ 甲 ＋ 1", "极值偏移"),
            ],
        ),
        (
            "D-previous",
            "延迟一拍",
            "输入新值",
            "保存本次甲，返回上一次传入的值，首次调用返回零。",
            "甲",
            [3, -2, 0, 4, 5],
            [
                ("返回 (旧值)", "返回 (甲)", "返回本次"),
                ("存量 ＝ 甲", "存量 ＝ 0", "未保存"),
                ("旧值 ＝ 存量", "旧值 ＝ 存量 ＋ 1", "错误初值"),
            ],
        ),
        (
            "D-roll",
            "滚动校验值",
            "累计校验",
            "甲为非负整数，状态更新为 (旧状态 × 31 ＋ 甲) 对 97 取余，返回新状态。",
            "(存量 × 31 ＋ 甲) ％ 97",
            [2, 7, 0, 219, 54],
            [("× 31", "× 30", "基数错"), ("％ 97", "％ 96", "模数错"), ("存量 ×", "0 ×", "不累计")],
        ),
        (
            "D-delta",
            "有状态差分",
            "差分",
            "保存本次甲，返回本次甲减上次甲的差。",
            "甲",
            [3, 9, 0, -4, 12],
            [
                ("甲 － 旧值", "旧值 － 甲", "差值反向"),
                ("存量 ＝ 甲", "存量 ＝ 0", "丢弃历史"),
                ("甲 － 旧值", "甲 ＋ 旧值", "求和"),
            ],
        ),
    ]:
        prefix = ".程序集变量 存量, 整数型\n\n.子程序 _初始化\n\n.子程序 _销毁\n"
        body = f"存量 ＝ {expr}\n返回 (存量)"
        if key == "D-ledger":
            body = body.replace("返回", ".如果真 (存量 ＜ 0)\n存量 ＝ 0\n.如果真结束\n返回")
        if key == "D-peak":
            body = ".如果真 (甲 ＞ 存量)\n存量 ＝ 甲\n.如果真结束\n返回 (存量)"
        if key in ("D-delta", "D-previous"):
            body = (
                ".局部变量 旧值, 整数型\n旧值 ＝ 存量\n存量 ＝ 甲\n返回 ("
                + ("甲 － 旧值" if key == "D-delta" else "旧值")
                + ")"
            )
        file = "src/采集器.txt"
        ref = (
            ".版本 2\n\n.程序集 采集器, <对象>\n"
            + prefix
            + f"\n.子程序 {name}, 整数型, 公开\n.参数 甲, 整数型\n"
            + block(body)
        )
        tests = []
        for i, a in enumerate(inputs):
            calls = [("一号", a), ("一号", 5), ("二号", 2), ("一号", 1), ("二号", a)]
            tests.append(
                {
                    "group": group(i),
                    "call": "\n".join(f"_评测_输出 (到文本 ({obj}.{name} ({val})))" for obj, val in calls),
                }
            )
        emit(
            key,
            "D",
            2 if key in ("D-sum", "D-peak", "D-previous") else 3,
            title,
            "implementation",
            f"实现独立的类 采集器，头为 .程序集 采集器, <对象>。包含公开方法 {name} (甲 整数型)，返回整数型。各实例互不影响，初始状态是0。{desc} 示例依次传入 {inputs[0]} 和 5。",
            tests,
            {file: ref},
            errors,
            "class value",
            locals=".局部变量 一号, 采集器\n.局部变量 二号, 采集器",
        )


def projects():
    entries = [
        (
            "E-shipping",
            "E",
            2,
            "阶梯运费",
            "运费",
            "重量为非负整数，零重量免运费，前3千克收8元，每增加1千克加2元。",
            "返回 (8 ＋ 正部 (甲 － 3) × 2)",
            "甲 ＝ 0",
            "0",
            [5, 1, 0, 3, 4, 10],
            [
                ("甲 － 3", "甲 － 2", "首重少算"),
                ("× 2", "× 3", "续重费率错"),
                ("甲 ＝ 0", "甲 ＜ 0", "空单仍计费"),
            ],
        ),
        (
            "E-grade",
            "E",
            1,
            "成绩归档",
            "评级",
            "小于0或大于100返回-1，否则小于60返回0，60至89返回1，90及以上返回2。",
            ".如果真 (甲 ≥ 90)\n返回 (2)\n.如果真结束\n返回 (达标 (甲))",
            "甲 ＜ 0 或 甲 ＞ 100",
            "-1",
            [62, 98, 0, 60, 90, 100, 101, -1],
            [
                ("≥ 90", "＞ 90", "漏掉90"),
                ("＞ 100", "≥ 100", "拒绝满分"),
                ("返回 (达标 (甲))", "返回 (0)", "忽略及格线"),
            ],
        ),
        (
            "E-stock",
            "E",
            1,
            "补货包装数",
            "补货箱数",
            "库存甲低于安全值20时补货到至少50件，按6件一箱向上取整。库存不低于20则返回0。",
            "返回 (整箱 (50 － 甲))",
            "甲 ≥ 20",
            "0",
            [16, 3, 20, 19, 0, 2, 45],
            [
                ("≥ 20", "＞ 20", "阈值取等"),
                ("50 － 甲", "50 ＋ 甲", "库存符号错误"),
                ("整箱 (50 － 甲)", "(50 － 甲) \\ 6", "未向上取整"),
            ],
        ),
        (
            "E-score",
            "E",
            2,
            "积分折算",
            "积分",
            "非负消费金额每满10元积1分，满100元起总积分翻倍。负数为退款，返回零。",
            ".如果真 (甲 ≥ 100)\n返回 (基分 (甲) × 2)\n.如果真结束\n返回 (基分 (甲))",
            "甲 ＜ 0",
            "0",
            [86, 123, 0, 100, -23, 99, 110],
            [
                ("≥ 100", "＞ 100", "遗漏阈值"),
                ("× 2", "× 3", "倍数错误"),
                ("甲 ＜ 0", "甲 ＜ -1000", "退款产生负分"),
            ],
        ),
        (
            "E-charge",
            "E",
            3,
            "分段计费",
            "计费",
            "用量甲非负。前10单位免费，接下来20单位每单位3元，超过30的部分每单位5元。",
            ".如果真 (甲 ＞ 30)\n返回 (60 ＋ 正部 (甲 － 30) × 5)\n.如果真结束\n返回 ((甲 － 10) × 3)",
            "甲 ≤ 10",
            "0",
            [12, 50, 0, 10, 11, 30, 31],
            [
                ("60 ＋", "30 ＋", "中段费低估"),
                ("甲 － 30", "甲 － 10", "重复计费"),
                ("甲 － 10", "甲 － 9", "少一免费单位"),
            ],
        ),
        (
            "E-clock",
            "E",
            2,
            "闰年月份",
            "二月天数",
            "公历年份在1至9999之间，返回二月天数。无效年份返回0。",
            ".如果真 (闰年标记 (甲) ＝ 1)\n返回 (29)\n.如果真结束\n返回 (28)",
            "甲 ＜ 1 或 甲 ＞ 9999",
            "0",
            [2024, 2031, 0, 1900, 2000, 10000],
            [
                ("闰年标记 (甲) ＝ 1", "甲 ％ 4 ＝ 0", "漏掉世纪例外"),
                ("返回 (29)", "返回 (28)", "忽略闰年"),
                ("甲 ＞ 9999", "甲 ＞ 10000", "上界错误"),
            ],
        ),
        (
            "G-repair1",
            "G",
            2,
            "修复分页数",
            "分页数",
            "每页20条，不足一页按一页计算，非正条数返回零。",
            "返回 (页数上取整 (甲))",
            "甲 ≤ 0",
            "0",
            [21, 40, 0, 1, 19, 20, 41],
            [
                ("页数上取整 (甲)", "甲 \\ 20", "尾页丢失"),
                ("页数上取整 (甲)", "甲 \\ 20 ＋ 1", "整页仍加一"),
                ("甲 ≤ 0", "甲 ≤ 1", "一条记录被忽略"),
            ],
        ),
        (
            "G-repair2",
            "G",
            3,
            "修复环形下标",
            "归一位置",
            "容量为7的环形缓冲区使用一基下标。给出任意有符号偏移位置（绝对值小于一百万），返回归一到1至7的位置。",
            "返回 (正模七 (甲 － 1) ＋ 1)",
            "甲 ＝ 0",
            "7",
            [8, -1, 0, 7, -7, -8, 14],
            [
                ("甲 － 1", "甲", "零基混用"),
                ("正模七 (甲 － 1)", "(甲 － 1) ％ 7", "负余数"),
                ("返回 (7)", "返回 (0)", "零位置错误"),
            ],
        ),
        (
            "G-repair3",
            "G",
            3,
            "修复折扣舍入",
            "折后金额",
            "原价为非负整数分，打八五折，结果按分四舍五入，负数原价返回-1。输入不超过一百万。",
            "返回 (分舍入 (甲 × 85))",
            "甲 ＜ 0",
            "-1",
            [100, 135, 0, 10, 1, 13, -1],
            [
                ("分舍入 (甲 × 85)", "甲 × 85 \\ 100", "直接截断"),
                ("× 85", "× 15", "求成折扣额"),
                ("甲 ＜ 0", "甲 ≤ 0", "零价误报"),
            ],
        ),
        (
            "G-repair4",
            "G",
            3,
            "修复时间回绕",
            "日内分钟",
            "输入相对午夜的有符号分钟数，返回其在24小时内的分钟编号（0至1439）。",
            "返回 (日余量 (甲))",
            "甲 ＝ 0",
            "0",
            [-1, 1445, 0, -1440, -2881, 1440, 1],
            [
                ("日余量 (甲)", "甲 ％ 1440", "负数未规范化"),
                ("日余量 (甲)", "日余量 (甲 ＋ 1)", "分钟偏移"),
                ("日余量 (甲)", "(甲 ＋ 1440) ％ 1440", "只修复前一天"),
            ],
        ),
    ]
    helpers = [
        ("正部", ".如果真 (数 ＜ 0)\n返回 (0)\n.如果真结束\n返回 (数)"),
        ("达标", ".如果真 (数 ≥ 60)\n返回 (1)\n.如果真结束\n返回 (0)"),
        ("整箱", "返回 ((数 ＋ 5) \\ 6)"),
        ("基分", "返回 (数 \\ 10)"),
        (
            "闰年标记",
            ".如果真 (数 ％ 400 ＝ 0 或 数 ％ 4 ＝ 0 且 数 ％ 100 ≠ 0)\n返回 (1)\n.如果真结束\n返回 (0)",
        ),
        ("页数上取整", "返回 ((数 ＋ 19) \\ 20)"),
        ("正模七", "返回 ((数 ％ 7 ＋ 7) ％ 7)"),
        ("分舍入", "返回 ((数 ＋ 50) \\ 100)"),
        ("日余量", "返回 ((数 ％ 1440 ＋ 1440) ％ 1440)"),
    ]
    for key, dim, level, title, name, desc, logic, cond, base, inputs, errors in entries:
        helper = ".版本 2\n\n.程序集 业务工具\n"
        for h, body in helpers:
            if h in logic:
                helper += f"\n.子程序 {h}, 整数型, 公开\n.参数 数, 整数型\n" + block(body) + "\n"
        body = f".如果真 ({cond})\n返回 ({base})\n.如果真结束\n" + logic
        old, new, why = errors[0]
        buggy = body.replace(old, new, 1) if dim == "G" else "返回 (-999)"
        extra = "\n.子程序 旧版校验, 整数型, 公开\n.参数 数据, 整数型\n返回 (数据 ％ 11)\n"
        scalar(
            key,
            dim,
            level,
            title,
            name,
            desc
            + " 保持旧版校验和业务工具原样，仅修改指定子程序。"
            + ("已观察到的问题为" + why + "。" if dim == "G" else "实现当前占位的功能。"),
            [I, I],
            body,
            inputs,
            errors,
            "cross_assembly division mod branch",
            seed={"src/业务工具.txt": helper},
            kind="repair" if dim == "G" else "modify",
            rules=[dict(kind="unchanged_subs", file=ANSWER, id="scope", **{"except": [name]})],
            extra=extra,
            buggy=buggy,
            alt=body.replace("返回 (" + base + ")", "返回 ((" + base + "))", 1),
        )


def predictions():
    for key, level, title, local, lines, features in [
        (
            "G-predict1",
            1,
            "字节数与一基位置",
            "",
            ["取文本长度 (“易A语”)", "寻找文本 (“易A语”, “A”, 1, 假)", "寻找文本 (“ABC”, “Z”, 1, 假)"],
            "length find not_found",
        ),
        (
            "G-predict2",
            2,
            "商与余数",
            "",
            ["(-17) \\ 5", "(-17) ％ 5", "17 ％ 5", "(-5) ％ 5"],
            "division mod",
        ),
        (
            "G-predict3",
            2,
            "字节顺序",
            ".局部变量 数值, 整数型\n.局部变量 数据, 字节集\n数值 ＝ 16909060\n数据 ＝ 到字节集 (数值)\n",
            ["数据 [1]", "数据 [4]", "取字节集长度 (数据)"],
            "byte_index bytes",
        ),
        (
            "G-predict4",
            3,
            "循环边界与跳过",
            ".局部变量 游标, 整数型\n.局部变量 累计, 整数型\n"
            + block(""".变量循环首 (9, 1, -2, 游标)
.如果真 (游标 ＝ 5)
到循环尾 ()
.如果真结束
累计 ＝ 累计 × 10 ＋ 游标
.变量循环尾 ()""")
            + "\n",
            ["累计", "累计 ％ 7", "累计 \\ 100"],
            "negative_step continue mod division",
        ),
    ]:
        code = (
            header()
            + local
            + "".join("标准输出 (1, 到文本 (" + s + ") ＋ 字符 (10))\n" for s in lines)
            + "返回 (0)"
        )
        emit(
            key,
            "G",
            level,
            title,
            "prediction",
            "请逐行预测以下经典易语言控制台程序的 stdout。\n\n" + code,
            [{"group": "hidden", "argv": []}],
            {MAIN: code},
            [],
            features,
        )


def migration():
    scalar(
        "H-slice",
        "H",
        2,
        "迁移 Python 右切片",
        "末段",
        "等价迁移 def tail(s, n): return s[-n:] if n > 0 else ''。输入甲为ASCII文本，乙为有符号整数。",
        [T, I, T],
        """.如果真 (乙 ≤ 0)
返回 (“”)
.如果真结束
返回 (取文本右边 (甲, 乙))""",
        [("hello", 2), ("abc", 9), ("", 1), ("a", 0), ("abc", -1), ("xyz", 3), ("xyz", 1)],
        [
            ("右边", "左边", "截取方向颠倒"),
            ("乙 ≤ 0", "乙 ≤ 1", "排除一位"),
            ("甲, 乙)", "甲, 乙 ＋ 1)", "右边界多一位"),
        ],
        "right branch",
        kind="migration",
    )
    scalar(
        "H-js",
        "H",
        3,
        "迁移 JavaScript 去重",
        "首现顺序",
        "移植 JavaScript 的 s => [...new Set(s)].join('')。甲由ASCII大小写字母组成，区分大小写。",
        [T, T],
        """.计次循环首 (取文本长度 (甲), 游标)
单字 ＝ 取文本中间 (甲, 游标, 1)
.如果真 (寻找文本 (结果, 单字, 1, 假) ＝ -1)
结果 ＝ 结果 ＋ 单字
.如果真结束
.计次循环尾 ()
返回 (结果)""",
        ["abac", "XxX", "", "vvv", "aBaCAB", "abcde"],
        [
            ("结果 ＋ 单字", "单字 ＋ 结果", "反向输出"),
            ("＝ -1", "≠ -1", "仅保留重复项"),
            ("甲, 游标, 1", "甲, 游标, 2", "错误步宽"),
        ],
        "count_loop find mid",
        kind="migration",
        variables="结果, 文本型;游标, 整数型;单字, 文本型",
    )
    scalar(
        "H-c",
        "H",
        3,
        "移植 C 校验和",
        "加权校验",
        "迁移 C 函数 int check(const char *s){ int r=0; for(int i=0;s[i];i++) r=(r+(i+1)*(unsigned char)s[i])%251; return r; }。甲为不含空字符的ASCII字符串。",
        [T, I],
        """.计次循环首 (取文本长度 (甲), 游标)
结果 ＝ (结果 ＋ 游标 × 取代码 (甲, 游标)) ％ 251
.计次循环尾 ()
返回 (结果)""",
        ["abc", "AZ", "", "aaaa", "a Z", "123456789"],
        [
            ("251", "256", "按字节截断"),
            ("游标 ×", "(游标 － 1) ×", "零基权重"),
            ("结果 ＋", "0 ＋", "漏掉累积"),
        ],
        "ascii count_loop mod",
        kind="migration",
        variables="结果, 整数型;游标, 整数型",
    )


def system_tasks():
    code = (
        header()
        + """.局部变量 参数表, 文本型, , "0"
.局部变量 甲, 整数型
.局部变量 乙, 整数型
取命令行 (参数表)
甲 ＝ 到整数 (参数表 [1])
乙 ＝ 到整数 (参数表 [2])
标准输出 (1, 到文本 (机器码加法 (甲, 乙)))
返回 (0)

.子程序 机器码加法, 整数型, 公开
.参数 左值, 整数型
.参数 右值, 整数型
.局部变量 结果, 整数型
结果 ＝ 左值 ＋ 右值
返回 (结果)"""
    )
    emit(
        "fmt-04",
        "F",
        1,
        "Win32 整数加法与回绕",
        "program",
        "实现完整控制台程序集 程序集1，含返回整数型的 _启动子程序。取命令行前两个十进制有符号32位整数，以两个按值参数调用公开整数型子程序 机器码加法，按Win32补码加法保留低32位，将结果按有符号十进制写到标准输出。例参数7和5输出12。仅用易语言算术完成，禁止置入机器码。",
        [
            {"group": group(i), "argv": list(map(str, pair))}
            for i, pair in enumerate([(7, 5), (-9, 4), (0, 0), (2147483647, 1), (-2147483647, -2)])
        ],
        {MAIN: code},
        [
            ("左值 ＋ 右值", "左值 － 右值", "误用减法"),
            ("参数表 [2]", "参数表 [1]", "读取同一参数"),
            ("返回 (结果)", "返回 (左值)", "忽略加数"),
        ],
        "argv overflow int value",
    )
    dll = '.版本 2\n\n.DLL命令 缩放取整, 整数型, "kernel32.dll", "MulDiv"\n    .参数 被乘数, 整数型\n    .参数 乘数, 整数型\n    .参数 除数, 整数型\n'
    scalar(
        "F-dpi",
        "F",
        3,
        "DPI 逻辑像素转换",
        "设备像素",
        "使用已声明的 Win32 缩放取整 命令，把96 DPI下的非负逻辑像素甲转换为目标DPI乙的设备像素，按最近整数取整。甲乙均不超过10000。禁止另行声明 DLL。",
        [I, I, I],
        "返回 (缩放取整 (甲, 乙, 96))",
        [(20, 144), (18, 120), (0, 96), (1, 144), (17, 192), (53, 120)],
        [
            ("乙, 96", "乙, 100", "错用百分比"),
            ("甲, 乙, 96", "甲, 96, 乙", "比例颠倒"),
            ("甲, 乙, 96", "甲, 96, 96", "忽略DPI"),
        ],
        "value public_sub",
        seed={"src/.DLL声明.txt": dll},
    )


def main():
    global BASE, SEED
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seed",
        type=int,
        default=ORIGINAL_SEED,
        help="A different seed creates an isolated candidate in .temp/drafts",
    )
    args = parser.parse_args()
    SEED = args.seed
    if SEED != ORIGINAL_SEED:
        original = BASE
        BASE = ROOT / ".temp/drafts" / f"v3-{SEED}"
        if not BASE.exists():
            shutil.copytree(original, BASE)
        print("Candidate:", BASE)
    core_tasks()
    anchors()
    numeric_tasks()
    algorithms()
    objects()
    projects()
    predictions()
    migration()
    system_tasks()
    assert len(IDS) == len(set(IDS)) == 54
    write_json(
        BASE / "suite.json",
        {
            "version": "v3-deep",
            "release": "v3.0-rc" if SEED == ORIGINAL_SEED else f"v3-draft-{SEED}",
            "tasks": IDS,
            "seed": SEED,
            "weights": {"functional": 70, "constraints": 20, "engineering": 10},
            "authority": "ide",
            "arch": "x86",
        },
    )


if __name__ == "__main__":
    main()
