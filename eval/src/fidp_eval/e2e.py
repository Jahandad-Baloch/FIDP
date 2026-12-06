# File: eval/src/fidp_eval/e2e.py
"""Tier-3 end-to-end benchmark against a RUNNING FIDP API (no fidp_api import).

Uploads dataset PDFs, forces a fresh run (dedup-safe rerun with optional provider/model
override), waits for terminal status, and scores extraction accuracy, deterministic
validation pass rate, review burden, alignment IoU (when ground-truth links exist),
latency, and cost.

Env: FIDP_EVAL_API_URL (default http://localhost:8000), FIDP_EVAL_TOKEN (optional bearer).
CLI: uv run python -m fidp_eval.e2e eval/datasets/demo_statements_e2e.json \
       --provider cohere --model command-a-03-2025 --out eval/reports/e2e_cohere.md
"""

from __future__ import annotations

import argparse
import os
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import fmean
from typing import Any, cast

import httpx
from fidp_contracts.common import new_id, utcnow
from fidp_contracts.doctypes.registry import AnyResult
from fidp_contracts.evaluation import EvalCaseResult, EvalDataset, EvalFailure, EvalMetrics
from fidp_contracts.settings import LlmProvider, LlmSelection
from fidp_core.doctypes import get_profile
from fidp_core.pointers import get_ptr, iter_leaves
from pydantic import BaseModel, TypeAdapter

from .runner import aggregate
from .score import pointer_types, score_alignment

_RESULT = TypeAdapter(AnyResult)
_TERMINAL = {"needs_review", "approved", "exported", "failed", "cancelled"}


class E2ECaseResult(BaseModel):
    case_id: str
    document_id: str
    run_id: str | None
    status: str
    extraction_accuracy: float | None = None
    validation_passed: bool | None = None
    failed_checks: list[str] = []
    review_pending: int | None = None
    metrics: EvalMetrics | None = None
    failures: list[EvalFailure] = []
    latency_ms: int | None = None
    cost_usd: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None


class E2EReport(BaseModel):
    run_id: str
    api_url: str
    dataset_id: str
    batch_id: str | None = None
    provider: str | None = None
    model: str | None = None
    started_at: Any
    cases: list[E2ECaseResult]
    aggregate: EvalMetrics | None
    mean_extraction_accuracy: float | None = None
    total_cost_usd: float


def _values_equal(expected: Any, actual: Any, pointer: str) -> bool:
    if expected is None and actual is None:
        return True
    if expected is None or actual is None:
        return False

    # Compare numeric decimals tolerantly ("90.00" == "90.0" == 90)
    try:
        return Decimal(str(expected).replace(",", "").strip()) == Decimal(
            str(actual).replace(",", "").strip()
        )
    except InvalidOperation:
        pass

    exp_s = str(expected).strip()
    act_s = str(actual).strip()
    if pointer == "/account_number_masked" and ("*" in exp_s or "*" in act_s):
        exp_tail = exp_s.replace(" ", "")[-4:]
        act_tail = act_s.replace(" ", "")[-4:]
        if len(exp_tail) == 4 and exp_tail == act_tail:
            return True
    return exp_s.casefold() == act_s.casefold()


def score_extraction(expected: dict[str, Any], actual: dict[str, Any]) -> float:
    """Compute leaf-level accuracy over all expected and unexpected non-null extraction leaves."""
    exp_leaves = set(iter_leaves(expected))
    act_leaves = set(iter_leaves(actual))
    all_ptrs = exp_leaves | act_leaves
    if not all_ptrs:
        return 1.0
    matched = sum(1 for p in all_ptrs if _values_equal(get_ptr(expected, p), get_ptr(actual, p), p))
    return round(matched / len(all_ptrs), 4)


