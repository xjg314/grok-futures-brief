import json

import pytest

from grok_futures_brief import cli


def test_dry_run_markdown(sample_csv, capsys):
    code = cli.main(["analyze", "--input", str(sample_csv), "--symbol", "SIM2605", "--dry-run"])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("# SIM2605 multi-timeframe brief (dry-run)")
    assert "| 4H |" in out


def test_dry_run_json(sample_csv, capsys):
    code = cli.main(["analyze", "--input", str(sample_csv), "--symbol", "SIM2605", "--dry-run", "--format", "json"])
    doc = json.loads(capsys.readouterr().out)
    assert code == 0
    assert doc["mode"] == "dry-run"
    assert set(doc["summary"]["timeframes"]) == {"15m", "1H", "4H"}
    assert doc["request"]["messages"][1]["role"] == "user"


def test_dry_run_show_prompt(sample_csv, capsys):
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605", "--dry-run", "--show-prompt"]) == 0
    assert "## Request preview (not sent)" in capsys.readouterr().out


def test_dry_run_never_touches_network(sample_csv, monkeypatch, capsys):
    def boom(*a, **k):
        raise AssertionError("network call attempted in dry-run")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605", "--dry-run"]) == 0


def test_out_file(sample_csv, tmp_path, capsys):
    target = tmp_path / "brief.md"
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605", "--dry-run", "--out", str(target)]) == 0
    assert capsys.readouterr().out == ""
    assert target.read_text(encoding="utf-8").startswith("# SIM2605")


def test_model_option_in_dry_run(sample_csv, capsys):
    cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605", "--dry-run", "-f", "json", "--model", "grok-4-fast"])
    assert json.loads(capsys.readouterr().out)["model"] == "grok-4-fast"


def test_live_mode_mocked(sample_csv, monkeypatch, capsys):
    monkeypatch.setattr(cli, "call_grok", lambda summary, model: "# Grok says hello")
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605"]) == 0
    assert capsys.readouterr().out == "# Grok says hello\n"


def test_live_mode_json_mocked(sample_csv, monkeypatch, capsys):
    monkeypatch.setattr(cli, "call_grok", lambda summary, model: "hello")
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605", "-f", "json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["mode"] == "live" and doc["brief_markdown"] == "hello"


def test_live_mode_without_key(sample_csv, monkeypatch, capsys):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "SIM2605"]) == 1
    assert "XAI_API_KEY is not set" in capsys.readouterr().err


def test_bad_input(tmp_path, capsys):
    assert cli.main(["analyze", "-i", str(tmp_path / "missing.csv"), "-s", "SIM2605", "--dry-run"]) == 1
    assert "error:" in capsys.readouterr().err


def test_bad_symbol(sample_csv, capsys):
    assert cli.main(["analyze", "-i", str(sample_csv), "-s", "bad symbol", "--dry-run"]) == 1


def test_missing_subcommand():
    with pytest.raises(SystemExit) as exc:
        cli.main([])
    assert exc.value.code == 2


def test_module_entrypoint(sample_csv):
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "grok_futures_brief", "analyze", "-i", str(sample_csv), "-s", "SIM2605", "--dry-run"],
        cwd=root,
        env={"PYTHONPATH": str(root / "src"), "PATH": ""},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "SIM2605" in proc.stdout
