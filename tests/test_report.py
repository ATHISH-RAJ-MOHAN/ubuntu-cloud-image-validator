import json
from pathlib import Path

from ubuntu_validator.report import write_reports


def sample_report():
    return {
        "overall_status": "FAIL",
        "release_ready": False,
        "execution_mode": "simulated",
        "release": "24.04",
        "region": "us-west-2",
        "ami": {"id": "ami-1", "source": "custom"},
        "started_at": "2026-01-01T00:00:00Z",
        "duration_seconds": 1.2,
        "checks": [
            {
                "name": "Unsafe <name>",
                "passed": False,
                "duration_seconds": 0.2,
                "details": "bad",
                "failure_reason": "failure <script>alert(1)</script>",
            }
        ],
        "cleanup": {"ssh_closed": True, "instance_terminated": True, "errors": []},
    }


def test_write_reports_creates_valid_json_and_html(tmp_path: Path):
    json_path, html_path = write_reports(sample_report(), tmp_path / "nested")
    assert json.loads(json_path.read_text(encoding="utf-8"))["execution_mode"] == "simulated"
    assert "SIMULATED" in html_path.read_text(encoding="utf-8")


def test_html_escapes_failure_details(tmp_path: Path):
    _, html_path = write_reports(sample_report(), tmp_path)
    html = html_path.read_text(encoding="utf-8")
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html

