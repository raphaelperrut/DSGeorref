import { useId } from "react";

/** Made-up ground, drawn by the system itself: no real photo and no real place (REQ-UX-003). */
export const PLACES = ["right", "moved", "bent", "changed"] as const;
export type Place = (typeof PLACES)[number];

const RIVER = "M-900 400C-500 300 -200 420 -20 330 70 300 90 230 170 236S270 330 350 292 420 150 505 150 600 210 660 176S1000 60 1500 240";
const ROAD = "M-200 -620L188 120 300 176 392 250 560 1000";
const OLD_TRACK = "M-900 0L188 120M392 250L1500 580";
// a corner of each field, its width, its height and its tone
const FIELDS = [[8, 8, 92, 70, 0], [214, 14, 120, 84, 1], [350, 10, 96, 92, 2], [470, 24, 118, 74, 0], [20, 132, 104, 66, 2], [250, 330, 104, 62, 0], [30, 336, 150, 56, 1],
  [470, 236, 118, 52, 1], [462, 344, 126, 50, 2], [330, 122, 62, 60, 0], [206, 120, 54, 40, 2]] as const;
const TREES = [[60, 236, 30], [96, 262, 22], [420, 196, 26], [250, 286, 20], [538, 116, 24], [566, 132, 18], [150, 60, 20]] as const;

function Lines({ water, way, wide }: { water: string; way: string; wide: number }) {
  return (
    <g fill="none" strokeLinecap="round">
      <path d={RIVER} stroke={water} strokeWidth={15} />
      <path d={ROAD} stroke={way} strokeWidth={wide} />
      <path d={OLD_TRACK} stroke={way} strokeWidth={wide / 2} />
    </g>
  );
}
function Today({ town }: { town: boolean }) {
  const tones = ["#b9b9b9", "#8f8f8f", "#a6a6a6"];
  return (
    <>
      <rect x={-900} y={-600} width={2400} height={1600} fill="#9b9b9b" />
      {FIELDS.map(([x, y, w, h, tone]) => <rect key={`${x},${y}`} x={x} y={y} width={w} height={h} fill={tones[tone]} />)}
      <Lines water="#3c3c3c" way="#ededed" wide={7} />
      {town && Array.from({ length: 30 }, (_, k) => <rect key={k} x={304 + 15 * (k % 6)} y={186 + 13 * Math.floor(k / 6)} width={10} height={8} fill={k % 4 ? "#dedede" : "#c4c4c4"} />)}
    </>
  );
}
function Then({ bare }: { bare: boolean }) {
  const tones = ["#c9b483", "#a8915f", "#b8a171"];
  return (
    <>
      <rect x={-60} y={-60} width={720} height={520} fill="#ae9868" />
      {FIELDS.filter((_, k) => !bare && k % 2 === 0).map(([x, y, w, h, tone]) => <rect key={`${x},${y}`} x={x} y={y} width={w} height={h} fill={tones[tone]} />)}
      {TREES.map(([x, y, r]) => <circle key={`${x},${y}`} cx={x} cy={y} r={bare ? r * 1.7 : r} fill="#7d6a40" />)}
      <Lines water="#4a3d22" way="#eadcb6" wide={5} />
    </>
  );
}

/** The photo as the system would put it: in its place, moved, or pulled out of shape. */
const PUT: Record<Place, string> = { right: "", changed: "", moved: "translate(34 -26)", bent: "translate(150 60) skewY(9) scale(1.16 .92) translate(-150 -60)" };
export function Scene({ place, opacity = 1, label }: { place: Place; opacity?: number; label: string }) {
  const id = useId();
  return (
    <svg viewBox="0 0 600 400" role="img" aria-label={label}>
      <Today town={place === "changed"} />
      <clipPath id={id}><rect x={150} y={60} width={290} height={280} /></clipPath>
      <g transform={PUT[place]} opacity={opacity}>
        <g clipPath={`url(#${id})`}><Then bare={place === "changed"} /></g>
        <rect x={150} y={60} width={290} height={280} fill="none" stroke="#122e38" strokeWidth={2.5} />
      </g>
    </svg>
  );
}

/** Fourteen photos of two strips, as they overlap. */
export function Strip({ label }: { label: string }) {
  return (
    <svg viewBox="0 0 600 190" role="img" aria-label={label}>
      {[0, 1].flatMap(strip => Array.from({ length: 7 }, (_, k) => (
        <rect key={`${strip}-${k}`} x={42 + strip * 22 + 68 * k} y={8 + strip * 74} width={96} height={96} fill="rgb(0 120 110 / 13%)" stroke="#00786e" strokeWidth={2} />)))}
    </svg>
  );
}

const SPREAD = [[24, 22], [70, 34], [128, 18], [172, 40], [30, 78], [92, 88], [150, 80], [22, 134], [76, 150], [122, 128], [176, 146], [56, 178], [140, 180]] as const;
/** The same number of points, spread over the photo and all in one corner. */
export function Spread({ label }: { label: string }) {
  const corner = SPREAD.map(([x, y]) => [12 + x * .4, 12 + y * .4] as const);
  return (
    <svg viewBox="0 0 460 200" role="img" aria-label={label}>
      {[SPREAD, corner].map((points, side) => (
        <g key={side} transform={`translate(${side * 256} 0)`}>
          <rect x={2} y={2} width={196} height={196} fill="#e8f1ef" stroke="#7b9896" strokeWidth={2} />
          {points.map(([x, y]) => <circle key={`${x},${y}`} cx={x} cy={y} r={5} fill={side ? "#8a4d08" : "#00786e"} />)}
        </g>))}
    </svg>
  );
}
