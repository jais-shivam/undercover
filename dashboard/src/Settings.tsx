import { useRef, useState } from "react";
import type { RefObject, SyntheticEvent } from "react";
import { useAuth } from "./authContext";
import { dateTime, money, readApi, useResource } from "./claims";
import type {
  BusinessSettings,
  ModelAllowance,
  SettingsHistoryEntry,
  SettingsResponse,
} from "./claims";
import { ConfirmDialog } from "./ConfirmDialog";
import { useTheme } from "./theme";
import type { Theme } from "./theme";
import {
  Button,
  ErrorState,
  InlineNotice,
  LoadingState,
  NumericCell,
  PageHeader,
  TableWrap,
} from "./ui";

function number(form: FormData, name: string) {
  return Number(form.get(name));
}

function submitted(form: FormData): BusinessSettings {
  return {
    payout_approval_limit: number(form, "payout_approval_limit"),
    objectives: {
      accuracy: number(form, "objective_accuracy"),
      grade: number(form, "objective_grade"),
    },
    noise: {
      accuracy: number(form, "noise_accuracy"),
      grade: number(form, "noise_grade"),
      model_cost_per_claim: number(form, "noise_model_cost_per_claim"),
      time_per_claim: number(form, "noise_time_per_claim"),
    },
    tolerance: {
      accuracy: number(form, "tolerance_accuracy"),
      grade: number(form, "tolerance_grade"),
      model_cost_per_claim: number(form, "tolerance_model_cost_per_claim"),
      time_per_claim: number(form, "tolerance_time_per_claim"),
    },
    round_limit: number(form, "round_limit"),
    improver_concurrency: number(form, "improver_concurrency"),
  };
}

interface FieldProps {
  readonly name: string;
  readonly label: string;
  readonly value: number;
  readonly disabled: boolean;
  readonly step?: string;
  readonly min?: string;
  readonly max?: string;
}

function Field({ name, label, value, disabled, step, min, max }: FieldProps) {
  return (
    <label>
      {label}
      <input
        name={name}
        type="number"
        step={step}
        min={min}
        max={max}
        defaultValue={value}
        disabled={disabled}
      />
    </label>
  );
}

function RateFields({
  kind,
  values,
  disabled,
}: {
  readonly kind: "noise" | "tolerance";
  readonly values: BusinessSettings["noise"];
  readonly disabled: boolean;
}) {
  return (
    <>
      {(
        ["accuracy", "grade", "model_cost_per_claim", "time_per_claim"] as const
      ).map((measure) => (
        <Field
          key={measure}
          name={kind + "_" + measure}
          label={measure.replaceAll("_", " ")}
          value={values[measure]}
          disabled={disabled}
          step="0.01"
          min="0"
        />
      ))}
    </>
  );
}

function SettingsForm({
  values,
  senior,
  formRef,
  saving,
  error,
  onSubmit,
}: {
  readonly values: BusinessSettings;
  readonly senior: boolean;
  readonly formRef: RefObject<HTMLFormElement | null>;
  readonly saving: boolean;
  readonly error: string;
  readonly onSubmit: (event: SyntheticEvent<HTMLFormElement>) => void;
}) {
  return (
    <form ref={formRef} className="settings-grid" onSubmit={onSubmit}>
      <section className="panel">
        <h2>Approval</h2>
        <Field
          name="payout_approval_limit"
          label="Payout approval limit"
          value={values.payout_approval_limit}
          disabled={!senior}
          step="0.01"
          min="0"
        />
      </section>
      <section className="panel">
        <h2>Objectives</h2>
        <Field
          name="objective_accuracy"
          label="Minimum held-out accuracy"
          value={values.objectives.accuracy}
          disabled={!senior}
          step="0.01"
          min="0"
          max="1"
        />
        <Field
          name="objective_grade"
          label="Minimum held-out grade"
          value={values.objectives.grade}
          disabled={!senior}
          step="0.01"
          min="0"
          max="3"
        />
        <Field
          name="round_limit"
          label="Round spending limit"
          value={values.round_limit}
          disabled={!senior}
          step="0.01"
          min="0"
        />
        <Field
          name="improver_concurrency"
          label="Improver concurrency"
          value={values.improver_concurrency}
          disabled={!senior}
          min="1"
          max="25"
        />
      </section>
      {(["noise", "tolerance"] as const).map((kind) => (
        <section className="panel" key={kind}>
          <h2>{kind === "noise" ? "Noise" : "Tolerance"}</h2>
          <RateFields kind={kind} values={values[kind]} disabled={!senior} />
        </section>
      ))}
      <div className="settings-actions">
        <Button variant="primary" type="submit" disabled={!senior || saving}>
          {saving ? "Saving…" : "Save settings"}
        </Button>
        {error && <InlineNotice>{error}</InlineNotice>}
      </div>
    </form>
  );
}

