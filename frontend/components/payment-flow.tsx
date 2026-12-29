"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import {
  POOLS, brokenNode, buildAxis, buildLayout, positionOf, startedBy, timeAt, weigh, type Axis, type Layout, type Measure, type Node,
} from "@/lib/flow";
import { amounts, clock, count, dayAndTime, merchant, money, zoneLabel } from "@/lib/format";
import type { Amounts, Flow, FlowPayment, Incident } from "@/lib/types";

import { FlowCanvas, type FlowCanvasHandle, type Hovered } from "./flow-canvas";
import { useLive } from "./live";

/** How long the whole replay takes at normal speed. */
const REPLAY_SECONDS = 90;
const SPEEDS = [1, 2, 4];
/** Payments sent each second when nothing is being replayed. */
const DRIFT = 12;
/** More changes than this at once is a new dataset, not payments arriving. */
const MOST_ARRIVALS = 40;
const BARS = 96;

const POOL_LABELS = new Map<string, string>(POOLS.map(({ stage, label }) => [stage, label]));

function whereabouts(payment: FlowPayment): string {
  if (payment.stage === "settled") return "Settled";
  if (payment.stage === "awaiting_settlement") return "Waiting to settle";
  return POOL_LABELS.get(payment.stage) ?? "In progress";
}

function totalOf(payments: FlowPayment[]): Amounts {
  const totals: Amounts = {};
  for (const { currency, amount_minor } of payments) {
    if (currency && amount_minor !== null) totals[currency] = (totals[currency] ?? 0) + amount_minor;
  }
  return totals;
}

