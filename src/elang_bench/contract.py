from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

from .workspace import ContractError


def unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ContractError("duplicate_key", "JSON 包含重复字段")
    return obj


def parse_response(content, allowed, *, program=False):
    text = content.lstrip("\ufeff").strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.partition("\n")[2][:-3].strip()
    if text.startswith("<<<FILE "):
        files = {}
        while text.startswith("<<<FILE "):
            match = re.match(
                r"<<<FILE ([^>\r\n]+)>>>\r?\n(.*?)^<<<END FILE>>>[ \t]*(?:\r?\n|\Z)",
                text,
                re.DOTALL | re.MULTILINE,
            )
            if not match or match[1] in files or "<<<FILE " in match[2]:
                raise ContractError("file_block", "重复文件或文件块格式错误")
            files[match[1]] = match[2]
            text = text[match.end() :].strip()
        if text and not re.fullmatch(r"<<<NOTE>>>.*?<<<END NOTE>>>", text, re.DOTALL):
            raise ContractError("unexpected_text", "文件块外存在额外内容")
    else:
        try:
            doc, _ = json.JSONDecoder(object_pairs_hook=unique).raw_decode(text[text.index("{") :])
        except ContractError:
            raise
        except (ValueError, RecursionError) as exc:
            raise ContractError("invalid_json", "无法解析完整源码") from exc
        files = doc.get("files") if isinstance(doc, dict) else None
    if not isinstance(files, dict) or set(files) != set(allowed) or not files:
        raise ContractError("file_set_mismatch", "交付文件集合与题目不符")
    for name, source in files.items():
        path = PurePosixPath(name)
        if (
            not re.fullmatch(r"src/[\w一-龥.]+\.txt", name)
            or ".." in name
            or path.name == "_评测工具.txt"
            or (not program and path.name == "程序集1.txt")
        ):
            raise ContractError("unsafe_path", "禁止写入保留文件或非法路径")
        if not isinstance(source, str) or "\0" in source or "_评测_" in source:
            raise ContractError("invalid_source", "源码非法或使用保留名称")
        try:
            source.encode("utf-8")
        except UnicodeError as exc:
            raise ContractError("invalid_utf8", "非法字符") from exc
    return files
