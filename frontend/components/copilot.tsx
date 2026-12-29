"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { message, send } from "@/lib/client";
import { actionSentence, words } from "@/lib/format";
import type { Citation, CopilotAnswer } from "@/lib/types";

type Turn = { role: "operator"; text: string } | { role: "copilot"; text: string; answer?: CopilotAnswer; failed?: boolean };

const STARTERS = ["What should I look at first?", "What is safe to retry?", "Which incidents are open?", "Which payments were charged twice?"];
const REMEMBERED = 8;

/** A panel beside the page, so the evidence stays visible while asking about it. */
export function Copilot({
  open, question, onAsked, onClose,
}: {
  open: boolean;
  /** A question typed somewhere else, asked as soon as the panel opens. */
  question: string | null;
  onAsked: () => void;
  onClose: () => void;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);

  async function ask(text: string) {
    const asked = text.trim();
    if (!asked || busy) return;
    const history = turns.slice(-REMEMBERED).map(({ role, text }) => ({ role, text: text.slice(0, 4000) }));
    setTurns((before) => [...before, { role: "operator", text: asked }]);
    setDraft("");
    setBusy(true);
    try {
      const answer = await send<CopilotAnswer>("/copilot", { question: asked, history });
      setTurns((before) => [...before, { role: "copilot", text: answer.answer, answer }]);
    } catch (error) {
      setTurns((before) => [...before, { role: "copilot", text: message(error), failed: true }]);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    // On the window, because a suggestion that was clicked is gone and takes the focus with it.
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && !event.defaultPrevented && onClose();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [open, onClose]);

  useEffect(() => {
    if (open && question) {
      onAsked();
      void ask(question);
    }
    // Asks once per question handed over. `ask` changes on every render and must not re-trigger it.
  }, [open, question]);

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [turns, busy]);

  const last = turns.at(-1);
  const suggestions = last?.role === "copilot" ? (last.answer?.suggestions ?? STARTERS) : STARTERS;

  return (
    <aside
      aria-label="Copilot"
      inert={!open}
      className={`fixed inset-y-0 right-0 z-40 flex w-full flex-col bg-white shadow-[-30px_0_70px_-30px_rgb(20_10_30/0.45)] transition-[translate,visibility] duration-300 sm:inset-y-3 sm:right-3 sm:w-[430px] sm:rounded-[30px] ${
        open ? "visible translate-x-0" : "invisible translate-x-[105%]"
      }`}
    >
      <header className="flex items-center justify-between px-6 pt-5 pb-3">
        <h2 className="title text-[25px]">Copilot</h2>
        <button type="button" onClick={onClose} aria-label="Close the copilot" className="grid size-10 place-items-center rounded-full bg-soft transition-colors hover:bg-[#e2e0e7]">
          <svg viewBox="0 0 16 16" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
            <path d="M4 4l8 8M12 4l-8 8" />
          </svg>
        </button>
      </header>

      <div className="flex-1 space-y-5 overflow-y-auto px-6 py-3" aria-live="polite">
        {!turns.length && (
          <p className="text-[16.5px] leading-[1.45] text-mut">
            Ask about any payment, incident or rule. Answers come from the logs and name their sources. The copilot can look
            things up, but it cannot move money.
          </p>
        )}
        {turns.map((turn, index) =>
          turn.role === "operator" ? (
            <p key={index} className="ml-auto w-fit max-w-[88%] rounded-[20px] rounded-br-[6px] bg-ink px-4 py-2.5 text-[16px] leading-[1.4] text-white">
              {turn.text}
            </p>
          ) : (
            <Answer key={index} turn={turn} onNavigate={onClose} />
          ),
        )}
        {busy && (
          <p className="flex items-center gap-2.5 text-[15.5px] text-mut">
            <span className="pulse size-2 rounded-full bg-hot" aria-hidden /> Looking it up…
          </p>
        )}
        <div ref={end} />
      </div>

      <div className="px-4 pt-2 pb-4">
        {!busy && (
          <ul className="mb-3 flex flex-wrap gap-2 px-2">
            {suggestions.map((text) => (
              <li key={text}>
                <button type="button" onClick={() => void ask(text)} className="rounded-full bg-soft px-3.5 py-2 text-[14.5px] leading-tight font-[560] transition-colors hover:bg-[#e2e0e7]">
                  {text}
                </button>
              </li>
            ))}
          </ul>
        )}
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void ask(draft);
          }}
        >
          <input
            ref={input}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            maxLength={500}
            placeholder="Ask about a payment"
            aria-label="Your question"
            className="h-13 min-w-0 flex-1 rounded-[18px] bg-soft px-5 text-[16px] placeholder:text-mut"
          />
          <button disabled={busy || !draft.trim()} className="h-13 rounded-[18px] bg-ink px-5 text-[15.5px] font-[640] text-white transition-colors enabled:hover:bg-black disabled:bg-[#dddbe1] disabled:text-mut">
            Ask
          </button>
        </form>
      </div>
    </aside>
  );
}

