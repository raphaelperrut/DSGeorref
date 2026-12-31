import { useEffect, useRef, useState } from "react";
import Overlay from "ol/Overlay";
import Feature from "ol/Feature";
import Polygon from "ol/geom/Polygon";
import OlMap from "ol/Map";
import View from "ol/View";
import type ImageTile from "ol/ImageTile";
import Attribution from "ol/control/Attribution";
import Zoom from "ol/control/Zoom";
import type BaseLayer from "ol/layer/Base";
import TileLayer from "ol/layer/Tile";
import OSM from "ol/source/OSM";
import "ol/ol.css";
import Collection from "ol/Collection";
import { extend, isEmpty } from "ol/extent";
import { fromExtent } from "ol/geom/Polygon";
import LayerGroup from "ol/layer/Group";
import { transformExtent } from "ol/proj";
import ImageLayer from "ol/layer/Image";
import VectorLayer from "ol/layer/Vector";
import ImageStatic from "ol/source/ImageStatic";
import VectorSource from "ol/source/Vector";
import { Fill, Stroke, Style } from "ol/style";
import { Button, options, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotMap as Found } from "../../../operator_experience/contracts/openapi/generated";

/** The map of the streets, which comes from the internet to the browser of who looks. */
export function streetsOf(visible: boolean, offline: () => void) {
  const streets = new TileLayer({ visible, source: new OSM({ tileLoadFunction: (tile, address) => {
    const picture = (tile as ImageTile).getImage() as HTMLImageElement;
    picture.referrerPolicy = "origin"; // whose map it is asks to know which site uses it
    picture.src = address;
  } }) });
  streets.getSource()?.on("tileloaderror", offline);
  return streets;
}
export function groundOf(target: HTMLDivElement, layers: BaseLayer[]) {
  return new OlMap({ target, layers,
    controls: [new Zoom({ zoomInTipLabel: t("map.closer"), zoomOutTipLabel: t("map.farther") }), new Attribution({ collapsible: false })],
    view: new View({ center: [-5_900_000, -1_700_000], zoom: 4, maxZoom: 18 }) });
}

const WHITE = new Style({ stroke: new Stroke({ color: "rgb(255 255 255 / 80%)", width: 5 }) });
const PLACED = [WHITE, new Style({ stroke: new Stroke({ color: "#00786e", width: 2.5 }), fill: new Fill({ color: "rgb(0 120 110 / 6%)" }) })];
const PROBABLE = [WHITE, new Style({ stroke: new Stroke({ color: "#8a4d08", width: 2.5, lineDash: [8, 6] }), fill: new Fill({ color: "rgb(138 77 8 / 3%)" }) })];
const styleOf = (feature: { get: (key: string) => unknown }) => feature.get("state") === "georeferenced" ? PLACED : PROBABLE;

const READY = new Stroke({ color: "#ffffff", width: 2 }), REVIEW = new Stroke({ color: "#ffb35c", width: 3.5, lineDash: [10, 5] }),
  REFUSED = new Stroke({ color: "#ff9d92", width: 2.5, lineDash: [2, 5] });
const DARK = new Style({ stroke: new Stroke({ color: "rgb(11 42 51 / 75%)", width: 5 }) });
const LIGHT = new Fill({ color: "rgb(255 255 255 / 1%)" }), OVER = [
  new Style({ stroke: new Stroke({ color: "#ffffff", width: 8 }), zIndex: 9 }),
  new Style({ stroke: new Stroke({ color: "#0b2a33", width: 4.5 }), fill: new Fill({ color: "rgb(255 255 255 / 1%)" }), zIndex: 9 })];
