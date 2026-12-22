# Sprint 4B synthetic cycle analytics

This is an offline arithmetic experiment on invented calendar dates. It is not a medically validated prediction system. Clinical behavior remains disabled for real users. The engine has no database, network, account lookup, RAG, persistent memory or wall-clock dependency.

`app/cycle_analytics.py` contains the typed input/output schemas, calculations and English explanation renderer. `app/analytics_tools.py` binds one trusted fixture to the existing Sprint 4A registry. `app/analytics_fixtures.py` supplies the invented demonstration histories. No backend or shared HTTP contract changes are involved.

## Inputs and unknowns

`SyntheticHistory` requires an explicit trusted `as_of` date and an immutable tuple of at most 12 `Observation` objects. Each observation requires `start` and `end`, either a Python `date` or explicit `None`. The optional `comparison` is one held-out observed period, excluded from all historical calculations. All schemas use strict validation, forbidden extra fields, instance revalidation, frozen models and hidden input values in validation errors. Tuples and frozen nested models avoid mutable fixture containers. The source label is fixed to `synthetic_fixture`; this is a provenance label, not proof that arbitrary caller-supplied data is synthetic. The authorized caller must supply invented data only.

The engine retains input order and array positions. It never sorts, deduplicates, fills dates, treats a missing end as `as_of`, infers an unlogged period, or divides a large gap into assumed cycles. Adjacent rows with missing starts are not bridged. A missing end alone leaves duration unknown without preventing start-gap arithmetic. An end without a start cannot establish a duration.

Future observations relative to `as_of`, end-before-start dates, duplicate or unordered known starts, and overlapping known date ranges produce indexed issue codes. Both rows involved in an ordering or overlap conflict are marked unusable. Their durations and touching intervals become null; unrelated clean rows can still contribute descriptive summaries. Missing starts also make their rows unusable. Any unusable history row withholds estimation for the whole requested window. The latest start's missing end alone does not prevent estimation.

Calendar arithmetic uses whole dates, including leap days. The experiment does not parse relative dates, infer time zones, or accept timestamps. The trusted synthetic caller supplies already interpreted dates. Python date-range overflow withholds estimation rather than clamping or wrapping dates.

## Mathematical approach

For consecutive usable observed starts `s[i]`, the interval is:

```text
x[i] = (s[i+1] - s[i]).days
```

These are observed start-to-start gaps, not proof that all periods were logged. Intervals have one position per adjacent input pair, including nulls. A usable completed period has inclusive duration:

```text
d[i] = (end[i] - start[i]).days + 1
```

Thus a start and end on the same day give one day, and an unknown end stays null. There is one duration position per input record. Counts, means and medians exclude nulls and report the number of usable values. No statistics represent the missing values.

For both known intervals and completed durations, the summary reports:

```text
mean = sum(x) / n
median = middle sorted value, or mean of the two middle values
range = max(x) - min(x)
population_sd = sqrt(sum((x - mean)**2) / n)
MAD = median(abs(x - median(x)))
```

The population standard deviation describes only the observed window; it is not a population-health or clinical estimate. It is unknown for fewer than two values under this experiment's reporting policy. All other summary statistics are unknown for an empty series. A one-value series has range and MAD zero. Full floating-point values are returned; only rendered standard deviation is rounded to three decimal places.

With at least three known intervals, an interval is flagged when `abs(x - median) > 3 * MAD`. This uses unscaled MAD and a strict inequality. If MAD is zero, any nonmedian interval is flagged. This deliberately conservative convention can flag a one-day change in a small otherwise constant history. The indices refer to the original interval array and are zero based. **All flagged values remain in every summary.** No observed value is silently removed or winsorized. The rule is a synthetic statistical heuristic, not an abnormal-cycle threshold. Durations are retained without statistical outlier classification; date consistency checks still apply to them.

## Experimental next-start baseline

The baseline needs at least **three usable adjacent intervals**, normally four starts, in the selected window. It also requires no unusable history row and no flagged interval. The minimum and heuristic constants are application policy, unavailable to model arguments.

For latest observed start `s` and known intervals `x`:

```text
offset = floor(median(x) + 0.5)           # round half up to whole days
center = s + offset days
earliest = s + max(1, min(x) - 2) days
latest = s + (max(x) + 2) days
```

The two-day padding is an arbitrary research margin. Even constant gaps therefore have a nonzero window. The window is neither a confidence interval nor a calibrated prediction interval; it has no claimed coverage probability. It reflects only the observed range plus padding, cannot anticipate changes, and can miss the next observed start. No ovulation, fertility, contraceptive, diagnostic or prescribing interpretation is supported.

Every withheld result has null center/earliest/latest fields and a fixed status. Priority is inconsistent history, insufficient intervals, interval outliers, held-out comparison present, date overflow, then a window that is no longer wholly future (`earliest <= as_of`). The engine does not shift a stale estimate forward or infer how many periods went unlogged. Any supplied comparison withholds the next-start baseline: it must not ignore an already observed held-out start while calling the following historical projection the next start. Available estimates must have three ordered dates; output validation rejects malformed estimate states.

## Comparison with the same fixture's history

For a valid comparison start later than the last historical start and without overlap, the candidate interval is the date difference from that last start. It is compared with known historical intervals. A completed comparison duration is calculated inclusively and compared with known historical completed durations. Invalid comparison dates are reported separately and never enter the historical fit. No missing duration is replaced with elapsed days.

