import type { CSSProperties } from "react";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function shortMonth(ym: string): string {
  const [y, m] = ym.split("-");
  const idx = Number(m) - 1;
  const label = MONTHS[idx] ?? ym;
  return y === "2026" ? `${label} 26` : label;
}

function formatCompact(v: number): string {
  if (v >= 1_000_000) return `$${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1_000) return `$${Math.round(v / 1_000)}k`;
  return `$${Math.round(v)}`;
}

export function MonthlyVolumeLine({
  data,
}: {
  data: { month: string; count: number; volume: number | null }[];
}) {
  if (data.length === 0) return null;

  const width = 460;
  const height = 112;
  const padX = 24;
  const padTop = 26;
  const padBottom = 26;
  const values = data.map((d) => d.volume ?? d.count);
  const maxVal = Math.max(...values, 1);
  const minVal = Math.min(...values, 0);
  const span = Math.max(maxVal - minVal, 1);

  const pts = data.map((d, i) => {
    const val = d.volume ?? d.count;
    const x = padX + (i / Math.max(data.length - 1, 1)) * (width - padX * 2);
    const y = height - padBottom - ((val - minVal) / span) * (height - padTop - padBottom);
    return { x, y, val, month: shortMonth(d.month) };
  });

  const pathD = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" ");
  let pathLen = 0;
  for (let i = 1; i < pts.length; i++) {
    pathLen += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
  }

  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-[var(--text-xs)] font-medium text-ink">
          Monthly posting volume
        </p>
        <span className="text-[var(--text-xs)] text-muted">
          {data.length} months (SQLite ledger)
        </span>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-28 w-full overflow-visible"
        role="img"
        aria-label="Monthly posting volume line chart"
      >
        <line
          x1={padX}
          y1={height - padBottom}
          x2={width - padX}
          y2={height - padBottom}
          stroke="var(--color-rule)"
          strokeWidth="1"
        />
        <path
          d={pathD}
          fill="none"
          stroke="var(--color-ink)"
          strokeWidth="1.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          className="ac-chart-line"
          style={{ "--ac-path-len": Math.ceil(pathLen + 10) } as CSSProperties}
        />
        {pts.map((p, i) => {
          const showLabel = i === 0 || i === pts.length - 1 || i % 3 === 0;
          const showTick = i % 2 === 0 || i === pts.length - 1;
          return (
            <g key={p.month}>
              <circle
                cx={p.x}
                cy={p.y}
                r={i === pts.length - 1 ? 3 : 2}
                fill={i === pts.length - 1 ? "var(--color-accent)" : "var(--color-ink)"}
                className="ac-chart-label"
              />
              {showLabel && (
                <text
                  x={p.x}
                  y={p.y - 8}
                  textAnchor="middle"
                  className="ac-chart-label fill-[var(--color-ink-2)] text-[9.5px]"
                  style={{ fontFamily: "var(--font-mono)" }}
                >
                  {formatCompact(p.val)}
                </text>
              )}
              {showTick && (
                <text
                  x={p.x}
                  y={height - 6}
                  textAnchor="middle"
                  className="fill-[var(--color-muted)] text-[9.5px]"
                >
                  {p.month}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