const DELIVERED = { ready: [DARK, new Style({ stroke: READY, fill: LIGHT })], review: [DARK, new Style({ stroke: REVIEW, fill: LIGHT })], refused: [DARK, new Style({ stroke: REFUSED, fill: LIGHT })] };
const AREA = [new Style({ stroke: new Stroke({ color: "rgb(255 255 255 / 80%)", width: 5 }) }), new Style({ stroke: new Stroke({ color: "#2457a6", width: 2.5 }), fill: new Fill({ color: "rgb(36 87 166 / 8%)" }) })];
/** The box around the outline of a photo is the one of its GeoTIFF, and of its picture. */
export function boxOf(outline: number[][]): [number, number, number, number] {
  const x = outline.map(([east = 0]) => east), y = outline.map(([, north = 0]) => north);
  return [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)];
}
type Kinds = ReadonlyMap<string, "ready" | "review" | "refused" | "none">;
type Told = { kinds: Kinds | undefined; chosen: string | undefined; onChoose: ((name: string) => void) | undefined };
function styleIn({ kinds, chosen }: Told) {
  return (feature: { get: (key: string) => unknown }) => {
    const name = String(feature.get("name")), kind = kinds?.get(name);
    return !kinds || !kind || kind === "none" ? styleOf(feature) : name === chosen ? OVER : DELIVERED[kind];
  };
}

/** Everything of the map that lives outside of React; made once for each lot opened. */
function build(place: HTMLDivElement, label: HTMLDivElement, offline: () => void, told: { current: Told }) {
  const photos = new VectorSource<Feature<Polygon>>();
  const image = new ImageLayer<ImageStatic>(), streets = streetsOf(false, offline);
  const name = new Overlay({ element: label, offset: [0, -12], positioning: "bottom-center", stopEvent: false });
  const shapes = new VectorLayer({ source: photos, style: styleOf });
  const pictures = new LayerGroup(), near = new VectorSource();
  const map = groundOf(place, [image, streets, pictures, new VectorLayer({ source: near, style: AREA }), shapes]);
  map.addOverlay(name);
  map.on(["pointermove", "click"] as never, ((event: { type: string; pixel: number[]; coordinate: number[]; dragging?: boolean }) => {
    if (event.dragging) return;
    const under = map.getFeaturesAtPixel(event.pixel).map(feature => feature.get("name") as string | undefined)
      .filter(found => found !== undefined); // the area of the search has no name
    label.textContent = under.length > 3 ? t("map.many", { names: under.slice(0, 3).join(", "), more: String(under.length - 3) }) : under.join(", ");
    name.setPosition(under.length ? event.coordinate : undefined);
    const { chosen, onChoose } = told.current; // where photos overlap, each click takes the next one
    const next = under[(under.indexOf(chosen ?? "") + 1) % under.length];
    if (event.type === "click" && next) onChoose?.(next);
  }) as never);
  return { map, photos, image, streets, shapes, pictures, near };
}
type Built = ReturnType<typeof build>;

type Given = { lotId: string; found: Found; kinds?: Kinds; chosen?: string; onChoose?: (name: string) => void; arriving?: boolean; searching?: boolean; gone?: boolean };
/** The photos of a lot on the ground. With `kinds`, those of its result, one of them chosen;
 *  `gone`, when the folder of its images is not there any more. */
