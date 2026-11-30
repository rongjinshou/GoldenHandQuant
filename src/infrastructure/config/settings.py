"""应用强类型配置模型与统一 YAML 加载器（1130-config-and-wiring）。

基于 Pydantic v2 BaseModel 实现严格 Schema 校验（extra="forbid" 拦截未知拼写错误，
字段边界约束拦截非法数值，None 空段自动收敛为默认配置，${VAR} 环境变量递归展开无副作用），
并将原分离手工拆字典的 load_backtest_config / load_trading_config 收口至同一加载链（核销 TD-07）。
"""

from __future__ import annotations

import os
import re
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


def _resolve_env_vars(value: str) -> str:
    """将字符串中的 ${VAR} 占位符替换为环境变量值。"""

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        return os.environ.get(var_name, "")

    return re.sub(r"\$\{(\w+)\}", _replace, value)


def _resolve_dict_env_vars(data: Any) -> Any:
    """递归解析字典/列表中所有字符串值的 ${VAR} 占位符（纯函数，不修改原对象）。"""
    if isinstance(data, str):
        return _resolve_env_vars(data)
    if isinstance(data, dict):
        return {k: _resolve_dict_env_vars(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_resolve_dict_env_vars(item) for item in data]
    return data


class _SettingsBase(BaseModel):
    """全部配置模型的公共基类：禁止未知键、赋值重校验、空配置段自动归一为默认字典。"""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    @model_validator(mode="before")
    @classmethod
    def _coerce_none_to_empty_dict(cls, data: Any) -> Any:
        if data is None:
            return {}
        return data


class BacktestSettings(_SettingsBase):
    symbols: list[str] = Field(default_factory=lambda: ["000021.SZ"])
    start_date: str = "2016-01-01"
    end_date: str = "2024-12-31"
    base_timeframe: str = "1d"
    initial_capital: float = Field(default=1_000_000.0, gt=0)
    plot: bool = True
    benchmark: str = "000852.SH"


class StrategySettings(_SettingsBase):
    name: str = "DualMaStrategy"
    top_n: int = Field(default=9, ge=1)
    weights: dict[str, float] = Field(default_factory=dict)


class PositionSizingSettings(_SettingsBase):
    type: Literal["FixedRatioSizer", "EqualWeightSizer"] = "FixedRatioSizer"
    ratio: float = Field(default=0.2, gt=0.0, le=1.0)
    n_symbols: int | None = Field(default=None, ge=1)
    rebalance_threshold: float = Field(default=0.05, ge=0.0, lt=1.0)
    cash_buffer: float = Field(default=0.01, ge=0.0, lt=1.0)


class QmtAccountConfig(_SettingsBase):
    """单个 QMT 账户配置。"""

    account_id: str = ""
    account_type: str = "STOCK"
    initial_capital: float = Field(default=1_000_000.0, gt=0)


class QmtSettings(_SettingsBase):
    userdata_path: str = ""
    session_id: int = Field(default=0, ge=0)
    account_id: str = ""
    account_type: str = "STOCK"
    accounts: list[QmtAccountConfig] = Field(default_factory=list)


class TushareDataSettings(_SettingsBase):
    token: str | None = None


class DataSettings(_SettingsBase):
    cache_dir: str = "data/"
    history_fetcher: str = "TushareHistoryDataFetcher"
    tushare: TushareDataSettings = Field(default_factory=TushareDataSettings)


class SystemGateSettings(_SettingsBase):
    index_symbol: str = "000852.SH"
    ma_period: int = Field(default=20, ge=1)


class StopLossSettings(_SettingsBase):
    max_loss_ratio: float = Field(default=0.03, gt=0.0, le=1.0)


class CircuitBreakerSettings(_SettingsBase):
    enabled: bool = False
    max_daily_loss: float = Field(default=0.03, gt=0.0, le=1.0)
    max_total_drawdown: float = Field(default=0.20, gt=0.0, le=1.0)
    cooldown_days: int = Field(default=1, ge=0)


class WeChatNotificationSettings(_SettingsBase):
    enabled: bool = False
    webhook_url: str = ""


class EmailNotificationSettings(_SettingsBase):
    enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = Field(default=465, ge=1, le=65535)
    sender: str = ""
    password: str = ""
    receivers: list[str] = Field(default_factory=list)


class NotificationSettings(_SettingsBase):
    console: bool = True
    wechat: WeChatNotificationSettings = Field(default_factory=WeChatNotificationSettings)
    email: EmailNotificationSettings = Field(default_factory=EmailNotificationSettings)


class RiskSettings(_SettingsBase):
    system_gate: SystemGateSettings = Field(default_factory=SystemGateSettings)
    stop_loss: StopLossSettings = Field(default_factory=StopLossSettings)
    circuit_breaker: CircuitBreakerSettings = Field(default_factory=CircuitBreakerSettings)
    notification: NotificationSettings = Field(default_factory=NotificationSettings)
    policies: list[str] = Field(default_factory=list)


class CostsSettings(_SettingsBase):
    commission_rate: float = Field(default=0.00025, ge=0.0)
    tax_rate: float = Field(default=0.001, ge=0.0)
    min_commission: float = Field(default=5.0, ge=0.0)
    slippage: float = Field(default=0.001, ge=0.0)


class TradingSectionSettings(_SettingsBase):
    """兼容 trading.yaml 顶层 trading 基础行情拉取段。"""

    symbols: list[str] = Field(default_factory=list)
    timeframe: str = "1d"
    bar_lookback: int = Field(default=100, ge=1)


class LiveTradeSettings(_SettingsBase):
    strategy: str = "dual_ma"
    symbols: list[str] = Field(default_factory=list)
    position_ratio: float = Field(default=0.1, gt=0.0, le=1.0)
    slippage_buy: float = Field(default=0.001, ge=0.0)
    slippage_sell: float = Field(default=0.001, ge=0.0)
    bar_lookback: int = Field(default=100, ge=1)
    strategy_params: dict[str, Any] = Field(default_factory=dict)


class AutoTradeSettings(_SettingsBase):
    """自动交易配置 (闭环 v1 设计 DD-8)。"""

    enabled: bool = False
    mode: Literal["dry_run", "live"] = "dry_run"  # dry_run | live (live 还需 CLI --live)
    strategy: str = "dual_ma"
    symbols: list[str] = Field(default_factory=list)
    execution_times: list[str] = Field(default_factory=lambda: ["09:35", "14:50"])
    max_orders_per_cycle: int = Field(default=3, ge=1)
    min_confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    check_interval_seconds: int = Field(default=60, ge=1)
    per_order_notional_cap: float = Field(default=1500.0, gt=0.0)
    daily_notional_cap: float = Field(default=3000.0, gt=0.0)
    daily_loss_limit_ratio: float = Field(default=0.02, gt=0.0, le=1.0)
    poll_timeout_seconds: float = Field(default=30.0, gt=0.0)
    position_ratio: float = Field(default=0.1, gt=0.0, le=1.0)
    bar_lookback: int = Field(default=100, ge=1)
    strategy_params: dict[str, Any] = Field(default_factory=dict)
    mainboard_only: bool = False
    per_order_notional_ceiling: float = Field(default=5000.0, gt=0.0)
    max_position_ratio: float = Field(default=0.30, gt=0.0, le=1.0)
    max_total_position_ratio: float = Field(default=0.80, gt=0.0, le=1.0)
    breaker_enabled: bool = True
    breaker_max_daily_loss: float = Field(default=0.03, gt=0.0, le=1.0)
    breaker_max_total_drawdown: float = Field(default=0.20, gt=0.0, le=1.0)
    db_path: str = "data/trading.db"


class AnomalySettings(_SettingsBase):
    """异常检测配置。"""

    min_win_rate: float = Field(default=0.45, ge=0.0, le=1.0)
    max_consecutive_losses: int = Field(default=5, ge=1)
    lookback_trades: int = Field(default=20, ge=1)
    crash_threshold: float = Field(default=-0.03, lt=0.0)
    max_price_jump: float = Field(default=0.10, gt=0.0)
    volume_spike_ratio: float = Field(default=10.0, gt=0.0)


class TelegramNotificationSettings(_SettingsBase):
    enabled: bool = False
    bot_token: str = ""
    chat_id: str = ""


class AutoNotificationSettings(_SettingsBase):
    """自动交易通知配置。"""

    quiet_hours_start: int = Field(default=23, ge=0, le=23)
    quiet_hours_end: int = Field(default=7, ge=0, le=23)
    rate_limit_per_minute: int = Field(default=10, ge=1)
    telegram: TelegramNotificationSettings = Field(default_factory=TelegramNotificationSettings)


class MonitorAlertSettings(_SettingsBase):
    daily_loss_threshold: float = Field(default=0.03, gt=0.0, le=1.0)
    stock_loss_threshold: float = Field(default=0.05, gt=0.0, le=1.0)
    position_ratio_max: float = Field(default=0.80, ge=0.0, le=1.0)
    position_ratio_min: float = Field(default=0.10, ge=0.0, le=1.0)
    concentration_max: float = Field(default=0.30, gt=0.0, le=1.0)


class MonitorSettings(_SettingsBase):
    refresh_interval: int = Field(default=3, ge=1)
    snapshot_dir: str = "data/snapshots/"
    alerts: MonitorAlertSettings = Field(default_factory=MonitorAlertSettings)


class MultiAccountSettings(_SettingsBase):
    """多账户配置。"""

    enabled: bool = False
    group_id: str = "default_group"
    group_name: str = "默认账户组"
    max_total_exposure: float = Field(default=0.0, ge=0.0)
    max_single_concentration: float = Field(default=0.30, gt=0.0, le=1.0)
    max_account_count: int = Field(default=10, ge=1)


class AppSettings(_SettingsBase):
    backtest: BacktestSettings = Field(default_factory=BacktestSettings)
    strategy: StrategySettings = Field(default_factory=StrategySettings)
    position_sizing: PositionSizingSettings = Field(default_factory=PositionSizingSettings)
    qmt: QmtSettings = Field(default_factory=QmtSettings)
    data: DataSettings = Field(default_factory=DataSettings)
    risk: RiskSettings = Field(default_factory=RiskSettings)
    costs: CostsSettings = Field(default_factory=CostsSettings)
    trading: TradingSectionSettings = Field(default_factory=TradingSectionSettings)
    live_trade: LiveTradeSettings = Field(default_factory=LiveTradeSettings)
    monitor: MonitorSettings = Field(default_factory=MonitorSettings)
    auto_trade: AutoTradeSettings = Field(default_factory=AutoTradeSettings)
    anomaly: AnomalySettings = Field(default_factory=AnomalySettings)
    auto_notification: AutoNotificationSettings = Field(default_factory=AutoNotificationSettings)
    multi_account: MultiAccountSettings = Field(default_factory=MultiAccountSettings)


def load_app_settings(path: str) -> AppSettings:
    """统一加载并严格校验 YAML 配置文件为 AppSettings。"""
    with open(path, encoding="utf-8") as f:
        raw_data = yaml.safe_load(f)
    resolved = _resolve_dict_env_vars(raw_data)
    return AppSettings.model_validate(resolved if resolved is not None else {})


def load_backtest_config(path: str = "resources/backtest.yaml") -> AppSettings:
    """加载回测配置文件（与 load_trading_config 共用同一严格 Schema 校验器）。"""
    return load_app_settings(path)


def load_trading_config(path: str = "resources/trading.yaml") -> AppSettings:
    """加载实盘/自动交易配置文件（与 load_backtest_config 共用同一严格 Schema 校验器）。"""
    return load_app_settings(path)
