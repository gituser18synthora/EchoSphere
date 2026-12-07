# Local event-loop gate

Synthetic 16 kHz mono PCM every 20 ms with scripted speech edges, mock services and staggered calls. Each call runs one greeting, question, reply and confirmed interruption. PCM continues throughout the trial. Transcript callbacks enter at the mock STT output. Each trial measures one warmed event loop in a fresh Linux process. No real calls were observed.

| Calls | Policy | Samples | Lag p50 / p95 / p99 / max (ms) | CPU s | Peak RSS KiB | Max shadow queue | Sink drops / errors |
| ---: | --- | ---: | --- | ---: | ---: | ---: | --- |
| 1 | legacy | 6000 | 0.936 / 1.456 / 1.765 / 9.926 | 10.73 | 277580 | n/a | 0 / 0 |
| 1 | shadow | 6000 | 0.940 / 1.543 / 1.773 / 12.210 | 11.43 | 276684 | 0 | 0 / 0 |
| 1 | shadow | 6000 | 0.926 / 1.609 / 1.947 / 111.659 | 12.82 | 277996 | 1 | 0 / 0 |
| 1 | legacy | 6000 | 0.957 / 1.626 / 1.971 / 15.355 | 13.46 | 276376 | n/a | 0 / 0 |
| 5 | legacy | 6000 | 0.361 / 1.285 / 5.514 / 62.805 | 40.56 | 380864 | n/a | 0 / 0 |
| 5 | shadow | 6000 | 0.399 / 2.256 / 11.125 / 39.760 | 42.88 | 387768 | 4 | 0 / 0 |
| 5 | shadow | 6000 | 0.404 / 1.488 / 7.028 / 25.352 | 42.58 | 366948 | 4 | 0 / 0 |
| 5 | legacy | 6000 | 0.495 / 4.515 / 13.715 / 44.686 | 45.51 | 379036 | n/a | 0 / 0 |
| 8 | legacy | 6000 | 6.131 / 38.010 / 54.713 / 84.384 | 68.94 | 467076 | n/a | 0 / 0 |
| 8 | shadow | 6000 | 7.651 / 55.837 / 77.408 / 167.595 | 67.64 | 436824 | 4 | 0 / 0 |
| 8 | shadow | 6000 | 5.956 / 44.427 / 68.115 / 122.797 | 70.88 | 405540 | 4 | 0 / 0 |
| 8 | legacy | 6000 | 0.930 / 25.683 / 41.609 / 65.545 | 67.09 | 437892 | n/a | 0 / 0 |

The comparison uses the pooled p99 of both runs for each policy. The allowance is the larger absolute difference between same-policy p99s. Fewer than 1,000 samples in any trial gives an inconclusive verdict.

| Calls | Pooled p99 legacy / shadow (ms) | Legacy spread (ms) | Shadow spread (ms) | Verdict |
| ---: | ---: | ---: | ---: | --- |
| 1 | 1.896 / 1.857 | 0.206 | 0.175 | no_worse |
| 5 | 11.171 / 8.553 | 8.201 | 4.098 | no_worse |
| 8 | 49.726 / 74.556 | 13.104 | 9.293 | worse |