function Models({ models }: { readonly models: ModelAllowance[] }) {
  return (
    <section className="panel">
      <h2>Models allowed</h2>
      <ul className="model-list">
        {models.map((model) => (
          <li key={model.model}>
            <strong>{model.model}</strong>
            <span>{model.reasoning_efforts.join(", ")}</span>
            <span>
              ${model.input_price_per_million.toFixed(2)} in / $
              {model.output_price_per_million.toFixed(2)} out per million
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function History({ history }: { readonly history: SettingsHistoryEntry[] }) {
  return (
    <section className="panel">
      <h2>Settings history</h2>
      {history.length ? (
        <TableWrap>
          <table className="score-table">
            <thead>
              <tr>
                <th>Setting</th>
                <th className="numeric">Change</th>
                <th>Who</th>
                <th>When</th>
              </tr>
            </thead>
            <tbody>
              {history.map((entry) => (
                <tr key={entry.id}>
                  <td>{entry.key.replaceAll("_", " ")}</td>
                  <NumericCell>
                    {String(entry.old_value)} → {String(entry.new_value)}
                  </NumericCell>
                  <td>{entry.changed_by}</td>
                  <td>{dateTime(entry.changed_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      ) : (
        <p className="muted">
          No settings have changed since the seed. Save a change above to record
          it here.
        </p>
      )}
    </section>
  );
}

export function Settings() {
  const { handler } = useAuth();
  const resource = useResource<SettingsResponse>("settings");
  const form = useRef<HTMLFormElement>(null);
  const [confirming, setConfirming] = useState(false);
  const [pendingLimit, setPendingLimit] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const { theme, setTheme } = useTheme();
  const senior = handler?.can_approve_over_limit ?? false;

  async function save() {
    if (!form.current) return;
    setSaving(true);
    setError("");
    try {
      resource.refresh(
        await readApi<SettingsResponse>("settings", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(submitted(new FormData(form.current))),
        }),
      );
      setConfirming(false);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Settings were not saved.",
      );
      setConfirming(false);
    } finally {
      setSaving(false);
    }
  }

  function review(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (form.current)
      setPendingLimit(
        number(new FormData(form.current), "payout_approval_limit"),
      );
    setConfirming(true);
  }

  if (resource.error)
    return (
      <main className="workspace page-stack">
        <PageHeader
          title="Settings"
          intro="Review the business limits, improvement rules, and models the agent may use."
        />
        <ErrorState inline>Unable to load the settings.</ErrorState>
      </main>
    );
  if (!resource.value)
    return (
      <main className="workspace page-stack">
        <PageHeader
          title="Settings"
          intro="Review the business limits, improvement rules, and models the agent may use."
        />
        <LoadingState label="Loading settings…" />
      </main>
    );
  return (
    <main className="workspace settings-page page-stack">
      <PageHeader
        title="Settings"
        intro="Review the business limits, improvement rules, and models the agent may use."
      />
      {!senior && (
        <p className="permission-note">
          Only a senior handler can change these settings. You can still review
          them and choose your appearance.
        </p>
      )}
      <SettingsForm
        values={resource.value.values}
        senior={senior}
        formRef={form}
        saving={saving}
        error={error}
        onSubmit={review}
      />
      <Models models={resource.value.models} />
      <section className="panel appearance">
        <h2>Appearance</h2>
        <label>
          Theme
          <select
            value={theme}
            onChange={(event) => {
              setTheme(event.target.value as Theme);
            }}
          >
            <option value="system">System</option>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
        </label>
      </section>
      <History history={resource.value.history} />
      {confirming && (
        <ConfirmDialog
          title="Save settings?"
          confirmLabel="Confirm save"
          busy={saving}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            void save();
          }}
        >
          <p>
            The new approval limit is {money(pendingLimit)}. Existing decisions
            keep the limit they recorded.
          </p>
        </ConfirmDialog>
      )}
    </main>
  );
}
