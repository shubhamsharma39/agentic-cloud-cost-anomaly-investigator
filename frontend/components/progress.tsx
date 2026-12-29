import { elapsed } from "@/lib/format";

import type { Run } from "./use-investigation";

/** Every step of the workflow, in order. Must match backend/workflows/investigation_graph.py. */
const STEPS = [
  "event_correlation",
  "timeline_reconstruction",
  "failure_analysis",
  "reconciliation_analysis",
  "evidence_investigation",
  "root_cause_analysis",
  "evidence_critic",
  "safety_engine",
  "recovery_recommendation",
  "safety_enforcement",
];

export function Progress({ run }: { run: Run }) {
  const finished = run.phase === "idle" ? new Set<string>() : new Set(run.steps.map((step) => step.agent));
  const furthest = Math.max(-1, ...[...finished].map((agent) => STEPS.indexOf(agent)));
  const running = run.phase === "running" ? furthest + 1 : -1;
  const skipped = run.phase === "done" ? STEPS.length - finished.size : 0;
  return (
    <div>
      <div className="flex gap-1.5" aria-hidden>
        {STEPS.map((agent, index) => (
          <span
            key={agent}
            className={`h-1.5 flex-1 rounded-full ${
              finished.has(agent) ? "bg-hot" : index === running ? "segment-running" : "bg-[#ececef]"
            }`}
          />
        ))}
      </div>
      <p className="label mt-3 flex justify-between text-mut uppercase" role="status">
        <span>
          {run.phase === "idle" && "Not started"}
          {run.phase === "running" && `Step ${Math.min(running + 1, STEPS.length)} of ${STEPS.length}`}
          {run.phase === "done" && `Finished in ${elapsed(run.result.duration_ms)}`}
          {run.phase === "failed" && "Stopped"}
        </span>
        <span>{skipped ? `${finished.size} done, ${skipped} not needed` : `${finished.size} of ${STEPS.length} done`}</span>
      </p>
    </div>
  );
}
