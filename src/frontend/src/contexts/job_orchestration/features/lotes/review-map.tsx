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
  useEffect(() => {
    if (!built.current || !box) return;
    const extent = box.split(",").map(Number);
    built.current.photo.setSource(still(`${address}/photo-image?${query}&large=true`, extent));
    built.current.map.getView().fit(extent, { padding: [30, 30, 150, 30], maxZoom: 18 });
  }, [lotId, name, box]);
  const { version } = ground?.image ?? {}, extent = ground?.image?.extent.join();
  useEffect(() => {
    built.current?.near.setSource(extent ? still(`${address}/review-image?${query}&version=${version}`, extent.split(",").map(Number)) : null);
  }, [lotId, name, version, extent]);
  useEffect(() => { built.current?.photo.setOpacity(opacity); }, [opacity, lotId]);
  return (
    <section className="map" aria-label={t("map.title")}>
      <div className="ground" ref={place} />
      {ground?.imageComing && <p className="note high" role="status">{t("map.coming")}</p>}
    </section>
  );
}
