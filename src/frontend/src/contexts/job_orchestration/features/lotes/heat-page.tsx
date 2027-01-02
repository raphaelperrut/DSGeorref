import { useEffect, useState } from "react";
import { call, Link, Notice, options, refusal, t, Title, Waiting } from "../../../operator_experience/contracts/frontend-shell/screens";
import { getLotsLotid, getLotsLotidResult, getProjectsProjectid } from "../../../operator_experience/contracts/openapi/generated/sdk.gen";

/** Where each photo of a lot fits worse and where it was stretched: the very page that goes with
 *  the files, so the screen and the delivery never say different things (EPIC-038, ADR-094). */
export function HeatPage({ lotId }: { lotId: string }) {
  const [shown, setShown] = useState<{ lot: string; project: string; there: boolean } | null>(null);
  const [said, setSaid] = useState("");
  useEffect(() => {
    const path = { lotId };
    async function look() {
      const [{ data: lot }, { data: result }] = await Promise.all([call(getLotsLotid({ ...options(), path })), call(getLotsLotidResult({ ...options(), path }))]);
      const { data: project } = await call(getProjectsProjectid({ ...options(), path: { projectId: lot.projectId } }));
      setShown({ lot: lot.name, project: project.name, there: result?.heatMap ?? false });
    }
    look().catch((error: unknown) => setSaid(refusal(error).text));
  }, [lotId]);
  if (!shown) return <main className="page narrow"><Notice>{said}</Notice>{!said && <Waiting />}</main>;
  return (
    <>
      <div className="over-all"><div><span className="muted">{shown.project}</span><Title>{t("heat.title", { lot: shown.lot })}</Title></div>
        <Link to={`/lotes/${lotId}`} className="button">{t("heat.leave")}</Link></div>
      {shown.there ? <main className="heat"><iframe title={t("heat.title", { lot: shown.lot })} sandbox="allow-scripts" src={`${options().baseUrl}/lots/${lotId}/heat-map`} /></main>
        : <main className="page narrow"><p>{t("heat.none")}</p></main>}
    </>
  );
}
