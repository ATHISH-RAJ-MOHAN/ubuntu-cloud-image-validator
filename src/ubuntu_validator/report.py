"""JSON and static HTML report generation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Ubuntu image validation report</title>
  <style>
    body { font: 16px/1.5 system-ui, sans-serif; max-width: 1000px; margin: 2rem auto; padding: 0 1rem; color: #222; }
    h1 { color: #5e2750; } .PASS { color: #087f23; } .FAIL { color: #c7162b; }
    table { width: 100%; border-collapse: collapse; margin: 1rem 0; }
    th, td { text-align: left; padding: .6rem; border-bottom: 1px solid #ddd; vertical-align: top; }
    code { background: #f4f4f4; padding: .15rem .3rem; }
  </style>
</head>
<body>
  <h1>Ubuntu cloud image validation</h1>
  <h2 class="{{ report.overall_status }}">{{ report.overall_status }} — release {{ "ready" if report.release_ready else "not ready" }}</h2>
  <p><strong>Execution mode:</strong> {{ report.execution_mode | upper }}</p>
  <p><strong>Ubuntu:</strong> {{ report.release }} | <strong>Region:</strong> {{ report.region }} |
     <strong>AMI:</strong> <code>{{ report.ami.id or "unavailable" }}</code> ({{ report.ami.source }})</p>
  <p><strong>Started:</strong> {{ report.started_at }} | <strong>Duration:</strong> {{ report.duration_seconds }}s</p>
  <table>
    <thead><tr><th>Check</th><th>Result</th><th>Duration</th><th>Details / failure</th></tr></thead>
    <tbody>{% for check in report.checks %}
      <tr><td>{{ check.name }}</td><td class="{{ "PASS" if check.passed else "FAIL" }}">{{ "PASS" if check.passed else "FAIL" }}</td>
      <td>{{ check.duration_seconds }}s</td><td>{{ check.failure_reason or check.details }}</td></tr>
    {% endfor %}</tbody>
  </table>
  <h2>Cleanup</h2>
  <p>SSH closed: {{ report.cleanup.ssh_closed }} | Instance terminated: {{ report.cleanup.instance_terminated }}</p>
  {% if report.cleanup.errors %}<ul>{% for error in report.cleanup.errors %}<li>{{ error }}</li>{% endfor %}</ul>{% endif %}
</body></html>
"""


def write_reports(report: dict[str, Any], output_directory: Path) -> tuple[Path, Path]:
    """Write deterministic report filenames and return their paths."""
    output_directory.mkdir(parents=True, exist_ok=True)
    json_path = output_directory / "validation-report.json"
    html_path = output_directory / "validation-report.html"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    environment = Environment(autoescape=select_autoescape(["html", "xml"]))
    html_path.write_text(
        environment.from_string(HTML_TEMPLATE).render(report=report), encoding="utf-8"
    )
    return json_path, html_path

