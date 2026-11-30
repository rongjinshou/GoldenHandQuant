import os
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.infrastructure.config.settings import (
    AppSettings,
    AutoTradeSettings,
    BacktestSettings,
    DataSettings,
    LiveTradeSettings,
    PositionSizingSettings,
    QmtSettings,
    load_app_settings,
    load_backtest_config,
    load_trading_config,
)


def test_load_backtest_config_defaults():
    """加载不存在的文件时应使用默认值（通过临时 YAML 文件测试）。"""
    yaml_content = """
backtest:
  symbols:
    - "000001.SZ"
    - "600000.SH"
  start_date: "2020-01-01"
  end_date: "2023-12-31"
  initial_capital: 500000.0
strategy:
  name: "TestStrategy"
position_sizing:
  type: "FixedRatioSizer"
  ratio: 0.3
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name

    try:
        settings = load_backtest_config(tmp_path)
        assert settings.backtest.symbols == ["000001.SZ", "600000.SH"]
        assert settings.backtest.initial_capital == 500000.0
        assert settings.strategy.name == "TestStrategy"
        assert settings.position_sizing.ratio == 0.3
    finally:
        os.unlink(tmp_path)


def test_load_trading_config():
    yaml_content = """
qmt:
  userdata_path: "/test/path"
  session_id: 999
  account_id: "12345678"
  account_type: "STOCK"
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name

    try:
        settings = load_trading_config(tmp_path)
        assert settings.qmt.userdata_path == "/test/path"
        assert settings.qmt.session_id == 999
        assert settings.qmt.account_id == "12345678"
    finally:
        os.unlink(tmp_path)


def test_backtest_settings_defaults():
    settings = BacktestSettings()
    assert settings.symbols == ["000021.SZ"]
    assert settings.initial_capital == 1_000_000.0
    assert settings.plot is True


def test_qmt_settings_defaults():
    settings = QmtSettings()
    assert settings.account_type == "STOCK"
    assert settings.session_id == 0


def test_live_trade_settings_defaults():
    settings = LiveTradeSettings()
    assert settings.strategy == "dual_ma"
    assert settings.symbols == []
    assert settings.position_ratio == 0.1
    assert settings.slippage_buy == 0.001
    assert settings.slippage_sell == 0.001
    assert settings.bar_lookback == 100


def test_auto_trade_new_fields_defaults():
    at = AutoTradeSettings()
    assert at.strategy_params == {}
    assert at.mainboard_only is False
    assert at.per_order_notional_ceiling == 5000.0


def test_load_trading_config_parses_risk_section(tmp_path):
    """confirmed-bug(2026-07-05 全项目排查发现): load_trading_config 此前完全不解析
    trading.yaml 的 risk 段(system_gate/stop_loss/circuit_breaker/notification/policies),
    AppSettings 恒为默认值——auto_trade 入口通过 settings.risk.notification 装配
    NotificationHub 时, 配置的 wechat/email 渠道永远不会生效, 只会拿到默认 console-only。"""
    p = tmp_path / "t.yaml"
    p.write_text(
        "risk:\n"
        "  policies:\n"
        "    - SimpleRiskPolicy\n"
        "  notification:\n"
        "    console: false\n"
        "    wechat:\n"
        "      enabled: true\n"
        "      webhook_url: https://example.com/hook\n"
        "    email:\n"
        "      enabled: true\n"
        "      smtp_host: smtp.example.com\n"
        "      receivers:\n"
        "        - a@example.com\n",
        encoding="utf-8")
    s = load_trading_config(str(p))
    assert s.risk.policies == ["SimpleRiskPolicy"]
    assert s.risk.notification.console is False
    assert s.risk.notification.wechat.enabled is True
    assert s.risk.notification.wechat.webhook_url == "https://example.com/hook"
    assert s.risk.notification.email.enabled is True
    assert s.risk.notification.email.receivers == ["a@example.com"]


def test_load_trading_config_parses_shadow_fields(tmp_path):
    p = tmp_path / "t.yaml"
    p.write_text(
        "auto_trade:\n  strategy: micro_value\n  strategy_params:\n    top_n: 20\n"
        "  mainboard_only: true\n  per_order_notional_ceiling: 10000.0\n",
        encoding="utf-8")
    s = load_trading_config(str(p))
    assert s.auto_trade.strategy_params == {"top_n": 20}
    assert s.auto_trade.mainboard_only is True
    assert s.auto_trade.per_order_notional_ceiling == 10000.0


