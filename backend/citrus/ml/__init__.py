"""Price forecasting (M6.1, ADR-0004): weekly real Hal price 1/4/8 weeks ahead with as-of features,
yearly expanding-window refits, leak-free conformal intervals and a rolling-origin evaluation.

`features`, `models`, `conformal`, `metrics` and `evaluate` are pure (no database); `store` reads
the inputs from and writes the results to Postgres.
"""
