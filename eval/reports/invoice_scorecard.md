## FIDP Alignment Benchmark: `ds_invoice_gold`

- **Run ID:** `eval_ea2ebab86f8e`
- **Documents Evaluated:** `3`
- **IoU Overlap Threshold:** `>=0.5`
- **Git SHA:** `ef1b149107ab157ba746bcd9e1b8e4fbc0bc980d`
- **Execution Latency:** p50 `5.9ms` · p95 `16.2ms`

### Key Performance Indicators

| Metric | Score | Gate Threshold | Status |
| :--- | :--- | :--- | :--- |
| **Link Precision** | **96.1%** | $\ge 90.0\%$ | ✅ PASS |
| **Link Recall** | **71.0%** | $\ge 85.0\%$ | ❌ FAIL |
| **Field Coverage** | **73.9%** | $\ge 90.0\%$ | ❌ FAIL |
| **Mean Bounding IoU** | **0.97** | $\ge 0.70$ | ✅ PASS |
| **Row Match Rate** | **66.7%** | $\ge 90.0\%$ | ❌ FAIL |

### Field-Type Breakdown

| Field Type | Ground Truth | Linked | Correct (IoU $\ge$ 0.5) | Precision | Recall |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `amount` | 45 | 33 | 31 | 93.9% | 68.9% |
| `date` | 6 | 6 | 6 | 100.0% | 100.0% |
| `id` | 3 | 1 | 1 | 100.0% | 33.3% |
| `text` | 15 | 11 | 11 | 100.0% | 73.3% |

### Evaluated Case Summaries

| Case ID | Precision | Recall | Mean IoU | Failures |
| :--- | :--- | :--- | :--- | :--- |
| `case_acme_cloud` | 100.0% | 96.3% | 0.99 | 1 error(s) |
| `case_techcorp_hardware` | 100.0% | 30.4% | 1.00 | 16 error(s) |
| `case_nordic_logistics` | 88.9% | 84.2% | 0.91 | 3 error(s) |
