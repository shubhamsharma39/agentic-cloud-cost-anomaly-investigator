import { merchant, words } from "./format";
import type { FlowPayment, FlowStage, Incident } from "./types";

/** The route a payment takes, drawn as boxes joined by streams. Pools catch the payments that leave it. */

export type PoolStage = Exclude<FlowStage, "in_progress" | "settled" | "awaiting_settlement">;

/** In the order a payment would meet them. */
export const POOLS: { stage: PoolStage; label: string; detail: string }[] = [
  { stage: "never_sent", label: "Never sent", detail: "Abandoned before any gateway was asked" },
  { stage: "unreachable", label: "Unreachable", detail: "The gateway refused the connection, so nobody was charged" },
  { stage: "declined", label: "Declined", detail: "The issuer said no" },
  { stage: "no_clear_answer", label: "No clear answer", detail: "Sent, but the answer is missing or contradicts itself" },
  { stage: "not_in_ledger", label: "Not in ledger", detail: "Charged, but the ledger has no entry" },
  { stage: "double_charge", label: "Double charge", detail: "Charged twice, or possibly charged twice" },
  { stage: "records_disagree", label: "Records disagree", detail: "Posted, but settlement is late or for another amount" },
];

const ENDS = [
  { stage: "settled", label: "Settled", detail: "The money arrived" },
  { stage: "awaiting_settlement", label: "Waiting to settle", detail: "Posted to the ledger, settlement still to come" },
] as const;

export type Kind = "source" | "service" | "gateway" | "ledger" | "end" | "pool";

export interface Node {
  id: string;
  kind: Kind;
  label: string;
  detail: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface Point {
  x: number;
  y: number;
  /** Width of the stream here, so particles can spread across it. */
  width: number;
}

export interface Edge {
  key: string;
  points: Point[];
  width: number;
  /** Ends in a pool. */
  spill: boolean;
}

export interface Layout {
  width: number;
  height: number;
  vertical: boolean;
  nodes: Node[];
  edges: Map<string, Edge>;
  /** The boxes a payment passes, first to last. */
  route: (payment: FlowPayment) => string[];
}

export type Measure = "payments" | "amount";

export const weigh = (payment: FlowPayment, measure: Measure) => (measure === "payments" ? 1 : (payment.amount_minor ?? 0));

/** The label and number under a pool. The rest of the box holds the liquid. */
export const POOL_TEXT = 56;

/** Beyond this many, the smallest share one box. */
const MOST = { source: 7, gateway: 4 };
const OTHER = "other";

/** The most common values, in a fixed order so that a box never changes place as counts change. */
function common(values: (string | null)[], most: number): string[] {
  const counts = new Map<string, number>();
  for (const value of values) if (value) counts.set(value, (counts.get(value) ?? 0) + 1);
  return [...counts]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, most)
    .map(([value]) => value)
    .sort();
}

const gatewayName = (id: string) => words(id.replace(/^gw-/, ""));