export default function LotMap({ lotId, found, kinds, chosen, onChoose, arriving, searching, gone }: Given) {
  const told = useRef<Told>({ kinds, chosen, onChoose });
  const place = useRef<HTMLDivElement>(null), label = useRef<HTMLDivElement>(null), built = useRef<Built | null>(null);
  const [streets, setStreets] = useState(gone ?? false);
  const [offline, setOffline] = useState(false);
  const [clear, setClear] = useState(false);
  const { photos, image, imageComing } = found;
  const area = searching ? found.area?.join() : undefined; // only while the images are looked for
  useEffect(() => {
    if (!place.current || !label.current) return;
    const made = built.current = build(place.current, label.current, () => setOffline(true), told);
    return () => { made.map.setTarget(undefined); made.map.dispose(); built.current = null; };
  }, [lotId]);
  useEffect(() => {
    const made = built.current;
    if (!made) return;
    const before = made.photos.getFeatures().length;
    made.photos.clear(true);
    // the ones already georeferenced lie over the ones that are only probable
    const inOrder = [...photos].sort((a, b) => Number(a.state === "georeferenced") - Number(b.state === "georeferenced"));
    made.photos.addFeatures(inOrder.map(({ name, state, outline }) =>
      new Feature({ name, state, geometry: new Polygon([outline]).transform("EPSG:4326", "EPSG:3857") as Polygon })));
    const extent = made.photos.getExtent();
    if (!before && extent && !isEmpty(extent)) {
      const all = area ? extend([...extent], transformExtent(area.split(",").map(Number), "EPSG:4326", "EPSG:3857")) : extent;
      const slow = arriving && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      made.map.getView().fit(all, { padding: [90, kinds && window.innerWidth > 1100 ? 410 : 50, 60, 50], maxZoom: 16, duration: slow ? 1800 : 0 });
    }
  }, [photos, lotId]);
  useEffect(() => {
    const near = built.current?.near;
    near?.clear(true);
    if (area) near?.addFeature(new Feature(fromExtent(transformExtent(area.split(",").map(Number), "EPSG:4326", "EPSG:3857"))));
  }, [area, lotId]);
  useEffect(() => {
    // the ones to review go under the ones that are ready
    const seen = gone ? [] : photos.filter(({ name }) => ["ready", "review"].includes(kinds?.get(name) ?? ""))
      .sort((a, b) => (kinds?.get(b.name) ?? "").localeCompare(kinds?.get(a.name) ?? ""));
    built.current?.pictures.setLayers(new Collection(seen.map(({ name, outline }) => new ImageLayer({ source: new ImageStatic({
      projection: "EPSG:3857", imageExtent: transformExtent(boxOf(outline), "EPSG:4326", "EPSG:3857"),
      url: `${options().baseUrl}/lots/${lotId}/photo-image?name=${encodeURIComponent(name)}` }) }))));
  }, [photos, kinds, lotId, gone]);
  useEffect(() => { built.current?.pictures.setVisible(!clear); }, [clear, lotId]);
  useEffect(() => {
    told.current = { kinds, chosen, onChoose };
    built.current?.shapes.setStyle(styleIn(told.current));
  }, [kinds, chosen, onChoose, lotId]);
  const { source, version } = image ?? {}, extent = image?.extent.join();
  useEffect(() => {
    if (!built.current || !source || !extent) return;
    built.current.image.setSource(new ImageStatic({ projection: "EPSG:3857", imageExtent: extent.split(",").map(Number),
      url: `${options().baseUrl}/lots/${lotId}/map-image?source=${source}&version=${version}` }));
  }, [lotId, source, version, extent]);
  useEffect(() => {
    setOffline(false);
    built.current?.streets.setVisible(streets); built.current?.image.setVisible(!streets);
  }, [streets, lotId]);
  const placed = photos.filter(photo => photo.state === "georeferenced").length, probable = photos.length - placed;
  const kind = (which: string) => photos.filter(photo => kinds?.get(photo.name) === which).length;
  const legend = (kinds ? [["ready", kind("ready")], ["review", kind("review")], ["refused", kind("refused")], ["probable", photos.length - kind("ready") - kind("review") - kind("refused")]] as const
    : [["placed", placed], ["probable", probable]] as const).filter(([, n]) => n);
  const note = streets ? offline && t("map.offline") : !image && photos.length > 0 && t(imageComing ? "map.coming" : "map.none");
  return (
    <section className={photos.length ? "map" : "map bare"} aria-label={t("map.title")}>
      <div className="ground" ref={place} />
      <div className="label" ref={label} />
      {photos.length === 0 ? <p className="note middle">{t("map.empty")}</p> : (
        <div className="legend">
          {area && <span><i className="key area" />{t("map.area")}</span>}
          {legend.map(([key, n]) => <span key={key}><i className={`key ${key}`} />{t(`map.${key}`, { n: String(n) })}</span>)}
        </div>
      )}
      {photos.length > 0 && <div className="layers">
        {kinds && !gone && <Button onClick={() => setClear(now => !now)}>{t(clear ? "map.photos" : "map.outlines")}</Button>}
        {(!gone || image) && <Button onClick={() => setStreets(now => !now)}>{t(streets ? "map.satellite" : "map.streets")}</Button>}</div>}
      {note && <p className="note" role="status">{note}</p>}
    </section>
  );
}
