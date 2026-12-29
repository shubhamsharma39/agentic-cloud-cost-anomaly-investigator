"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { message, send } from "@/lib/client";
import { count } from "@/lib/format";
import type { ImportReport } from "@/lib/types";

import { PaymentTable } from "./payment-table";
import { TextLink } from "./text-link";

const MAX_CHARACTERS = 4_000_000;

/** One payment across the five log sources: a timeout, an acceptance downstream, and no ledger entry. */
const EXAMPLE = `[
  {"transaction_id": "TXN-DEMO-1", "trace_id": "TRACE-8X91", "attempt": 1, "timestamp": "10:00:01", "status": "TIMEOUT"},
  {"transaction_id": "TXN-DEMO-1", "processor_reference": "PR-DEMO55", "status": "ACCEPTED", "timestamp": "10:00:03"},
  {"batch_id": "BATCH-DEMO-1", "transaction_id": "TXN-DEMO-1", "job_status": "PARTIAL_FAILURE", "database_status": "CONNECTION_ERROR"},
  {"transaction_id": "TXN-DEMO-1", "ledger_status": "NOT_POSTED", "settlement_status": "PENDING"},
  {"transaction_id": "TXN-DEMO-1", "idempotency_key": "IDEMP-DEMO-1", "retry_limit": 3, "retry_allowed": false}
]`;

type Stage = { name: "editing" } | { name: "previewed" | "stored"; report: ImportReport };

export function ImportLogs() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [synthetic, setSynthetic] = useState(false);
  const [stage, setStage] = useState<Stage>({ name: "editing" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const file = useRef<HTMLInputElement>(null);

  function change(value: string) {
    setText(value);
    setStage({ name: "editing" });
    setError(null);
  }

  async function read(files: FileList | null) {
    if (!files?.length) return;
    const contents = await Promise.all([...files].map((each) => each.text()));
    // Several files can only be joined line by line, so an array in each is unpacked first.
    const joined = contents.length === 1 ? contents[0]! : contents.map(asLines).join("\n");
    if (joined.length > MAX_CHARACTERS) return setError("That is more than 4 MB of logs. Import it in smaller parts.");
    change(joined);
  }

  async function submit(path: "/import/preview" | "/import") {
    setBusy(true);
    setError(null);
    try {
      const report = await send<ImportReport>(path, { text, synthetic: true });
      setStage({ name: path === "/import" ? "stored" : "previewed", report });
      if (path === "/import") router.refresh();
    } catch (problem) {
      setError(message(problem));
    } finally {
      setBusy(false);
    }
  }

  const button = "h-12 rounded-[16px] px-6 text-[15.5px] font-[640] transition-colors";
  return (
    <div className="grid gap-5">
      <section
        className={`card p-6 transition-shadow sm:p-7 ${over ? "ring-3 ring-hot" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setOver(false);
          void read(event.dataTransfer.files);
        }}
      >
        <div className="mb-3 flex flex-wrap gap-2.5">
          <button type="button" onClick={() => file.current?.click()} className={`${button} bg-soft hover:bg-[#e2e0e7]`}>
            Choose files
          </button>
          <button type="button" onClick={() => change(EXAMPLE)} className={`${button} bg-soft hover:bg-[#e2e0e7]`}>
            Use an example
          </button>
          <input ref={file} type="file" multiple accept=".json,.jsonl,.ndjson,.log,.txt" className="sr-only" tabIndex={-1} aria-label="Log files" onChange={(event) => { void read(event.target.files); event.target.value = ""; }} />
        </div>
        <textarea
          value={text}
          onChange={(event) => change(event.target.value)}
          rows={11}
          spellCheck={false}
          maxLength={MAX_CHARACTERS}
          aria-label="Log records"
          placeholder="Paste log records, or drop files here. A JSON array, or one JSON object per line."
          className="label block w-full rounded-[18px] bg-soft p-5 text-[13px] leading-[1.6] placeholder:font-sans placeholder:text-[16px] placeholder:tracking-normal placeholder:text-mut"
        />
        <div className="mt-4 flex flex-wrap items-center justify-between gap-4">
          <label className="flex cursor-pointer items-center gap-3 text-[16px]">
            <input type="checkbox" checked={synthetic} onChange={(event) => setSynthetic(event.target.checked)} className="size-5 accent-ink" />
            These logs are synthetic. They contain no real customer or payment data.
          </label>
          <button type="button" disabled={!text.trim() || !synthetic || busy} onClick={() => void submit("/import/preview")} className={`${button} bg-ink text-white enabled:hover:bg-black disabled:bg-soft disabled:text-mut`}>
            {busy && stage.name === "editing" ? "Reading…" : "Read the logs"}
          </button>
        </div>
        <p role="status" className="mt-2 text-[15px] text-critical">{error}</p>
      </section>

      {stage.name !== "editing" && (
        <>
          <section className="card p-6 sm:p-7">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h2 className="title text-[27px]">
                  {stage.name === "stored"
                    ? stage.report.added ? `${count(stage.report.added, "event")} added` : "Already imported"
                    : `${count(stage.report.events, "event")} from ${count(stage.report.records, "record")}`}
                </h2>
                <p className="mt-1.5 text-[16px] text-mut">
                  {stage.name === "stored"
                    ? stage.report.added ? "The payments below are now part of the log." : "These records were already in the log, so nothing changed."
                    : "Nothing is stored yet. Check the result, then add it."}
                </p>
              </div>
              {stage.name === "previewed" && stage.report.events > 0 && (
                <button type="button" disabled={busy} onClick={() => void submit("/import")} className={`${button} bg-ink text-white hover:bg-black disabled:opacity-60`}>
                  {busy ? "Adding…" : "Add to the log"}
                </button>
              )}
              {stage.name === "stored" && <TextLink href="/transactions?view=attention&order=priority">Open the queue</TextLink>}
            </div>
            {stage.report.notes.length > 0 && (
              <ul className="mt-4 space-y-1.5 text-[15.5px] text-mut">
                {stage.report.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            )}
            {stage.report.problems.length > 0 && (
              <div className="mt-5 rounded-[18px] bg-critical-tint p-5 text-critical">
                <h3 className="text-[16px] font-[640]">{count(stage.report.problems.length, "record")} left out</h3>
                <ul className="mt-2 max-h-52 space-y-1 overflow-auto text-[15px]">
                  {stage.report.problems.map((problem, index) => (
                    <li key={index}>
                      Record {problem.record}: {problem.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
          {stage.report.payments.length > 0 && (
            // Before they are stored, these payments have no page of their own to open.
            <div inert={stage.name === "previewed"}>
              <PaymentTable items={stage.report.payments} />
            </div>
          )}
        </>
      )}
    </div>
  );
}

function asLines(text: string): string {
  try {
    const parsed: unknown = JSON.parse(text);
    const records = Array.isArray(parsed) ? parsed : [parsed];
    return records.map((record) => JSON.stringify(record)).join("\n");
  } catch {
    return text;
  }
}
