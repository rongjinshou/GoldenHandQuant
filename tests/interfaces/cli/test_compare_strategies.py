"""CLI compare_strategies 集成测试。"""
from datetime import datetime
from unittest.mock import MagicMock, patch

from src.application.strategy_comparison_app import StrategyComparisonAppService
from src.domain.backtest.entities.backtest_report import BacktestReport
from src.domain.backtest.services.comparison_report_service import ComparisonReportService


def _make_report(name: str) -> BacktestReport:
    return BacktestReport(
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 12, 31),
        initial_capital=100_000,
        final_capital=115_000,
        total_return=0.15,
        annualized_return=0.15,
        max_drawdown=0.10,
        win_rate=0.55,
        profit_loss_ratio=1.5,
        trade_count=20,
        strategy_name=name,
    )


class TestCompareStrategies:
    def test_compare_two_strategies_returns_report(self):
        """使用 mock 数据对比两个策略，返回 ComparisonReport，metric_table 有 2 行。"""
        mock_backtest = MagicMock()
        mock_backtest.run_backtest.return_value = [
            _make_report("dual_ma"),
            _make_report("micro_value"),
        ]

        comparison_service = ComparisonReportService()
        app = StrategyComparisonAppService(mock_backtest, comparison_service)

        report = app.run_comparison(
            strategy_names=["dual_ma", "micro_value"],
            symbols=["000001.SZ"],
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 12, 31),
        )

        assert len(report.metric_table) == 2
        assert report.metric_table[0].strategy_name == "dual_ma"
        assert report.metric_table[1].strategy_name == "micro_value"
        assert len(report.correlation_matrix) == 2
        assert report.best_by_sharpe in ("dual_ma", "micro_value")

    @patch("src.application.strategy_comparison_app.create_strategy")
    def test_compare_prints_table(self, mock_create, capsys):
        """运行 ComparisonRichPrinter 输出包含策略名称。"""
        from src.infrastructure.visualization.comparison_printer import ComparisonRichPrinter

        mock_s1 = MagicMock()
        mock_s1.name = "alpha"
        mock_s2 = MagicMock()
        mock_s2.name = "beta"
        mock_create.side_effect = [mock_s1, mock_s2]

        mock_backtest = MagicMock()
        mock_backtest.run_backtest.return_value = [
            _make_report("alpha"),
            _make_report("beta"),
        ]

        comparison_service = ComparisonReportService()
        app = StrategyComparisonAppService(mock_backtest, comparison_service)
        report = app.run_comparison(
            strategy_names=["alpha", "beta"],
            symbols=["000001.SZ"],
            start_date=datetime(2024, 1, 1),
            end_date=datetime(2024, 12, 31),
        )

        ComparisonRichPrinter().print(report)

        captured = capsys.readouterr()
        assert "alpha" in captured.out
        assert "beta" in captured.out
        assert "COMPARISON" in captured.out.upper()

    def test_run_comparison_cli_merges_config_params_and_cli_numeric_overrides(
        self, tmp_path, monkeypatch
    ):
        """1130-config-and-wiring: compare_strategies CLI 继承配置文件策略参数并解析数值型 --params。"""
        from src.domain.portfolio.services.equal_weight_sizer import EqualWeightSizer
        from src.interfaces.cli import compare_strategies

        cfg = tmp_path / "bt.yaml"
        cfg.write_text(
            "backtest:\n"
            "  symbols:\n    - 000001.SZ\n"
            "  start_date: '2024-01-01'\n"
            "  end_date: '2024-01-31'\n"
            "  initial_capital: 150000.0\n"
            "strategy:\n"
            "  name: MultiFactorStrategy\n"
            "  top_n: 3\n"
            "  weights:\n    pb_value: 0.6\n    roe: 0.4\n"
            "position_sizing:\n"
            "  type: EqualWeightSizer\n",
            encoding="utf-8",
        )
        monkeypatch.setenv("GHQ_NO_STORE", "1")

        captured_call: dict = {}
        real_assemble = compare_strategies.assemble_backtest_runtime

        def spy_assemble(**kwargs):
            from src.domain.market.services.fundamental_registry import FundamentalRegistry
            from src.domain.market.value_objects.suspension import StockStatusRegistry

            rt = real_assemble(
                **kwargs,
                fetcher_builder=lambda *_: MagicMock(),
                cross_section_builder=lambda *_, **__: (FundamentalRegistry(), ["000001.SZ"]),
                status_loader=lambda **_: StockStatusRegistry(),
            )
            captured_call["runtime"] = rt
            return rt

        def fake_run_comparison(self, **kwargs):
            captured_call["comparison_kwargs"] = kwargs
            return ComparisonReportService().build_comparison([
                _make_report("multi_factor"),
                _make_report("micro_value"),
            ])

        monkeypatch.setattr(compare_strategies, "assemble_backtest_runtime", spy_assemble)
        monkeypatch.setattr(compare_strategies, "prepare_backtest_data", lambda *_, **__: None)
        monkeypatch.setattr(StrategyComparisonAppService, "run_comparison", fake_run_comparison)

        args = compare_strategies.parse_args([
            "--strategies", "multi_factor,micro_value",
            "--config", str(cfg),
            "--params", "micro_value.top_n=7",
        ])
        compare_strategies.run_comparison_cli(args)

        rt = captured_call["runtime"]
        assert isinstance(rt.app.cross_section_sizer, EqualWeightSizer)
        assert rt.app.risk_settings is not None
        sp = captured_call["comparison_kwargs"]["strategy_params"]
        assert sp["multi_factor"] == {"top_n": 3, "weights": {"pb_value": 0.6, "roe": 0.4}}
        assert sp["micro_value"] == {"top_n": 7}
