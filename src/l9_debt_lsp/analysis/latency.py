from __future__ import annotations

DOCUMENT_P95_MS = 200.0
EVALUATION_TIMEOUT_MS = 5000.0
# Budget for one document evaluated by the SDK source evaluator: a Semgrep
# process per document measured at ~4.7-4.9 s on a 4-core host (version
# detection ~1.5 s plus the scan), so the 5 s budget would time most out.
# The unavailable (fail-closed) path keeps EVALUATION_TIMEOUT_MS.
SDK_EVALUATION_TIMEOUT_MS = 15000.0


def classify_latency(
    latency_ms: float,
    *,
    cancelled: bool = False,
    timed_out: bool = False,
) -> str:
    if timed_out:
        return "timed_out"
    if cancelled:
        return "cancelled"
    if latency_ms <= DOCUMENT_P95_MS:
        return "within_budget"
    if latency_ms <= DOCUMENT_P95_MS * 2:
        return "elevated"
    return "exceeded"
