import type { MonthlyEntryCount } from "@/api/types";

const MONTH_NAMES = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function shortMonthLabel(ym: string): string {
  const [yr, mo] = ym.split("-");
  const idx = Number(mo) - 1;
  const mon = MONTH_NAMES[idx] ?? mo;
  return `${mon} ${yr.slice(2)}`;
}

export function MonthlyVolumeChart({
  data,
  dateStart,
  dateEnd,
}: {
  data: MonthlyEntryCount[];
  dateStart: string;
  dateEnd: string;
}) {
  if (!data.length) return null;

  const maxCount = Math.max(...data.map((d) => d.count), 1);
  const svgW = 780;
  const svgH = 200;
  const padTop = 26;
  const padBottom = 34;
  const padLeft = 10;
  const padRight = 10;
  const chartW = svgW - padLeft - padRight;
  const chartH = svgH - padTop - padBottom;
  const step = chartW / data.length;
  const barW = Math.min(34, step * 0.58);

  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-[var(--text-sm)] font-medium text-ink">
          Monthly posting volume (entries per month)
        </p>
        <p className="text-[var(--text-xs)] text-muted">
          13-month export span ({dateStart} to {dateEnd})
        </p>
      </div>

      <div className="mt-3 overflow-x-auto">
        <svg
          viewBox={`0 0 ${svgW} ${svgH}`}
          role="img"
          aria-label={`Monthly ledger entry volume across ${data.length} months from ${dateStart} to ${dateEnd}`}
          className="h-auto w-full min-w-[34rem]"
        >
          <title>
            Monthly posting volume: entries per month from {dateStart} to {dateEnd}
          </title>

          {/* Hairline horizontal baseline and midpoint rule */}
          <line
            x1={padLeft}
            y1={padTop + chartH * 0.5}
            x2={svgW - padRight}
            y2={padTop + chartH * 0.5}
            stroke="var(--color-rule)"
            strokeWidth="1"
            strokeDasharray="3 3"
          />
          <line
            x1={padLeft}
            y1={padTop + chartH}
            x2={svgW - padRight}
            y2={padTop + chartH}
            stroke="var(--color-rule-2)"
            strokeWidth="1"
          />

          {data.map((item, idx) => {
            const h = Math.max(4, (item.count / maxCount) * chartH);
            const cx = padLeft + idx * step + step / 2;
            const x = cx - barW / 2;
            const y = padTop + chartH - h;
            const isPostYearEnd = item.month > "2025-12";

            return (
              <g key={item.month}>
                <rect
                  x={x}
                  y={y}
                  width={barW}
                  height={h}
                  rx="2"
                  fill={isPostYearEnd ? "var(--color-ink-2)" : "var(--color-cool)"}
                  opacity={isPostYearEnd ? 0.72 : 0.88}
                />
                <text
                  x={cx}
                  y={y - 7}
                  textAnchor="middle"
                  fill="var(--color-ink-2)"
                  fontSize="11"
                  fontFamily="var(--font-mono)"
                >
                  {item.count.toLocaleString()}
                </text>
                <text
                  x={cx}
                  y={padTop + chartH + 18}
                  textAnchor="middle"
                  fill="var(--color-muted)"
                  fontSize="11"
                  fontFamily="var(--font-body)"
                >
                  {shortMonthLabel(item.month)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
