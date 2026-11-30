"""quant.py 统一入口测试。"""

import pytest

from src.interfaces.cli.quant import build_parser, main


class TestBuildParser:
    """build_parser 参数解析测试。"""

    def test_parser_has_all_subcommands(self) -> None:
        parser = build_parser()
        # 解析 --help 会触发 SystemExit(0)
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["--help"])
        assert exc_info.value.code == 0

    def test_list_subcommand(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["list"])
        assert args.command == "list"

    def test_backtest_requires_strategy(self) -> None:
        parser = build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["backtest"])
        assert exc_info.value.code != 0

    def test_backtest_with_strategy(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["backtest", "--strategy", "dual_ma"])
        assert args.command == "backtest"
        assert args.strategy == "dual_ma"
        assert args.config == "resources/backtest.yaml"
        assert args.plot is False

    def test_backtest_short_flag(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["backtest", "-s", "micro_value"])
        assert args.strategy == "micro_value"

    def test_research_requires_idea(self) -> None:
        parser = build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["research"])
        assert exc_info.value.code != 0

    def test_research_with_idea(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["research", "--idea", "微盘价值"])
        assert args.command == "research"
        assert args.idea == "微盘价值"
        assert args.period == "2020-2025"

    def test_live_defaults(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["live"])
        assert args.command == "live"
        assert args.strategy is None
        assert args.config == "resources/trading.yaml"

    def test_compare_requires_strategies(self) -> None:
        parser = build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["compare"])
        assert exc_info.value.code != 0

    def test_factor_test_requires_factors(self) -> None:
        parser = build_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["factor-test"])
        assert exc_info.value.code != 0

    def test_factor_test_rebalance_days_flag(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["factor-test", "--factors", "P0", "--rebalance-days", "5"])
        assert args.rebalance_days == 5
        # 默认 1 = 每日调仓 (现行为)
        args_default = parser.parse_args(["factor-test", "--factors", "P0"])
        assert args_default.rebalance_days == 1

    def test_no_command_shows_help(self) -> None:
        parser = build_parser()
        args = parser.parse_args([])
        assert args.command is None


class TestMain:
    """main() 分发测试。"""

    def test_list_command_runs(self, capsys) -> None:
        """quant list 应输出策略列表且不报错。"""
        import sys

        sys.argv = ["quant", "list"]
        main()
        captured = capsys.readouterr()
        assert "dual_ma" in captured.out
        assert "micro_value" in captured.out
        assert "multi_factor" in captured.out

    def test_config_check_subcommand_passes_on_valid_yaml(self, tmp_path, capsys) -> None:
        import sys

        valid_yaml = tmp_path / "bt.yaml"
        valid_yaml.write_text(
            "backtest:\n  initial_capital: 200000.0\nstrategy:\n  name: micro_value\n  top_n: 10\n",
            encoding="utf-8",
        )
        sys.argv = ["quant", "config", "check", "--file", str(valid_yaml)]
        main()
        out = capsys.readouterr().out
        assert "PASS" in out
        assert "bt.yaml" in out

    def test_config_check_subcommand_exits_nonzero_on_invalid_yaml(self, tmp_path, capsys) -> None:
        import sys

        bad_yaml = tmp_path / "bad.yaml"
        bad_yaml.write_text("backtest:\n  unknown_field: 123\n", encoding="utf-8")
        sys.argv = ["quant", "config", "check", "--file", str(bad_yaml)]
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 1
        out = capsys.readouterr().out
        assert "FAIL" in out
        assert "unknown_field" in out