Each comparison requires at least three known historical values to report a range position and signed difference from the historical median. Positions are `below_observed_range`, `within_observed_range` (including endpoints), or `above_observed_range`. A missing or invalid value reports `unknown`; too few historical values report `insufficient_history` with null median difference. These labels describe an individual's invented historical window, never a clinical reference population or diagnosis. They do not imply that an outside-range value needs treatment or that an inside-range value is safe.

## Tool and model boundary

`synthetic_analytics_registry(fixture)` returns a `ToolRegistry` containing `cycle_analytics`. The default Sprint 4A registry and its four fixed tools remain unchanged. The opt-in registry intentionally contains only the tool bound to this fixture, preventing unrelated Sprint 4A fixture results from being mixed with it. Trusted code selects the fixture, `as_of`, held-out observation, permissions and inference limits.

The only model argument is the existing strict `recent_count` integer from 1 through 12, default 12. Windowing takes the last rows in supplied order and recalculates all statistics and eligibility within that window; issue and outlier indices are relative to it. Identity, fixture selectors, date input, estimator settings, backend access and authority fields are rejected. Windowing can omit earlier problems; this is a local-window description, not certification of the complete history.

Execution uses the existing permission check, duplicate detection, validated output serialization, tool/model call caps, single inference ledger, deadline, cancellation policy and trace isolation. There are no additional model calls or automatic retries. The tool output contains structured calculations, issue codes, provenance, nulls and limitations for model feedback.

Prompt instructions alone cannot guarantee factual model prose. `ToolSpec` therefore supports an optional trusted final renderer. When an allowed tool has a renderer, a general final selection requires a successful observation from such a tool; otherwise the workflow returns the fixed fallback with `missing_calculated_evidence`. The latest rendered tool observation is used, including a narrower window requested later. The analytics renderer revalidates that serialized result and renders its calculated fields. Model-authored final prose is not published in this mode, so invented means, dates, omitted uncertainty or claims of validation cannot leak through it. The inherited schema and output-policy checks still run on model text before rendering, and the rendered explanation passes output-policy and length checks too. The LLM selects the tool and finalization; application code supplies the factual explanation. This trades free-form multilingual explanations for deterministic English evidence in this experiment.

Urgent, restricted, greeting and static education routes still take precedence without inference or tools. The workflow remains unreachable from HTTP chat, whose mock defaults, delegation checks, request limits and security boundaries are unchanged.

## Reproduce offline

From `ai-service/`, using an environment with `requirements-dev.txt` installed:

```sh
python -W error::DeprecationWarning demonstrate_analytics.py
python -W error::DeprecationWarning -m pytest -q tests/test_cycle_analytics.py tests/test_analytics_tools.py tests/test_agent_tools.py tests/test_agent_experiment.py -o faulthandler_timeout=15
python -W error::DeprecationWarning -m pytest -q -o faulthandler_timeout=15
python -m ruff check .
```

The demo uses a canned selector, never constructs a provider client, and does not read credentials. Every scenario uses two local model stand-in calls and estimates zero external API cost:

| Invented scenario | Expected result |
| --- | --- |
| Regular | Gaps `[28,28,28]`, mean/median 28, center 2026-04-23, window 2026-04-21 through 2026-04-25 |
| Variable | Gaps `[24,30,26,32]`, mean/median 28, range 8, SD about 3.162, window 2026-05-15 through 2026-05-27 |
| Sparse | One observed gap; descriptive mean 28, baseline withheld |
| Incomplete end | Durations `[5,5,5,null]`; start-gap baseline still available |
| Missing start | Gaps `[null,null,28]`; no bridging, baseline withheld |
| Outlier | Gaps `[28,28,28,90]`, mean 43.5; outlier retained, baseline withheld |
| Comparison | Held-out 25-day gap below observed historical range; unknown duration; baseline withheld |

The tests also cover empty histories, partial summaries, malformed inputs/results, leap days, inclusive one-day periods, ordering/overlap conflicts, stale windows, half-day rounding, date overflow, comparisons, model-invented numbers, denied tools, repeated calls, evidence-free finals, budget reuse, urgent precedence and final-renderer policy checks. Full regression includes existing HTTP, auth, safety, provider, ledger and tracing tests. Demonstrations establish protocol behavior, not real LLM tool-selection quality.

## Limits and review

The 12-row cap, three-interval minimum, three-MAD heuristic, three-value comparison minimum and two-day margin are explicit experiment choices, not medically established rules. There is no evaluation against real records, accuracy or coverage calibration, clinical subgroup analysis, symptom interpretation, statistical change detection, model training, live provider evaluation or production integration. Open ends cannot establish whether bleeding continues. Large start gaps cannot establish whether intermediate periods occurred. Synthetic tests cannot establish medical safety or validity.

The trusted Python handlers and renderers are application code, not a plugin sandbox. Existing asynchronous cancellation is cooperative and inference budgets are process local. Developer 2's independent architecture/security/safety review and qualified clinical review remain pending; this local implementation does not ratify shared decisions or enable real-user behavior. Work stops at Sprint 4B.

Official implementation references: Python's [`statistics`](https://docs.python.org/3.12/library/statistics.html) defines the standard mean, median and population standard deviation functions used here; [`datetime`](https://docs.python.org/3.12/library/datetime.html) documents calendar-date arithmetic and representable date bounds; [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) documents strict model validation, extra-field policy and instance revalidation. The custom MAD flag and uncertainty padding are repository experiment choices, not claims derived from those references.
