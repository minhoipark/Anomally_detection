from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import github_reporter


PROJECT_ROOT = Path(__file__).resolve().parent
STORE_DIR = PROJECT_ROOT / "surveillance_state"
EVENTS_FILE = STORE_DIR / "events.json"
REPORTS_DIR = STORE_DIR / "reports"


SOURCE_TRUST = {
    "WHO": 2.0,
    "CDC": 2.0,
    "ECDC": 2.0,
    "NEJM": 1.8,
    "BMJ": 1.8,
    "PubMed": 1.4,
    "JMCR": 1.3,
    "IDSA": 1.2,
    "Virology Blog": 1.0,
    "medRxiv": 0.8,
}


ALERT_THRESHOLD = 8.0
CONFIDENCE_THRESHOLD = 0.62


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _load_events() -> list[dict[str, Any]]:
    if not EVENTS_FILE.exists():
        return []
    with EVENTS_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _save_events(events: list[dict[str, Any]]) -> None:
    STORE_DIR.mkdir(exist_ok=True)
    tmp_path = EVENTS_FILE.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(EVENTS_FILE)


def _event_id(source: str, evidence: str) -> str:
    digest = hashlib.sha1(f"{source}:{evidence}".encode("utf-8")).hexdigest()
    return f"evt_{digest[:12]}"


def _title_from_summary(source: str, summary: str) -> str:
    text = re.sub(r"^[•\\-\\s]+", "", summary.strip())
    text = re.split(r"(?<=[.!?。])\\s+| 근거:", text, maxsplit=1)[0]
    if not text:
        text = f"{source} surveillance signal"
    return text[:120]


def _extract_evidence(summary: str) -> list[str]:
    quoted = re.findall(r'"([^"]{6,160})"', summary)
    if quoted:
        return quoted[:5]
    bullets = [part.strip(" •-\n\t") for part in re.split(r"[•\\n]+", summary) if part.strip()]
    return bullets[:3]


def _confidence(source: str, risk: str, score: int, evidence_count: int) -> float:
    trust = SOURCE_TRUST.get(source, 1.0)
    risk_bonus = {"high": 0.22, "medium": 0.12, "watch": 0.04}.get(risk, 0.04)
    raw = 0.28 + risk_bonus + min(score, 20) * 0.018 + min(evidence_count, 5) * 0.035 + trust * 0.055
    return round(min(raw, 0.96), 2)


def _risk_score(source: str, risk: str, score: int, confidence: float) -> float:
    trust = SOURCE_TRUST.get(source, 1.0)
    risk_weight = {"high": 4.0, "medium": 2.2, "watch": 1.0}.get(risk, 1.0)
    return round(score * 0.55 + trust * 1.2 + confidence * 3.0 + risk_weight, 2)


def analyze_latest_events(limit: int = 12) -> dict[str, Any]:
    report = github_reporter.build_report()
    existing = {event["id"]: event for event in _load_events()}
    generated_at = _now()
    generated: list[dict[str, Any]] = []

    for section in report.get("sections", [])[:limit]:
        source = str(section.get("source") or "unknown")
        summary = str(section.get("summary") or "")
        evidence = _extract_evidence(summary)
        risk = str(section.get("risk") or "watch")
        score = int(section.get("score") or 0)
        confidence = _confidence(source, risk, score, len(evidence))
        risk_score = _risk_score(source, risk, score, confidence)
        event_id = _event_id(source, summary[:500])

        previous = existing.get(event_id, {})
        status = previous.get("status") or ("alert" if risk_score >= ALERT_THRESHOLD else "watch")
        event = {
            "id": event_id,
            "title": previous.get("title") or _title_from_summary(source, summary),
            "source": source,
            "risk": risk,
            "risk_score": risk_score,
            "confidence": confidence,
            "status": status,
            "summary": summary,
            "evidence": evidence,
            "analysis_file": report.get("analysis_file"),
            "llm_file": report.get("llm_file"),
            "created_at": previous.get("created_at") or generated_at,
            "updated_at": generated_at,
            "feedback": previous.get("feedback", []),
        }
        generated.append(event)
        existing[event_id] = event

    events = sorted(existing.values(), key=lambda item: (item["risk_score"], item["updated_at"]), reverse=True)
    _save_events(events)
    return {
        "generated_at": generated_at,
        "source_report": {
            "analysis_file": report.get("analysis_file"),
            "llm_file": report.get("llm_file"),
        },
        "created_or_updated": len(generated),
        "events": generated,
        "alerts": [event for event in generated if is_alert(event)],
    }


