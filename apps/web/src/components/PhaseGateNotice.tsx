interface PhaseGateNoticeProps {
  title: string;
  phase: string;
  description: string;
  items: string[];
}

export function PhaseGateNotice({
  title,
  phase,
  description,
  items,
}: PhaseGateNoticeProps) {
  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <div className="flex items-center justify-between border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
        <span className="rounded border border-border bg-elevated px-2.5 py-1 font-mono text-xs text-accent">
          {phase}
        </span>
      </div>

      <div className="rounded-lg border border-border bg-surface p-5">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-muted">
          Planned Blueprint Capabilities
        </h2>
        <ul className="mt-3 space-y-2 text-sm text-ink">
          {items.map((item) => (
            <li key={item} className="flex items-start gap-2">
              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
              <span>{item}</span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
