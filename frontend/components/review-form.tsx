"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { message, send } from "@/lib/client";
import type { ReviewDecision } from "@/lib/types";

import { useCan, useUser } from "./user";

const DECISIONS: { value: ReviewDecision; label: string }[] = [
  { value: "ACKNOWLEDGED", label: "Agree" },
  { value: "ESCALATED", label: "Escalate" },
  { value: "DISPUTED", label: "Disagree" },
];

export function ReviewForm({ caseId }: { caseId: string }) {
  const router = useRouter();
  const user = useUser();
  const canDecide = useCan("decide");
  const [problem, setProblem] = useState("");
  const [decision, setDecision] = useState<ReviewDecision>("ACKNOWLEDGED");
  const [state, setState] = useState<"ready" | "saving" | "saved" | "failed">("ready");
  const [, startTransition] = useTransition();

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setState("saving");
    try {
      await send(`/transactions/${encodeURIComponent(caseId)}/reviews`, { decision, note: data.get("note") });
      setState("saved");
      (form.elements.namedItem("note") as HTMLTextAreaElement).value = "";
      startTransition(() => router.refresh());
    } catch (error) {
      setProblem(message(error));
      setState("failed");
    }
  }

  if (!canDecide) return <p className="text-[15px] text-mut">Your role can read this case. An operator records the decision.</p>;

  const field = "w-full rounded-[14px] bg-soft px-4 text-[15.5px] placeholder:text-mut";
  return (
    <form onSubmit={save} className="space-y-2.5">
      <fieldset className="grid grid-cols-3 rounded-[14px] bg-[#ededf0] p-1">
        <legend className="sr-only">Decision</legend>
        {DECISIONS.map(({ value, label }) => (
          <label
            key={value}
            className={`grid h-10 cursor-pointer place-items-center rounded-[10px] text-[15px] font-[600] transition-colors has-focus-visible:outline-3 has-focus-visible:outline-[#2f6bff] ${
              decision === value ? "bg-white text-ink shadow-[0_1px_2px_rgb(20_18_30/0.16),0_3px_10px_rgb(20_18_30/0.08)]" : "text-mut"
            }`}
          >
            <input type="radio" name="decision" value={value} checked={decision === value} onChange={() => setDecision(value)} className="sr-only" />
            {label}
          </label>
        ))}
      </fieldset>
      <textarea name="note" rows={3} maxLength={1000} placeholder="Note (optional)" aria-label="Note" className={`${field} block py-3`} />
      <button disabled={state === "saving"} className="h-12 w-full rounded-[16px] bg-ink text-[15.5px] font-[640] text-white transition-colors hover:bg-black disabled:opacity-60">
        {state === "saving" ? "Recording…" : "Record decision"}
      </button>
      <p role="status" className={`text-[14.5px] ${state === "failed" ? "text-critical" : "text-mut"}`}>
        {state === "saved" && "Recorded in the audit log."}
        {state === "failed" && `Not recorded. ${problem}`}
        {(state === "ready" || state === "saving") && `This is written to the audit log as ${user?.name}. It does not change the payment.`}
      </p>
    </form>
  );
}
