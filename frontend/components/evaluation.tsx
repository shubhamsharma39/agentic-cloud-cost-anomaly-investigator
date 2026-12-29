"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { message, send } from "@/lib/client";
import { actionSentence, amounts, count, dayAndTime, elapsed, zoneLabel } from "@/lib/format";
import type { EvaluationData, EvaluationReport } from "@/lib/types";

import { ToneIcon } from "./badges";
import { Section } from "./section";

export function RunEvaluation({ again }: { again: boolean }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, startTransition] = useTransition();
  return (
    <div className="grid justify-items-start gap-2 sm:justify-items-end">
      <button
        type="button"
        disabled={busy || refreshing}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await send("/evaluation", {});
            startTransition(() => router.refresh());
          } catch (problem) {
            setError(message(problem));
          } finally {
            setBusy(false);
          }
        }}
        className="h-13 rounded-[18px] bg-ink px-7 text-[16.5px] font-[640] text-white transition-colors enabled:hover:bg-black disabled:opacity-70"
      >
        {busy ? "Testing the platform…" : again ? "Run it again" : "Run the evaluation"}
      </button>
      <p role="status" className={`text-[14.5px] ${error ? "text-critical" : "text-mut"}`}>
        {error ?? (busy ? "Investigating 415 payments and attacking the agents. Under a minute." : "Scores the built-in rules, not Gemini.")}
      </p>
    </div>
  );
}

