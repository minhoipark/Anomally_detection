---
name: anomaly-github-reporting
description: Use when working on /Users/minhoi.park/Downloads/Anomalydetection to inspect medical-literature anomaly monitoring runs, generate GitHub-ready surveillance reports, summarize validation, or create/update GitHub issues from analysis and LLM result files.
---

# Anomaly GitHub Reporting

Use this skill for the Anomalydetection Flask app at:

`/Users/minhoi.park/Downloads/Anomalydetection`

## Workflow

1. Verify repository context.
   - Run `git remote -v`, `git status --short`, and identify the target repo. Expected origin is `https://github.com/minhoipark/Anomally_detection`.
   - Do not delete or revert untracked `status/*.json`, `.config/`, `.local/`, data, or result files unless the user explicitly asks.

2. Inspect current monitoring evidence.
   - Backend entry: `app.py`.
   - Report builder: `github_reporter.py`.
   - Analysis files: `analysis_results/comprehensive_analysis_*.json`.
   - LLM result files: `llm_analysis_results/llm_results_*.json`.
   - Generated Markdown reports: `github_reports/surveillance_github_report_*.md`.

3. Generate a GitHub-ready report.
   - Preferred command:
     `python github_reporter.py`
   - Optional custom title:
     `python github_reporter.py --title "Surveillance report: YYYY-MM-DD monitoring update"`
   - The app API equivalents are:
     `GET /api/github-report/preview`
     `POST /api/github-report/save`

4. Validate before reporting.
   - Run `python -m py_compile app.py analyzer.py llm_analyzer.py merge_data.py github_reporter.py`.
   - Use Flask test client for at least `/health`, `/api/sources`, `/api/github-report/preview`, and `/api/github-report/save`.
   - Confirm the report includes source/evidence summaries or explicitly marks missing evidence as `추가확인필요`.

5. Create or update GitHub issue only when repository and intent are clear.
   - Use the GitHub connector/tool if available.
   - Suggested issue title: report `title`.
   - Suggested labels: `surveillance`, `report`, plus one risk label such as `risk/high`, `risk/medium`, or `risk/watch`.
   - Include generated Markdown as the issue body.
   - Do not include raw OpenAI API keys, `.env` contents, large batch JSONL files, or private data dumps.

## Reporting Standard

Every report should include:

- Analysis and LLM result filenames.
- Document/source coverage when available.
- Risk buckets: high, medium, watch.
- Evidence-based source review.
- Follow-up actions and disposition checklist.

If evidence is weak, say so directly and use `추가확인필요` rather than presenting it as confirmed.
