"""gateway 测试目录守卫（纯 Windows 单环境基线）。

本目录测试全部用 mock 打桩 SDK，不依赖 QMT 客户端在线，但被测模块顶层导入 `xtquant`。
Windows 主环境下强制要求 `xtquant.xttrader` 可导入（缺失直接报错，禁止静默跳过 38 个实盘防腐层用例）；
非 Windows 环境（如未来云端 Linux CI）才优雅跳过。
"""

import sys

import pytest

if sys.platform == "win32":
    import xtquant.xttrader  # noqa: F401
else:
    pytest.importorskip(
        "xtquant.xttrader",
        reason="gateway 测试需可用的 xtquant SDK（Windows 环境）",
        exc_type=ImportError,
    )
