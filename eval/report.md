# Prompt Engine — Agent Accuracy Report

Cases: 43


## Intent classification

- **Accuracy:** 1.000
- **Macro-F1:** 0.875  ·  **Weighted-F1:** 1.000

| intent | precision | recall | f1 | support |
|---|---|---|---|---|
| BUILD | 1.00 | 1.00 | 1.00 | 25 |
| MODIFY | 1.00 | 1.00 | 1.00 | 7 |
| QUESTION | 1.00 | 1.00 | 1.00 | 2 |
| DEBUG | 1.00 | 1.00 | 1.00 | 2 |
| DEPLOY | 1.00 | 1.00 | 1.00 | 3 |
| UNDO | 1.00 | 1.00 | 1.00 | 2 |
| CHAT | 1.00 | 1.00 | 1.00 | 2 |

Confusion matrix (rows = expected, cols = predicted):

| | BUILD | MODIFY | QUESTION | DEBUG | DEPLOY | UNDO | CHAT |
|---|---|---|---|---|---|---|---|
| **BUILD** | 25 | 0 | 0 | 0 | 0 | 0 | 0 |
| **MODIFY** | 0 | 7 | 0 | 0 | 0 | 0 | 0 |
| **QUESTION** | 0 | 0 | 2 | 0 | 0 | 0 | 0 |
| **DEBUG** | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| **DEPLOY** | 0 | 0 | 0 | 0 | 3 | 0 | 0 |
| **UNDO** | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| **CHAT** | 0 | 0 | 0 | 0 | 0 | 0 | 2 |

## Clarification gate (ask / don't-ask)

- BUILD cases scored: 25
- **Accuracy:** 0.800
- **Precision:** 0.706  ·  **Recall:** 1.000  ·  **F1:** 0.828
- **Cohen's kappa:** 0.606

## Question quality (LLM-as-judge, 0-1)

- Questions judged: 66
- **Mean quality:** 0.912
- **% passing (≥0.60):** 91%
