from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent
ANALYSIS_DIR = PROJECT_ROOT / "analysis_results"
LLM_ANALYSIS_DIR = PROJECT_ROOT / "llm_analysis_results"
REPORT_DIR = PROJECT_ROOT / "github_reports"


RISK_TERMS = {
    "high": [
        "outbreak",
        "epidemic",
        "pandemic",
        "mortality",
        "fatal",
        "death",
        "severe",
        "variant",
        "resistance",
        "mutation",
        "확산",
        "사망",
        "중증",
        "변이",
        "내성",
        "유행",
        "집단감염",
    ],
    "medium": [
        "increase",
        "surge",
        "cluster",
        "transmission",
        "hospitalization",
        "vaccine",
        "증가",
        "전파",
        "입원",
        "백신",
        "위험",
        "감염",
    ],
}


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def _json_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(
        [p for p in directory.iterdir() if p.suffix == ".json"],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def latest_analysis_file() -> Path | None:
    files = [
        p
        for p in _json_files(ANALYSIS_DIR)
        if p.name.startswith("comprehensive_analysis_")
    ]
    return files[0] if files else None


def latest_llm_result_file() -> Path | None:
    files = [
        p
        for p in _json_files(LLM_ANALYSIS_DIR)
        if p.name.startswith("llm_results_")
    ]
    return files[0] if files else None


def _truncate(text: str, limit: int = 900) -> str:
    text = re.sub(r"\s+", " ", str(text)).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _extract_keywords(analysis_data: dict[str, Any], limit: int = 18) -> list[str]:
    results = analysis_data.get("analysis_results", {})
    candidates: list[str] = []

    for method_result in results.values():
        if not isinstance(method_result, dict):
            continue
        keywords = method_result.get("keywords") or method_result.get("top_keywords")
        if isinstance(keywords, list):
            for item in keywords:
                if isinstance(item, str):
                    candidates.append(item)
                elif isinstance(item, (list, tuple)) and item:
                    candidates.append(str(item[0]))
                elif isinstance(item, dict):
                    term = item.get("keyword") or item.get("word") or item.get("term")
                    if term:
                        candidates.append(str(term))

        topics = method_result.get("topics")
        if isinstance(topics, list):
            for topic in topics:
                if isinstance(topic, dict):
                    words = topic.get("words") or topic.get("keywords")
                    if isinstance(words, list):
                        candidates.extend(str(word[0] if isinstance(word, list) else word) for word in words[:4])

    normalized = []
    seen = set()
    for keyword in candidates:
        keyword = keyword.strip()
        lowered = keyword.lower()
        if keyword and lowered not in seen:
            seen.add(lowered)
            normalized.append(keyword)
    return normalized[:limit]


def _score_text(text: str) -> tuple[str, int]:
    lowered = text.lower()
    high_hits = sum(1 for term in RISK_TERMS["high"] if term.lower() in lowered)
    medium_hits = sum(1 for term in RISK_TERMS["medium"] if term.lower() in lowered)
    score = high_hits * 2 + medium_hits
    if score >= 5:
        return "high", score
    if score >= 2:
        return "medium", score
    return "watch", score


def _extract_llm_sections(llm_data: dict[str, Any], limit: int = 8) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    per_source = llm_data.get("per_source")

    if isinstance(per_source, dict):
        for source, text in per_source.items():
            risk, score = _score_text(str(text))
            sections.append(
                {
                    "source": source,
                    "risk": risk,
                    "score": score,
                    "summary": _truncate(str(text), 850),
                }
            )

    if not sections and isinstance(llm_data.get("summaries"), list):
        grouped: dict[str, list[str]] = {}
        for item in llm_data["summaries"]:
            if not isinstance(item, dict):
                continue
            source = str(item.get("source") or "unknown")
            summary = str(item.get("summary") or "")
            grouped.setdefault(source, []).append(summary)
        for source, summaries in grouped.items():
            text = "\n\n".join(summaries[:3])
            risk, score = _score_text(text)
            sections.append(
                {
                    "source": source,
                    "risk": risk,
                    "score": score,
                    "summary": _truncate(text, 850),
                }
            )

    risk_order = {"high": 0, "medium": 1, "watch": 2}
    return sorted(sections, key=lambda item: (risk_order[item["risk"]], -item["score"], item["source"]))[:limit]


def build_report(
    analysis_file: str | None = None,
    llm_file: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    analysis_path = ANALYSIS_DIR / analysis_file if analysis_file else latest_analysis_file()
    llm_path = LLM_ANALYSIS_DIR / llm_file if llm_file else latest_llm_result_file()

    analysis_data = _read_json(analysis_path) if analysis_path and analysis_path.exists() else {}
    llm_data = _read_json(llm_path) if llm_path and llm_path.exists() else {}

    generated_at = datetime.now().isoformat(timespec="seconds")
    keywords = _extract_keywords(analysis_data)
    sections = _extract_llm_sections(llm_data)
    risk_counts = Counter(section["risk"] for section in sections)

    issue_title = title or f"Surveillance report: {generated_at[:10]} anomaly monitoring update"
    body = render_markdown(
        title=issue_title,
        generated_at=generated_at,
        analysis_path=analysis_path,
        llm_path=llm_path,
        analysis_data=analysis_data,
        keywords=keywords,
        sections=sections,
        risk_counts=risk_counts,
    )

    return {
        "title": issue_title,
        "body": body,
        "generated_at": generated_at,
        "analysis_file": analysis_path.name if analysis_path else None,
        "llm_file": llm_path.name if llm_path else None,
        "risk_counts": dict(risk_counts),
        "sections": sections,
    }


def render_markdown(
    title: str,
    generated_at: str,
    analysis_path: Path | None,
    llm_path: Path | None,
    analysis_data: dict[str, Any],
    keywords: list[str],
    sections: list[dict[str, Any]],
    risk_counts: Counter,
) -> str:
    metadata = analysis_data.get("metadata", {})
    total_documents = metadata.get("total_documents") or metadata.get("n_documents") or "unknown"
    sources = metadata.get("sources") or metadata.get("source_count") or "unknown"

    lines = [
        f"# {title}",
        "",
        "## Executive Summary",
        f"- Generated at: `{generated_at}`",
        f"- Analysis file: `{analysis_path.name if analysis_path else 'not available'}`",
        f"- LLM result file: `{llm_path.name if llm_path else 'not available'}`",
        f"- Documents analyzed: `{total_documents}`",
        f"- Sources represented: `{sources}`",
        f"- Risk buckets: high `{risk_counts.get('high', 0)}`, medium `{risk_counts.get('medium', 0)}`, watch `{risk_counts.get('watch', 0)}`",
        "",
        "## Key Signals",
    ]

    if keywords:
        lines.append("- " + ", ".join(f"`{keyword}`" for keyword in keywords[:18]))
    else:
        lines.append("- No keyword summary was available in the selected analysis result.")

    lines.extend(["", "## Evidence-Based Source Review"])
    if sections:
        for item in sections:
            lines.extend(
                [
                    f"### {item['source']} [{item['risk'].upper()}]",
                    f"- Heuristic risk score: `{item['score']}`",
                    f"- Evidence summary: {item['summary']}",
                    "",
                ]
            )
    else:
        lines.extend(
            [
                "- No completed LLM source summaries were found.",
                "- 추가확인필요: run or download LLM batch results before treating this report as evidence-backed.",
                "",
            ]
        )

    lines.extend(
        [
            "## Recommended Follow-Up",
            "- Review high and medium buckets first, especially claims involving mortality, mutation, resistance, vaccine escape, or rapid geographic spread.",
            "- Convert confirmed signals into tracked events with source URL, publication date, affected region, pathogen/disease, and confidence.",
            "- Mark unsupported or single-source claims as `추가확인필요` until corroborated by WHO/CDC/ECDC or peer-reviewed sources.",
            "- Feed false alarms and confirmed alerts back into threshold/prompt evaluation before the next monitoring cycle.",
            "",
            "## GitHub Reporting Checklist",
            "- [ ] Confirm source links and publication dates for each high-risk item.",
            "- [ ] Add labels: `surveillance`, `report`, and one of `risk/high`, `risk/medium`, `risk/watch`.",
            "- [ ] Assign reviewer for clinical or public-health interpretation.",
            "- [ ] Record disposition: confirmed event, false alarm, duplicate, or needs follow-up.",
        ]
    )

    return "\n".join(lines).strip() + "\n"


def save_report(report: dict[str, Any], output_dir: Path = REPORT_DIR) -> Path:
    output_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = output_dir / f"surveillance_github_report_{timestamp}.md"
    output_path.write_text(report["body"], encoding="utf-8")
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a GitHub-ready surveillance report.")
    parser.add_argument("--analysis-file", help="Specific file under analysis_results/")
    parser.add_argument("--llm-file", help="Specific file under llm_analysis_results/")
    parser.add_argument("--title", help="GitHub issue title")
    parser.add_argument("--output", help="Optional markdown output path")
    args = parser.parse_args()

    report = build_report(args.analysis_file, args.llm_file, args.title)
    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report["body"], encoding="utf-8")
    else:
        output_path = save_report(report)
    print(json.dumps({**report, "output_path": str(output_path)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
