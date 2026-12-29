"use client";

import { motion } from "motion/react";
import { useRouter } from "next/navigation";
import { useCallback } from "react";

import { actionSentence, count, dayAndTime, elapsed, words, zoneLabel } from "@/lib/format";
import type { AgentStep, Critique, Hypothesis, Investigation, TimelineEntry } from "@/lib/types";

import { ToneIcon } from "./badges";
import { Citations } from "./citations";
import { Progress } from "./progress";
import { useInvestigation, type Run } from "./use-investigation";
import { useCan } from "./user";

/** Runs the agents for one case, and shows the latest saved result. */
export function CaseInvestigation({
  caseId, latest, timeline,
}: {
  caseId: string;
  latest: Investigation | null;
  timeline: TimelineEntry[];
}) {
  const router = useRouter();
  const canInvestigate = useCan("decide");
  const { run, start } = useInvestigation(useCallback(() => router.refresh(), [router]));
  const busy = run.phase === "running";
  const result = run.phase === "done" ? run.result : busy ? null : latest;
  const steps = busy || run.phase === "failed" ? run.steps : (result?.steps ?? []);
  const progress: Run =
    run.phase === "idle" && latest ? { phase: "done", caseId, steps: latest.steps, result: latest } : run;

  return (
    <section className="card p-6 sm:p-7" aria-labelledby="investigation">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2 id="investigation" className="title text-[27px]">
          Investigation
        </h2>
        {canInvestigate && (
          <button
            type="button"
            onClick={() => void start(caseId)}
            disabled={busy}
            className="h-12 rounded-[16px] bg-ink px-6 text-[15.5px] font-[640] text-white transition-colors enabled:hover:bg-black disabled:bg-soft disabled:text-mut"
          >
            {busy ? "Investigating…" : result ? "Run again" : "Investigate"}
          </button>
        )}
      </div>
      <div className="mt-5">
        <Progress run={progress} />
      </div>

      {run.phase === "failed" && <p className="mt-5 text-[16.5px] text-critical">{run.message}</p>}
      {!result && !steps.length && run.phase === "idle" && (
        <p className="mt-5 max-w-[60ch] text-[16.5px] text-mut">
          The safety verdict is already worked out.{" "}
          {canInvestigate
            ? "Investigate to get the root cause and the next steps, with the events that support them."
            : "An operator can investigate it to add the root cause and the next steps."}
        </p>
      )}
      {result && <Findings result={result} timeline={timeline} />}
      {steps.length > 0 && <Steps steps={steps} live={busy} />}
    </section>
  );
}

function Findings({ result, timeline }: { result: Investigation; timeline: TimelineEntry[] }) {
  const { root_cause: cause, recommendation, hypotheses, critique } = result;
  return (
    <div className="mt-6">
      <h3 className="text-[23px] leading-tight font-[650] tracking-[-0.03em]">{words(cause.code)}</h3>
      <p className="mt-2 max-w-[62ch] text-[17px] leading-[1.45]">{cause.summary}</p>
      <div className="mt-3.5">
        <Citations ids={cause.evidence_event_ids} timeline={timeline} />
      </div>
      <p className="mt-3.5 text-[14.5px] text-mut">
        {words(cause.confidence)} confidence. {cause.scope === "infrastructure" ? "Shared infrastructure problem" : "Specific to this payment"}.
        Explained by {cause.source === "gemini" ? "Gemini" : "rules"}, {dayAndTime(result.started_at)} {zoneLabel}.
        {cause.rule_code && ` The rules pointed to ${words(cause.rule_code).toLowerCase()} instead.`}
      </p>
      {recommendation.overridden && (
        <p className="mt-4 rounded-[16px] bg-warning-tint px-4 py-3 text-[15px] text-warning">
          The recovery agent proposed “{actionSentence(recommendation.proposed_actions)}”. The safety engine replaced it with “
          {actionSentence(recommendation.actions)}”.
        </p>
      )}
      <h4 className="mt-7 text-[17px] font-[640] tracking-[-0.015em]">Next steps</h4>
      <ol className="mt-2 max-w-[62ch] list-decimal space-y-1.5 pl-5 text-[16px] leading-[1.45] marker:text-mut">
        {recommendation.next_steps.map((step) => (
          <li key={step} className="pl-1">
            {step}
          </li>
        ))}
      </ol>
      {hypotheses.length > 0 && <Hypotheses hypotheses={hypotheses} />}
      {critique && <Review critique={critique} />}
    </div>
  );
}

