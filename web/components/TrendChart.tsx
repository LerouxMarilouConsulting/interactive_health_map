import type { HistoryPoint } from "@/lib/api";

// Proportions proches de l'affichage réel : le texte garde ainsi sa taille.
const WIDTH = 1100;
const HEIGHT = 200;
const PAD = { top: 14, right: 16, bottom: 28, left: 52 };

/** Mois « 2026-11 » → « nov. 2026 » ; un millésime « 2023 » reste tel quel. */
export function periodLabel(period: string): string {
  if (!/^\d{4}-\d{2}$/.test(period)) return period;
  return new Date(`${period}-01T00:00:00`).toLocaleDateString("fr-FR", { month: "short", year: "numeric" });
}

/** Courbe du nombre de communes en désert, une valeur par période. */
export default function TrendChart({ points }: { points: HistoryPoint[] }) {
  const values = points.map((p) => p.desert_communes);
  const min = Math.min(...values);
  const max = Math.max(...values);
  // Un peu d'air au-dessus et en dessous ; échelle non nulle même si la série est plate.
  const margin = Math.max(1, Math.round((max - min) * 0.15));
  const low = Math.max(0, min - margin);
  const high = max + margin;

  const x = (i: number) => PAD.left + (i * (WIDTH - PAD.left - PAD.right)) / Math.max(1, points.length - 1);
  const y = (v: number) => PAD.top + ((high - v) * (HEIGHT - PAD.top - PAD.bottom)) / (high - low);
  const path = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const last = points.length - 1;

  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className="w-full"
      role="img"
      aria-label={`Communes en désert : ${values[0]} en ${periodLabel(points[0].period)}, ${values[last]} en ${periodLabel(points[last].period)}`}
    >
      {[low, high].map((v) => (
        <g key={v}>
          <line x1={PAD.left} x2={WIDTH - PAD.right} y1={y(v)} y2={y(v)} stroke="#e7e5e4" />
          <text x={PAD.left - 8} y={y(v) + 4} textAnchor="end" fontSize="12" fill="#78716c">
            {v.toLocaleString("fr-FR")}
          </text>
        </g>
      ))}
      <path d={path} fill="none" stroke="#a32d2d" strokeWidth="2" strokeLinejoin="round" />
      {points.map((p, i) => (
        <circle key={p.period} cx={x(i)} cy={y(p.desert_communes)} r="4" fill="#a32d2d">
          <title>{`${periodLabel(p.period)} : ${p.desert_communes.toLocaleString("fr-FR")} communes en désert`}</title>
        </circle>
      ))}
      <text x={x(0)} y={HEIGHT - 6} fontSize="12" fill="#78716c">
        {periodLabel(points[0].period)}
      </text>
      <text x={x(last)} y={HEIGHT - 6} textAnchor="end" fontSize="12" fill="#78716c">
        {periodLabel(points[last].period)}
      </text>
    </svg>
  );
}
