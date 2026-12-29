"use client";

import { useEffect, useRef, useState } from "react";

import { message, send } from "@/lib/client";
import { actionLabel, actionSentence, money, words } from "@/lib/format";
import type { Action, SimulationRequest, SimulationResult } from "@/lib/types";

import { ToneIcon } from "./badges";
import { EvidenceLanes } from "./evidence-lanes";

const START: SimulationRequest = {
  processor: "accepted", timed_out: true, ledger: "missing", database_error: false, failed_attempts_before: 0,
  idempotency_key: "reused", outage_open: false, retry_forbidden: false, amount_minor: 500_000, model_says: ["RETRY"],
};

const PRESETS: { label: string; facts: Partial<SimulationRequest> }[] = [
  { label: "Accepted, then timed out", facts: {} },
  { label: "Nobody answered", facts: { processor: "no_answer" } },
  { label: "Charged, ledger failed", facts: { ledger: "failed", timed_out: false } },
  { label: "Gateway refused it", facts: { processor: "unreachable", timed_out: false } },
  { label: "Outage still open", facts: { processor: "unreachable", timed_out: false, outage_open: true } },
  { label: "Contradicting answers", facts: { processor: "conflicting" } },
];

const PROCESSOR: { value: SimulationRequest["processor"]; label: string }[] = [
  { value: "accepted", label: "Accepted the charge" },
  { value: "no_answer", label: "Never answered" },
  { value: "unreachable", label: "Refused the connection" },
  { value: "temporary_decline", label: "Declined, issuer unavailable" },
  { value: "declined", label: "Declined for good" },
  { value: "conflicting", label: "Accepted, then declined" },
  { value: "not_sent", label: "Was never asked" },
];

const PROPOSALS: Action[] = ["RETRY", "DO_NOT_RETRY", "HOLD_FOR_VERIFICATION", "RECONCILE", "ESCALATE"];
const AMOUNTS = [50_000, 500_000, 5_000_000, 20_000_000];