def list_events(status: str | None = None) -> list[dict[str, Any]]:
    events = _load_events()
    if status:
        events = [event for event in events if event.get("status") == status]
    return sorted(events, key=lambda item: (item.get("risk_score", 0), item.get("updated_at", "")), reverse=True)


def is_alert(event: dict[str, Any]) -> bool:
    return event.get("status") == "alert" or (
        float(event.get("risk_score") or 0) >= ALERT_THRESHOLD
        and float(event.get("confidence") or 0) >= CONFIDENCE_THRESHOLD
    )


def list_alerts() -> list[dict[str, Any]]:
    return [event for event in list_events() if is_alert(event)]


def add_feedback(event_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    events = _load_events()
    for event in events:
        if event.get("id") != event_id:
            continue
        verdict = payload.get("verdict") or "needs_review"
        note = payload.get("note") or ""
        event.setdefault("feedback", []).append(
            {
                "verdict": verdict,
                "note": note,
                "created_at": _now(),
            }
        )
        if verdict in {"false_alarm", "duplicate"}:
            event["status"] = verdict
        elif verdict in {"confirmed", "confirmed_alert"}:
            event["status"] = "alert"
        elif verdict == "resolved":
            event["status"] = "resolved"
        else:
            event["status"] = "needs_review"
        event["updated_at"] = _now()
        _save_events(events)
        return event
    return None


def build_weekly_report(save: bool = True) -> dict[str, Any]:
    events = list_events()
    alerts = [event for event in events if is_alert(event)]
    risk_counts = Counter(event.get("risk", "watch") for event in events)
    generated_at = _now()

    lines = [
        f"# Weekly Surveillance Report ({generated_at[:10]})",
        "",
        "## Summary",
        f"- Generated at: `{generated_at}`",
        f"- Events tracked: `{len(events)}`",
        f"- Active alerts: `{len(alerts)}`",
        f"- Risk buckets: high `{risk_counts.get('high', 0)}`, medium `{risk_counts.get('medium', 0)}`, watch `{risk_counts.get('watch', 0)}`",
        "",
        "## Alerts",
    ]

    if alerts:
        for event in alerts[:10]:
            evidence = "; ".join(event.get("evidence") or ["추가확인필요"])
            lines.extend(
                [
                    f"### {event['title']}",
                    f"- Source: `{event['source']}`",
                    f"- Risk score: `{event['risk_score']}` / confidence `{event['confidence']}`",
                    f"- Status: `{event['status']}`",
                    f"- Evidence: {evidence}",
                    "",
                ]
            )
    else:
        lines.append("- No active alerts. 추가확인필요: run event analysis if no recent LLM result exists.")

    lines.extend(
        [
            "",
            "## Review Queue",
            "- Confirm high-risk alerts against primary sources.",
            "- Mark false alarms so threshold and prompt evaluation can be improved.",
            "- Promote confirmed alerts into the next GitHub reporting issue.",
        ]
    )
    body = "\n".join(lines).strip() + "\n"

    result = {
        "generated_at": generated_at,
        "event_count": len(events),
        "alert_count": len(alerts),
        "risk_counts": dict(risk_counts),
        "body": body,
    }
    if save:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORTS_DIR / f"weekly_surveillance_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        path.write_text(body, encoding="utf-8")
        result["output_file"] = path.name
        result["output_path"] = str(path)
    return result
