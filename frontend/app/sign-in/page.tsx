import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { DemoAccounts } from "@/components/demo-accounts";
import { Ember } from "@/components/ember";
import { currentUser, get } from "@/lib/api";
import type { SignInOptions } from "@/lib/types";

export const metadata: Metadata = { title: "Sign in" };

const PROBLEMS: Record<string, string> = {
  "no-role": "You are signed in with your company, but nobody has given you access here yet. Ask your administrator for a role.",
  expired: "That sign-in took too long, or was started in another window. Try again.",
  refused: "Your company's sign-in was not accepted. Try again, and tell your administrator if it keeps happening.",
  unavailable: "Your company's sign-in page cannot be reached right now. Try again in a minute.",
};

const HIGHLIGHTS = [
  {
    title: "Multi-cloud billing",
    detail: "Track AWS, Azure & GCP spend vs budget, spot idle nodes and catch bill mismatches.",
  },
  {
    title: "Server CPU monitoring",
    detail: "Inspect vCPU, RAM, disk specs, load average and live utilization on every node.",
  },
  {
    title: "Prometheus & guardrails",
    detail: "Filter structured exporter logs, copy PromQL queries and block unsafe actions.",
  },
];

export default async function SignInPage({ searchParams }: PageProps<"/sign-in">) {
  const { next, problem } = await searchParams;
  const path = typeof next === "string" && /^\/(?![/\\])/.test(next) ? next : "/";
  if (await currentUser()) redirect(path);
  const { sso, demo } = await get<SignInOptions>("/api/auth/options");
  const message = typeof problem === "string" && Object.hasOwn(PROBLEMS, problem) ? PROBLEMS[problem] : null;

  return (
    <section className="ember relative isolate flex min-h-svh flex-col overflow-hidden">
      <Ember className="absolute inset-0 -z-10 size-full" />

      {/* Clean website top bar */}
      <header className="wrap flex h-20 w-full items-center justify-between gap-4 border-b border-white/10">
        <div className="flex items-center gap-3">
          <svg viewBox="0 0 36 28" className="h-7 w-9 shrink-0" fill="none" aria-hidden>
            <path
              d="M10.5 22h15.2a6.3 6.3 0 0 0 .9-12.5A8.5 8.5 0 0 0 10.3 8.2 5.9 5.9 0 0 0 4.6 14c0 3.3 2.6 8 5.9 8Z"
              fill="#38bdf8"
            />
            <path
              d="M9 15.5h4.2l2.1-4 3 7.2 2.2-3.2H26"
              stroke="#0b1220"
              strokeWidth="2.3"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <div>
            <p className="text-[16px] leading-none font-[660] tracking-[-0.02em] text-white">Cloud Cost Investigator</p>
            <p className="mt-1 font-mono text-[11px] leading-none text-white/60">Agentic FinOps &amp; Observability</p>
          </div>
        </div>

        <span className="hidden items-center gap-2 rounded-full bg-white/10 px-3.5 py-1.5 font-mono text-[11.5px] text-white/85 inset-ring inset-ring-white/15 sm:inline-flex">
          <span className="pulse size-2 rounded-full bg-[#38bdf8]" aria-hidden />
          AWS · Azure · GCP · Prometheus
        </span>
      </header>

      {/* Main structured two-column landing + sign-in */}
      <main className="wrap grid flex-1 items-center gap-12 py-12 lg:grid-cols-[minmax(0,1.1fr)_450px] lg:gap-16">
        <div>
          <p className="label mb-5 inline-flex items-center gap-2 rounded-full bg-white/10 px-3.5 py-1.5 text-white/90 uppercase inset-ring inset-ring-white/15">
            DevOps &amp; FinOps Control Plane
          </p>
          <h1 className="display text-[clamp(44px,6vw,78px)] text-white">
            Find cloud spend spikes before the bill hits.
          </h1>
          <p className="mt-6 max-w-[50ch] text-[18px] leading-[1.5] text-white/78">
            Investigate AWS, Azure and GCP cost anomalies with multi-agent root-cause analysis, live server CPU/RAM monitoring,
            Prometheus-style logs and deterministic safety guardrails.
          </p>

          <ul className="mt-9 grid gap-3.5 sm:grid-cols-3">
            {HIGHLIGHTS.map((item) => (
              <li
                key={item.title}
                className="rounded-[20px] bg-white/8 p-4 inset-ring inset-ring-white/12 backdrop-blur-md"
              >
                <p className="text-[15px] font-[640] text-white">{item.title}</p>
                <p className="mt-1.5 text-[13.5px] leading-snug text-white/70">{item.detail}</p>
              </li>
            ))}
          </ul>

          <div className="mt-8 flex flex-wrap gap-x-8 gap-y-3 text-[13.5px] font-mono text-white/65">
            <span>3 cloud providers</span>
            <span>8 monitored nodes</span>
            <span>7 deterministic safety checks</span>
          </div>
        </div>

        {/* Right sign-in card */}
        <div className="min-w-0 overflow-hidden rounded-[30px] bg-white p-6 text-ink shadow-2xl shadow-black/35 sm:p-7">
          {message && (
            <p role="alert" className="mb-5 rounded-[16px] bg-warning-tint px-4 py-3 text-[14.5px] leading-snug text-warning">
              {message}
            </p>
          )}
          {sso && (
            <div className={demo.length > 0 ? "mb-6 border-b border-line pb-6" : ""}>
              <h2 className="title text-[28px]">Work account sign-in</h2>
              <p className="mt-2 text-[15px] leading-snug text-mut">Continue with your company&apos;s OpenID Connect provider.</p>
              <a
                href={`/api/auth/sign-in?next=${encodeURIComponent(path)}`}
                className="mt-4 grid h-13 place-items-center rounded-field bg-ink text-[16px] font-[640] tracking-[-0.015em] text-white transition-colors hover:bg-black"
              >
                Continue with SSO
              </a>
            </div>
          )}
          {demo.length > 0 && <DemoAccounts accounts={demo} next={path} />}
          {!sso && !demo.length && (
            <>
              <h2 className="title text-[28px]">Sign-in is not set up</h2>
              <p className="mt-3 text-[15.5px] leading-relaxed text-mut">
                Nobody can get in until it is. Set <code className="label">OIDC_ISSUER</code> for SSO, or{" "}
                <code className="label">DEMO_ACCOUNTS=true</code> for a local demo, then restart the API.
              </p>
            </>
          )}
        </div>
      </main>

      {/* Clean footer */}
      <footer className="wrap flex w-full flex-wrap items-center justify-between gap-3 border-t border-white/10 py-5 font-mono text-[12px] text-white/55">
        <span>Agentic Cloud Cost Anomaly Investigator</span>
        <span>Synthetic observability data · Zero production changes</span>
      </footer>
    </section>
  );
}
