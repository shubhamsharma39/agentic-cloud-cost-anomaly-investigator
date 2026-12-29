"use client";

import { useState } from "react";

import { message, send } from "@/lib/client";
import type { Role, User } from "@/lib/types";

import { ROLES } from "./roles";

const ROLE_META: Record<Role, { badge: string; access: string; iconBg: string }> = {
  viewer: { badge: "Read", access: "Dashboards", iconBg: "bg-[#e0f2fe] text-[#0369a1]" },
  operator: { badge: "Investigate", access: "Ops & FinOps", iconBg: "bg-[#dbeafe] text-[#1d4ed8]" },
  admin: { badge: "Full", access: "All tools", iconBg: "bg-[#dcfce7] text-[#15803d]" },
  auditor: { badge: "Audit", access: "Logs only", iconBg: "bg-[#fef3c7] text-[#92400e]" },
};

function RoleIcon({ role }: { role: Role }) {
  const paths: Record<Role, string> = {
    viewer: "M1.5 8s2.5-4.2 6.5-4.2S14.5 8 14.5 8 12 12.2 8 12.2 1.5 8 1.5 8ZM8 9.9a1.9 1.9 0 1 0 0-3.8 1.9 1.9 0 0 0 0 3.8Z",
    operator: "M8.8 1.8 3.2 9h4l-.8 5.2L12.8 7h-4l.8-5.2Z",
    admin: "M8 1.7 13 3.8v4.1c0 3.1-2.1 5.4-5 6.4-2.9-1-5-3.3-5-6.4V3.8L8 1.7Z",
    auditor: "M4 2.5h6l2.5 2.5v8.5H4V2.5Zm6 0V5h2.5M6.2 8.2h3.6M6.2 10.8h2.6",
  };
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="size-4" aria-hidden>
      <path d={paths[role]} />
    </svg>
  );
}

/** Individual role cards for local demo sign-in. Offered only on the local machine. */
export function DemoAccounts({ accounts, next }: { accounts: User[]; next: string }) {
  const [busy, setBusy] = useState<Role | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function choose(role: Role) {
    setBusy(role);
    setError(null);
    try {
      await send("/auth/demo", { role });
      location.assign(next);
    } catch (problem) {
      setError(message(problem));
      setBusy(null);
    }
  }

  return (
    <div>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="label text-hot uppercase">Workspace access</p>
          <h2 className="title mt-1.5 text-[28px] sm:text-[30px]">Sign in by role</h2>
        </div>
        <span className="rounded-full bg-soft px-3 py-1 font-mono text-[11.5px] font-[600] text-mut">Local demo</span>
      </div>
      <p className="mt-2.5 text-[15px] leading-snug text-mut">
        Select an individual role account below to enter the dashboard. No password required locally.
      </p>

      <ul className="mt-5 grid min-w-0 gap-2.5">
        {accounts.flatMap(({ roles }) => roles).map((role) => {
          const meta = ROLE_META[role];
          const isBusy = busy === role;
          return (
            <li key={role} className="min-w-0">
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void choose(role)}
                className="group flex w-full min-w-0 items-center gap-3.5 rounded-[18px] bg-soft px-4 py-3.5 text-left inset-ring inset-ring-line/80 transition-all duration-150 enabled:hover:-translate-y-0.5 enabled:hover:bg-[#eaf2fe] enabled:hover:inset-ring-hot/35 disabled:opacity-60"
              >
                <span className={`grid size-10 shrink-0 place-items-center rounded-[12px] ${meta.iconBg}`}>
                  <RoleIcon role={role} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <b className="text-[16px] font-[640] tracking-[-0.02em] text-ink">
                      {isBusy ? "Signing in…" : ROLES[role].label}
                    </b>
                    <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[10.5px] font-[600] text-mut">
                      {meta.badge}
                    </span>
                  </span>
                  <span className="mt-0.5 block text-[13px] leading-snug text-mut">{ROLES[role].detail}</span>
                </span>
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className="size-4 shrink-0 text-mut transition-transform group-hover:translate-x-0.5 group-hover:text-hot"
                  aria-hidden
                >
                  <path d="M6 3.5 10.5 8 6 12.5" />
                </svg>
              </button>
            </li>
          );
        })}
      </ul>

      {error && (
        <p role="alert" className="mt-4 rounded-[14px] bg-critical-tint px-3.5 py-2.5 text-[14px] text-critical">
          {error}
        </p>
      )}

      <p className="mt-5 border-t border-line pt-4 text-center font-mono text-[11.5px] text-mut">
        Read-only FinOps mode · Actions audited per role
      </p>
    </div>
  );
}
