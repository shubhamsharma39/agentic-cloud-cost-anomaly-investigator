"use client";

import { useEffect, useImperativeHandle, useRef } from "react";

import { POOL_TEXT, retryLoop, trackOf, type Layout, type Point } from "@/lib/flow";
import type { FlowPayment } from "@/lib/types";

const HOT = "255,84,32";
const PALE = "255,222,196";
/** Pixels per second along the route. */
const SPEED = 230;
const TRAIL = 46;
const REACH = 20;
const MOST_AT_ONCE = 260;

interface Particle {
  payment: FlowPayment;
  track: Point[];
  /** Distance from the start to each point of the track. */
  marks: number[];
  at: number;
  /** Where in the stream it swims, from -1 to 1. */
  lane: number;
  size: number;
  fresh: boolean;
  spills: boolean;
}

interface Splash {
  x: number;
  y: number;
  age: number;
  hot: boolean;
}

export interface FlowCanvasHandle {
  /** Send one payment down the route. A fresh one has only just arrived, and glows brighter. */
  emit: (payment: FlowPayment, fresh?: boolean) => void;
  clear: () => void;
}

export interface Hovered {
  payment: FlowPayment;
  x: number;
  y: number;
}

/** The moving part of the flow map: the streams, the payments in them, and the pools they fall into. */
export function FlowCanvas({ ref, layout, levels, moving, selected, highlighted, onHover, onPick }: {
  ref: React.Ref<FlowCanvasHandle>;
  layout: Layout;
  /** How full each pool is, from 0 to 1. */
  levels: Record<string, number>;
  moving: boolean;
  selected: string | null;
  /** Share of each stream that belongs to the selected box, from 0 to 1. */
  highlighted: Map<string, number> | null;
  onHover: (hovered: Hovered | null) => void;
  onPick: (payment: FlowPayment) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const particles = useRef<Particle[]>([]);
  const splashes = useRef<Splash[]>([]);
  const held = useRef<Particle | null>(null);
  const shownLevels = useRef<Record<string, number>>({});
  const wake = useRef<() => void>(() => {});
  const latest = useRef({ layout, levels, moving, selected, highlighted, onHover });

  useEffect(() => {
    const resized = latest.current.layout !== layout;
    latest.current = { layout, levels, moving, selected, highlighted, onHover };
    if (resized) {
      // Payments keep their place on the route when its shape changes.
      particles.current = particles.current.flatMap((old) => {
        const made = particle(old.payment, layout, old.fresh);
        if (!made) return [];
        return [{ ...made, at: (old.at / length(old)) * length(made), lane: old.lane }];
      });
    }
    wake.current();
  });

  useImperativeHandle(
    ref,
    () => ({
      emit(payment, fresh = false) {
        if (particles.current.length >= MOST_AT_ONCE) return;
        const made = particle(payment, latest.current.layout, fresh);
        if (made) particles.current.push(made);
        wake.current();
      },
      clear() {
        particles.current = [];
        splashes.current = [];
      },
    }),
    [],
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    let frame = 0;
    let before = 0;
    let visible = true;
    let clock = 0;

    const tick = (now: number) => {
      const { layout, levels, moving, selected, highlighted, onHover } = latest.current;
      const seconds = before ? Math.min((now - before) / 1000, 0.05) : 0;
      before = now;
      if (moving) clock += seconds;

      const ratio = Math.min(window.devicePixelRatio, 2);
      const wide = Math.round(layout.width * ratio);
      const tall = Math.round(layout.height * ratio);
      if (canvas.width !== wide || canvas.height !== tall) {
        canvas.width = wide;
        canvas.height = tall;
      }
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, layout.width, layout.height);

      drawStreams(context, layout, highlighted, clock);
      const reached = highlighted && new Set([...highlighted.keys()].map((key) => key.split(">")[1]));
      let settling = false;
      for (const node of layout.nodes) {
        if (node.kind !== "pool") continue;
        const target = levels[node.id] ?? 0;
        const old = shownLevels.current[node.id] ?? target;
        const level = Math.abs(target - old) < 0.002 ? target : old + (target - old) * (moving ? 1 - Math.exp(-5 * seconds) : 1);
        shownLevels.current[node.id] = level;
        settling ||= level !== target;
        drawPool(context, node, level, clock, reached !== null && !reached.has(node.id));
      }

      context.globalCompositeOperation = "lighter";
      particles.current = particles.current.filter((each) => {
        if (moving && each !== held.current) {
          const left = 1 - each.at / length(each);
          // Payments speed up as they fall.
          each.at += SPEED * seconds * (each.spills && left < 0.25 ? 1 + (0.25 - left) * 5 : 1);
        }
        if (each.at < length(each)) {
          drawParticle(context, each, selected !== null && !latest.current.layout.route(each.payment).includes(selected));
          return true;
        }
        const end = place(each, length(each));
        splashes.current.push({ ...end, age: 0, hot: each.payment.needs_attention });
        if (held.current === each) {
          held.current = null;
          onHover(null);
        }
        return false;
      });
      splashes.current = splashes.current.filter((splash) => {
        if (moving) splash.age += seconds * 1.7;
        if (splash.age >= 1) return false;
        context.strokeStyle = `rgba(${splash.hot ? HOT : PALE},${(1 - splash.age) * 0.9})`;
        context.lineWidth = 2;
        context.beginPath();
        context.arc(splash.x, splash.y, 4 + splash.age * 20, 0, Math.PI * 2);
        context.stroke();
        return true;
      });
      context.globalCompositeOperation = "source-over";
      if (held.current) {
        const spot = place(held.current, held.current.at);
        context.strokeStyle = "#fff";
        context.lineWidth = 2;
        context.beginPath();
        context.arc(spot.x, spot.y, 11, 0, Math.PI * 2);
        context.stroke();
      }

      frame = visible && (moving || settling) ? requestAnimationFrame(tick) : 0;
      if (!frame) before = 0;
    };
    wake.current = () => {
      if (!frame && visible) frame = requestAnimationFrame(tick);
    };
    const watching = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? true;
      wake.current();
    });
    watching.observe(canvas);
    wake.current();
    return () => {
      cancelAnimationFrame(frame);
      watching.disconnect();
      wake.current = () => {};
    };
  }, []);

  const nearest = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - box.left;
    const y = event.clientY - box.top;
    let best: Particle | null = null;
    let distance = REACH;
    for (const each of particles.current) {
      const spot = place(each, each.at);
      const gap = Math.hypot(spot.x - x, spot.y - y);
      if (gap < distance) {
        best = each;
        distance = gap;
      }
    }
    return best;
  };

  const hold = (found: Particle | null) => {
    if (held.current === found) return;
    held.current = found;
    onHover(found && { payment: found.payment, ...place(found, found.at) });
    wake.current();
  };

  return (
    <canvas
      ref={canvasRef}
      aria-hidden
      className="absolute inset-0 size-full"
      onPointerMove={(event) => hold(nearest(event))}
      onPointerLeave={(event) => event.pointerType === "mouse" && hold(null)}
      onPointerUp={(event) => {
        const found = nearest(event);
        // A first tap on a touch screen only shows what the payment is.
        if (found && event.pointerType === "mouse") onPick(found.payment);
        else hold(found);
      }}
    />
  );
}

