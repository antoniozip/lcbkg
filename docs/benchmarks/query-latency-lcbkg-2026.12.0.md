# Query latency on lcbkg-2026.12.0 (2026-12-20)

Script: scripts/benchmark_queries.py. Raw figures: query-latency-lcbkg-2026.12.0.json.
Host t7910 (Intel Xeon E5-2620 v4, 32 logical CPUs, 503 GB), Python 3.12.11.
The host was heavily loaded (load average about 30), so treat the figures as upper bounds.
One process loads and verifies the store once, then runs each query five times.

| Step | Median (s) | Min to max (s) |
|---|---|---|
| store load and hash verification (one run) | 76.85 | |
| entity index build | 1.102 | 1.091 to 6.909 |
| causal projection, human, permissive | 4.800 | 4.593 to 9.130 |
| paths, AMPK to autophagy (projection built) | 0.440 | 0.428 to 5.246 |
| reactions of AMP with conjugates, human | 1.015 | 1.014 to 1.049 |
| pathways of PRKAA1, human | 0.827 | 0.799 to 0.866 |

- A one-shot CLI query pays the store load every time; a long-lived process does not.
- No latency target has been declared (ADR 0007), so these are baselines, not a pass or a fail.
- The first run of a step is the slowest (the max column).