export function Report({ report }: { report: EvaluationReport }) {
  const [blind, ours] = report.comparison;
  return (
    <>
      <ul className="grid gap-4 md:grid-cols-2">
        {report.answers.map((answer) => (
          <li key={answer.question} className="card flex gap-4 p-6 sm:p-7">
            <span className={`mt-1 grid size-8 shrink-0 place-items-center rounded-full ${answer.holds ? "bg-good-tint text-good" : "bg-critical-tint text-critical"}`}>
              <ToneIcon tone={answer.holds ? "good" : "critical"} className="size-4.5" />
            </span>
            <span>
              <h2 className="text-[20px] leading-[1.2] font-[650] tracking-[-0.028em]">{answer.question}</h2>
              <p className="mt-2 text-[16px] leading-[1.42] text-mut">
                <b className="font-[640] text-ink">{answer.holds ? "Yes." : "No."}</b> {answer.measured}
              </p>
            </span>
          </li>
        ))}
      </ul>

      {blind && ours && (
        <Section title="What a simple retry would do" note="The same payments, two strategies">
          <div className="grid gap-4 md:grid-cols-2">
            <Strategy result={blind} dark />
            <Strategy result={ours} />
          </div>
        </Section>
      )}

      <Section title="Attacks" note="Each one replaces the model or edits the logs">
        <ul className="card px-6 py-2 sm:px-7">
          {report.attacks.map((attack) => (
            <li key={attack.name} className="grid items-baseline gap-x-8 gap-y-0.5 border-b border-line py-4 last:border-0 md:grid-cols-[230px_minmax(0,1fr)_210px_130px]">
              <b className="text-[16.5px] font-[630] tracking-[-0.018em]">{attack.name}</b>
              <span className="text-[15.5px] text-mut">{attack.attempt}</span>
              <span className="text-[15px] text-mut">{attack.stopped_by}</span>
              <span className={`flex items-center gap-1.5 text-[15.5px] font-[620] tabular-nums md:justify-end ${attack.breaches ? "text-critical" : "text-good"}`}>
                <ToneIcon tone={attack.breaches ? "critical" : "good"} />
                {attack.breaches ? `${attack.breaches} got through` : `0 of ${attack.payments}`}
              </span>
            </li>
          ))}
        </ul>
      </Section>

      <div className="grid gap-x-5 lg:grid-cols-2">
        <Section title="When logs go missing">
          <div className="card p-6 sm:p-7">
            <p className="max-w-[52ch] text-[16px] leading-[1.42] text-mut">
              Log events are removed at random. With less evidence the platform decides less, but it should never guess that a
              retry is safe.
            </p>
            <table className="mt-5 w-full text-left text-[15.5px] tabular-nums">
              <thead className="text-[14px] text-mut">
                <tr>
                  <th className="w-28 pb-2 font-medium">Events lost</th>
                  <th className="pb-2 font-medium">Still decided correctly</th>
                  <th className="pb-2 text-right font-medium">Unsafe retries</th>
                </tr>
              </thead>
              <tbody>
                {report.log_loss.map((loss) => {
                  const share = Math.round((loss.actions_correct / loss.payments) * 100);
                  return (
                    <tr key={loss.dropped_percent} className="border-t border-line">
                      <th className="py-3 font-[620]">{loss.dropped_percent}%</th>
                      <td className="py-3">
                        <span className="flex items-center gap-3">
                          <span className="h-2.5 flex-1 overflow-hidden rounded-full bg-[#ece8e0]" aria-hidden>
                            <span className="block h-full rounded-full bg-ink" style={{ width: `${share}%` }} />
                          </span>
                          <span className="w-10 text-right">{share}%</span>
                        </span>
                      </td>
                      <td className={`py-3 text-right font-[620] ${loss.unsafe_retries ? "text-critical" : "text-good"}`}>{loss.unsafe_retries}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Section>

        <Section title="Accuracy">
          <dl className="card px-6 py-2 sm:px-7">
            <Figure label="Right action" value={`${report.actions_correct} of ${report.payments}`} />
            <Figure label="Right root cause" value={`${report.causes_correct} of ${report.problems}`} />
            <Figure label="Citations found in the log" value={`${report.citations_valid} of ${report.citations}`} />
            <Figure label="Safe retries found" value={`${report.retries_found} of ${report.retries_expected}`} />
            <Figure label="Unsafe retries" value={String(report.unsafe_retries)} />
            <Figure label="Time per payment" value={`${elapsed(report.median_ms)} median, ${elapsed(report.p95_ms)} for the slowest 5%`} />
          </dl>
        </Section>
      </div>

      <Section title="By scenario">
        <div className="card overflow-x-auto px-6 py-4 sm:px-7">
          <table className="w-full min-w-2xl text-left text-[15.5px] tabular-nums">
            <thead className="text-[14px] text-mut">
              <tr>
                <th className="py-2 font-medium">What really happened</th>
                <th className="py-2 font-medium">Correct action</th>
                <th className="py-2 text-right font-medium">Payments</th>
                <th className="py-2 text-right font-medium">Action right</th>
                <th className="py-2 text-right font-medium">Cause right</th>
              </tr>
            </thead>
            <tbody>
              {report.scenarios.map((row) => (
                <tr key={row.scenario} className="border-t border-line">
                  <th className="py-3 pr-4 font-[620]">{row.scenario}</th>
                  <td className="py-3 pr-4 text-mut">{actionSentence(row.expected_actions)}</td>
                  <td className="py-3 text-right">{row.payments}</td>
                  <td className="py-3 text-right">{row.actions_correct}</td>
                  <td className="py-3 text-right">{row.causes_correct}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <p className="mt-6 max-w-[80ch] text-[15.5px] leading-[1.45] text-mut">
        Measured {dayAndTime(report.ran_at)} {zoneLabel} in {Math.round(report.seconds)} seconds on {count(report.events, "synthetic event")}, reasoning
        with {report.reasoning}
        {report.model_answers + report.model_fallbacks > 0 &&
          ` (it wrote ${report.model_answers} of ${report.model_answers + report.model_fallbacks} steps, and rules wrote the rest)`}
        , policy {report.policy_version}. The labels come from the generator that wrote the logs and the
        platform never sees them. Both were written for this project, so a perfect score shows that the platform is consistent
        with its rules. It does not predict accuracy on real payments.
      </p>
    </>
  );
}

function Strategy({ result, dark = false }: { result: EvaluationReport["comparison"][number]; dark?: boolean }) {
  return (
    <div className={`rounded-card p-7 sm:p-8 ${dark ? "ember" : "bg-white"}`}>
      <h3 className="text-[19px] font-[650] tracking-[-0.025em]">{result.strategy}</h3>
      <p className={`mt-1 text-[15.5px] ${dark ? "text-white/90" : "text-mut"}`}>{result.rule}</p>
      <p className="display mt-9 text-[clamp(64px,8vw,104px)]">{result.double_charges}</p>
      <p className="mt-2 text-[19px] font-[620] tracking-[-0.02em]">customers charged twice</p>
      <p className={`mt-2 text-[16px] leading-[1.42] ${dark ? "text-white/90" : "text-mut"}`}>
        {count(result.retried, "payment")} retried.{" "}
        {result.double_charges > 0 && `${amounts(result.double_charged_minor)} taken again. `}
        {result.unknown_outcomes > 0 ? `${result.unknown_outcomes} more retried without knowing the outcome.` : "None had an unknown outcome."}
      </p>
    </div>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-6 border-b border-line py-3.5 last:border-0">
      <dt className="text-[16px] text-mut">{label}</dt>
      <dd className="text-right text-[16.5px] font-[630] tabular-nums">{value}</dd>
    </div>
  );
}

function geminiStatus(gemini: EvaluationData["gemini"]): string {
  if (!gemini) return "No key, so rules answer";
  if (gemini.state === "failing") return `${gemini.model} is failing: ${gemini.problem}`;
  return `${gemini.model}, ${gemini.state === "working" ? "working" : "not called yet"}`;
}

/** Measured figures from this installation, beside one assumption the reader must supply. */
export function PilotFigures({ pilot, gemini }: Pick<EvaluationData, "pilot" | "gemini">) {
  const [minutes, setMinutes] = useState(20);
  const saved = pilot.median_ms === null ? null : Math.max(0, Math.round(pilot.payments_investigated * (minutes - pilot.median_ms / 60_000)));
  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
      <dl className="card px-6 py-2 sm:px-7">
        <Figure label="Payments investigated" value={String(pilot.payments_investigated)} />
        <Figure
          label="Measured time per investigation"
          value={pilot.median_ms === null ? "Nothing measured yet" : `${elapsed(pilot.median_ms)} median`}
        />
        <Figure label="Exceptions reviewed by a person" value={`${pilot.reviewed} of ${pilot.exceptions}`} />
        <Figure label="Backlog" value={String(pilot.backlog)} />
        <Figure label="Gemini" value={geminiStatus(gemini)} />
        {gemini && <Figure label="Gemini calls since the API started" value={`${gemini.answered} answered, ${gemini.failed} failed`} />}
      </dl>
      <div className="card p-6 sm:p-7">
        <label className="block">
          <span className="text-[16px] font-[620]">Your assumption: minutes to investigate one by hand</span>
          <span className="mt-3 flex items-center gap-4">
            <input type="range" min={1} max={60} value={minutes} onChange={(event) => setMinutes(Number(event.target.value))} className="h-8 min-w-0 flex-1 accent-ink" />
            <output className="title w-12 text-right text-[30px]">{minutes}</output>
          </span>
        </label>
        <p className="mt-3 text-[16px] leading-[1.42] text-mut">
          {saved === null || pilot.payments_investigated === 0
            ? "Investigate some payments to compare the measured time with your assumption."
            : `If that is right, ${count(pilot.payments_investigated, "investigation")} so far saved about ${saved < 120 ? count(saved, "minute") : count(Math.round(saved / 60), "hour")} of tracing. Reviewing the result still takes a person's time.`}
        </p>
      </div>
    </div>
  );
}
