"""单文件 HTML 报告渲染：JSON 内联进模板，无外部依赖，可直接 file:// 打开。"""

from __future__ import annotations

import json
import pathlib

from .data import MESSAGES
from .model import build_model

_TEMPLATE = pathlib.Path(__file__).with_name("report_template.html")

# 防止 JSON 里的字符序列提前闭合 <script>
_ESCAPE = {
    "<": "\\u003c",
    ">": "\\u003e",
    " ": "\\u2028",
    " ": "\\u2029",
    "&": "\\u0026",
}


def _safe_json(obj) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    for k, v in _ESCAPE.items():
        raw = raw.replace(k, v)
    return raw


def render_html(messages=None) -> str:
    messages = messages or MESSAGES
    model = build_model(messages)
    template = _TEMPLATE.read_text(encoding="utf-8")
    return template.replace("__DATA__", _safe_json(model))


def write_report(path: str, messages=None) -> str:
    html = render_html(messages)
    out = pathlib.Path(path)
    out.write_text(html, encoding="utf-8")
    return str(out.resolve())
