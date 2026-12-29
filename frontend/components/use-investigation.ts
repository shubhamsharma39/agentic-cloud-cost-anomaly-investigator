"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { signInAgain } from "@/lib/client";
import type { AgentStep, Investigation } from "@/lib/types";

type Message =
  | { type: "step"; step: AgentStep }
  | { type: "investigation"; investigation: Investigation }
  | { type: "error"; message: string };

export type Run =
  | { phase: "idle" }
  | { phase: "running"; caseId: string; steps: AgentStep[] }
  | { phase: "done"; caseId: string; steps: AgentStep[]; result: Investigation }
  | { phase: "failed"; caseId: string; steps: AgentStep[]; message: string };

/** The agents can finish in milliseconds. Showing each for a beat makes the order readable. */
const STEP_PAUSE_MS = 260;

/** Runs an investigation and exposes each agent's step as it arrives. */
export function useInvestigation(onDone?: (result: Investigation) => void) {
  const [run, setRun] = useState<Run>({ phase: "idle" });
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);

  const start = useCallback(
    async (caseId: string) => {
      abort.current?.abort();
      const controller = new AbortController();
      abort.current = controller;
      const pause = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : STEP_PAUSE_MS;
      const steps: AgentStep[] = [];
      setRun({ phase: "running", caseId, steps: [] });
      const fail = (message: string) => setRun({ phase: "failed", caseId, steps: [...steps], message });

      try {
        const response = await fetch(`/api/transactions/${encodeURIComponent(caseId)}/investigate/stream`, {
          method: "POST",
          signal: controller.signal,
        });
        if (response.status === 401) return signInAgain();
        if (response.status === 403) return fail("Your role does not allow this.");
        if (response.status === 404) return fail(`No payment has the ID ${caseId}. Check it and try again.`);
        if (!response.ok || !response.body) return fail("The API did not respond. Check that the backend is running.");

        for await (const message of messages(response.body)) {
          if (controller.signal.aborted) return;
          if (message.type === "error") return fail(message.message);
          if (message.type === "investigation") {
            setRun({ phase: "done", caseId, steps: [...steps], result: message.investigation });
            onDone?.(message.investigation);
            return;
          }
          steps.push(message.step);
          setRun({ phase: "running", caseId, steps: [...steps] });
          await new Promise((resolve) => setTimeout(resolve, pause));
        }
        fail("The investigation stopped before it finished. Run it again.");
      } catch {
        if (!controller.signal.aborted) fail("The connection dropped. Run the investigation again.");
      }
    },
    [onDone],
  );

  const reset = useCallback(() => {
    abort.current?.abort();
    setRun({ phase: "idle" });
  }, []);

  return { run, start, reset };
}

/** Parses server-sent events, which may be split anywhere across network chunks. */
async function* messages(body: ReadableStream<Uint8Array>): AsyncGenerator<Message> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const complete = buffer.split("\n\n");
      buffer = complete.pop() ?? "";
      for (const chunk of complete) yield JSON.parse(chunk.replace(/^data: /, "")) as Message;
    }
  } finally {
    reader.releaseLock();
  }
}
