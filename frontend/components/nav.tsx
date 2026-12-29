"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import type { Health, User } from "@/lib/types";

import { CommandPalette } from "./command-palette";
import { Copilot } from "./copilot";
import { pagesFor } from "./pages";
import { UserMenu } from "./user-menu";

/** Clear over the hero, frosted paper everywhere else. Also owns the two panels that any page can open. */
export function Nav({ user, reasoning }: { user: User; reasoning: Health["reasoning"] }) {
  const path = usePathname();
  const pages = pagesFor(user);
  const canView = user.permissions.includes("view");
  const overHero = path === "/";
  const [searching, setSearching] = useState(false);
  const [asking, setAsking] = useState(false);
  const [question, setQuestion] = useState<string | null>(null);
  const menu = useRef<HTMLDetailsElement>(null);
  const askButton = useRef<HTMLButtonElement>(null);
  const closeCopilot = useCallback(() => {
    setAsking(false);
    askButton.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearching((open) => !open);
      }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => menu.current?.removeAttribute("open"), [path]);

  const isHere = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  const control = `grid h-10 place-items-center rounded-full text-[14.5px] font-[600] transition-colors ${
    overHero ? "bg-white/14 text-white hover:bg-white/24" : "bg-white text-ink hover:bg-[#ebe5da]"
  }`;

  if (path === "/sign-in") return null; // The session has ended, and this is what is left of it.
  return (
    <>
      <header
        className={
          overHero ? "absolute inset-x-0 top-0 z-20 text-white" : "sticky top-0 z-20 bg-paper/80 backdrop-blur-xl backdrop-saturate-150"
        }
      >
        <nav className="wrap flex h-17 items-center gap-6" aria-label="Main">
          <Link href="/" className="flex items-center" aria-label="Agentic Cloud Cost Anomaly Investigator, overview">
            <svg viewBox="0 0 36 28" className="h-7 w-9" fill="none" aria-hidden>
              <path
                d="M10.5 22h15.2a6.3 6.3 0 0 0 .9-12.5A8.5 8.5 0 0 0 10.3 8.2 5.9 5.9 0 0 0 4.6 14c0 3.3 2.6 8 5.9 8Z"
                fill={overHero ? "#38bdf8" : "#2563eb"}
              />
              <path
                d="M9 15.5h4.2l2.1-4 3 7.2 2.2-3.2H26"
                stroke={overHero ? "#0b1220" : "#ffffff"}
                strokeWidth="2.3"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </Link>
          <div className="hidden items-center gap-6 lg:flex">
            {pages.filter((page) => page.main).map(({ href, label }) => (
              <Link
                key={href}
                href={href}
                aria-current={isHere(href) ? "page" : undefined}
                className={`py-3 text-[15px] leading-none transition-colors ${
                  isHere(href) ? "font-[640]" : overHero ? "font-medium text-white/75 hover:text-white" : "font-medium text-mut hover:text-ink"
                }`}
              >
                {label}
              </Link>
            ))}
          </div>
          <div className="ml-auto flex items-center gap-2">
            <span title={reasoning.detail} className={`label mr-2 hidden 2xl:block ${overHero ? "text-white/75" : "text-mut"}`}>
              {!reasoning.ok ? "Gemini failing, using rules" : reasoning.detail === "rules" ? "Rule-based reasoning" : reasoning.detail}
            </span>
            <button type="button" onClick={() => setSearching(true)} className={`${control} grid-flow-col gap-2 px-3.5`} aria-label="Search" aria-keyshortcuts="Control+K Meta+K">
              <svg viewBox="0 0 16 16" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
                <circle cx="7" cy="7" r="4.5" />
                <path d="M10.5 10.5L14 14" />
              </svg>
              <span className="label hidden sm:block">Ctrl K</span>
            </button>
            {canView && (
              <button ref={askButton} type="button" onClick={() => setAsking((open) => !open)} aria-expanded={asking} className={`${control} px-4.5`}>
                Copilot
              </button>
            )}
            <UserMenu user={user} control={control} />
            <details ref={menu} className="relative lg:hidden">
              <summary className={`${control} w-10 list-none [&::-webkit-details-marker]:hidden`} aria-label="Menu">
                <svg viewBox="0 0 16 16" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
                  <path d="M2.5 5h11M2.5 11h11" />
                </svg>
              </summary>
              <ul className="absolute top-12 right-0 w-60 rounded-[22px] bg-white p-2 text-ink shadow-[0_26px_54px_-18px_rgb(20_10_30/0.45)]">
                {pages.map(({ href, label }) => (
                  <li key={href}>
                    <Link
                      href={href}
                      aria-current={isHere(href) ? "page" : undefined}
                      className={`block rounded-[14px] px-4 py-2.5 text-[16px] ${isHere(href) ? "bg-soft font-[640]" : "font-medium hover:bg-soft"}`}
                    >
                      {label}
                    </Link>
                  </li>
                ))}
              </ul>
            </details>
          </div>
        </nav>
      </header>
      <CommandPalette
        open={searching}
        onClose={() => setSearching(false)}
        onAsk={(text) => {
          setQuestion(text);
          setAsking(true);
        }}
      />
      {canView && <Copilot open={asking} question={question} onAsked={() => setQuestion(null)} onClose={closeCopilot} />}
    </>
  );
}