function Answer({ turn, onNavigate }: { turn: Extract<Turn, { role: "copilot" }>; onNavigate: () => void }) {
  const { answer } = turn;
  return (
    <div className="max-w-[96%]">
      <div className={`space-y-1.5 text-[16px] leading-[1.45] ${turn.failed ? "text-critical" : ""}`}>
        {turn.text.split("\n").map((line, index) =>
          line.startsWith("- ") ? (
            <p key={index} className="relative pl-4 before:absolute before:top-[0.62em] before:left-0.5 before:size-1.5 before:rounded-full before:bg-hot">
              {line.slice(2)}
            </p>
          ) : (
            line && <p key={index}>{line}</p>
          ),
        )}
      </div>
      {answer && answer.citations.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Sources">
          {answer.citations.map((citation) => (
            <li key={citation.id}>
              <Source citation={citation} onNavigate={onNavigate} />
            </li>
          ))}
        </ul>
      )}
      {answer && (
        <details className="mt-2.5 text-[13.5px] text-mut">
          <summary className="w-fit hover:text-ink">
            {answer.source === "gemini" ? "Written by Gemini" : "Answered by rules"}, {answer.lookups.length || "no"}{" "}
            {answer.lookups.length === 1 ? "lookup" : "lookups"}
          </summary>
          {answer.note && <p className="mt-1.5">{answer.note}</p>}
          <ol className="mt-1.5 space-y-1.5">
            {answer.lookups.map((call, index) => (
              <li key={index}>
                <b className="font-[620] text-ink">{words(call.tool)}</b> {describe(call.arguments)}
                <span className="block">{call.finding}</span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

/** {needs_attention: "True", order: "priority"} becomes "needs attention, order priority". */
function describe(filters: Record<string, string>): string {
  return Object.entries(filters)
    .map(([name, value]) => {
      const label = words(name).toLowerCase();
      if (value === "True") return label;
      return name === "id" ? value : `${label} ${/^[A-Z]+(_[A-Z]+)*$/.test(value) ? words(value).toLowerCase() : value}`;
    })
    .join(", ");
}

/** For a payment, the label is the safety engine's verdict and not something the model wrote. */
function Source({ citation, onNavigate }: { citation: Citation; onNavigate: () => void }) {
  const href = citation.kind === "incident" ? `/incidents/${citation.id}` : `/transactions/${encodeURIComponent(citation.id)}`;
  return (
    <Link
      href={href}
      onClick={() => matchMedia("(max-width: 639px)").matches && onNavigate()}
      className="block rounded-[13px] bg-paper px-3 py-2 text-[13.5px] leading-tight transition-colors hover:bg-[#ebe5da]"
    >
      <b className="font-[640]">{citation.id}</b>
      <span className="block text-mut">{citation.actions.length ? actionSentence(citation.actions) : citation.label}</span>
    </Link>
  );
}