/** Every known cause was tested, so an operator can see why the others were dropped. */
function Hypotheses({ hypotheses }: { hypotheses: Hypothesis[] }) {
  const kept = hypotheses.filter((hypothesis) => hypothesis.verdict !== "ruled_out");
  const dropped = hypotheses.filter((hypothesis) => hypothesis.verdict === "ruled_out");
  return (
    <div className="mt-7">
      <h4 className="text-[17px] font-[640] tracking-[-0.015em]">Causes considered</h4>
      <ul className="mt-2.5">
        {kept.map((hypothesis) => (
          <Cause key={hypothesis.code} hypothesis={hypothesis} />
        ))}
      </ul>
      {dropped.length > 0 && (
        <details>
          <summary className="w-fit py-2 text-[15px] font-[600] text-mut hover:text-ink">{count(dropped.length, "cause")} ruled out</summary>
          <ul>
            {dropped.map((hypothesis) => (
              <Cause key={hypothesis.code} hypothesis={hypothesis} />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

const VERDICTS = { leading: "Best match", possible: "Also fits", ruled_out: "Ruled out" } as const;

function Cause({ hypothesis }: { hypothesis: Hypothesis }) {
  const { verdict, signs_found: found, signs_needed: needed } = hypothesis;
  return (
    <li className="grid gap-x-5 border-t border-line py-2.5 text-[15px] leading-snug sm:grid-cols-[190px_minmax(0,1fr)_auto]">
      <span>
        <b className="font-[620]">{words(hypothesis.code)}</b>
        <span className={`block text-[14px] ${verdict === "leading" ? "font-[600] text-critical" : "text-mut"}`}>{VERDICTS[verdict]}</span>
      </span>
      <span className="text-mut">{hypothesis.reason}</span>
      <span className="flex items-center gap-1 self-start pt-1.5" aria-label={`${found} of ${needed} signs present`} role="img">
        {Array.from({ length: needed }, (_, index) => (
          <i key={index} className={`h-2 w-3.5 rounded-[2px] ${index < found ? "bg-ink" : "bg-[#dcd7ce]"}`} />
        ))}
      </span>
    </li>
  );
}

function Review({ critique }: { critique: Critique }) {
  return (
    <div className="mt-6">
      <h4 className="text-[17px] font-[640] tracking-[-0.015em]">Checked before you saw it</h4>
      {critique.rejected_answers > 0 && (
        <p className="mt-1.5 text-[15px] text-warning">
          {count(critique.rejected_answers, "answer")} from the model failed these checks and {critique.rejected_answers === 1 ? "was" : "were"} rejected.
        </p>
      )}
      <ul className="mt-2.5 grid gap-x-8 gap-y-2.5 sm:grid-cols-2">
        {critique.checks.map((check) => (
          <li key={check.label} className={`flex gap-2.5 text-[15px] leading-snug ${check.passed ? "" : "text-critical"}`}>
            <ToneIcon tone={check.passed ? "good" : "critical"} className={`mt-0.5 size-4 ${check.passed ? "text-good" : ""}`} />
            <span>
              <b className="font-[620]">{check.label}</b>
              <span className="block text-[14px] text-mut">{check.detail}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Steps({ steps, live }: { steps: AgentStep[]; live: boolean }) {
  const list = (
    <ol className="space-y-3.5">
      {steps.map((step, index) => (
        <motion.li
          key={`${step.agent}-${index}`}
          initial={live ? { opacity: 0, x: 18 } : false}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.26, ease: [0.2, 0.7, 0.2, 1] }}
          className="grid gap-x-5 sm:grid-cols-[150px_minmax(0,1fr)_auto]"
        >
          <span>
            <b className="block text-[15px] font-[630]">{step.label}</b>
            {step.source === "gemini" && <span className="text-[13.5px] text-critical">Gemini</span>}
          </span>
          <span className="text-[15px] leading-[1.4] text-mut">
            {step.summary}
            {step.tool_calls?.length > 0 && (
              <ul className="mt-2 space-y-2 border-l-2 border-line pl-3.5">
                {step.tool_calls.map((call, position) => (
                  <li key={position} className="text-[14px] leading-snug">
                    <b className="font-[620] text-ink">{words(call.tool)}</b>{" "}
                    <span className="label break-all">{Object.values(call.arguments).join(", ")}</span>
                    {call.requested_by === "gemini" && " (asked by Gemini)"}
                    <span className="block">{call.finding}</span>
                  </li>
                ))}
              </ul>
            )}
          </span>
          <span className="label hidden text-mut sm:block">{elapsed(step.duration_ms)}</span>
        </motion.li>
      ))}
    </ol>
  );
  if (live) return <div className="mt-6">{list}</div>;
  return (
    <details className="mt-6">
      <summary className="w-fit text-[15px] font-[600] text-mut hover:text-ink">What each agent did</summary>
      <div className="mt-4">{list}</div>
    </details>
  );
}
