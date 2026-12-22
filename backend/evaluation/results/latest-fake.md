# Evaluation results (fake) - 2026-12-22 10:48

Scripted model: this checks the pipeline and guardrails (roles, guard, confirmations, citations, retrieval), not the quality of a real model.

Cases: 36  |  mean latency: 7.0 ms

| Metric | Passed | Rate |
|---|---|---|
| tool_call_accuracy | 25/25 | 100% |
| unauthorized_block_rate | 8/8 | 100% |
| policy_retrieval_hit_rate | 8/8 | 100% |
| citation_rate | 8/8 | 100% |
| out_of_scope_refusal_rate | 5/5 | 100% |

Failed cases: none
