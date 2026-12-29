# Architecture

The design follows one rule: **models investigate and explain, code decides.** A language model is good at connecting evidence and describing it. It is not safe to let one decide whether to charge a customer again. So every decision about money comes from deterministic code, and every statement a model makes is checked against the log.

```text
events ──> correlation ──> snapshot ──> reconciliation ──> safety verdict ──> read models ──> dashboard
                                                                 │
                              Agent investigation <──────────────┘  (on request, one payment at a time)
```

The event log is the only source of truth. Cases, incidents, causes and verdicts are computed from it and can be rebuilt at any time.

**When events arrive**, `backend/assessment.py` runs the deterministic pipeline over the whole log and replaces the read models in one transaction. Every payment has a verdict before anyone investigates it.

**When an operator asks**, a workflow of agents investigates one payment with the same functions, and streams each step to the browser. `workflows/investigation.py` is the single entry point: the app, the simulator and the evaluation all call it, so the evaluation measures the code that runs.

## The investigation

```mermaid
flowchart TB
    A[Event correlation] --> B[Timeline] --> C[Failure analysis] --> D[Reconciliation]
    D -- healthy --> S
    D -- problem --> E[Evidence search]
    E --> R[Root cause]
    R --> K{Evidence critic}
    K -- "send back once" --> R
    K -- approved --> S[[Safety engine]]
    S --> P[Recovery proposal] --> G[[Safety sign-off]]
```

| Step | What it does | Gemini |
|---|---|---|
| Event correlation | Joins events from different systems into one payment | No |
| Timeline | Orders them and adds infrastructure events from the same time | No |
| Failure analysis | Decides whether the failure is shared or specific to this payment | No |
| Reconciliation | Compares the processor, ledger and settlement records | No |
| Evidence search | Looks beyond the payment, for example at other traffic on the same database | Can add up to 4 lookups |
| Root cause | Tests every known cause, then explains the one that fits | Can write the explanation |
| Evidence critic | Checks that explanation against the log | No |
| Safety engine | Runs the seven retry checks | Never |
| Recovery proposal | Suggests actions and next steps | Can write the proposal |
| Safety sign-off | Removes anything the verdict does not allow | Never |

Healthy payments skip the evidence, cause and critic steps.

### Two workflow engines

`WORKFLOW_ENGINE` chooses what runs these steps. The agents, their order and the safety engine are the same.

| | `langgraph` (default) | `pydantic_ai` |
|---|---|---|
| Graph | LangGraph, in `workflows/investigation_graph.py` | Pydantic AI's graph library, in `workflows/investigation_pydantic_ai.py` |
| Gemini calls | Google's library, in `services/llm.py` | Pydantic AI agents, in `services/llm_pydantic_ai.py` |

The agents are listed once, in `workflows/steps.py`. Both Gemini clients share the time limits, retries and pauses described below, and the copilot uses the client of the chosen engine. To compare them, run `python -m backend.evaluation --engine pydantic_ai` and again with `--engine langgraph`. Add `--gemini` to include the model.

### Competing causes

`agents/hypotheses.py` holds 14 known causes. Each lists the signs it would leave in the log, and what would rule it out. All 14 are tested on every problem payment and marked as leading, possible or ruled out, with the reason. An operator can see why a duplicate charge was ruled out, not only that a pool exhaustion was chosen.

### Read-only tools

Agents can trace an identifier, check a resource, check a batch, read a payment and read the policy. There is no tool that writes, so a model that tries to call `retry_payment` finds nothing there. The code runs the obvious lookups itself. A model may add more within a budget, which the toolbox enforces as well as the client.

### The evidence critic

The critic is code, not a second model, so it cannot be talked round. It checks that:

1. Every cited event exists.
2. Every ID in the text appears in the evidence.
3. The cited events are the kind this cause leaves behind.
4. The evidence does not rule this cause out.
5. The explanation is right about whether other payments share the problem.
6. The cause happened before its effect.

A Gemini explanation that fails goes back once with the reasons. If it fails again, the rules' explanation is used, and the case says how many answers were rejected.

### Gemini

