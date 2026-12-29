import { priorityLabel } from "@/lib/format";
import type { Priority, PriorityLevel } from "@/lib/types";

const BARS: Record<PriorityLevel, number> = { high: 3, medium: 2, low: 1, none: 0 };

/** Rising bars plus the word, so the level never rests on colour. */
export function PriorityMark({ level }: { level: PriorityLevel }) {
  return (
    <span className={`inline-flex items-center gap-2 text-[14.5px] font-[600] ${level === "high" ? "text-critical" : "text-mut"}`}>
      <svg viewBox="0 0 14 12" className="h-3 w-3.5" aria-hidden>
        {[4, 8, 12].map((height, index) => (
          <rect key={height} x={index * 5} y={12 - height} width="3.6" height={height} rx="1" fill={index < BARS[level] ? "currentColor" : "#dcd7ce"} />
        ))}
      </svg>
      {priorityLabel(level)}
    </span>
  );
}

export function PriorityReasons({ priority }: { priority: Priority }) {
  return (
    <ul className="space-y-1.5 text-[15px]">
      {priority.factors.map((factor) => (
        <li key={factor.label} className="flex justify-between gap-5">
          <span>{factor.label}</span>
          <span className="text-mut tabular-nums">{factor.points > 0 ? `+${factor.points}` : `−${-factor.points}`}</span>
        </li>
      ))}
      <li className="flex justify-between gap-5 border-t border-line pt-1.5 font-[640]">
        <span>{priorityLabel(priority.level)} priority</span>
        <span className="tabular-nums">{priority.score}</span>
      </li>
    </ul>
  );
}
