"use client";
import { SHOWCASE, STEPS, usePresentation } from "@/lib/presentation";

export function Accent({ text }: { text: string }) {
  return <>{text.split("*").map((part, i) => (i % 2 ? <em key={i}>{part}</em> : part))}</>;
}

function Showcase() {
  const board = usePresentation((s) => s.board);
  const b = SHOWCASE[board];
  return (
    <>
      <div className="pz-kicker">
        <span>Any board, any test</span>
        <span className="pz-count">{board + 1} / {SHOWCASE.length}</span>
      </div>
      <div key={board} className="pz-swap">
        <h1 className="pz-title">{b.name}</h1>
        <p className="pz-sub"><span className="pz-ok">✓</span> <Accent text={b.test} /></p>
      </div>
      <div className="pz-bar" aria-hidden="true">
        {SHOWCASE.map((s, i) => <i key={s.board} className={i < board ? "done" : i === board ? "on" : ""} />)}
      </div>
    </>
  );
}

export function StepWindow({ step }: { step: number }) {
  const def = STEPS[step];
  const error = usePresentation((s) => s.error);
  const title = def.id === "title";
  return (
    <section className={`pz-win ${title ? "hero" : ""}`}>
      <div className="pz-card px-corners">
        {error ? (
          <h1 className="pz-title">Bench <em>unavailable</em></h1>
        ) : def.showcase ? (
          <Showcase />
        ) : (
          <>
            {def.kicker && <div className="pz-kicker"><span>{def.kicker}</span></div>}
            <h1 className="pz-title"><Accent text={def.title} /></h1>
            {def.sub && <p className="pz-sub">{def.sub}</p>}
          </>
        )}
      </div>
    </section>
  );
}
