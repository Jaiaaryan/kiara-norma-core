import Link from "next/link";
import type { ReactNode } from "react";

export function BenchPage({ title, description, sections, children }: {
  title: string;
  description: string;
  sections: readonly (readonly [string, string])[];
  children: ReactNode;
}) {
  return (
    <article className="bench-page px-corners">
      <header className="bench-page-header">
        <h1 className="t-title">{title}</h1>
        <p>{description}</p>
      </header>
      <div className="bench-page-layout">
        <nav className="bench-page-index" aria-label="On this page">
          <div className="t-group">On this page</div>
          {sections.map(([id, label]) => <Link href={`#${id}`} key={id}>{label}</Link>)}
        </nav>
        <div className="bench-page-content">{children}</div>
      </div>
    </article>
  );
}
