## FIDP Alignment Benchmark: `ds_bank_statement_gold`

- **Run ID:** `eval_cfc4bbfae988`
- **Documents Evaluated:** `1`
- **IoU Overlap Threshold:** `>=0.5`
- **Git SHA:** `ef1b149107ab157ba746bcd9e1b8e4fbc0bc980d`
- **Execution Latency:** p50 `17.4ms` · p95 `17.4ms`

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