class E2EClient:
    def __init__(self, base_url: str, token: str | None, timeout_s: float = 300.0):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.c = httpx.Client(base_url=base_url, headers=headers, timeout=30.0)
        self.timeout_s = timeout_s

    def login(self, email: str, password: str) -> None:
        r = self.c.post("/api/v1/auth/login", json={"email": email, "password": password})
        r.raise_for_status()
        token = r.json()["access_token"]
        self.c.headers["Authorization"] = f"Bearer {token}"

    def upload(
        self,
        pdf: Path,
        doc_type: str,
        *,
        batch_id: str | None = None,
        on_duplicate: str = "rerun",
    ) -> dict[str, Any]:
        data: dict[str, str] = {
            "requested_type": doc_type,
            "processing_mode": "realtime",
            "on_duplicate": on_duplicate,
        }
        if batch_id:
            data["batch_id"] = batch_id
        with pdf.open("rb") as fh:
            r = self.c.post(
                "/api/v1/documents",
                files={"file": (pdf.name, fh, "application/pdf")},
                data=data,
            )
        r.raise_for_status()
        return cast(dict[str, Any], r.json())

    def detail(self, doc_id: str) -> dict[str, Any]:
        r = self.c.get(f"/api/v1/documents/{doc_id}")
        r.raise_for_status()
        return cast(dict[str, Any], r.json())

    def wait_terminal(self, doc_id: str, *, expected_run_id: str | None) -> dict[str, Any]:
        t0 = time.monotonic()
        while time.monotonic() - t0 < self.timeout_s:
            d = self.detail(doc_id)
            rec = d["record"]
            run_matches = expected_run_id is None or rec.get("current_run_id") == expected_run_id
            if run_matches and rec["status"] in _TERMINAL:
                return d
            time.sleep(2.0)
        raise TimeoutError(f"Document {doc_id} did not reach terminal status in {self.timeout_s}s")

    def result(self, doc_id: str) -> Any:
        r = self.c.get(f"/api/v1/documents/{doc_id}/result")
        r.raise_for_status()
        return _RESULT.validate_python(r.json())

    def reasoning(self, run_id: str) -> dict[str, Any]:
        r = self.c.get(f"/api/v1/runs/{run_id}/reasoning")
        return r.json() if r.status_code == 200 else {}

    def set_llm(self, llm: LlmSelection) -> None:
        r = self.c.patch("/api/v1/settings", json={"llm": llm.model_dump(mode="json")})
        r.raise_for_status()

    def bulk_delete(self, document_ids: list[str]) -> None:
        r = self.c.post(
            "/api/v1/documents/bulk",
            json={"action": "delete", "document_ids": document_ids},
        )
        r.raise_for_status()


