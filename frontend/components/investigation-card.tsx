"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useState } from "react";

import { actionSentence } from "@/lib/format";

import { Progress } from "./progress";
import { useInvestigation } from "./use-investigation";

const slide = {
  initial: { opacity: 0, x: 18 },
  animate: { opacity: 1, x: 0 },
  exit: { opacity: 0, x: -12 },
  transition: { duration: 0.26, ease: [0.2, 0.7, 0.2, 1] },
} as const;

export function InvestigationCard({ exampleId }: { exampleId: string | null }) {
  const [id, setId] = useState("");
  const { run, start, reset } = useInvestigation();
  const ready = id.trim().length > 0;

  return (
    <section className="rounded-[34px] bg-white p-5 text-ink sm:p-7" aria-label="Investigate a cost anomaly">
      <Progress run={run} />
      <AnimatePresence mode="wait" initial={false}>
        {run.phase === "idle" && (
          <motion.form
            key="ask"
            {...slide}
            className="mt-5"
            onSubmit={(event) => {
              event.preventDefault();
              if (ready) void start(id.trim());
            }}
          >
            <h2 className="title text-[30px] sm:text-[33px]">Investigate an anomaly</h2>
            <p className="mt-3 text-[17px] leading-[1.4] text-mut">
              Enter a case ID to trace the billing spike, server logs and policy checks.
              {exampleId && (
                <>
                  {" "}
                  Try{" "}
                  <button
                    type="button"
                    onClick={() => setId(exampleId)}
                    className="font-[600] text-ink underline decoration-2 decoration-black/20 underline-offset-4 hover:decoration-hot"
                  >
                    {exampleId}
                  </button>
                  , a spike with mismatched usage & billing logs.
                </>
              )}
            </p>
            <label className="mt-5 block">
              <span className="sr-only">Anomaly Case ID</span>
              <input
                value={id}
                onChange={(event) => setId(event.target.value)}
                placeholder="TXN-500000"
                autoComplete="off"
                spellCheck={false}
                maxLength={64}
                className="h-15 w-full rounded-field bg-soft px-5 text-[17px] font-medium outline-offset-0 placeholder:text-[#8b8892]"
              />
            </label>
            <button
              disabled={!ready}
              className="mt-2 h-15 w-full rounded-field bg-ink text-[17.5px] font-[650] tracking-[-0.018em] text-white transition-colors enabled:hover:bg-black disabled:bg-soft disabled:text-[#77747d]"
            >
              Investigate
            </button>
          </motion.form>
        )}

        {(run.phase === "running" || run.phase === "failed") && (
          <motion.div key="steps" {...slide} className="mt-5">
            <h2 className="title text-[30px] sm:text-[33px]">{run.phase === "failed" ? "No result" : run.caseId}</h2>
            <ol className="mt-4 min-h-[13.5rem] space-y-3">
              {run.steps.slice(-3).map((step, index) => (
                // Counted from the start, because an agent can run twice.
                <motion.li key={Math.max(0, run.steps.length - 3) + index} {...slide}>
                  <p className="text-[15.5px] font-[640] tracking-[-0.012em]">{step.label}</p>
                  <p className="text-[15px] leading-[1.35] text-mut">{step.summary}</p>
                </motion.li>
              ))}
              {run.phase === "failed" && <li className="text-[17px] leading-[1.4] text-mut">{run.message}</li>}
            </ol>
            {run.phase === "failed" && <SecondaryButton onClick={reset}>Try another payment</SecondaryButton>}
          </motion.div>
        )}

        {run.phase === "done" && (
          <motion.div key="result" {...slide} className="mt-5">
            <p className="label text-mut">{run.caseId}</p>
            <h2 className="title mt-1.5 text-[30px] sm:text-[33px]">{actionSentence(run.result.recommendation.actions)}</h2>
            <p className="mt-3 text-[17px] leading-[1.4] text-mut">{run.result.root_cause.summary}</p>
            <Link
              href={`/transactions/${encodeURIComponent(run.caseId)}`}
              className="mt-6 flex h-15 items-center justify-center rounded-field bg-ink text-[17.5px] font-[650] tracking-[-0.018em] text-white transition-colors hover:bg-black"
            >
              Open the case
            </Link>
            <SecondaryButton
              onClick={() => {
                setId("");
                reset();
              }}
            >
              Investigate another
            </SecondaryButton>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

function SecondaryButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="mt-2 h-13 w-full rounded-[18px] bg-[#ededf0] text-[16.5px] font-[620] transition-colors hover:bg-[#dfdfe4]"
    >
      {children}
    </button>
  );
}
