import { useEffect, useRef, useState } from "react";
import OlMap from "ol/Map";
import View from "ol/View";
import Overlay from "ol/Overlay";
import Feature from "ol/Feature";
import Polygon from "ol/geom/Polygon";
import ImageTile from "ol/ImageTile";
import Attribution from "ol/control/Attribution";
import Zoom from "ol/control/Zoom";
import { isEmpty } from "ol/extent";
import ImageLayer from "ol/layer/Image";
import TileLayer from "ol/layer/Tile";
import VectorLayer from "ol/layer/Vector";
import ImageStatic from "ol/source/ImageStatic";
import OSM from "ol/source/OSM";
import VectorSource from "ol/source/Vector";
import { Fill, Stroke, Style } from "ol/style";
import "ol/ol.css";
import { Button, options, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotMap as Found } from "../../../operator_experience/contracts/openapi/generated";

const WHITE = new Style({ stroke: new Stroke({ color: "rgb(255 255 255 / 80%)", width: 5 }) });
const PLACED = [WHITE, new Style({ stroke: new Stroke({ color: "#00786e", width: 2.5 }), fill: new Fill({ color: "rgb(0 120 110 / 6%)" }) })];
const PROBABLE = [WHITE, new Style({ stroke: new Stroke({ color: "#8a4d08", width: 2.5, lineDash: [8, 6] }), fill: new Fill({ color: "rgb(138 77 8 / 3%)" }) })];
const styleOf = (feature: { get: (key: string) => unknown }) => feature.get("state") === "georeferenced" ? PLACED : PROBABLE;

/** Everything of the map that lives outside of React; made once for each lot opened. */
function build(place: HTMLDivElement, label: HTMLDivElement, offline: () => void) {
  const photos = new VectorSource<Feature<Polygon>>();
  const image = new ImageLayer<ImageStatic>();
  const streets = new TileLayer({ visible: false, source: new OSM({ tileLoadFunction: (tile, address) => {
    const picture = (tile as ImageTile).getImage() as HTMLImageElement;
    picture.referrerPolicy = "origin"; // whose map it is asks to know which site uses it
    picture.src = address;
  } }) });
  streets.getSource()?.on("tileloaderror", offline);
  const name = new Overlay({ element: label, offset: [0, -12], positioning: "bottom-center", stopEvent: false });
  const map = new OlMap({ target: place, layers: [image, streets, new VectorLayer({ source: photos, style: styleOf })], overlays: [name],
    controls: [new Zoom({ zoomInTipLabel: t("map.closer"), zoomOutTipLabel: t("map.farther") }), new Attribution({ collapsible: false })],
    view: new View({ center: [-5_900_000, -1_700_000], zoom: 4, maxZoom: 18 }) });
  map.on(["pointermove", "click"] as never, ((event: { pixel: number[]; coordinate: number[]; dragging?: boolean }) => {
    if (event.dragging) return;
    const under = map.getFeaturesAtPixel(event.pixel).map(feature => String(feature.get("name")));
    label.textContent = under.length > 3 ? t("map.many", { names: under.slice(0, 3).join(", "), more: String(under.length - 3) }) : under.join(", ");
    name.setPosition(under.length ? event.coordinate : undefined);
  }) as never);
  return { map, photos, image, streets };
}
type Built = ReturnType<typeof build>;

export default function LotMap({ lotId, found }: { lotId: string; found: Found }) {
  const place = useRef<HTMLDivElement>(null), label = useRef<HTMLDivElement>(null), built = useRef<Built | null>(null);
  const [streets, setStreets] = useState(false);
  const [offline, setOffline] = useState(false);
  const { photos, image, imageComing } = found;
  useEffect(() => {
    if (!place.current || !label.current) return;
    const made = built.current = build(place.current, label.current, () => setOffline(true));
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
    if (!before && extent && !isEmpty(extent)) made.map.getView().fit(extent, { padding: [90, 50, 60, 50], maxZoom: 16 });
  }, [photos, lotId]);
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
  const note = streets ? offline && t("map.offline") : !image && photos.length > 0 && t(imageComing ? "map.coming" : "map.none");
  return (
    <section className={photos.length ? "map" : "map bare"} aria-label={t("map.title")}>
      <div className="ground" ref={place} />
      <div className="label" ref={label} />
      {photos.length === 0 ? <p className="note middle">{t("map.empty")}</p> : (
        <div className="legend">
          {placed > 0 && <span><i className="key placed" />{t("map.placed", { n: String(placed) })}</span>}
          {probable > 0 && <span><i className="key probable" />{t("map.probable", { n: String(probable) })}</span>}
        </div>
      )}
      {photos.length > 0 && <Button onClick={() => setStreets(now => !now)}>{t(streets ? "map.satellite" : "map.streets")}</Button>}
      {note && <p className="note" role="status">{note}</p>}
    </section>
  );
}
