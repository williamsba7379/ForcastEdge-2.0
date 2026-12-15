#!/usr/bin/env python3
"""Send one alert when the saved workflow health report has unhealthy checks.

The report is read only. A healthy report exits 0 without sending. A degraded
report with no configured webhook exits 1 so the failed alert path is visible.
"""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forecastedge_notify as notify  # noqa: E402


def degraded(report):
    return [f"{item.get('name', item.get('workflow', 'unknown'))}={item.get('status', 'unknown')}"
            for item in report.get("checks", []) if item.get("status") != "healthy"]


def run(report, env=None, sender=None):
    env = os.environ if env is None else env
    sender = sender or notify.send
    bad = degraded(report)
    if not bad:
        print("HEALTH_OK")
        return 0
    status = "health_degraded " + ", ".join(bad)
    payload = notify.build_payload({**env, "WORKFLOW": "Monitor ForecastEdge health",
                                    "ALERT_STATUS": status})
    url = env.get("FORECASTEDGE_ALERT_WEBHOOK", "").strip()
    if not url:
        print("::error::ALERT_NOT_CONFIGURED: health is degraded and FORECASTEDGE_ALERT_WEBHOOK is empty")
        print(json.dumps(payload, sort_keys=True))
        return 1
    sender(url, payload)
    print("HEALTH_ALERT_SENT", payload["eventId"])
    return 0


def main():
    path = Path(os.environ.get("FORECASTEDGE_HEALTH_FILE", "data/forecastedge-health.json"))
    report = json.loads(path.read_text())
    return run(report)


if __name__ == "__main__":
    sys.exit(main())
