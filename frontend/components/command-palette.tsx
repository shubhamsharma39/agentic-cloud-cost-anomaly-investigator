"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { send } from "@/lib/client";
import { actionSentence, money } from "@/lib/format";
import type { CasePage } from "@/lib/types";

import { pagesFor } from "./pages";
import { useCan, useUser } from "./user";

interface Item {
  key: string;
  title: string;
  detail: string;
  run: () => void;
}

/** Ctrl K or ⌘ K: jump to any payment or page, or hand the text to the copilot. */
export function CommandPalette({ open, onClose, onAsk }: { open: boolean; onClose: () => void; onAsk: (question: string) => void }) {
  const router = useRouter();
  const user = useUser();
  const canView = useCan("view");
  const dialog = useRef<HTMLDialogElement>(null);
  const listId = useId();
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ text: string; items: CasePage["items"] } | null>(null);
  const [entered, setEntered] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const text = query.trim();
  const lower = text.toLowerCase();
  const loaded = found?.text === text;
  // Until the new results arrive, keep only the old ones that still match, so Enter cannot open a different payment.
  const payments = loaded ? found.items : (found?.items ?? []).filter((payment) => payment.case_id.toLowerCase().includes(lower));

  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal();
    if (!open && dialog.current?.open) dialog.current.close();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    if (!canView) return setFound({ text, items: [] });
    const controller = new AbortController();
    const filter = text ? `q=${encodeURIComponent(text)}` : "needs_attention=true";
    const timer = setTimeout(async () => {
      try {
        setFound({ text, items: (await send<CasePage>(`/transactions?${filter}&order=priority&limit=5`, undefined, controller.signal)).items });
      } catch {
        if (!controller.signal.aborted) setFound({ text, items: [] });
      }
    }, 140);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, text, canView]);

  const go = (href: string) => () => {
    onClose();
    router.push(href);
  };
  const items: Item[] = [
    ...payments.map((payment) => ({
      key: payment.case_id,
      title: payment.case_id,
      detail: `${money(payment.amount_minor, payment.currency)}, ${actionSentence(payment.actions).toLowerCase()}`,
      run: go(`/transactions/${encodeURIComponent(payment.case_id)}`),
    })),
    ...pagesFor(user).filter((page) => `${page.label} ${page.detail}`.toLowerCase().includes(lower)).map((page) => ({
      key: page.href,
      title: page.label,
      detail: page.detail,
      run: go(page.href),
    })),
    ...(text && canView
      ? [{ key: "ask", title: "Ask the copilot", detail: `“${text}”`, run: () => { onClose(); onAsk(text); } }]
      : []),
  ];
  const selected = Math.min(active, items.length - 1);

  useEffect(() => {
    if (!open || !loaded || entered !== text) return;
    setEntered(null);
    items[0]?.run();
  }, [open, loaded, entered, text]);

  useEffect(() => {
    if (open) document.getElementById(`${listId}-${selected}`)?.scrollIntoView({ block: "nearest" });
  }, [open, listId, selected]);

  return (
    <dialog
      ref={dialog}
      onClose={() => {
        setQuery("");
        setActive(0);
        setFound(null);
        setEntered(null);
        onClose();
      }}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label="Search"
      className="m-auto mt-[12vh] w-[min(640px,calc(100vw-24px))] overflow-hidden rounded-[26px] bg-white p-0 text-ink shadow-[0_40px_90px_-20px_rgb(20_10_30/0.5)] backdrop:bg-char/45 backdrop:backdrop-blur-[3px]"
    >
      <input
        autoFocus
        role="combobox"
        aria-expanded
        aria-controls={listId}
        aria-activedescendant={items.length ? `${listId}-${selected}` : undefined}
        aria-label="Search payments and pages, or ask a question"
        value={query}
        maxLength={200}
        spellCheck={false}
        onChange={(event) => {
          setQuery(event.target.value);
          setActive(0);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const step = event.key === "ArrowDown" ? 1 : -1;
            setActive((selected + step + items.length) % Math.max(1, items.length));
          } else if (event.key === "Enter") {
            event.preventDefault();
            if (loaded || active > 0) items[selected]?.run();
            else setEntered(text); // Runs as soon as the results for this text are in.
          }
        }}
        placeholder="Payment, page or question"
        className="h-17 w-full border-b border-line px-6 text-[19px] font-medium tracking-[-0.015em] outline-none placeholder:text-mut"
      />
      <ul id={listId} role="listbox" aria-label="Results" className="max-h-[min(440px,60vh)] overflow-auto p-2">
        {items.map((item, index) => (
          <li
            key={item.key}
            id={`${listId}-${index}`}
            role="option"
            aria-selected={index === selected}
            onMouseMove={() => setActive(index)}
            onClick={item.run}
            className={`flex cursor-pointer items-baseline justify-between gap-5 rounded-[16px] px-4 py-3 ${index === selected ? "bg-soft" : ""}`}
          >
            <b className="shrink-0 text-[16px] font-[630] tracking-[-0.015em]">{item.title}</b>
            <span className="truncate text-[14.5px] text-mut">{item.detail}</span>
          </li>
        ))}
        {!items.length && <li className="px-4 py-3 text-[15.5px] text-mut">Nothing matches.</li>}
      </ul>
    </dialog>
  );
}
