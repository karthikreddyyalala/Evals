# Paired retrieval uncertainty

A retrieval score delta describes observed cases, not necessarily future
workloads. Related paraphrases and variants should not be treated as independent
samples. A scenario family is a group defined by the benchmark designer before
scoring, such as queries derived from the same policy question.

```sh
python -m ky_evals run examples/suite.json examples/cases.jsonl examples/base.jsonl examples/new.jsonl > report.json
python -m ky_evals.uncertainty report.json examples/families.jsonl --samples 5000 --seed 42
```

Every report case needs exactly one family mapping (JSONL objects with case_id
and family). The example deliberately has incomplete evidence and too few
families for an interval. The result explicitly reports those limitations.

For each metric, calculate candidate minus baseline on the same query. Average
within each complete family, then average those family means equally. This
estimand differs from the existing case-weighted report if families differ in
size. Example: two related queries improve by 1, one independent query drops
by 1. The case-weighted delta is +1/3; the equally weighted family delta is 0.

For a complete benchmark with at least ten families, sample the same number
of families with replacement using a seeded pseudorandom generator. Compute
the mean of sampled family deltas for each replicate; the 2.5th and 97.5th
percentiles using linear interpolation are the nominal 95% interval. Use the
same family draw across metrics. The ten-family floor is a conservative product
policy, not a guarantee of statistical validity. Archive the original replay
report, case-to-family mapping, code version, seed, and sample count.

The estimator assumes families are independently sampled and representative of
the target population. It cannot verify either assumption. It can be
unreliable with few families, skewed or degenerate deltas, or convenience
samples. It is exploratory, not a hypothesis test or release gate; no adjustment
for multiple metrics is made. Incomplete families are excluded from descriptive
means and any incomplete family blocks all intervals. A constant delta can
yield a zero-width interval without demonstrating generalization.

Background reading: [NIST, Using Replicates in Information Retrieval
Evaluation](https://www.nist.gov/publications/using-replicates-information-retrieval-evaluation)
discusses system-topic interactions and bootstrap analysis. The specific
equal-family percentile procedure here is an explicit design choice, not a
reproduction of that paper's bootstrap ANOVA.
