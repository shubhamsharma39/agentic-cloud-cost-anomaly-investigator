"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { message, send } from "@/lib/client";

const DATASETS = [
  { id: "day", label: "A busy day, 395 payments" },
  { id: "batch", label: "One batch of 20 payments" },
] as const;

/** Replaces every record with a synthetic dataset, so it asks first. */
export function LoadDataset() {
  const router = useRouter();
  const [chosen, setChosen] = useState<(typeof DATASETS)[number] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, startTransition] = useTransition();

  async function load(dataset: string) {
    setBusy(true);
    setError(null);
    try {
      await send("/synthetic/dataset", { dataset });
      setChosen(null);
      startTransition(() => router.refresh());
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy(false);
    }
  }

  const button = "h-11 rounded-[14px] px-4 text-[15px] font-[620] transition-colors disabled:opacity-60";
  if (!chosen) {
    return (
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Load a dataset">
        <span className="mr-1">{refreshing ? "Refreshing…" : "Load fresh data"}</span>
        {DATASETS.map((dataset) => (
          <button key={dataset.id} type="button" onClick={() => setChosen(dataset)} className={`${button} bg-white text-ink hover:bg-[#ebe5da]`}>
            {dataset.label}
          </button>
        ))}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Replace the dataset">
      <p className={`mr-2 text-[15px] ${error ? "text-critical" : ""}`} role="status">
        {error ?? "This replaces all payments, investigations and reviews. The audit log is kept."}
      </p>
      <button type="button" onClick={() => void load(chosen.id)} disabled={busy} className={`${button} bg-ink text-white hover:bg-black`}>
        {busy ? "Loading…" : "Replace data"}
      </button>
      <button type="button" onClick={() => { setChosen(null); setError(null); }} disabled={busy} className={`${button} bg-white text-ink hover:bg-[#ebe5da]`}>
        Cancel
      </button>
    </div>
  );
}
