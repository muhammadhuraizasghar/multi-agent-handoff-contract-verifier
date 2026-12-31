# Examples

Three files model one handoff: a research agent passes findings to a writer
agent under the `research-to-writer` contract.

- `contract.json` declares the required context fields (topic, findings,
  confidence between 0 and 1, language `en` or `ur`, a source snapshot no
  older than one hour), a required `evidence-pack` artifact with a SHA-256
  checksum, two preconditions (confidence at least 0.7, supported language),
  a 30-minute maximum handoff age, a 20,000 token budget, and required risk
  acknowledgement.
- `handoff-valid.json` satisfies every rule at the time it was written.
- `handoff-broken.json` is identical except `confidence` drops to 0.41, which
  breaks the confidence precondition while staying perfectly schema-valid.
  That gap is the point of the verifier: presence and types are not enough.

## Run them

From the repository root, with no installation step:

```bash
PYTHONPATH=src python -m handoff_verifier.cli verify \
  --contract examples/contract.json \
  --handoff examples/handoff-valid.json
```

Exit code `0` means accepted, `2` means rejected, `1` means the input could
not be read. Add `--json` for a machine-readable report, or
`--audit-log audit.jsonl` to append the decision to the hash-chained audit
log.

One honest caveat: the example timestamps are fixed, and the contract caps
handoff age at 30 minutes and snapshot age at one hour. Running the valid
example later therefore rejects it with `expired_handoff` and `stale_state`
violations. That is the freshness rule working as designed, not a broken
example. To see a clean accept, update `created_at` and
`context.source_snapshot_updated_at` in a copy of the file to the current UTC
time; the broken example still rejects on the confidence precondition no
matter what the clock says.

## Adapt the contract to your agents

Copy `contract.json` and change the field list first: every value the
receiving agent silently assumes (units, language, snapshot identity, minimum
confidence) belongs in `fields` with its bounds, and every "only start if"
rule belongs in `preconditions`. Keep `require_checksum` on for artifacts the
receiver will quote or execute, and set `max_handoff_age_seconds` to how long
the sender's state stays true, not how long your queue usually takes.

## Audit log walkthrough

```bash
PYTHONPATH=src python3 examples/audit-log-walkthrough.py
```

Records one accepted and one rejected decision in a temporary hash-chained
audit log, verifies the chain, then hand-edits the rejected line and shows
`verify_chain` reporting the break. Nothing is left on disk.