export function buildLayout(payments: FlowPayment[], width: number, measure: Measure): Layout {
  const vertical = width < 900;
  const merchants = common(payments.map((p) => p.merchant_id), MOST.source);
  const gateways = common(payments.map((p) => p.gateway), MOST.gateway);

  const sourceOf = (p: FlowPayment) =>
    vertical ? "source:all" : `source:${p.merchant_id && merchants.includes(p.merchant_id) ? p.merchant_id : OTHER}`;
  const gatewayOf = (p: FlowPayment) => `gateway:${p.gateway && gateways.includes(p.gateway) ? p.gateway : OTHER}`;
  const route = (p: FlowPayment): string[] => {
    const start = [sourceOf(p), "service"];
    if (p.stage === "never_sent") return [...start, "never_sent"];
    const asked = [...start, gatewayOf(p)];
    if (p.stage === "in_progress") return asked;
    return p.posted ? [...asked, "ledger", p.stage] : [...asked, p.stage];
  };

  const routes = payments.map((payment) => ({ path: route(payment), weight: weigh(payment, measure) }));
  const used = new Set(routes.flatMap(({ path }) => path));
  const sources = vertical
    ? [{ id: "source:all", label: "Merchants", detail: `${merchants.length} merchants` }]
    : [...merchants, OTHER].map((id) => ({
        id: `source:${id}`,
        label: id === OTHER ? "Other merchants" : merchant(id),
        detail: "Where the payment began",
      }));
  const doors = [...gateways, OTHER].map((id) => ({
    id: `gateway:${id}`,
    label: id === OTHER ? "Other" : gatewayName(id),
    detail: id === OTHER ? "No gateway named in the logs, or a rare one" : "Payment gateway",
  }));
  const shownSources = sources.filter(({ id }) => used.has(id));
  const shownDoors = doors.filter(({ id }) => used.has(id));

  const nodes = vertical ? placeDown(width, shownSources, shownDoors) : placeAcross(width, shownSources, shownDoors);
  const height = Math.max(...nodes.map((node) => node.y + node.h)) + 12;
  return { width, height, vertical, nodes, edges: joinUp(nodes, routes, vertical), route };
}

type Named = { id: string; label: string; detail: string };
const SERVICE: Named = { id: "service", label: "Payment service", detail: "Every payment starts here" };
const LEDGER: Named = { id: "ledger", label: "Ledger", detail: "Where a charge is written down" };

function placeAcross(width: number, sources: Named[], doors: Named[]): Node[] {
  const top = 14;
  const tall = 384;
  const middle = top + tall / 2;
  const column = (items: Named[], kind: Kind, centre: number, w: number, h: number, pitch: number): Node[] =>
    items.map((item, index) => ({
      ...item, kind, w, h,
      x: centre * width - w / 2,
      y: middle + (index - (items.length - 1) / 2) * pitch - h / 2,
    }));
  const poolLeft = 0.19 * width;
  const pitch = (width - poolLeft) / POOLS.length;
  return [
    ...column(sources, "source", 0.068, 0.136 * width, 40, tall / Math.max(sources.length, 1)),
    ...column([SERVICE], "service", 0.225, 0.1 * width, 136, 0),
    ...column(doors, "gateway", 0.385, 0.105 * width, 74, Math.min(112, tall / Math.max(doors.length, 1))),
    ...column([LEDGER], "ledger", 0.685, 0.1 * width, 118, 0),
    ...column(ENDS.map(({ stage, ...rest }) => ({ id: stage, ...rest })), "end", 0.935, 0.13 * width, 92, 150),
    ...POOLS.map(({ stage, ...rest }, index) => ({
      id: stage, ...rest, kind: "pool" as const,
      x: poolLeft + index * pitch + 5, y: top + tall + 84, w: pitch - 10, h: 92 + POOL_TEXT,
    })),
  ];
}

function placeDown(width: number, sources: Named[], doors: Named[]): Node[] {
  const stream = width * 0.64;
  const wide = (item: Named, kind: Kind, y: number, h: number): Node => ({
    ...item, kind, x: stream * 0.14, y, w: stream * 0.72, h,
  });
  const share = (items: Named[], kind: Kind, y: number, h: number): Node[] =>
    items.map((item, index) => ({
      ...item, kind, y, h, x: (index * stream) / items.length + 2, w: stream / items.length - 4,
    }));
  const pitch = 98;
  return [
    ...sources.map((item) => wide(item, "source", 10, 58)),
    wide(SERVICE, "service", 128, 62),
    ...share(doors, "gateway", 288, 70),
    wide(LEDGER, "ledger", 486, 62),
    ...share(ENDS.map(({ stage, ...rest }) => ({ id: stage, ...rest })), "end", 640, 76),
    ...POOLS.map(({ stage, ...rest }, index) => ({
      id: stage, ...rest, kind: "pool" as const, x: width * 0.7, y: 30 + index * pitch, w: width * 0.3 - 2, h: 38 + POOL_TEXT,
    })),
  ];
}

