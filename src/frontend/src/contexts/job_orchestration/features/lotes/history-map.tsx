import { useEffect, useRef, useState } from "react";
import type OlMap from "ol/Map";
import Overlay from "ol/Overlay";
import Feature from "ol/Feature";
import MultiLineString from "ol/geom/MultiLineString";
import Polygon from "ol/geom/Polygon";
import { isEmpty } from "ol/extent";
import VectorLayer from "ol/layer/Vector";
import VectorSource from "ol/source/Vector";
import { Fill, Stroke, Style } from "ol/style";
import { t } from "../../../operator_experience/contracts/frontend-shell/screens";
import { groundOf, streetsOf } from "./lot-map";

const STYLE = [new Style({ stroke: new Stroke({ color: "rgb(255 255 255 / 80%)", width: 6 }) }),
  new Style({ stroke: new Stroke({ color: "#00655c", width: 3 }), fill: new Fill({ color: "rgb(0 120 110 / 18%)" }) })];
export type Drawn = { lotId: string; title: string; outline: number[][][] };

/** Where the lots are, over the map of the streets; a click on one opens it. */
export default function HistoryMap({ lots, onOpen }: { lots: Drawn[]; onOpen: (lotId: string) => void }) {
  const place = useRef<HTMLDivElement>(null), label = useRef<HTMLDivElement>(null), open = useRef(onOpen);
  const built = useRef<{ map: OlMap; source: VectorSource } | null>(null);
  const [offline, setOffline] = useState(false);
  useEffect(() => { open.current = onOpen; });
  useEffect(() => {
    if (!place.current || !label.current) return;
    const source = new VectorSource(), text = label.current, ground = place.current;
    const name = new Overlay({ element: text, offset: [0, -12], positioning: "bottom-center", stopEvent: false });
    const map = groundOf(ground, [streetsOf(true, () => setOffline(true)), new VectorLayer({ source, style: STYLE })]);
    map.addOverlay(name);
    map.on("pointermove", event => {
      if (event.dragging) return;
      const under = map.getFeaturesAtPixel(event.pixel).map(feature => String(feature.get("title")));
      text.textContent = [...new Set(under)].join(" · ");
      name.setPosition(under.length ? event.coordinate : undefined);
      ground.style.cursor = under.length ? "pointer" : "";
    });
    map.on("singleclick", event => {
      const [first] = map.getFeaturesAtPixel(event.pixel);
      if (first) open.current(String(first.get("lotId")));
    });
    built.current = { map, source };
    return () => { map.setTarget(undefined); map.dispose(); built.current = null; };
  }, []);
  useEffect(() => {
    if (!built.current) return;
    const { map, source } = built.current;
    source.clear(true);
    source.addFeatures(lots.flatMap(({ lotId, title, outline }) => {
      // a hole between photos is a ring too: each is filled by itself, faintly, and it does not matter
      const shapes = outline.map(ring => ring.length > 3 ? new Polygon([ring]) : new MultiLineString([ring]));
      return shapes.map(shape => new Feature({ lotId, title, geometry: shape.transform("EPSG:4326", "EPSG:3857") }));
    }));
    const extent = source.getExtent();
    if (extent && !isEmpty(extent)) map.getView().fit(extent, { padding: [50, 60, 40, 60], maxZoom: 11 });
  }, [lots]);
  return (
    <section className="map" aria-label={t("past.map")}>
      <div className="ground" ref={place} />
      <div className="label" ref={label} />
      {offline && <p className="note" role="status">{t("map.offline")}</p>}
    </section>
  );
}
