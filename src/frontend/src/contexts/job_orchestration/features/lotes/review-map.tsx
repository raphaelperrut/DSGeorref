import { useEffect, useRef } from "react";
import { transformExtent } from "ol/proj";
import ImageLayer from "ol/layer/Image";
import ImageStatic from "ol/source/ImageStatic";
import type OlMap from "ol/Map";
import { options, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotMap as Found, ReviewGround } from "../../../operator_experience/contracts/openapi/generated";
import { boxOf, groundOf } from "./lot-map";

type Built = { map: OlMap; wide: ImageLayer<ImageStatic>; near: ImageLayer<ImageStatic>; photo: ImageLayer<ImageStatic> };
const still = (url: string, imageExtent: number[]) => new ImageStatic({ projection: "EPSG:3857", imageExtent, url });

/** One photo over the satellite image of the same ground, as much of it as the slider asks. */
export default function ReviewMap({ lotId, name, found, ground, opacity }:
  { lotId: string; name: string; found: Found; ground: ReviewGround | null; opacity: number }) {
  const place = useRef<HTMLDivElement>(null), built = useRef<Built | null>(null);
  const outline = found.photos.find(photo => photo.name === name)?.outline;
  const box = outline && transformExtent(boxOf(outline), "EPSG:4326", "EPSG:3857").join();
  const address = `${options().baseUrl}/lots/${lotId}`, query = `name=${encodeURIComponent(name)}`;
  useEffect(() => {
    if (!place.current) return;
    const [wide, near, photo] = [new ImageLayer<ImageStatic>(), new ImageLayer<ImageStatic>(), new ImageLayer<ImageStatic>()];
    const map = groundOf(place.current, [wide, near, photo]);
    if (found.image) wide.setSource(still(`${address}/map-image?source=${found.image.source}&version=${found.image.version}`, found.image.extent));
    built.current = { map, wide, near, photo };
    return () => { map.setTarget(undefined); map.dispose(); built.current = null; };
  }, [lotId]);
  // A layer keeps drawing its last image until the next one arrives: each photo has new layers, so
  // that nobody decides on one photo while looking at the one before.
  useEffect(() => {
    if (!built.current || !box) return;
    const extent = box.split(",").map(Number), photo = new ImageLayer<ImageStatic>({ source: still(`${address}/photo-image?${query}&large=true`, extent) });
    built.current.map.getLayers().setAt(2, photo);
    built.current.photo = photo;
    built.current.map.getView().fit(extent, { padding: [30, 30, 150, 30], maxZoom: 18 });
  }, [lotId, name, box]);
  const { version } = ground?.image ?? {}, extent = ground?.image?.extent.join();
  useEffect(() => {
    if (!built.current) return;
    const near = new ImageLayer<ImageStatic>(extent ? { source: still(`${address}/review-image?${query}&version=${version}`, extent.split(",").map(Number)) } : {});
    built.current.map.getLayers().setAt(1, near);
    built.current.near = near;
  }, [lotId, name, version, extent]);
  useEffect(() => { built.current?.photo.setOpacity(opacity); }, [opacity, lotId, name, box]);
  return (
    <section className="map" aria-label={t("map.title")}>
      <div className="ground" ref={place} />
      {ground?.imageComing && <p className="note corner" role="status">{t(found.image ? "map.sharper" : "map.coming")}</p>}
    </section>
  );
}