const SAMPLES = 28;

function joinUp(nodes: Node[], routes: { path: string[]; weight: number }[], vertical: boolean): Map<string, Edge> {
  const byId = new Map(nodes.map((node, index) => [node.id, { node, index }]));
  const weights = new Map<string, { from: string; to: string; weight: number }>();
  let total = 0;
  for (const { path, weight } of routes) {
    total += weight;
    path.slice(1).forEach((to, index) => {
      const from = path[index]!;
      const key = `${from}>${to}`;
      const found = weights.get(key);
      if (found) found.weight += weight;
      else weights.set(key, { from, to, weight });
    });
  }
  // The whole flow is this thick. Thin streams stay visible.
  const scale = (vertical ? 66 : 104) / Math.max(total, 1);
  const thick = (weight: number) => Math.max(2.5, weight * scale);
  const list = [...weights.values()].filter(({ from, to }) => byId.has(from) && byId.has(to));
  const rank = (id: string) => byId.get(id)!.index;

  /** Stack the streams on one side of a box, centred, so that they do not cover each other. */
  const offsets = (side: "from" | "to") => {
    const other = side === "from" ? "to" : "from";
    const found = new Map<string, number>();
    for (const id of new Set(list.map((edge) => edge[side]))) {
      const mine = list.filter((edge) => edge[side] === id).sort((a, b) => rank(a[other]) - rank(b[other]));
      let at = -mine.reduce((sum, edge) => sum + thick(edge.weight), 0) / 2;
      for (const edge of mine) {
        const size = thick(edge.weight);
        found.set(`${edge.from}>${edge.to}`, at + size / 2);
        at += size;
      }
    }
    return found;
  };
  const leaving = offsets("from");
  const arriving = offsets("to");

  const edges = new Map<string, Edge>();
  for (const { from, to, weight } of list) {
    const key = `${from}>${to}`;
    const a = byId.get(from)!.node;
    const b = byId.get(to)!.node;
    const spill = b.kind === "pool";
    const width = thick(weight);
    const out = leaving.get(key)!;
    const into = arriving.get(key)!;
    const start = vertical ? { x: a.x + a.w / 2 + out, y: a.y + a.h } : { x: a.x + a.w, y: a.y + a.h / 2 + out };
    const end = vertical
      ? spill
        ? { x: b.x, y: b.y + (b.h - POOL_TEXT) / 2 + into }
        : { x: b.x + b.w / 2 + into, y: b.y }
      : spill
        ? { x: b.x + b.w / 2 + into, y: b.y }
        : { x: b.x, y: b.y + b.h / 2 + into };
    const across = (end.x - start.x) / 2;
    const down = (end.y - start.y) / 2;
    const [c1, c2] = vertical
      ? spill
        ? [{ x: start.x, y: start.y + 46 }, { x: end.x - 56, y: end.y }]
        : [{ x: start.x, y: start.y + down }, { x: end.x, y: end.y - down }]
      : spill
        ? [{ x: start.x + 54, y: start.y }, { x: end.x, y: end.y - 130 }]
        : [{ x: start.x + across, y: start.y }, { x: end.x - across, y: end.y }];
    edges.set(key, { key, width, spill, points: curve(start, c1, c2, end, width) });
  }
  return edges;
}

type XY = { x: number; y: number };

export function curve(a: XY, b: XY, c: XY, d: XY, width: number): Point[] {
  return Array.from({ length: SAMPLES + 1 }, (_, index) => {
    const t = index / SAMPLES;
    const u = 1 - t;
    const mix = (axis: "x" | "y") =>
      u ** 3 * a[axis] + 3 * u * u * t * b[axis] + 3 * u * t * t * c[axis] + t ** 3 * d[axis];
    return { x: mix("x"), y: mix("y"), width };
  });
}

