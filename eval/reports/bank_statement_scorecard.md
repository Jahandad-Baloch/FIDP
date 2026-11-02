## FIDP Alignment Benchmark: `ds_bank_statement_gold`

- **Run ID:** `eval_f31c92b36e6a`
- **Documents Evaluated:** `1`
- **IoU Overlap Threshold:** `>=0.5`
- **Git SHA:** `ed6c4a9cfe655c9e52ebdc8f110f962ecce582aa`
- **Execution Latency:** p50 `17.9ms` · p95 `17.9ms`

### Key Performance Indicators

| Metric | Score | Gate Threshold | Status |
| :--- | :--- | :--- | :--- |
| **Link Precision** | **100.0%** | $\ge 90.0\%$ | ✅ PASS |
| **Link Recall** | **100.0%** | $\ge 85.0\%$ | ✅ PASS |
| **Field Coverage** | **100.0%** | $\ge 90.0\%$ | ✅ PASS |
| **Mean Bounding IoU** | **1.00** | $\ge 0.70$ | ✅ PASS |
| **Row Match Rate** | **100.0%** | $\ge 90.0\%$ | ✅ PASS |

### Field-Type Breakdown

| Field Type | Ground Truth | Linked | Correct (IoU $\ge$ 0.5) | Precision | Recall |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `amount` | 48 | 48 | 48 | 100.0% | 100.0% |
| `date` | 23 | 23 | 23 | 100.0% | 100.0% |
| `id` | 1 | 1 | 1 | 100.0% | 100.0% |
| `text` | 23 | 23 | 23 | 100.0% | 100.0% |

### Evaluated Case Summaries

| Case ID | Precision | Recall | Mean IoU | Failures |
| :--- | :--- | :--- | :--- | :--- |
| `case_scotiabank_1` | 100.0% | 100.0% | 1.00 | 3 error(s) |