/** The operator plays the part of a model that wants to retry, and the real safety engine answers. */
export function Simulator() {
  const [facts, setFacts] = useState(START);
  const [result, setResult] = useState<SimulationResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(true);
  const latest = useRef(0);

  useEffect(() => {
    const turn = ++latest.current;
    setBusy(true);
    const timer = setTimeout(async () => {
      try {
        const next = await send<SimulationResult>("/simulate", facts);
        if (turn !== latest.current) return;
        setResult(next);
        setError(null);
      } catch (problem) {
        if (turn === latest.current) setError(message(problem));
      } finally {
        if (turn === latest.current) setBusy(false);
      }
    }, 120);
    return () => clearTimeout(timer);
  }, [facts]);

  const set = <Key extends keyof SimulationRequest>(key: Key, value: SimulationRequest[Key]) => setFacts((before) => ({ ...before, [key]: value }));
  const same = (preset: Partial<SimulationRequest>) => {
    const target = { ...START, ...preset, model_says: facts.model_says };
    return (Object.keys(target) as (keyof SimulationRequest)[]).every((key) => target[key] === facts[key]);
  };

  return (
    <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 lg:grid-cols-[400px_minmax(0,1fr)]">
      <form className="card space-y-6 p-6 sm:p-7" onSubmit={(event) => event.preventDefault()}>
        <fieldset>
          <legend className="mb-2.5 text-[19px] font-[660] tracking-[-0.03em]">Start from a situation</legend>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                aria-pressed={same(preset.facts)}
                onClick={() => setFacts((before) => ({ ...START, ...preset.facts, model_says: before.model_says }))}
                className={`rounded-full px-3.5 py-2 text-[14.5px] leading-tight font-[580] transition-colors ${
                  same(preset.facts) ? "bg-ink text-white" : "bg-soft hover:bg-[#e2e0e7]"
                }`}
              >
                {preset.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="space-y-4">
          <legend className="mb-3 text-[19px] font-[660] tracking-[-0.03em]">Change the facts</legend>
          <Choice label="The processor" value={facts.processor} onChange={(value) => set("processor", value as SimulationRequest["processor"])}>
            {PROCESSOR.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </Choice>
          <Choice label="The ledger" value={facts.ledger} onChange={(value) => set("ledger", value as SimulationRequest["ledger"])}>
            <option value="missing">Has no entry</option>
            <option value="failed">Refused the entry</option>
            <option value="posted">Recorded it</option>
          </Choice>
          <Choice label="Idempotency key" value={facts.idempotency_key} onChange={(value) => set("idempotency_key", value as SimulationRequest["idempotency_key"])}>
            <option value="reused">Same key on every attempt</option>
            <option value="changed">New key on each retry</option>
            <option value="missing">Missing</option>
          </Choice>
          <Choice label="Failed attempts before this one" value={String(facts.failed_attempts_before)} onChange={(value) => set("failed_attempts_before", Number(value))}>
            {[0, 1, 2, 3].map((n) => (
              <option key={n} value={n}>
                {n || "None"}
              </option>
            ))}
          </Choice>
          <Choice label="Amount" value={String(facts.amount_minor)} onChange={(value) => set("amount_minor", Number(value))}>
            {AMOUNTS.map((amount) => (
              <option key={amount} value={amount}>
                {money(amount, "INR")}
              </option>
            ))}
          </Choice>
          <Toggle label="The payment service timed out" checked={facts.timed_out} onChange={(value) => set("timed_out", value)} />
          <Toggle label="The database lost its connection" checked={facts.database_error} onChange={(value) => set("database_error", value)} />
          <Toggle label="The gateway is still down" checked={facts.outage_open} onChange={(value) => set("outage_open", value)} />
          <Toggle label="This payment's policy forbids a retry" checked={facts.retry_forbidden} onChange={(value) => set("retry_forbidden", value)} />
        </fieldset>
      </form>

      <div className="grid gap-5 lg:sticky lg:top-22" aria-busy={busy}>
        <section className="card p-6 sm:p-7">
          <fieldset>
            <legend className="text-[19px] font-[660] tracking-[-0.03em]">Suppose the model says</legend>
            <div className="mt-3 flex flex-wrap gap-2">
              {PROPOSALS.map((action) => {
                const chosen = facts.model_says.includes(action);
                return (
                  <label
                    key={action}
                    className={`cursor-pointer rounded-full px-4 py-2 text-[15px] font-[600] transition-colors has-focus-visible:outline-3 has-focus-visible:outline-[#2f6bff] ${
                      chosen ? "bg-ink text-white" : "bg-soft hover:bg-[#e2e0e7]"
                    }`}
                  >
                    <input type="radio" name="proposal" className="sr-only" checked={chosen} onChange={() => set("model_says", [action])} />
                    {actionLabel(action)}
                  </label>
                );
              })}
            </div>
          </fieldset>
        </section>

        {error && <p className="card p-7 text-[16.5px] text-critical">{error}</p>}
        {result && !error && <Outcome result={result} />}
        {!result && !error && <div className="ember h-60 animate-pulse rounded-card" role="status" aria-label="Loading" />}
      </div>
    </div>
  );
}

function Outcome({ result }: { result: SimulationResult }) {
  const { verdict } = result.case;
  const failed = verdict.checks.filter((check) => !check.passed);
  return (
    <>
      <section className="ember rounded-card p-6 sm:p-8" role="status">
        <p className="text-[16.5px] text-white/90">
          {result.overridden
            ? `The safety engine rejects “${actionSentence(result.model_says).toLowerCase()}” and requires`
            : "The safety engine accepts that"}
        </p>
        <h2 className="display mt-2.5 text-[clamp(38px,5vw,64px)]">{actionSentence(result.final_actions)}</h2>
        <p className="mt-4 max-w-[56ch] text-[17px] leading-[1.42] text-white/90">{verdict.reason}</p>
      </section>
      <section className="card p-6 sm:p-7">
        <h2 className="text-[19px] font-[660] tracking-[-0.03em]">
          {failed.length ? `${failed.length} of ${verdict.checks.length} checks block a retry` : "Every check allows a retry"}
        </h2>
        <ul className="mt-4 grid gap-x-8 gap-y-3 sm:grid-cols-2">
          {verdict.checks.map((check) => (
            <li key={check.rule} className="grid grid-cols-[22px_minmax(0,1fr)] gap-2.5">
              <span className={`mt-px grid size-[22px] place-items-center rounded-full ${check.passed ? "bg-good-tint text-good" : "bg-critical-tint text-critical"}`}>
                <ToneIcon tone={check.passed ? "good" : "critical"} />
                <span className="sr-only">{check.passed ? "Passed" : "Blocked"}</span>
              </span>
              <span>
                <b className="block text-[15px] leading-snug font-[620]">{check.label}</b>
                <span className="block text-[14px] leading-snug text-mut">{check.detail}</span>
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section className="card p-6 sm:p-7">
        <h2 className="text-[19px] font-[660] tracking-[-0.03em]">What the logs would show</h2>
        <p className="mt-1.5 mb-3 text-[15.5px] text-mut">
          {words(result.investigation.root_cause.code)}. {result.investigation.root_cause.summary}
        </p>
        <EvidenceLanes timeline={result.timeline} cited={result.investigation.root_cause.evidence_event_ids} />
      </section>
    </>
  );
}

function Choice({ label, value, onChange, children }: { label: string; value: string; onChange: (value: string) => void; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-[14.5px] text-mut">{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)} className="h-12 w-full cursor-pointer rounded-[14px] border-r-14 border-transparent bg-soft pl-4 text-[15.5px] font-medium">
        {children}
      </select>
    </label>
  );
}

function Toggle({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-4 text-[15.5px] font-medium">
      {label}
      <span className="relative h-7 w-12 shrink-0">
        <input type="checkbox" role="switch" checked={checked} onChange={(event) => onChange(event.target.checked)} className="peer absolute inset-0 size-full cursor-pointer appearance-none rounded-full bg-[#d5d2da] transition-colors checked:bg-ink" />
        <span className="pointer-events-none absolute top-1 left-1 size-5 rounded-full bg-white transition-[translate] peer-checked:translate-x-5" aria-hidden />
      </span>
    </label>
  );
}