/** The line one payment follows. A payment that was retried goes back to the payment service and out again. */
export function trackOf(payment: FlowPayment, layout: Layout): Point[] {
  const path = layout.route(payment);
  const track: Point[] = [];
  path.slice(1).forEach((to, index) => {
    const from = path[index]!;
    const points = layout.edges.get(`${from}>${to}`)?.points;
    if (!points) return;
    track.push(...points);
    if (payment.attempts > 1 && to.startsWith("gateway:")) {
      const back = retryLoop(to, layout);
      if (back) track.push(...back, ...points);
    }
  });
  return track;
}

export function retryLoop(gatewayId: string, layout: Layout): Point[] | null {
  const gateway = layout.nodes.find((node) => node.id === gatewayId);
  const service = layout.nodes.find((node) => node.id === "service");
  if (!gateway || !service) return null;
  const start = { x: gateway.x + gateway.w / 2, y: gateway.y };
  if (layout.vertical) {
    const end = { x: service.x + 12, y: service.y + service.h };
    return curve(start, { x: start.x - 12, y: start.y - 40 }, { x: end.x, y: end.y + 40 }, end, 4);
  }
  const end = { x: service.x + service.w / 2, y: service.y };
  return curve(start, { x: start.x - 10, y: start.y - 54 }, { x: end.x + 10, y: end.y - 90 }, end, 4);
}

// --- Replay --------------------------------------------------------------------------------------

/** Between two payments, quiet stretches are cut to the longest and bursts are stretched to the shortest. */
const LONGEST_GAP = 6 * 60_000;
const SHORTEST_GAP = 75_000;
const TAIL = 60_000;

/** A clock for the replay. Positions run from 0 to `length`, and each payment starts at its own `starts` entry. */
export interface Axis {
  starts: number[];
  times: number[];
  length: number;
}

export function buildAxis(payments: FlowPayment[]): Axis {
  const times = payments.map((payment) => Date.parse(payment.started_at));
  const starts: number[] = [];
  times.forEach((time, index) => {
    const gap = index === 0 ? 0 : Math.min(Math.max(time - times[index - 1]!, SHORTEST_GAP), LONGEST_GAP);
    starts.push((starts[index - 1] ?? 0) + gap);
  });
  return { starts, times, length: (starts.at(-1) ?? 0) + TAIL };
}

/** How many payments have started by this position. */
export function startedBy(axis: Axis, position: number): number {
  let low = 0;
  let high = axis.starts.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (axis.starts[middle]! <= position) low = middle + 1;
    else high = middle;
  }
  return low;
}

export function timeAt(axis: Axis, position: number): number {
  const index = Math.max(0, startedBy(axis, position) - 1);
  const [time, next] = [axis.times[index] ?? 0, axis.times[index + 1]];
  if (next === undefined) return time;
  const [start, end] = [axis.starts[index]!, axis.starts[index + 1]!];
  return time + ((next - time) * (position - start)) / (end - start);
}

export function positionOf(axis: Axis, time: number): number {
  const next = axis.times.findIndex((each) => each >= time);
  if (next < 0) return axis.length;
  if (next === 0) return 0;
  const [before, after] = [axis.times[next - 1]!, axis.times[next]!];
  const [start, end] = [axis.starts[next - 1]!, axis.starts[next]!];
  return start + ((end - start) * (time - before)) / (after - before);
}

/** The box an incident breaks, when it breaks one. */
export function brokenNode(incident: Incident): { id: string; label: string } | null {
  if (incident.kind === "GATEWAY_OUTAGE") return { id: `gateway:${incident.resource}`, label: "Down" };
  if (incident.kind === "DB_POOL_EXHAUSTION") return { id: "ledger", label: "No connections" };
  if (incident.kind === "BATCH_WORKER_CRASH") return { id: "service", label: "Worker crashed" };
  return null;
}
