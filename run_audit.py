"""命令行入口：跑全量审计、打印控制台对账摘要、生成 HTML 报告。

用法（-I 隔离模式，路径显式传入）：
    python3 -I run_audit.py --report report.html
    python3 -I run_audit.py --text-only
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# -I 模式下 cwd 不在 sys.path，把项目根显式加进去（本文件位于项目根）
_ROOT = str(Path(__file__).resolve().parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from sms_audit.carriers import CARRIERS  # noqa: E402
from sms_audit.data import MESSAGES  # noqa: E402
from sms_audit.model import build_model  # noqa: E402
from sms_audit.report import write_report  # noqa: E402


def _print_text_summary(model: dict) -> None:
    print("=" * 78)
    print("一、逐单拆段与计费（客户估算 → 网关实际）")
    print("=" * 78)
    for m in model["messages"]:
        print(f"\n[{m['id']}] {m['note']}")
        print(f"      手机号 {m['msisdn']}｜{'营销' if m['isMarketing'] else '通知'}"
              f"｜签名 {m['signature'] or '无'}")
        for a in m["audits"]:
            gap = a["segmentCount"] - a["naiveSegments"]
            tag = f"多拆{gap}段" if gap > 0 else "一致"
            print(f"  {a['carrierName']:<4} {a['encoding']:<7} "
                  f"{a['naiveSegments']}段→{a['segmentCount']}段（{tag}）"
                  f"  费用 ¥{a['naiveBill']:.4f}→¥{a['bill']:.4f}"
                  f"  ref{a['refBits']}bit UDH{a['udhOctets']}B")
            if a["fixed"]:
                f = a["fixed"]
                print(f"        ↳ 替换方案：{f['impactText']}，"
                      f"每条省 ¥{f['savingsPerSend']:.4f}，"
                      f"每万条省 ¥{f['savingsPer10000']:.2f}")

    print("\n" + "=" * 78)
    print("二、运营商账单汇总对账")
    print("=" * 78)
    for c in model["carrierSummary"]:
        print(f"{c['carrierName']:<4} 客户估 {c['naiveSegments']} 段 / "
              f"¥{c['naiveBill']:.4f}  →  网关 {c['auditedSegments']} 段 / "
              f"¥{c['auditedBill']:.4f}  多 {c['gapPct']:+.1f}%，"
              f"多收 ¥{c['overcharge']:.4f}")

    print("\n" + "=" * 78)
    print("三、密集发送拼接冲突仿真（手机重组窗口 30s）")
    print("=" * 78)
    for s in model["scenarios"]:
        print(f"\n{s['key']} {s['title']}（{s['bits']}bit，"
              f"{'按机计数' if s['perPhone'] else '全局计数'}）")
        print(f"  发 {s['messagesSent']} 条 / {s['segmentsSent']} 段，"
              f"丢段 {s['segmentsLost']}｜正常 {s['clean']}，"
              f"错拼 {s['mixed']}（{s['misjoinRatePct']}%），超时丢弃 {s['dropped']}")
        print(f"  安全间隔 ≥ {s['safeInterval']}s（临界 {s['safeRate']} 条/s）")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="短信拆段计费与拼接冲突审计")
    parser.add_argument("--report", default="sms_audit_report.html",
                        help="HTML 报告输出路径（默认 sms_audit_report.html）")
    parser.add_argument("--text-only", action="store_true",
                        help="只打印控制台摘要，不生成 HTML")
    args = parser.parse_args(argv)

    model = build_model(MESSAGES)
    _print_text_summary(model)

    if not args.text_only:
        path = write_report(args.report, MESSAGES)
        print("\n" + "=" * 78)
        print(f"HTML 报告已生成：{path}")
        print("浏览器直接打开即可（单文件、无外部依赖）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
