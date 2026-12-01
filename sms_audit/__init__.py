"""短信下发前拆段计费与拼接冲突仿真审计包。

模块划分：
- encoding:     GSM 03.38 / UCS-2 编码判定与码元计数、字形簇切分
- segmentation: 单条/长短信拆段（含 8bit/16bit UDH 容量）
- naive:        客户侧“字数除以固定长度”的粗放估段基线
- carriers:     三家运营商画像、签名/退订拼接、计费
- offenders:    导致多拆段的字符定位与替换建议
- audit:        单条文案全流程审计编排
- concat:       UDH 参考号分配 + 手机端重组仿真 + 冲突频率分析
- data:         合成测试数据
- report:       单文件 HTML 报告
- cli:          命令行入口
"""

__all__ = [
    "encoding",
    "segmentation",
    "naive",
    "carriers",
    "offenders",
    "audit",
    "concat",
    "data",
    "report",
    "cli",
]
