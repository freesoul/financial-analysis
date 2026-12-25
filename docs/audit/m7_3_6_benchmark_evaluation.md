# Milestone 7.3.6 — Research depth evaluation

Frozen commit: `63ee39c7c7ad9d6f866e91e384558354d4d2901f` · cutoff 2026-12-20 · quick/standard/deep executed against production code and persistent evidence cache.

| Metric | NFLX quick | NFLX standard | NFLX deep | ADBE quick | ADBE standard | ADBE deep |
|---|---:|---:|---:|---:|---:|---:|
| Guidance commitments | 10 | 15 | 22 | 44 | 1 | 1 |
| Guidance credibility | None | 0.4 | 0.1 | None | None | None |
| Guidance evaluated / eligible | 0/5 | 3/8 | 8/13 | 0/29 | 0/1 | 0/1 |
| Operating driver count | 9 | 18 | 28 | 3 | 3 | 3 |
| Driver forecast applied | True (0.13) | True (0.13) | True (0.13) | True (0.117) | False (None) | False (None) |
| Dependency statements / valuation | 1/1 | 1/3 | 2/3 | 1/1 | 1/2 | 1/1 |
| Isolated quantified coverage | 1/1 | 3/3 | 5/5 | 1/1 | 2/2 | 1/1 |
| Verified news events | 3 | 6 | 10 | 3 | 0 | 0 |
| News discovery-only | 3 | 13 | 16 | 0 | 11 | 11 |
| Segmentation approach | consolidated | consolidated | consolidated | consolidated | consolidated | sum_of_the_parts |
| AI calls / cost (€) | 12 / 0.012 | 14 / 0.16 | 16 / 0.186 | 12 / 0.014 | 14 / 0.162 | 15 / 0.174 |

## Observations and original depth failures

- **NFLX**: coverage increases meaningfully with depth, though the reported **0.1 deep credibility score is unreliable** because an 8.0M paid-net-additions excerpt was scored against a missed FY24 revenue target and other guidance-to-actual matches are noisy. Quantitatively, — operating drivers 9 → 18 → 28, guidance commitments 10 → 15 → 22 (evaluated credibility 0.4 at standard, 0.1 at deep), verified news 3 → 6 → 10, and dependency valuation transmission 1 → 3 → 3; geography shares and single-reportable-segment consolidation are stable. Content bridge consistently refuses with specific overlap/cash-payment reasons across depths.
- **ADBE**: mixed/non-monotonic depth behavior is an original failure. Quick acquired 44 guidance commitments (including FY2026/FY2027 revenue and segment subscription ranges) and applied the 11.7% then 5.46% extrapolated revenue path; standard and deep instead retained only 1 operating-cash-flow commitment and did not apply a guidance growth path. Root cause: an upfront 8-K earnings exhibit made guidance look "available" so the research loop did not run the broader earnings-release history acquisition; quick lacked that exhibit and therefore ran acquisition. Deep reached SOTP (Digital Media / Digital Experience / Publishing & Advertising) while quick/standard stayed consolidated; deep news verification dropped to 0 because the 8-K evidence kind was not treated as an accessible primary record while quick's earnings-release evidence was. These are recorded as failures; no post-freeze code changes were made.
- **ASML quick (Group A benchmark check)** applied a single annual guidance point as a constant 34.7% revenue growth rate across the entire horizon, and geography extraction recognized only US and Rest of Asia (12.5% coverage) because inline two-letter country codes were not canonicalized; recorded as limitations of the frozen implementation.
- No failures indicate fabricated data: refusals, missing availability and unknown basis were rendered honestly; the trade-off is that several breadth/consistency failures remain for future milestones.