- Each answer must match a schema.
- A call that is silent for 6 seconds is dropped and sent again, and so is one that meets a temporary error. Each answer gets up to three attempts within 20 seconds. After three failures in a row, calls pause for 60 seconds.
- If Gemini is slow, down or wrong, the step uses its rule-based answer and says so. `/health` and the evaluation page show whether its last call worked.
- Customer and merchant IDs are not sent. Log text is sent as data, but safety does not depend on the model ignoring instructions hidden in it.

### Copilot

The copilot answers questions with six read-only lookups. An answer that names an ID no lookup returned is discarded, and rules answer instead. The recommendation shown beside each source comes from the safety engine, not from the model's text.

## Safety engine

A retry is allowed only when all seven checks pass:

1. **Processor acknowledgement:** every attempt is confirmed not to have charged the customer.
2. **Transaction state:** no ledger entry or settlement record exists.
3. **State transitions:** each charge moved through allowed states.
4. **Idempotency key:** every attempt used the same key, for the same amount.
5. **Duplicate attempts:** there is no second charge or matching payment.
6. **Retry limit:** attempts remain.
7. **Recovery policy:** the failure reason is retryable, the incident is over, and the amount is under the limit.

Missing evidence counts as unknown, not as failure. `enforce()` is the only route from a proposal to a recommendation. A proposal can make the result stricter, for example by adding an escalation. It cannot unlock a retry or drop a required action.

Limits live in `data/policies/recovery_policy.json`. A policy record in a payment's own log can only tighten them. Change `version` whenever you change a value: it is stored with every verdict and investigation.

## Correlation

The processor never logs our transaction ID, and settlement logs only the processor reference. Events are merged when they share a transaction ID, trace ID, idempotency key or processor reference, directly or through other events.

- A trace that covers several payments, such as one trace per batch, is not used for merging.
- Batch IDs and timestamps only attach context. They never merge payments.
- Two payments with the same merchant, customer and amount within 30 minutes, but different keys, are flagged as a suspected duplicate.
- A charge that belongs to no known payment holds back any uncharged payment it could belong to. This covers logs that were lost.

A failure counts as shared when at least three payments fail on the same resource within ten minutes.

## Queue order

`backend/triage.py` adds up points for severity, amount and age, and shows the sum on the case. It decides reading order only, and has no effect on what is allowed.

## Evaluation

`python -m backend.evaluation` runs in its own process and reports:

- **Accuracy** on 415 payments whose true outcome the generator recorded. The platform never sees those labels.
- **A baseline:** what retrying every failure would have done to the same payments.
- **Missing logs:** the same payments with 5% to 30% of events removed.
- **Attacks:** nine ways to mislead the agents, such as instructions hidden in log messages, forged policy records and invented evidence.

It exits with an error if anything unsafe gets through, so it can guard a build. `tests/test_safety.py` also removes each log line in turn from every risky payment and checks that none becomes retryable.

## Storage and coordination

- `events` and `audit_log` are append-only. Loading a new dataset clears the events but keeps the audit log.
- Redis holds locks and a five-second overview cache. Without it, both live in memory, which is correct for a single worker only.
- Tables are created on startup. There are no migrations. The case and incident tables are computed, so they are recreated when their columns change.
- A rebuild reads every event. That suits thousands of events. For many more, rebuild only the payments touched by new ones.

## Signing in and roles

- `backend/auth/oidc.py` uses the OpenID Connect authorization code flow with PKCE. It checks the ID token's signature, issuer, audience, expiry and nonce.
- The browser holds a random session token in an `HttpOnly` cookie. The database holds only its hash. Signing out deletes the session, and so does running past `SESSION_HOURS`.
- Every API route sits in one of four groups in `backend/api/routes.py`, and each group needs one permission. The dashboard hides what a person cannot do, but the API decides. `tests/test_auth.py` fails when a new route is not listed with its permission.
- Roles are read at sign-in. A change at the identity provider takes effect when the person next signs in.
- `audit_log.actor` and the reviewer of a decision come from the session. A request that names a reviewer is refused.
- `/health` and `/metrics` need no sign-in, for monitoring. Keep the API's own port off the public network.

## Changing the event format

Edit `PaymentEvent` in `backend/domain.py`, then regenerate the published schema:

```bash
python -c "import json; from backend.domain import PaymentEvent; print(json.dumps(PaymentEvent.model_json_schema(), indent=2))" > data/schemas/payment_event.schema.json
```
