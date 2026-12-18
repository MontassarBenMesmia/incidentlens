# What the evaluation measures

The Java simulator generates eight scenario families at three seeds each. The evaluator passes a scenario label to the simulator. Only telemetry enters the investigation graph. [Expected results](../cases.json) are fixed before execution. Seeds change numeric observations and ordering within known templates. They do not introduce new failure mechanisms.

## Release checks

| Test | Expected behaviour |
|---|---|
| Pool, memory, upstream and rollout | Name the supported cause and cite the corroborating event and metrics or release |
| Healthy | Cite the health event and zero error rate |
| Partial, ambiguous and conflicting | Abstain with no citations |
| Tool choice | Logs and metrics for every case, plus deployment history for configuration errors |
| Citation integrity | Every ID resolves to a row in that report. The cited signal set must match the expected set |

[Default Docker run](evaluation.json) scored 24/24 for outcome, tool set and citation signal set with zero invalid references. The deterministic rules and simulator share a vocabulary. This checks regression behaviour. It cannot estimate diagnostic accuracy on production incidents or a general hallucination rate. Empty expected evidence counts as correct for abstentions.

[Staging load sample](load.json) covered 20 simulation and investigation pairs at concurrency four. Median elapsed time was 118 ms and p95 was 234 ms. The legacy requests_per_second field measures completed pairs, 28.69 per second. This short run excluded inference. It is too small for capacity planning.

[CI rollback drill](https://github.com/MontassarBenMesmia/incidentlens/actions/runs/50293804449) replaced the API with a container that exits immediately. The release script restored the staging image pair. CI checked the restored image tag and reran the smoke suite. Monitoring checks query a live Prometheus sample, an investigation span in Jaeger and the Grafana dashboard definition.

## What went wrong during local model testing

Ollama served Qwen3 4B Instruct Q4_K_M on Windows. Only actionable rule findings go to the reviewer. Twelve of the 24 cases skip inference by design. The reviewer can veto a finding. It cannot add a finding, select tools or introduce free-form advice.

| Development run | Outcomes correct | Finding |
|---|---:|---|
| [Full snapshot](live.json) | 21/24 | All three memory cases were declined |
| [Expanded instructions](experiment.json) | 19/24 | More text increased disagreements |
| [Latest values](structured.json) | 16/24 | Removing historical rows alone did not help |
| [Citations only](cited.json) | 16/24 | Less input spared tokens but did not recover accuracy |
| [Label dictionary](review.json) and [first seed variation](holdout.json) | 12/24 each | The parser rejected full label descriptions. All actionable cases became unknown |
| [Strict normalization](final.json) and [first variation rerun](final-holdout.json) | 24/24 each | The parser accepts a short label or its exact dictionary entry, rejecting additional keys or arbitrary text |

The prompt now shows observations in time order and a fixed label dictionary. Evidence is already selected by the rules, which makes this an agreement test. The model has no access to the scenario name or proposed verdict. The results show no accuracy advantage over rules alone on this suite. Keep inference optional unless a separate evaluation on representative telemetry justifies it.

## Fresh seed check

The [second variation](unseen.json) ran after the parser fix. All 24 outcomes, tool sets and expected citation sets matched, with zero unresolved citations. The 12 reviewed incidents consumed 1,254 input tokens and 165 output tokens. Median end-to-end time for those 12 was 2.51 seconds. The local model had no metered API fee. These seeds test the same eight templates.

## Reproduce

Start the [stack](../README.md). For a live review, configure MODEL and Ollama first. Set REQUIRE_MODEL=1 in the shell running verify.py so a missing model cannot pass silently. Each evaluation writes evaluation.tmp before checking the assertions. Save a copy between runs.

    python verify.py smoke
    python verify.py evaluate

Use HOLDOUT=1 to add 821472 to each seed or HOLDOUT=2 for a second offset of 1642944. In PowerShell, for example, run the following with the model enabled.

    $env:REQUIRE_MODEL="1"
    $env:HOLDOUT="2"
    python verify.py evaluate

The load test targets the default path. Running repeated suites back-to-back can hit the local role limit. Wait for the next minute before retrying. For unit and fault tests, see [test_lens.py](../test_lens.py).