function particle(payment: FlowPayment, layout: Layout, fresh: boolean): Particle | null {
  const track = trackOf(payment, layout);
  if (track.length < 2) return null;
  const marks = [0];
  for (let index = 1; index < track.length; index++) {
    const a = track[index - 1]!;
    const b = track[index]!;
    marks.push(marks[index - 1]! + Math.hypot(b.x - a.x, b.y - a.y));
  }
  // Larger payments are larger, but never so large that they hide the rest.
  const size = 1.9 + Math.min(2.4, Math.log10(1 + (payment.amount_minor ?? 0) / 100_000) * 1.5);
  const spills = !["settled", "awaiting_settlement", "in_progress"].includes(payment.stage);
  return { payment, track, marks, at: 0, lane: Math.random() * 2 - 1, size, fresh, spills };
}

const length = (each: Particle) => each.marks.at(-1)!;

function place(each: Particle, distance: number): { x: number; y: number } {
  const at = Math.max(0, Math.min(distance, length(each)));
  let index = 1;
  while (index < each.marks.length - 1 && each.marks[index]! < at) index++;
  const a = each.track[index - 1]!;
  const b = each.track[index]!;
  const span = each.marks[index]! - each.marks[index - 1]! || 1;
  const t = (at - each.marks[index - 1]!) / span;
  const side = each.lane * Math.max(0, a.width / 2 - 2);
  return {
    x: a.x + (b.x - a.x) * t - ((b.y - a.y) / span) * side,
    y: a.y + (b.y - a.y) * t + ((b.x - a.x) / span) * side,
  };
}

function drawParticle(context: CanvasRenderingContext2D, each: Particle, faded: boolean) {
  const colour = each.payment.needs_attention ? HOT : PALE;
  const strength = faded ? 0.12 : 1;
  const size = each.size * (each.fresh ? 1.5 : 1);
  context.lineCap = "round";
  let from = place(each, each.at);
  const head = from;
  const steps = 5;
  for (let step = 1; step <= steps; step++) {
    const to = place(each, each.at - (TRAIL * (each.fresh ? 1.7 : 1) * step) / steps);
    context.strokeStyle = `rgba(${colour},${0.5 * strength * (1 - step / (steps + 1))})`;
    context.lineWidth = size * 1.5 * (1 - step / (steps + 2));
    context.beginPath();
    context.moveTo(from.x, from.y);
    context.lineTo(to.x, to.y);
    context.stroke();
    from = to;
  }
  context.fillStyle = `rgba(${colour},${0.2 * strength})`;
  dot(context, head, size * (each.fresh ? 4.5 : 2.8));
  context.fillStyle = `rgba(${colour},${strength})`;
  dot(context, head, size);
  context.fillStyle = `rgba(255,255,255,${0.75 * strength})`;
  dot(context, head, size * 0.45);
}

