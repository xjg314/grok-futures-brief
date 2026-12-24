from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_ohlcv_15m.csv"


@pytest.fixture
def sample_csv() -> Path:
    return SAMPLE


@pytest.fixture
def write_csv(tmp_path):
    def _write(text: str, name: str = "bars.csv") -> Path:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return path

    return _write