def run_e2e(
    dataset: EvalDataset,
    root: Path,
    client: E2EClient,
    api_url: str,
    llm: LlmSelection | None = None,
    batch_id: str | None = None,
) -> E2EReport:
    cases: list[E2ECaseResult] = []
    scored_align: list[EvalCaseResult] = []
    ext_scores: list[float] = []

    if llm is not None:
        client.set_llm(llm)

    for case in dataset.cases:
        # Rerun-on-upload: one fresh, batch-tagged run per case; no separate bulk rerun.
        doc = client.upload(root / case.pdf_path, case.spec.document_type.value, batch_id=batch_id)
        target_run_id = doc.get("current_run_id")
        detail = client.wait_terminal(doc["document_id"], expected_run_id=target_run_id)
        rec = detail["record"]
        run_id = rec.get("current_run_id")
        usage = client.reasoning(run_id) if run_id else {}
        review_summary = rec.get("review_summary") or {}

        entry = E2ECaseResult(
            case_id=case.case_id,
            document_id=doc["document_id"],
            run_id=run_id,
            status=rec["status"],
            review_pending=review_summary.get("pending"),
            latency_ms=usage.get("latency_ms"),
            cost_usd=usage.get("cost_usd"),
            tokens_in=usage.get("tokens_in"),
            tokens_out=usage.get("tokens_out"),
        )
        if rec["status"] not in {"failed", "cancelled"}:
            res = client.result(doc["document_id"])
            extraction = res.extraction.model_dump(mode="json")
            ext_acc = score_extraction(case.truth.expected_extraction, extraction)
            entry.extraction_accuracy = ext_acc
            ext_scores.append(ext_acc)

            failed = [c.id for c in res.validation.checks if c.status.value == "failed"]
            entry.validation_passed = len(failed) == 0
            entry.failed_checks = failed

            if case.truth.links:
                profile = get_profile(case.spec.document_type)
                metrics, failures = score_alignment(
                    res.provenance,
                    case.truth,
                    pointer_types(profile, extraction),
                    extraction=extraction,
                )
                metrics.extraction_accuracy = ext_acc
                entry.metrics, entry.failures = metrics, failures
                scored_align.append(
                    EvalCaseResult(
                        case_id=case.case_id,
                        metrics=metrics,
                        report=None,
                        failures=failures,
                    )
                )
        cases.append(entry)

    agg = aggregate(scored_align) if scored_align else None
    mean_ext = round(fmean(ext_scores), 4) if ext_scores else None
    if agg is not None:
        agg.extraction_accuracy = mean_ext

    return E2EReport(
        run_id=new_id("e2e"),
        api_url=api_url,
        dataset_id=dataset.dataset_id,
        provider=llm.provider.value if llm else None,
        model=llm.model if llm else None,
        started_at=utcnow(),
        cases=cases,
        aggregate=agg,
        mean_extraction_accuracy=mean_ext,
        total_cost_usd=round(sum(c.cost_usd or 0.0 for c in cases), 6),
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fidp-eval-e2e")
    ap.add_argument("dataset", type=Path)
    ap.add_argument(
        "--api-url", default=os.environ.get("FIDP_EVAL_API_URL", "http://localhost:8000")
    )
    ap.add_argument("--provider", choices=[p.value for p in LlmProvider])
    ap.add_argument("--model")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--email", help="Optional login email when FIDP_AUTH_MODE=token")
    ap.add_argument("--password", help="Optional login password when FIDP_AUTH_MODE=token")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument(
        "--cleanup",
        action="store_true",
        help="Soft-delete benchmark documents after scoring to keep the operator queue clean",
    )

    args = ap.parse_args(argv)

    if bool(args.provider) != bool(args.model):
        ap.error("--provider and --model must be provided together")

    llm = (
        LlmSelection(
            provider=LlmProvider(args.provider),
            model=args.model,
            temperature=args.temperature,
        )
        if args.provider and args.model
        else None
    )

    ds = EvalDataset.model_validate_json(args.dataset.read_text(encoding="utf-8"))
    client = E2EClient(args.api_url, os.environ.get("FIDP_EVAL_TOKEN"))
    if args.email and args.password:
        client.login(args.email, args.password)
    stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
    batch_id = f"eval_{llm.provider.value if llm else 'default'}_{stamp}"
    report = run_e2e(ds, args.dataset.parent, client, args.api_url, llm=llm, batch_id=batch_id)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    model_label = f"{report.provider}/{report.model}" if report.model else "user-settings-default"
    lines = [
        f"## FIDP E2E Benchmark `{report.run_id}` · `{model_label}` → {report.api_url}",
        "",
    ]
    summary_parts: list[str] = []
    if report.aggregate:
        summary_parts.append(f"Link P **{report.aggregate.link_precision:.1%}**")
        summary_parts.append(f"R **{report.aggregate.link_recall:.1%}**")
    if report.mean_extraction_accuracy is not None:
        summary_parts.append(f"Extraction accuracy **{report.mean_extraction_accuracy:.1%}**")
    summary_parts.append(f"Total cost **${report.total_cost_usd:.4f}**")
    lines.append(" · ".join(summary_parts))

    lines += [
        "",
        "| Case | Status | Extraction | Validation | Review Pending | Link P | Latency | Cost |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for c in report.cases:
        prec = f"{c.metrics.link_precision:.1%}" if c.metrics else "—"
        ext = f"{c.extraction_accuracy:.1%}" if c.extraction_accuracy is not None else "—"
        val = (
            "PASS"
            if c.validation_passed is True
            else (f"FAIL ({', '.join(c.failed_checks)})" if c.validation_passed is False else "—")
        )
        pending = str(c.review_pending) if c.review_pending is not None else "—"
        lat = f"{c.latency_ms}ms" if c.latency_ms is not None else "—"
        cost = f"${c.cost_usd:.4f}" if c.cost_usd is not None else "—"
        lines.append(
            f"| {c.case_id} | {c.status} | {ext} | {val} | {pending} | {prec} | {lat} | {cost} |"
        )

    md = "\n".join(lines) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"\nOutput saved to {args.out}")
    else:
        print(md)
    if args.cleanup:
        client.bulk_delete([c.document_id for c in report.cases])
        print(f"Cleaned up {len(report.cases)} benchmark document(s) (batch {batch_id}).")

    return 0  # trend-tracked; never gates CI


if __name__ == "__main__":
    raise SystemExit(main())
