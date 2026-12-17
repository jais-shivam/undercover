import type { ButtonHTMLAttributes, ReactNode, TdHTMLAttributes } from "react";
import type { StatusTone } from "./status";

export function PageHeader({
  title,
  intro,
}: {
  readonly title: string;
  readonly intro?: ReactNode;
}) {
  return (
    <header className="page-header">
      <h1>{title}</h1>
      {intro && <p className="page-intro">{intro}</p>}
    </header>
  );
}

type ButtonVariant = "primary" | "secondary" | "danger";

const buttonClasses: Record<ButtonVariant, string> = {
  primary: "btn btn-primary",
  secondary: "btn btn-secondary",
  danger: "btn btn-danger",
};

export function Button({
  variant = "secondary",
  className,
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  readonly variant?: ButtonVariant;
}) {
  return (
    <button
      type={type}
      className={[buttonClasses[variant], className].filter(Boolean).join(" ")}
      {...props}
    />
  );
}

export function StatusLabel({
  label,
  tone = "neutral",
  dot = false,
  className,
}: {
  readonly label: string;
  readonly tone?: StatusTone;
  readonly dot?: boolean;
  readonly className?: string;
}) {
  return (
    <span
      className={[
        "status-label",
        "tone-" + tone,
        dot ? "with-dot" : "",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      {label}
    </span>
  );
}

type StateKind = "loading" | "empty" | "error";

function StatePanel({
  kind,
  title,
  children,
  action,
  inline = false,
  className,
  ariaLabel,
}: {
  readonly kind: StateKind;
  readonly title?: string;
  readonly children?: ReactNode;
  readonly action?: ReactNode;
  readonly inline?: boolean;
  readonly className?: string;
  readonly ariaLabel?: string;
}) {
  const classes = [
    inline ? "state-inline" : "panel state-panel",
    "state-" + kind,
    className,
  ]
    .filter(Boolean)
    .join(" ");
  const props = {
    className: classes,
    role: kind === "error" ? "alert" : undefined,
    "aria-live": kind === "loading" ? "polite" : undefined,
    "aria-label": ariaLabel,
  } as const;
  const content = (
    <>
      {title &&
        (inline ? (
          <strong className="state-title">{title}</strong>
        ) : (
          <h2 className="state-title">{title}</h2>
        ))}
      {children && <div className="state-copy">{children}</div>}
      {action && <div className="state-action">{action}</div>}
    </>
  );
  return inline ? (
    <div {...props}>{content}</div>
  ) : (
    <section {...props}>{content}</section>
  );
}

interface ContentStateProps {
  readonly title?: string;
  readonly children?: ReactNode;
  readonly action?: ReactNode;
  readonly inline?: boolean;
  readonly className?: string;
  readonly ariaLabel?: string;
}

export function LoadingState({
  label,
  inline,
  className,
  ariaLabel,
}: ContentStateProps & { readonly label: string }) {
  return (
    <StatePanel
      kind="loading"
      inline={inline}
      className={className}
      ariaLabel={ariaLabel}
    >
      <span>{label}</span>
    </StatePanel>
  );
}

export function EmptyState(props: ContentStateProps) {
  return <StatePanel kind="empty" {...props} />;
}

export function ErrorState(props: ContentStateProps) {
  return <StatePanel kind="error" {...props} />;
}

export function InlineNotice({
  children,
  action,
  className,
}: {
  readonly children: ReactNode;
  readonly action?: ReactNode;
  readonly className?: string;
}) {
  return (
    <div
      className={["inline-notice", className].filter(Boolean).join(" ")}
      role="alert"
    >
      <span>{children}</span>
      {action}
    </div>
  );
}

export function TableWrap({
  children,
  className,
}: {
  readonly children: ReactNode;
  readonly className?: string;
}) {
  return (
    <div className={["table-wrap", className].filter(Boolean).join(" ")}>
      {children}
    </div>
  );
}

export function NumericHeader({ children }: { readonly children: ReactNode }) {
  return <th className="numeric">{children}</th>;
}

export function NumericCell({
  children,
  className,
  ...props
}: Readonly<TdHTMLAttributes<HTMLTableCellElement>>) {
  return (
    <td className={["numeric", className].filter(Boolean).join(" ")} {...props}>
      {children}
    </td>
  );
}
