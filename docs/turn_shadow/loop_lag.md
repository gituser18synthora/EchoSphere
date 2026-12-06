# Local event-loop gate

Synthetic 16 kHz mono PCM every 20 ms with scripted speech edges, mock services and staggered calls. Each call runs one greeting, question, reply and confirmed interruption. PCM continues throughout the trial. Transcript callbacks enter at the mock STT output. Each trial measures one warmed event loop in a fresh Linux process. No real calls were observed.

| Calls | Policy | Samples | Lag p50 / p95 / p99 / max (ms) | CPU s | Peak RSS KiB | Max shadow queue | Sink drops / errors |
| ---: | --- | ---: | --- | ---: | ---: | ---: | --- |
| 1 | legacy | 6000 | 0.854 / 1.347 / 1.511 / 36.136 | 13.96 | 270908 | n/a | 0 / 0 |
| 1 | shadow | 6000 | 0.877 / 1.365 / 1.487 / 30.166 | 14.87 | 279120 | 20 | 0 / 0 |
| 1 | shadow | 6000 | 0.853 / 1.360 / 1.470 / 30.383 | 15.81 | 277736 | 21 | 0 / 0 |
| 1 | legacy | 6000 | 0.866 / 1.403 / 1.480 / 25.048 | 14.64 | 277732 | n/a | 0 / 0 |
| 5 | legacy | 6000 | 7.707 / 19.125 / 30.052 / 63.805 | 70.28 | 377204 | n/a | 0 / 0 |
| 5 | shadow | 6000 | 8.206 / 18.431 / 25.904 / 41.678 | 68.22 | 368456 | 86 | 0 / 0 |
| 5 | shadow | 6000 | 8.647 / 18.069 / 25.273 / 52.715 | 70.24 | 369836 | 91 | 0 / 0 |
| 5 | legacy | 6000 | 5.573 / 16.164 / 22.666 / 61.090 | 70.61 | 369916 | n/a | 0 / 0 |
| 8 | legacy | 6000 | 21.321 / 34.411 / 45.281 / 80.458 | 72.14 | 414400 | n/a | 0 / 0 |
| 8 | shadow | 6000 | 23.730 / 39.718 / 52.570 / 81.503 | 72.50 | 443472 | 75 | 0 / 0 |
| 8 | shadow | 6000 | 12.669 / 35.533 / 47.330 / 85.000 | 75.22 | 406520 | 65 | 0 / 0 |
| 8 | legacy | 6000 | 19.024 / 35.295 / 46.352 / 66.391 | 75.01 | 356128 | n/a | 0 / 0 |

The comparison uses the pooled p99 of both runs for each policy. The allowance is the larger absolute difference between same-policy p99s. Fewer than 1,000 samples in any trial gives an inconclusive verdict.

| Calls | Pooled p99 legacy / shadow (ms) | Legacy spread (ms) | Shadow spread (ms) | Verdict |
| ---: | ---: | ---: | ---: | --- |
| 1 | 1.493 / 1.483 | 0.031 | 0.018 | no_worse |
| 5 | 26.799 / 25.692 | 7.386 | 0.630 | no_worse |
| 8 | 45.847 / 49.589 | 1.072 | 5.241 | no_worse |
