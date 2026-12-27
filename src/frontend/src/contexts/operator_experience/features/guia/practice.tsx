import { useEffect, useRef, useState } from "react";
import { Button, language, Link, t, Title } from "../../contracts/frontend-shell/screens";
import { guides } from "./content";
import { PLACES, Scene } from "./scene";

/** The review with made-up photos: the same controls, nothing goes to the server, and each answer is explained. */
export function Practice() {
  const { cases } = guides[language];
  const [at, setAt] = useState(0);
  const [answers, setAnswers] = useState<boolean[]>([]);
  const [opacity, setOpacity] = useState(60);
  const one = cases[at], place = PLACES[at], answer = answers[at], right = answers.filter((each, k) => each === cases[k]?.good).length;
  const onward = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (answer !== undefined) onward.current?.focus(); }, [answer]);
  const next = () => { setAt(at + 1); setOpacity(60); };
  return (
    <>
      <div className="over-all"><div><span className="muted">{t("guide.example")}</span><Title>{t("guide.practice")}</Title></div>
        <Link to="/guia/revisao" className="button">{t("guide.back")}</Link></div>
      <main className="reviewing example">
        {one && place ? (
          <>
            <div className="map drawn"><Scene place={place} opacity={opacity / 100} label={t("guide.drawing", { n: String(at + 1) })} /></div>
            <div className="decide">
              <div className="which"><small>{t("guide.photo", { n: String(at + 1), total: String(cases.length) })}</small>
                <div role="status">{answer === undefined ? <p>{t(one.doubt)}</p>
                  : <p><b className={answer === one.good ? "found" : "lean"}>{t(answer === one.good ? "guide.right" : one.good ? "guide.should_approve" : "guide.should_refuse")}</b> {one.why}</p>}</div></div>
              <label className="slide"><span>{t("review.satellite")}</span>
                <input type="range" min={0} max={100} value={opacity} aria-label={t("review.slide")} onChange={event => setOpacity(Number(event.target.value))} />
                <span>{t("review.photo")}</span></label>
              <div className="actions">{answer === undefined
                ? <><Button danger onClick={() => setAnswers([...answers, false])}>{t("review.refuse")}</Button><Button main onClick={() => setAnswers([...answers, true])}>{t("review.approve")}</Button></>
                : <Button main ref={onward} onClick={next}>{t(at + 1 < cases.length ? "guide.next_photo" : "guide.finish")}</Button>}</div>
            </div>
          </>
        ) : (
          <section className="card ended">
            <h2>{t("guide.score", { right: String(right), total: String(cases.length) })}</h2>
            <p className="muted">{t("guide.nothing_saved")}</p>
            <div className="actions"><Button onClick={() => { setAnswers([]); setAt(0); setOpacity(60); }}>{t("guide.again")}</Button>
              <Link to="/guia/revisao" className="button main">{t("guide.back")}</Link></div>
          </section>)}
      </main>
    </>
  );
}
