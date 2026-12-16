import type { ConfigurationChanges, DiffChanges } from "./claims";

function includesModel(changes: DiffChanges): changes is ConfigurationChanges {
  return "model" in changes;
}

export function ChangesDiff({
  title,
  changes,
}: {
  readonly title?: string;
  readonly changes: DiffChanges;
}) {
  return (
    <div className="diff">
      {title && <h3>{title}</h3>}
      {includesModel(changes) && (
        <p className="diff-summary">
          Model <code>{changes.model.from}</code> to{" "}
          <code>{changes.model.to}</code>; reasoning effort{" "}
          <code>{changes.reasoning_effort.from}</code> to{" "}
          <code>{changes.reasoning_effort.to}</code>.
        </p>
      )}
      {changes.instructions.length ? (
        <ul className="diff-lines" aria-label="Instruction changes">
          {changes.instructions.map((line, index) => (
            <li className={line.kind} key={line.kind + String(index)}>
              <span aria-hidden="true">
                {line.kind === "added" ? "+" : "−"}
              </span>{" "}
              {line.text}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No instruction text changed.</p>
      )}
    </div>
  );
}
