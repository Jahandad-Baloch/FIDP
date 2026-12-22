### Evaluation `eval_d5931736609d` on `ds_bank_statement_gold` (1 documents, IoU >= 0.5)

Link precision **100.0%** · recall **100.0%** · coverage **100.0%** · mean IoU **1.00**

## FIDP Alignment Benchmark: `ds_bank_statement_gold`

- **Run ID:** `eval_d5931736609d`
- **Documents Evaluated:** `1`
- **IoU Overlap Threshold:** `>=0.5`
- **Git SHA:** `30273c60d6d1d0e6b635423938f0920318deada2`
- **Execution Latency:** p50 `128.2ms` · p95 `128.2ms`

### Key Performance Indicators

| Metric | Score | Gate Threshold | Status |
| :--- | :--- | :--- | :--- |
| **link_precision** | **100.0%** | ≥ 95.0% | ✅ PASS |
| **link_recall** | **100.0%** | ≥ 95.0% | ✅ PASS |
| **coverage** | **100.0%** | ≥ 95.0% | ✅ PASS |
| **mean_iou** | **1.00** | ≥ 0.85 | ✅ PASS |
| **row_match_rate** | **100.0%** | ≥ 95.0% | ✅ PASS |

### Field-Type Breakdown

| Field type | Links | Linked | Correct | Precision | Recall |
|---|---|---|---|---|---|
| amount | 48 | 48 | 48 | 100.0% | 100.0% |
| date | 24 | 24 | 24 | 100.0% | 100.0% |
| id | 1 | 1 | 1 | 100.0% | 100.0% |
| text | 25 | 25 | 25 | 100.0% | 100.0% |

### Evaluated Case Summaries

| Case ID | Precision | Recall | Mean IoU | Failures |
| :--- | :--- | :--- | :--- | :--- |
| `case_scotiabank_1` | 100.0% | 100.0% | 1.00 | None (clean) |
