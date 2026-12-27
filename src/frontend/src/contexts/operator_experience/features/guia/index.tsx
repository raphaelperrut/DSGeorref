import { Link, t, Title } from "../../contracts/frontend-shell/screens";
import { Guide, topicOf } from "./guide";
import { Practice } from "./practice";

/** `/guia`, `/guia/<subject>` and `/guia/praticar`. */
export default function Learn({ place }: { place: string | undefined }) {
  if (place === "praticar") return <Practice />;
  const topic = topicOf(place);
  return topic ? <Guide topic={topic} />
    : <main className="page narrow"><Title>{t("app.missing")}</Title><p><Link to="/guia">{t("guide.title")}</Link></p></main>;
}