/** Payments as light running from merchant to settlement. The failures pour into the pool that names their problem. */
export function PaymentFlow({ flow, incidents, compact = false }: { flow: Flow; incidents: Incident[]; compact?: boolean }) {
  const { payments } = flow;
  const router = useRouter();
  const { run } = useLive();
  const isLive = run?.state === "running";
  const stage = useRef<HTMLDivElement>(null);
  const canvas = useRef<FlowCanvasHandle>(null);
  const [width, setWidth] = useState<number | null>(null);
  const [moving, setMoving] = useState(true);
  const [measure, setMeasure] = useState<Measure>("payments");
  const [selected, setSelected] = useState<string | null>(null);
  const [hovered, setHovered] = useState<Hovered | null>(null);
  const [speed, setSpeed] = useState(1);
  /** Where the replay is, or null to show everything up to now. */
  const [position, setPosition] = useState<number | null>(null);
  const exact = useRef<number | null>(null);

  const currencies = useMemo(() => [...new Set(payments.flatMap((p) => p.currency ?? []))], [payments]);
  const axis = useMemo(() => buildAxis(payments), [payments]);
  const layout = useMemo(() => (width ? buildLayout(payments, width, measure) : null), [payments, width, measure]);
  const visible = useMemo(
    () => (position === null ? payments : payments.slice(0, startedBy(axis, position))),
    [payments, axis, position],
  );

  const goTo = useCallback((next: number | null) => {
    exact.current = next;
    setPosition(next);
    setHovered(null);
    canvas.current?.clear();
  }, []);

  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) setMoving(false);
    const box = stage.current;
    if (!box) return;
    const measuring = new ResizeObserver(() => setWidth(Math.round(box.clientWidth)));
    measuring.observe(box);
    return () => measuring.disconnect();
  }, []);

  useEffect(() => {
    if (isLive) goTo(null);
  }, [isLive, goTo]);

  // Send payments down the route: the replayed ones at their own time, or a steady sample of all of them.
  useEffect(() => {
    if (!moving || !payments.length) return;
    let frame = 0;
    let before = 0;
    let painted = 0;
    let owed = 0;
    const tick = (now: number) => {
      const seconds = before ? Math.min((now - before) / 1000, 0.1) : 0;
      before = now;
      if (exact.current === null) {
        // Fewer while an incident plays, so the payments that are arriving stand out.
        owed += seconds * (isLive ? DRIFT / 4 : DRIFT);
        for (; owed >= 1; owed--) canvas.current?.emit(payments[Math.floor(Math.random() * payments.length)]!);
      } else {
        const from = exact.current;
        const to = from + (seconds * speed * axis.length) / REPLAY_SECONDS;
        for (let index = startedBy(axis, from); index < startedBy(axis, to); index++) canvas.current?.emit(payments[index]!);
        exact.current = to >= axis.length ? null : to;
        if (now - painted > 90 || exact.current === null) {
          painted = now;
          setPosition(exact.current);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [moving, payments, axis, speed, isLive]);

  // Payments that have just arrived, or have just moved on, run the route at once.
  const known = useRef<Map<string, string> | null>(null);
  useEffect(() => {
    const before = known.current;
    const now = new Map(payments.map((p) => [p.case_id, `${p.stage} ${p.needs_attention}`]));
    known.current = now;
    if (!before || exact.current !== null) return;
    const changed = payments.filter((p) => p.stage !== "in_progress" && before.get(p.case_id) !== now.get(p.case_id));
    if (changed.length > MOST_ARRIVALS) return;
    changed.forEach((payment, index) => setTimeout(() => canvas.current?.emit(payment, true), index * 260));
  }, [payments]);

  const totals = useMemo(() => {
    const found = new Map<string, number>();
    if (layout) {
      for (const payment of visible) {
        for (const id of layout.route(payment)) found.set(id, (found.get(id) ?? 0) + weigh(payment, measure));
      }
    }
    return found;
  }, [layout, visible, measure]);

  const levels = useMemo(() => {
    const full = new Map<string, number>();
    for (const payment of payments) full.set(payment.stage, (full.get(payment.stage) ?? 0) + weigh(payment, measure));
    const most = Math.max(1, ...POOLS.map(({ stage }) => full.get(stage) ?? 0));
    // The square root keeps a small pool visible beside a large one. The number carries the exact value.
    return Object.fromEntries(POOLS.map(({ stage }) => [stage, Math.sqrt((totals.get(stage) ?? 0) / most)]));
  }, [payments, totals, measure]);

  const picked = layout?.nodes.some((node) => node.id === selected) ? selected : null;
  const highlighted = useMemo(() => {
    if (!layout || !picked) return null;
    const all = new Map<string, number>();
    const mine = new Map<string, number>();
    for (const payment of payments) {
      const route = layout.route(payment);
      const weight = weigh(payment, measure);
      const matches = route.includes(picked);
      route.slice(1).forEach((to, index) => {
        const key = `${route[index]}>${to}`;
        all.set(key, (all.get(key) ?? 0) + weight);
        if (matches) mine.set(key, (mine.get(key) ?? 0) + weight);
      });
    }
    return new Map([...mine].map(([key, weight]) => [key, weight / (all.get(key) || 1)]));
  }, [layout, picked, payments, measure]);

  const time = position === null ? null : timeAt(axis, position);
  const broken = new Map<string, string>();
  for (const incident of incidents) {
    const at = brokenNode(incident);
    const active =
      time === null
        ? incident.ended_at === null
        : Date.parse(incident.started_at) <= time && (incident.ended_at === null || time <= Date.parse(incident.ended_at));
    if (at && active) broken.set(at.id, at.label);
  }

  const show = (value: number) => {
    if (measure === "payments") return value.toLocaleString("en-IN");
    return new Intl.NumberFormat("en-IN", {
      style: "currency", currency: currencies[0] ?? "INR", notation: "compact", maximumFractionDigits: 1,
    }).format(value / 100);
  };

  if (!payments.length) return <p className="card p-7 text-mut">There are no payments yet. Import logs or load a dataset.</p>;

  return (
    <>
      <section id="flow-map" aria-label="Payment flow" className="scroll-mt-20 overflow-hidden rounded-card bg-char text-white">
        <header className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 pt-5 sm:px-7">
          <p className="flex items-baseline gap-3">
            <span className="title text-[34px] tabular-nums">
              {time === null ? (isLive ? "Live" : "Now") : clock(new Date(time).toISOString())}
            </span>
            <span className="text-[15px] text-white/70">
              {isLive && run
                ? `${run.sent} of ${run.total} log events have arrived`
                : time === null
                  ? `${count(payments.length, "payment")}, in a repeating sample`
                  : `${zoneLabel}, ${count(visible.length, "payment")} so far`}
            </span>
          </p>
          <div className="flex flex-wrap gap-2">
            {!compact && currencies.length === 1 && (
              <Choice label="Measure" value={measure} onChange={setMeasure} options={[["payments", "Payments"], ["amount", "Amount"]]} />
            )}
            {position !== null && (
              <>
                <Choice label="Speed" value={speed} onChange={setSpeed} options={SPEEDS.map((each) => [each, `${each}×`])} />
                <Button onClick={() => goTo(null)}>Back to now</Button>
              </>
            )}
            {!compact && position === null && (
              <Button
                disabled={isLive}
                onClick={() => {
                  goTo(0);
                  setMoving(true);
                }}
              >
                Replay from the start
              </Button>
            )}
            <Button onClick={() => setMoving((on) => !on)}>{moving ? "Pause" : "Play"}</Button>
          </div>
        </header>

        <div className="p-3 sm:p-5">
          <div ref={stage} className="relative" style={{ height: layout?.height ?? 630 }}>
            {layout && (
              <>
                <FlowCanvas
                  ref={canvas}
                  layout={layout}
                  levels={levels}
                  moving={moving}
                  selected={picked}
                  highlighted={highlighted}
                  onHover={setHovered}
                  onPick={(payment) => router.push(`/transactions/${payment.case_id}`)}
                />
                {layout.nodes.map((node) => (
                  <Box
                    key={node.id}
                    node={node}
                    value={show(totals.get(node.id) ?? 0)}
                    broken={broken.get(node.id)}
                    pressed={picked === node.id}
                    faded={highlighted !== null && picked !== node.id && ![...highlighted.keys()].some((key) => key.split(">").includes(node.id))}
                    onClick={() => setSelected((old) => (old === node.id ? null : node.id))}
                  />
                ))}
                {hovered && <Tip hovered={hovered} width={layout.width} />}
                {!layout.vertical && <Legend className="absolute bottom-3 left-1 w-[17%]" />}
              </>
            )}
          </div>
          {layout?.vertical && <Legend className="mt-4 px-2 pb-1" />}
        </div>

        {!compact && (
          <Timeline
            axis={axis}
            payments={payments}
            incidents={incidents}
            position={position}
            disabled={isLive}
            onMove={goTo}
            onJump={(next) => {
              goTo(next);
              setMoving(true);
            }}
          />
        )}
      </section>

      {!compact && layout && <Findings layout={layout} visible={visible} selected={picked} />}
    </>
  );
}

const BOX: Record<Node["kind"], string> = {
  source: "flex-row justify-between gap-1 rounded-[13px] bg-[#34211a] px-2.5",
  service: "flex-col justify-center rounded-[22px] bg-[#34211a]",
  gateway: "flex-col justify-center rounded-[20px] bg-[#34211a]",
  ledger: "flex-col justify-center rounded-[22px] bg-[#34211a]",
  end: "flex-col justify-center rounded-[22px] bg-[#ffe9d9] text-ink",
  pool: "flex-col justify-end rounded-[20px]",
};

function Box({ node, value, broken, pressed, faded, onClick }: {
  node: Node; value: string; broken?: string; pressed: boolean; faded: boolean; onClick: () => void;
}) {
  const big = node.kind !== "source" && node.kind !== "gateway";
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={pressed}
      aria-label={`${node.label}: ${value}${broken ? `. ${broken}` : ""}`}
      title={node.detail}
      className={`absolute flex items-center text-center leading-tight transition-[opacity,box-shadow] duration-200 ${BOX[node.kind]} ${
        pressed ? "ring-[3px] ring-white" : broken ? "ring-2 ring-hot" : "hover:ring-2 hover:ring-white/60"
      } ${faded ? "opacity-45" : ""}`}
      style={{ left: node.x, top: node.y, width: node.w, height: node.h }}
    >
      <span className={`max-w-full px-1 text-[clamp(11.5px,1.05vw,14px)] font-[560] ${node.kind === "source" ? "truncate px-0! text-[13px]! tracking-[-0.01em]" : ""}`}>{node.label}</span>
      <span className={`font-[660] tracking-[-0.03em] tabular-nums ${big ? "text-[clamp(19px,2vw,27px)]" : "text-[clamp(14px,1.4vw,18px)]"}`}>
        {value}
      </span>
      {broken && (
        <span className="absolute -top-2.5 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full bg-critical-tint px-2 py-1 text-[11.5px] leading-none font-[640] whitespace-nowrap text-critical">
          <i className="pulse size-1.5 rounded-full bg-hot" aria-hidden />
          {broken}
        </span>
      )}
    </button>
  );
}

function Tip({ hovered: { payment, x, y }, width }: { hovered: Hovered; width: number }) {
  const below = y < 120;
  return (
    <Link
      href={`/transactions/${payment.case_id}`}
      tabIndex={-1}
      className={`absolute z-10 w-52 -translate-x-1/2 rounded-2xl bg-white p-3.5 text-[13.5px] leading-snug text-ink ${below ? "" : "-translate-y-full"}`}
      style={{ left: Math.max(106, Math.min(x, width - 106)), top: below ? y + 18 : y - 18 }}
    >
      <b className="font-[640]">{payment.case_id}</b>
      <span className="block">
        {money(payment.amount_minor, payment.currency)}, {merchant(payment.merchant_id)}
      </span>
      <span className="block text-mut">
        {whereabouts(payment)}
        {payment.attempts > 1 && `, ${payment.attempts} attempts`}
      </span>
    </Link>
  );
}

function Legend({ className }: { className: string }) {
  return (
    <ul className={`flex flex-wrap gap-x-5 gap-y-2 text-[13.5px] leading-snug text-white/75 ${className}`}>
      <li className="flex items-center gap-2.5">
        <i className="h-1 w-5 shrink-0 rounded-full bg-hot" /> Needs a decision
      </li>
      <li className="flex items-center gap-2.5">
        <i className="h-1 w-5 shrink-0 rounded-full bg-[#ffdec4]" /> No action needed
      </li>
      <li className="flex items-center gap-2.5">
        <i className="w-5 shrink-0 border-t-2 border-dashed border-[#ffdec4]/70" /> Retry
      </li>
    </ul>
  );
}

function Button({ children, ...props }: React.ComponentProps<"button">) {
  return (
    <button
      type="button"
      className="min-h-10 rounded-[20px] bg-white/14 px-4 py-2 text-[14.5px] leading-tight font-[600] transition-colors enabled:hover:bg-white/24 disabled:opacity-50"
      {...props}
    >
      {children}
    </button>
  );
}

function Choice<T extends string | number>({ label, value, options, onChange }: {
  label: string; value: T; options: (readonly [T, string])[]; onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex h-10 rounded-full bg-white/14 p-1">
      {options.map(([each, text]) => (
        <button
          key={each}
          type="button"
          aria-pressed={each === value}
          onClick={() => onChange(each)}
          className={`rounded-full px-3 text-[14px] font-[600] transition-colors ${each === value ? "bg-white text-ink" : "hover:bg-white/14"}`}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** The whole period as bars. Drag through it, or jump to the moment an incident began. */
function Timeline({ axis, payments, incidents, position, disabled, onMove, onJump }: {
  axis: Axis; payments: FlowPayment[]; incidents: Incident[]; position: number | null; disabled: boolean;
  onMove: (position: number) => void; onJump: (position: number) => void;
}) {
  const bars = useMemo(() => {
    const found = Array.from({ length: BARS }, () => ({ healthy: 0, attention: 0 }));
    payments.forEach((payment, index) => {
      const bar = found[Math.min(BARS - 1, Math.floor((axis.starts[index]! / axis.length) * BARS))]!;
      bar[payment.needs_attention ? "attention" : "healthy"]++;
    });
    return found;
  }, [axis, payments]);
  const most = Math.max(1, ...bars.map((bar) => bar.healthy + bar.attention));
  const at = position ?? axis.length;
  const label = (each: number) => dayAndTime(new Date(timeAt(axis, each)).toISOString());

  return (
    <div className="border-t border-white/12 px-5 pt-5 pb-6 sm:px-7">
      <div className="relative h-16 rounded-lg has-[:focus-visible]:outline-3 has-[:focus-visible]:outline-offset-4 has-[:focus-visible]:outline-[#8fb0ff]">
        <div className="absolute inset-0 flex items-end gap-px sm:gap-0.5" aria-hidden>
          {bars.map((bar, index) => (
            <span key={index} className={`flex h-full flex-1 flex-col justify-end gap-px ${(index / BARS) * axis.length > at ? "opacity-35" : ""}`}>
              {bar.attention > 0 && <i className="block rounded-t-[2px] bg-hot" style={{ height: `${(bar.attention / most) * 100}%` }} />}
              {bar.healthy > 0 && <i className="block bg-[#c9ad99]" style={{ height: `${(bar.healthy / most) * 100}%` }} />}
            </span>
          ))}
        </div>
        <span className="pointer-events-none absolute -inset-y-1.5 w-0.5 rounded-full bg-white" style={{ left: `${(at / axis.length) * 100}%` }} aria-hidden />
        <input
          type="range"
          aria-label="Time"
          aria-valuetext={position === null ? "Now" : label(at)}
          min={0}
          max={Math.floor(axis.length)}
          step={1000}
          value={at}
          disabled={disabled}
          onChange={(event) => onMove(Number(event.target.value))}
          className="absolute inset-0 size-full cursor-ew-resize opacity-0 disabled:cursor-default"
        />
      </div>
      <p className="mt-2.5 flex justify-between text-[13px] text-white/70 tabular-nums">
        <span>{label(0)}</span>
        <span className="hidden sm:block">Drag to move through time. Bursts are stretched and quiet stretches shortened.</span>
        <span>{dayAndTime(payments.at(-1)!.started_at)}</span>
      </p>
      {incidents.length > 0 && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <span className="mr-1 text-[14.5px] text-white/70">Jump to</span>
          {incidents.toSorted((a, b) => a.started_at.localeCompare(b.started_at)).map((incident) => (
            <Button key={incident.incident_id} disabled={disabled} onClick={() => onJump(positionOf(axis, Date.parse(incident.started_at)))}>
              {incident.title}, {clock(incident.started_at)}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}

const ROWS = 6;

/** What is in the selected box, or in the fullest pool, beside the payments that left the route last. */
function Findings({ layout, visible, selected }: { layout: Layout; visible: FlowPayment[]; selected: string | null }) {
  const troubled = visible.filter((payment) => payment.needs_attention);
  const biggest = POOLS.map(({ stage }) => ({ stage, size: troubled.filter((p) => p.stage === stage).length })).sort((a, b) => b.size - a.size)[0]!;
  const id = selected ?? biggest.stage;
  const node = layout.nodes.find((each) => each.id === id)!;
  const inside = visible.filter((payment) => layout.route(payment).includes(id));
  const largest = inside.toSorted((a, b) => (b.amount_minor ?? 0) - (a.amount_minor ?? 0)).slice(0, ROWS);
  const latest = troubled.slice(-ROWS).reverse();

  return (
    <div className="mt-5 grid gap-5 lg:grid-cols-2">
      <section aria-label={node.label} className="card p-6 sm:p-7">
        <h2 className="title text-[27px]">{selected ? node.label : `Biggest leak: ${node.label.toLowerCase()}`}</h2>
        <p className="mt-2 text-[15.5px] text-mut">
          {node.detail}. {count(inside.length, "payment")}, {amounts(totalOf(inside))}
          {inside.length > ROWS && `. The ${ROWS} largest:`}
        </p>
        <ul className="mt-4">
          {largest.map((payment) => (
            <li key={payment.case_id}>
              <Row payment={payment} note={merchant(payment.merchant_id)} />
            </li>
          ))}
        </ul>
        {!selected && <p className="mt-4 text-[14.5px] text-mut">Select any box on the map to follow only its payments.</p>}
      </section>
      <section aria-label="Latest to need a decision" className="card p-6 sm:p-7">
        <h2 className="title text-[27px]">Latest to need a decision</h2>
        <p className="mt-2 text-[15.5px] text-mut">{count(troubled.length, "payment")} so far, newest first</p>
        <ul className="relative mt-4">
          <AnimatePresence initial={false} mode="popLayout">
            {latest.map((payment) => (
              <motion.li key={payment.case_id} layout initial={{ opacity: 0, y: -14 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }}>
                <Row payment={payment} note={`${whereabouts(payment)}, ${clock(payment.started_at)}`} />
              </motion.li>
            ))}
          </AnimatePresence>
        </ul>
      </section>
    </div>
  );
}

function Row({ payment, note }: { payment: FlowPayment; note: string }) {
  return (
    <Link href={`/transactions/${payment.case_id}`} className="-mx-3 flex items-center justify-between gap-4 rounded-xl px-3 py-2.5 transition-colors hover:bg-soft">
      <span className="min-w-0">
        <b className="block truncate text-[15.5px] font-[620]">{payment.case_id}</b>
        <span className="block truncate text-[14.5px] text-mut">{note}</span>
      </span>
      <span className="text-[15.5px] font-[600] whitespace-nowrap tabular-nums">{money(payment.amount_minor, payment.currency)}</span>
    </Link>
  );
}
