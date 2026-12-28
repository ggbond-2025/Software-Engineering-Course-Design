import React from "react";

export function Examples({ title, hint, children }) {
  return <section className="life-examples" aria-label={title}>
    <header><h2>{title}</h2><span>{hint}</span></header>
    <div className="example-grid">{children}</div>
  </section>;
}

export function Example({ icon: Icon, title, detail, action, disabled, onClick, children }) {
  return <article>
    <h3><Icon size={18} aria-hidden="true" />{title}</h3>
    <p>{detail}</p>
    {children}
    <button type="button" disabled={disabled} aria-label={action + " · " + title} onClick={onClick}>{action}</button>
  </article>;
}