def test_load_trading_config_with_live_trade():
    yaml_content = """
qmt:
  userdata_path: "/test/path"
  session_id: 999
  account_id: "12345678"
  account_type: "STOCK"
live_trade:
  strategy: "custom_strategy"
  symbols:
    - "600519.SH"
  position_ratio: 0.2
  slippage_buy: 0.002
  slippage_sell: 0.002
  bar_lookback: 200
"""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name

    try:
        settings = load_trading_config(tmp_path)
        assert settings.qmt.userdata_path == "/test/path"
        assert settings.live_trade.strategy == "custom_strategy"
        assert settings.live_trade.symbols == ["600519.SH"]
        assert settings.live_trade.position_ratio == 0.2
        assert settings.live_trade.slippage_buy == 0.002
        assert settings.live_trade.bar_lookback == 200
    finally:
        os.unlink(tmp_path)


class TestPydanticStrongTypedValidation:
    """1130-config-and-wiring: Pydantic v2 强类型校验与 TD-07 核销回归测试。"""

    def test_unknown_key_in_section_raises_validation_error(self, tmp_path):
        p = tmp_path / "typo.yaml"
        p.write_text("backtest:\n  inital_capital: 500000.0\n", encoding="utf-8")
        with pytest.raises(ValidationError, match="inital_capital"):
            load_backtest_config(str(p))

    def test_unknown_toplevel_section_raises_validation_error(self, tmp_path):
        p = tmp_path / "typo_top.yaml"
        p.write_text("unkown_section:\n  enabled: true\n", encoding="utf-8")
        with pytest.raises(ValidationError, match="unkown_section"):
            load_trading_config(str(p))

    def test_invalid_domain_bounds_raise_validation_error(self):
        with pytest.raises(ValidationError):
            BacktestSettings(initial_capital=0)
        with pytest.raises(ValidationError):
            BacktestSettings(initial_capital=-100.0)
        with pytest.raises(ValidationError):
            AutoTradeSettings(mode="invalid_mode")  # type: ignore[arg-type]
        with pytest.raises(ValidationError):
            PositionSizingSettings(type="UnknownSizer")  # type: ignore[arg-type]

    def test_empty_file_and_null_sections_use_defaults(self, tmp_path):
        empty = tmp_path / "empty.yaml"
        empty.write_text("# comment only\n", encoding="utf-8")
        s_empty = load_app_settings(str(empty))
        assert s_empty == AppSettings()

        null_sec = tmp_path / "null_sec.yaml"
        null_sec.write_text("risk:\ndata:\n", encoding="utf-8")
        s_null = load_app_settings(str(null_sec))
        assert s_null.risk.system_gate.ma_period == 20
        assert s_null.data.history_fetcher == "DuckDBHistoryDataFetcher"

    def test_data_settings_defaults_to_duckdb_and_rejects_retired_tushare_fetcher(self):
        assert DataSettings().history_fetcher == "DuckDBHistoryDataFetcher"
        with pytest.raises(ValidationError):
            DataSettings(history_fetcher="TushareHistoryDataFetcher")  # type: ignore[arg-type]

    def test_env_var_interpolation_in_nested_dict_and_list(self, tmp_path, monkeypatch):
        monkeypatch.setenv("GHQ_TEST_ACC", "88800011")
        monkeypatch.setenv("GHQ_TEST_SYM", "600519.SH")
        p = tmp_path / "env.yaml"
        p.write_text(
            'qmt:\n  account_id: "${GHQ_TEST_ACC}"\n'
            'live_trade:\n  symbols:\n    - "${GHQ_TEST_SYM}"\n'
            "  strategy_params:\n    top_n: 15\n",
            encoding="utf-8",
        )
        s = load_trading_config(str(p))
        assert s.qmt.account_id == "88800011"
        assert s.live_trade.symbols == ["600519.SH"]
        assert s.live_trade.strategy_params == {"top_n": 15}

    def test_repo_yaml_files_pass_strict_schema(self):
        repo_root = Path(__file__).resolve().parents[3]
        candidates = [
            repo_root / "resources" / "backtest.yaml.example",
            repo_root / "resources" / "backtest.yaml",
            repo_root / "resources" / "backtest_multi_factor.yaml",
            repo_root / "resources" / "trading.yaml",
        ]
        checked = 0
        for yaml_path in candidates:
            if yaml_path.exists():
                loaded = load_app_settings(str(yaml_path))
                assert isinstance(loaded, AppSettings)
                checked += 1
        assert checked >= 1