function dot(context: CanvasRenderingContext2D, at: { x: number; y: number }, radius: number) {
  context.beginPath();
  context.arc(at.x, at.y, radius, 0, Math.PI * 2);
  context.fill();
}

function line(context: CanvasRenderingContext2D, points: Point[]) {
  context.beginPath();
  points.forEach((point, index) => (index ? context.lineTo(point.x, point.y) : context.moveTo(point.x, point.y)));
  context.stroke();
}

function drawStreams(context: CanvasRenderingContext2D, layout: Layout, highlighted: Map<string, number> | null, clock: number) {
  context.lineCap = "butt";
  context.lineJoin = "round";
  for (const edge of layout.edges.values()) {
    const colour = edge.spill && !edge.key.endsWith(">declined") ? HOT : PALE;
    context.strokeStyle = `rgba(${colour},${highlighted ? 0.07 : edge.spill ? 0.24 : 0.15})`;
    context.lineWidth = edge.width;
    line(context, edge.points);
    const share = highlighted?.get(edge.key);
    if (share) {
      context.strokeStyle = `rgba(${colour},0.42)`;
      context.lineWidth = Math.max(2.5, edge.width * share);
      line(context, edge.points);
    }
    if (!highlighted || share) drawArrows(context, edge.points, edge.width, colour, clock);
  }

  context.setLineDash([4, 7]);
  context.lineDashOffset = -clock * 26;
  context.lineWidth = 1.5;
  context.strokeStyle = `rgba(${PALE},0.38)`;
  for (const node of layout.nodes) {
    const loop = node.kind === "gateway" ? retryLoop(node.id, layout) : null;
    if (loop) line(context, loop);
  }
  context.setLineDash([]);
}

/** Arrowheads that drift with the stream, so the direction is clear even with no payment in sight. */
function drawArrows(context: CanvasRenderingContext2D, points: Point[], width: number, colour: string, clock: number) {
  const last = points.length - 1;
  const size = Math.min(6, 3 + width * 0.09);
  context.lineWidth = 1.6;
  for (const start of [0.2, 0.7]) {
    const at = ((start + clock * 0.14) % 1) * last;
    const index = Math.min(last - 1, Math.floor(at));
    const a = points[index]!;
    const b = points[index + 1]!;
    const t = at - index;
    const turn = Math.atan2(b.y - a.y, b.x - a.x);
    context.strokeStyle = `rgba(${colour},${0.75 * Math.sin((at / last) * Math.PI)})`;
    context.save();
    context.translate(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t);
    context.rotate(turn);
    context.beginPath();
    context.moveTo(-size, -size);
    context.lineTo(0, 0);
    context.lineTo(-size, size);
    context.stroke();
    context.restore();
  }
}

function drawPool(
  context: CanvasRenderingContext2D, pool: { id: string; x: number; y: number; w: number; h: number }, level: number,
  clock: number, faded: boolean,
) {
  const calm = pool.id === "declined";
  const tall = pool.h - POOL_TEXT;
  context.save();
  context.beginPath();
  context.roundRect(pool.x, pool.y, pool.w, tall, Math.min(20, tall / 2));
  context.fillStyle = "#24140e";
  context.fill();
  context.clip();
  if (level > 0) {
    context.globalAlpha = faded ? 0.4 : 1;
    const surface = pool.y + tall - level * (tall - 12);
    const wave = (x: number) => surface + Math.sin(x / 17 + clock * 2.1) * 2.4 + Math.sin(x / 9 - clock * 1.4) * 1.3;
    context.beginPath();
    context.moveTo(pool.x, pool.y + tall);
    for (let x = pool.x; x <= pool.x + pool.w + 4; x += 4) context.lineTo(x, wave(x));
    context.lineTo(pool.x + pool.w + 4, pool.y + tall);
    context.fillStyle = calm ? "#57483f" : "#9a2f0c";
    context.fill();
    context.beginPath();
    for (let x = pool.x - 4; x <= pool.x + pool.w + 4; x += 4) context.lineTo(x, wave(x));
    context.strokeStyle = calm ? "#c9b3a2" : "#ff7a45";
    context.lineWidth = 2.5;
    context.stroke();
  }
  context.restore();
}
