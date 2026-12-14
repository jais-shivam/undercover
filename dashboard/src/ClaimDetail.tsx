import { useState } from "react";
import {
  dateTime,
  money,
  readApi,
  statuses,
  useResource,
  words,
} from "./claims";
import type { Claim, Handler } from "./claims";

function SignOffForm({
  claim,
  onSaved,
}: {
  readonly claim: Claim;
  readonly onSaved: (claim: Claim) => void;
}) {
  const handlers = useResource<Handler[]>("handlers");
  const [handler, setHandler] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  async function sign() {
    setBusy(true);
    setFailed(false);
    try {
      onSaved(
        await readApi<Claim>("claims/" + claim.claim_id + "/sign-off", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ handler_id: handler }),
        }),
      );
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }
  return (
    <div className="sign-form">
      <label>
        Signing handler
        <select
          value={handler}
          onChange={(e) => {
            setHandler(e.target.value);
          }}
        >
          <option value="">Choose a handler</option>
          {handlers.value
            ?.filter((h) => h.can_approve_over_limit)
            .map((h) => (
              <option key={h.handler_id} value={h.handler_id}>
                {h.name}
              </option>
            ))}
        </select>
      </label>
      <button
        type="button"
        className="primary"
        disabled={busy || !handler}
        onClick={() => {
          void sign();
        }}
      >
        Sign off payout
      </button>
      {handlers.error && (
        <button
          type="button"
          onClick={() => {
            handlers.refresh();
          }}
        >
          Retry loading handlers
        </button>
      )}
      {failed && (
        <p role="alert">Sign-off could not be saved. Please try again.</p>
      )}
    </div>
  );
}

function DecisionPanel({
  claim,
  onSaved,
}: {
  readonly claim: Claim;
  readonly onSaved: (claim: Claim) => void;
}) {
  const decision = claim.decision;
  if (!decision) return null;
  const evaluationCopy = Boolean(claim.source_claim_id);
  const title = { approve: "Approved", decline: "Declined", refer: "Referred" }[
    decision.outcome
  ];
  return (
    <section
      className="decision panel"
      aria-label="Claim decision"
      aria-live="polite"
    >
      <div className="section-top">
        <h3>{claim.payment ? "Paid" : title}</h3>
        {decision.outcome === "approve" && (
          <strong className="payout">{money(decision.payout)}</strong>
        )}
      </div>
      <p>{decision.rationale}</p>
      <p className="policy-ref">{decision.policy_section}</p>
      {claim.sign_off && (
        <p>
          <strong>Signed off by {claim.sign_off.handler}</strong> ·{" "}
          <time dateTime={claim.sign_off.signed_at}>
            {dateTime(claim.sign_off.signed_at)}
          </time>
        </p>
      )}
      {claim.payment && (
        <p className="muted">
          Payment recorded {dateTime(claim.payment.paid_at)}
        </p>
      )}
      {claim.status === "waiting_for_sign_off" && !evaluationCopy && (
        <SignOffForm claim={claim} onSaved={onSaved} />
      )}
      {evaluationCopy && (
        <p className="muted">
          This is an evaluation copy. A held payout counts as finished and it
          cannot be signed off.
        </p>
      )}
    </section>
  );
}

export function ClaimDetail({
  id,
  onChange,
}: {
  readonly id: string;
  readonly onChange: () => void;
}) {
  const {
    value: claim,
    error,
    refresh,
  } = useResource<Claim>("claims/" + id, 800);
  if (!claim)
    return (
      <section className="panel" aria-live="polite">
        {error ? "Unable to load the claim." : "Loading claim…"}
      </section>
    );
  const evaluationCopy = Boolean(claim.source_claim_id);
  const shownStatus =
    evaluationCopy && claim.status === "waiting_for_sign_off"
      ? "Decided"
      : statuses[claim.status];
  return (
    <article className="file">
      <header className="file-head panel">
        <div className="section-top">
          <span className="identifier">{claim.claim_id}</span>
          <span className={"status " + claim.status}>{shownStatus}</span>
        </div>
        <h2>{claim.summary}</h2>
        <dl className="facts">
          <div>
            <dt>Claimed</dt>
            <dd className="amount">{money(claim.amount_claimed)}</dd>
          </div>
          <div>
            <dt>Claimant</dt>
            <dd>{claim.customer.name}</dd>
          </div>
          <div>
            <dt>Benefit</dt>
            <dd className="capitalize">{words(claim.claim_type)}</dd>
          </div>
        </dl>
      </header>
      {error && (
        <p role="alert">
          Unable to refresh this claim. Showing its last update.
        </p>
      )}
      <DecisionPanel
        claim={claim}
        onSaved={(updated) => {
          refresh(updated);
          onChange();
        }}
      />
      <section className="panel">
        <h3>Claim details</h3>
        <p>{claim.story}</p>
        <dl className="facts secondary">
          <div>
            <dt>Incident location</dt>
            <dd>{claim.incident_location}</dd>
          </div>
          <div>
            <dt>Incident date</dt>
            <dd>{claim.incident_date}</dd>
          </div>
          <div>
            <dt>Filed</dt>
            <dd>{claim.submitted_on}</dd>
          </div>
        </dl>
        <h4>Claimed items</h4>
        <ul className="items">
          {claim.items.map((item) => (
            <li key={item.description}>
              <span>{item.description}</span>
              <strong>{money(item.amount)}</strong>
            </li>
          ))}
        </ul>
        <h4>Supporting documents</h4>
        {claim.documents.map((doc) => (
          <details key={doc.name}>
            <summary>{doc.name}</summary>
            <p>{doc.content}</p>
          </details>
        ))}
      </section>
      <section className="panel">
        <h3>Policy and claim history</h3>
        <details>
          <summary>
            <span className="capitalize">{claim.policy.plan}</span> ·{" "}
            {claim.policy.policy_id}
          </summary>
          <p>
            {claim.policy.trip.destination} · {claim.policy.trip.departs_on} to{" "}
            {claim.policy.trip.returns_on}
          </p>
          <p>
            Trip cost {money(claim.policy.trip.trip_cost)} ·{" "}
            {claim.policy.travelers.join(", ")}
          </p>
          {claim.policy.add_ons.length > 0 && (
            <p>Add-ons · {claim.policy.add_ons.map(words).join(", ")}</p>
          )}
        </details>
        {claim.customer.previous_claims.length ? (
          <ul>
            {claim.customer.previous_claims.map((c) => (
              <li key={c.claim_id}>
                {c.claim_id} · {c.summary} ({c.outcome})
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">No previous claims.</p>
        )}
      </section>
      <section className="panel">
        <div className="section-top">
          <h3>Agent activity</h3>
          <span className="muted">Attempts · {claim.attempts}</span>
        </div>
        {claim.steps.length ? (
          <ol className="timeline">
            {claim.steps.map((step, index) => (
              <li key={step.thread_id + "/" + String(index)}>
                <time dateTime={step.at}>{dateTime(step.at)}</time>
                <p>{step.message}</p>
              </li>
            ))}
          </ol>
        ) : (
          <p className="muted">The agent has not started this claim.</p>
        )}
      </section>
    </article>
  );
}
