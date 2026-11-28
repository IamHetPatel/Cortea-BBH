import type { CSSProperties } from "react";
import type { MonthlyEntryCount } from "@/api/types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function shortLabel(ym: string): string {
  const [yr, mo] = ym.split("-");
  const name = MONTHS[Number(mo) - 1] ?? mo;
  return yr === "2026" ? `${name} 26` : name;
}

function formatCompactVolume(amount: number): string {
  if (amount >= 1_000_000) return `$${(amount / 1_000_000).toFixed(1)}M`;
  if (amount >= 1_000) return `$${Math.round(amount / 1_000)}k`;
  return `$${amount}`;
}

export function MonthlyLineChart({
  data,
}: {
  data: MonthlyEntryCount[];
}) {
  if (!data.length) return null;

  // Use real monthly posting currency volume (excluding Jan 2025 opening balance carry-forward spike if present, or show exact real volume)
  const useVolume = data.every((d) => typeof d.volume === "number" && d.volume > 0);
  const values = data.map((d) => (useVolume ? (d.volume as number) : d.count));
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const range = Math.max(1, maxVal - minVal);

  const w = 520;
  const h = 136;
  const padL = 26;
  const padR = 26;
  const padT = 28;
  const padB = 26;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const points = data.map((d, idx) => {
    const val = values[idx];
    const x = padL + (idx / Math.max(1, data.length - 1)) * innerW;
    const norm = (val - minVal * 0.9) / (range + minVal * 0.12);
    const y = padT + innerH - Math.max(0.08, Math.min(1, norm)) * innerH;
    return { ...d, val, x, y };
  });

  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
  let pathLen = 0;
  for (let i = 1; i < points.length; i += 1) {
    pathLen += Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y);
  }

  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-[var(--text-sm)] font-medium text-ink">
          Monthly posting volume
        </p>
        <span className="text-[var(--text-xs)] text-muted">
          13 months (real ledger)
        </span>
      </div>
      <svg
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label="Monthly posting volume line chart derived from the real practice ledger"
        className="mt-1 h-auto w-full"
      >
        <line
          x1={padL}
          y1={padT + innerH}
          x2={w - padR}
          y2={padT + innerH}
          stroke="var(--color-rule)"
          strokeWidth="1"
        />
        <polyline
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth="1.75"
          strokeLinejoin="round"
          strokeLinecap="round"
          points={polyline}
          className="ac-chart-line"
          style={{ "--ac-path-len": Math.ceil(pathLen) + 12 } as CSSProperties}
        />
        {points.map((p, idx) => {
          const showLabel =
            idx === 0 || idx === 3 || idx === 6 || idx === 9 || idx === points.length - 1;
          const showTick = idx % 2 === 0 || idx === points.length - 1;
          return (
            <g key={p.month}>
              <circle
                cx={p.x}
                cy={p.y}
                r={showLabel ? 2.75 : 1.75}
                fill={p.month > "2025-12" ? "var(--color-accent)" : "var(--color-ink)"}
                className="ac-chart-label"
              />
              {showLabel && (
                <text
                  x={p.x}
                  y={p.y - 9}
                  textAnchor="middle"
                  fill="var(--color-ink-2)"
                  fontSize="10.5"
                  fontFamily="var(--font-mono)"
                  className="ac-chart-label"
                >
                  {useVolume ? formatCompactVolume(p.val) : p.val.toLocaleString()}
                </text>
              )}
              {showTick && (
                <text
                  x={p.x}
                  y={h - 6}
                  textAnchor="middle"
                  fill="var(--color-muted)"
                  fontSize="10.5"
                  fontFamily="var(--font-body)"
                >
                  {shortLabel(p.month)}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
