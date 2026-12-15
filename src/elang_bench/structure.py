"""Parse editable sources into procedure declarations and a local call graph."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

IDENT = r"[^\W\d]\w*"
CALL = re.compile(r"(" + IDENT + r")\s*\(")
LITERALS = re.compile(r'“[^”]*”|"[^"]*"|[‘\x27].*$')
CONTROL = {
    "如果",
    "如果真",
    "判断",
    "判断开始",
    "计次循环首",
    "判断循环首",
    "变量循环首",
    "循环判断首",
    "计次循环尾",
    "判断循环尾",
    "变量循环尾",
    "循环判断尾",
    "跳出循环",
    "到循环尾",
    "返回",
    "到数值",
    "到整数",
    "到长整数",
    "到小数",
    "到双精度小数",
    "到文本",
    "到字节",
    "到短整数",
    "取整",
    "四舍五入",
    "取绝对值",
    "取余数",
    "求次方",
    "取文本长度",
    "取文本左边",
    "取文本右边",
    "取文本中间",
    "寻找文本",
    "倒找文本",
    "子文本替换",
    "文本替换",
    "分割文本",
    "删首尾空",
    "删首空",
    "删尾空",
    "删全部空",
    "到大写",
    "到小写",
    "字符",
    "取代码",
    "取空白文本",
    "取重复文本",
    "取数组成员数",
    "清除数组",
    "清空数组",
    "加入成员",
    "插入成员",
    "删除成员",
    "重定义数组",
    "数组排序",
    "复制数组",
    "到字节集",
    "取字节集数据",
    "取字节集长度",
    "取字节集左边",
    "取字节集右边",
    "取字节集中间",
    "寻找字节集",
    "位与",
    "位或",
    "位异或",
    "位取反",
    "左移",
    "右移",
    "取十六进制文本",
    "选择",
    "多项选择",
    "交换变量",
    "取最大值",
    "取最小值",
    "取空白字节集",
    "取余",
    "位右移",
    "位左移",
    "取文本左",
    "取文本右",
    "取文本中",
    "取字符代码",
    "取文本",
    "取整除",
    "是否为空",
    "是否已创建",
    "取命令行",
    "标准输出",
    "取反",
    "到逻辑值",
    "取数组下标",
    "取数组维数",
    "取字节集",
    "到货币",
    "取符号",
    "取字节集左部",
    "取字节集右部",
    "去首尾空",
    "取数值",
    "否则",
    "位运算",
    "调试输出",
    "或",
    "且",
    "和",
    "求余",
    "取命令行参数",
}
BLOCKED = {
    "运行",
    "执行",
    "写注册项",
    "删除文件",
    "创建目录",
    "打开文件",
    "启动线程",
    "写到文件",
    "调用子程序",
    "载入",
    "取变量数据地址",
    "读入文件",
    "读入一行",
    "读注册项",
    "置入代码",
    "调用DLL",
    "写内存",
    "读内存",
    "取子程序地址",
    "调用易语言子程序",
}


@dataclass
class Sub:
    file: str
    params: list = field(default_factory=list)
    calls: set = field(default_factory=set)
    body: list = field(default_factory=list)
    original: list = field(default_factory=list)


DECLARATION = re.compile(
    r"^\.(?:版本|程序集|程序集变量|子程序|参数|局部变量|全局变量|数据类型|成员|常量)(?:\s|$)"
)
WIDTH = str.maketrans("（），．", "(),.")


def clean_line(raw):
    return LITERALS.sub(lambda m: "" if m[0][0] in "'‘" else "“”", raw).strip().translate(WIDTH)


def parse(files):
    subs = {}
    for name, content in files.items():
        sub = None
        for raw in content.splitlines():
            line = clean_line(raw)
            if DECLARATION.match(line):
                line = re.sub(r"\s+", " ", line, count=1)
            if not line:
                continue
            if line.startswith(".子程序 "):
                sub = Sub(name)
                subs[line[5:].split(",")[0].strip()] = sub
            if sub is None:
                continue
            sub.original.append(raw.strip())
            if line.startswith(".参数 "):
                sub.params.append([s.strip() for s in line[4:].split(",")])
            elif not line.startswith((".子程序 ", ".局部变量 ")):
                sub.body.append(line)
                sub.calls.update(CALL.findall(line))
    return subs


def unsafe(files, *, trusted=False, allowed=()):
    local = set(parse(files))
    for text in files.values():
        for line in text.splitlines():
            clean = clean_line(line)
            if not clean:
                continue
            if clean.upper().startswith((".DLL", ".支持库", ".引用", ".引入")):
                return "external_declaration"
            if any(token in clean for token in ("置入代码", "取变量数据地址", "取子程序地址", "调用子程序")):
                return "native_code"
            # Declarations can carry prose in their last column.
            if DECLARATION.match(clean):
                continue
            for cmd in CALL.findall(clean):
                if cmd in allowed and (trusted or cmd == "缩放取整"):
                    continue
                if cmd in BLOCKED or (cmd not in CONTROL and cmd not in local):
                    return cmd
    return None


def constraints(files, rules, seed):
    subs = parse(files)
    originals = parse(seed)
    result = {}
    for r in rules:
        kind, name = r["kind"], r.get("sub", "*")
        selected = list(subs.values()) if name == "*" else [subs[name]] if name in subs else []
        if kind == "no_recursion":
            ok = bool(selected)
            for origin in subs if name == "*" else [name]:
                stack = [origin]
                seen = set()
                while stack:
                    current = stack.pop()
                    if current in seen or current not in subs:
                        continue
                    seen.add(current)
                    if origin in subs[current].calls:
                        ok = False
                        break
                    stack.extend(subs[current].calls)
        elif kind == "param_attr":
            if "index" not in r and "param" not in r:
                raise ValueError("param_attr needs an index or a parameter name")
            ok = any(
                len(p) > 2 and r["attr"] in p[2].split()
                for s in selected
                for i, p in enumerate(s.params)
                if (i == r["index"] if "index" in r else p[0] == r["param"])
            )
        elif kind == "forbid_command":
            ok = bool(selected) and all(r["command"] not in s.calls for s in selected)
        elif kind == "body_only":
            ok = bool(selected) and all(
                s.body and all(line.split("(")[0].strip() in r["allow"] for line in s.body) for s in selected
            )
        elif kind == "unchanged_subs":
            retained = [(k, s) for k, s in originals.items() if s.file == r["file"] and k not in r["except"]]
            ok = (
                r["file"] in seed
                and r["file"] in files
                and all(
                    k in subs and subs[k].file == s.file and subs[k].original == s.original
                    for k, s in retained
                )
            )
        else:
            raise ValueError(kind)
        result[r["id"]] = ok
    return result
