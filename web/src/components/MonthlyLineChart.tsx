import type { MonthlyEntryCount } from "@/api/types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function shortLabel(ym: string): string {
  const [yr, mo] = ym.split("-");
  const name = MONTHS[Number(mo) - 1] ?? mo;
  return yr === "2026" ? `${name} 26` : name;
}

export function MonthlyLineChart({
  data,
}: {
  data: MonthlyEntryCount[];
}) {
  if (!data.length) return null;

  const minVal = Math.min(...data.map((d) => d.count));
  const maxVal = Math.max(...data.map((d) => d.count));
  const range = Math.max(1, maxVal - minVal);

  const w = 520;
  const h = 132;
  const padL = 24;
  const padR = 24;
  const padT = 26;
  const padB = 26;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const points = data.map((d, idx) => {
    const x = padL + (idx / Math.max(1, data.length - 1)) * innerW;
    const norm = (d.count - minVal * 0.88) / (range + minVal * 0.16);
    const y = padT + innerH - Math.max(0.08, Math.min(1, norm)) * innerH;
    return { ...d, x, y };
  });

  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");

  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-[var(--text-sm)] font-medium text-ink">
          Monthly posting volume
        </p>
        <span className="text-[var(--text-xs)] text-muted">
          13 months (real entries)
        </span>
      </div>
      <svg
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label="Monthly posting volume line chart across 13 months"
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
        />
        {points.map((p, idx) => {
          const showLabel = idx === 0 || idx === 3 || idx === 6 || idx === 9 || idx === points.length - 1;
          const showTick = idx % 2 === 0 || idx === points.length - 1;
          return (
            <g key={p.month}>
              <circle
                cx={p.x}
                cy={p.y}
                r={showLabel ? 2.75 : 1.75}
                fill={p.month > "2025-12" ? "var(--color-accent)" : "var(--color-ink)"}
              />
              {showLabel && (
                <text
                  x={p.x}
                  y={p.y - 9}
                  textAnchor="middle"
                  fill="var(--color-ink-2)"
                  fontSize="10.5"
                  fontFamily="var(--font-mono)"
                >
                  {p.count.toLocaleString()}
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
