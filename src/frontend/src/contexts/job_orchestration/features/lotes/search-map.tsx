import { useMemo, useState, type PointerEvent } from "react";
import { COUNTRY, STATES } from "./state-lines";
import { t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotSearch } from "../../../operator_experience/contracts/openapi/generated";

const SHADES = [10, 30, 100]; // points from which the green is darker; chance alone gives up to some 15
/** How strong the green of a sheet is: 0 not seen yet, 1 seen, up to 4 where many points agreed. */
export const shade = (points: number) => points < 0 ? 0 : 1 + SHADES.filter(from => points >= from).length;

/** The sheets of each shade as one drawing, and the box around them all; north is up. */
export function drawing({ cells }: Pick<LotSearch, "cells">) {
  const paths = ["", "", "", "", ""];
  let [left, top, right, bottom] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [west, south, points] of cells as [number, number, number][]) {
    const x = west, y = -south - 1;
    paths[shade(points)] += `M${x} ${y}h.9v.9h-.9z`;
    left = Math.min(left, x); right = Math.max(right, x + 1); top = Math.min(top, y); bottom = Math.max(bottom, y + 1);
  }
  return { paths, box: [left - 1, top - 1, right - left + 2, bottom - top + 2] as const };
}

/** Where the search has already looked, sheet by sheet (EPIC-113). It is not a result yet. */
export function SearchMap({ search, checking }: { search: LotSearch; checking: boolean }) {
  const { paths, box } = useMemo(() => drawing(search), [search]);
  const places = useMemo(() => new Map(search.cells.map(([x, y], n) => [`${x} ${y}`, n])), [search]);
  const [over, setOver] = useState<{ n: number; x: number; y: number } | null>(null);
  const best = search.best && search.cells[search.sheets.indexOf(search.best.sheet)];
  function point(event: PointerEvent<SVGSVGElement>) {
    const matrix = event.currentTarget.getScreenCTM(), frame = event.currentTarget.getBoundingClientRect();
    if (!matrix) return;
    const at = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    const n = places.get(`${Math.floor(at.x)} ${-Math.floor(at.y) - 1}`);
    setOver(n === undefined ? null : { n, x: event.clientX - frame.left, y: event.clientY - frame.top });
  }
  const points = over ? search.cells[over.n]?.[2] ?? -1 : -1;
  const number = (value: number) => value.toLocaleString(document.documentElement.lang);
  const far = t("search.seen", { seen: number(search.seen), total: number(search.total) });
  const top = search.best ? t("search.best", { sheet: search.best.sheet, points: number(search.best.points) }) : "";
  return (
    <section className="map searching" aria-label={t("search.title")}>
      <div className="grid">
        <svg viewBox={box.join(" ")} role="img" aria-label={far} onPointerMove={point} onPointerLeave={() => setOver(null)}>
          {paths.map((path, level) => path && <path key={level} className={`seen${level}`} d={path} />)}
          <path className="border" d={STATES} /><path className="border country" d={COUNTRY} />
          {best && <rect className="best" x={(best[0] ?? 0) - 0.2} y={-(best[1] ?? 0) - 1.2} width={1.3} height={1.3} />}
        </svg>
        {over && <div className="label" style={{ left: over.x, top: over.y }}>
          {points < 0 ? t("search.unseen", { sheet: search.sheets[over.n] ?? "" }) : t("search.sheet", { sheet: search.sheets[over.n] ?? "", points: number(points) })}</div>}
      </div>
      <div className="told">
        <p><b>{far}</b>{checking && ` ${t("search.checking")}`}</p>
        {top && <p><i className="key best" />{top}</p>}
        <p className="scale"><span>{t("search.few")}</span>{[1, 2, 3, 4].map(level => <i key={level} className={`seen${level}`} />)}<span>{t("search.many")}</span></p>
      </div>
    </section>
  );
}
