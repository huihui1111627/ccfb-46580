#!/bin/zsh
# 一键验收：隔离模式跑全部单元测试 + 全量审计并生成 HTML 报告
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"

echo "================ 1/2 单元测试（python -I 隔离模式） ================"
python3 -I -m unittest discover -s "$ROOT/tests" -t "$ROOT" -v

echo
echo "================ 2/2 全量审计 + HTML 报告 ================"
python3 -I "$ROOT/run_audit.py" --report "$ROOT/sms_audit_report.html"

echo
echo "验收完成，浏览器打开：$ROOT/sms_audit_report.html"
