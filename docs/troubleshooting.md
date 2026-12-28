# Troubleshooting

## A handoff passes verification but the receiving agent still fails

Verification checks the contract, not the whole task. If the payload is well-formed but missing context the receiver needs, the contract itself is incomplete: add the missing field to the contract rather than relying on agents to infer it from conversation history.

## Verification fails on a handoff that looks correct

Compare field names, types, and required-versus-optional status exactly; most false alarms are a renamed field, a number sent as a string, or an empty value where the contract expects the field to be absent. Check which contract version each agent is using before debugging values.

## Agents disagree about who owns the next step

A handoff should name the receiving agent, the objective, and what "done" means for that step. If ownership is ambiguous in the payload, agents will duplicate work or each wait for the other; make the owner and completion condition explicit contract fields.

## What to include in a bug report

The handoff payload with secrets redacted, the contract version, the verifier output, and what the receiving agent did next.
