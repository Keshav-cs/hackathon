"use client";

import React from "react";
import { CheckCircle2, ClipboardCheck, Loader2 } from "lucide-react";
import {
  DISPOSITIONS,
  EvWrapup,
  Lead,
  WRAPUP_FIELD_SPECS,
} from "@/lib/contracts";

// Agent-entered extras the demo call never fills; they don't count towards "auto-filled".
const OPTIONAL_FIELDS = new Set(["callback_time", "nominee"]);
const AUTO_FIELD_SPECS = WRAPUP_FIELD_SPECS.filter((s) => !OPTIONAL_FIELDS.has(s.id));

interface WrapupReviewProps {
  wrapup: EvWrapup | null;
  liveFields: Record<string, unknown>;
  lead: Lead | null;
  saving?: boolean;
  saveError?: string | null;
  onSaveWrapup: (payload: {
    fields: Record<string, unknown>;
    disposition: string;
    consent: { recording: boolean; data: boolean };
  }) => void;
}

export function WrapupReview({
  wrapup,
  liveFields,
  saving = false,
  saveError = null,
  onSaveWrapup,
}: WrapupReviewProps) {
  const [formValues, setFormValues] = React.useState<Record<string, string>>({});
  const [disposition, setDisposition] = React.useState<string>("sale_paid");
  const dirtyFieldsRef = React.useRef<Set<string>>(new Set());
  const dirtyDispositionRef = React.useRef<boolean>(false);

  // Sync incoming wrapup or liveFields into editable form state without overwriting user edits
  React.useEffect(() => {
    const merged = { ...liveFields, ...(wrapup?.fields ?? {}) };
    setFormValues((prev) => {
      const next: Record<string, string> = { ...prev };
      for (const spec of WRAPUP_FIELD_SPECS) {
        if (dirtyFieldsRef.current.has(spec.id)) continue;
        const val = merged[spec.id];
        next[spec.id] = val === undefined || val === null ? "" : String(val);
      }
      return next;
    });
    if (wrapup?.disposition && !dirtyDispositionRef.current) {
      setDisposition(wrapup.disposition);
    }
  }, [wrapup, liveFields]);

  const filledCount = AUTO_FIELD_SPECS.filter(
    (spec) => (formValues[spec.id] ?? "").trim() !== "",
  ).length;
  // Open by itself while anything is empty; once the agent toggles it, their choice wins.
  const [fieldsToggled, setFieldsToggled] = React.useState<boolean | null>(null);
  const fieldsOpen = fieldsToggled ?? filledCount < AUTO_FIELD_SPECS.length;

  const handleFieldChange = (id: string, value: string) => {
    dirtyFieldsRef.current.add(id);
    setFormValues((prev) => ({ ...prev, [id]: value }));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();

    const typedFields: Record<string, unknown> = {};
    for (const spec of WRAPUP_FIELD_SPECS) {
      const raw = formValues[spec.id] ?? "";
      if (spec.type === "number") {
        typedFields[spec.id] = raw === "" ? null : Number(raw);
      } else {
        typedFields[spec.id] = raw;
      }
    }

    onSaveWrapup({
      fields: typedFields,
      disposition,
      // Consent is asked and ticked on the live checklist during the call; saving the wrap-up confirms it.
      consent: { recording: true, data: true },
    });
  };

  return (
    <section
      className="postcall-card"
      aria-label="Post-call Wrap-up Review"
      data-testid="wrapup-review"
    >
      <div className="postcall-header">
        <h2 className="postcall-title" style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <ClipboardCheck size={16} aria-hidden="true" />
          <span>Wrap-up Review</span>
        </h2>
        <span className="chip">Step 1 / 2</span>
      </div>

      {wrapup ? (
        <div className="summary-box" data-testid="wrapup-summary">
          <strong>Call Summary:</strong> {wrapup.summary}
        </div>
      ) : (
        <div className="summary-box" style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <Loader2 size={13} aria-hidden="true" />
          <span>Generating call summary &amp; final fields…</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="wrapup-fields-list">
        <div className="field-group">
          <label className="field-label" htmlFor="wrapup-disposition">
            Disposition
          </label>
          <select
            id="wrapup-disposition"
            className="field-select"
            value={disposition}
            onChange={(e) => {
              dirtyDispositionRef.current = true;
              setDisposition(e.target.value);
            }}
            data-testid="wrapup-disposition"
          >
            {DISPOSITIONS.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </select>
        </div>

        {saveError && (
          <div
            role="alert"
            data-testid="wrapup-save-error"
            style={{
              padding: "8px 10px",
              borderRadius: 6,
              background: "var(--danger-bg)",
              border: "1px solid var(--danger-border)",
              color: "var(--danger-text)",
              fontSize: "var(--fs-sm)",
              fontWeight: 600,
            }}
          >
            Save rejected: {saveError}
          </div>
        )}

        <button
          type="submit"
          className="primary-btn"
          disabled={saving}
          data-testid="wrapup-save-btn"
        >
          {saving ? (
            <Loader2 size={15} aria-hidden="true" />
          ) : (
            <CheckCircle2 size={15} aria-hidden="true" />
          )}
          <span>{saving ? "Saving & handing off to QA…" : "Save Wrap-up & Continue"}</span>
        </button>

        <details
          className="wrapup-fields"
          open={fieldsOpen}
          data-testid="wrapup-fields"
        >
          <summary
            onClick={(e) => {
              e.preventDefault();
              setFieldsToggled(!fieldsOpen);
            }}
          >
            Review auto-filled fields ({filledCount} of {AUTO_FIELD_SPECS.length} filled)
          </summary>
          <div className="wrapup-fields-body">
        {WRAPUP_FIELD_SPECS.map((spec) => (
          <div className="field-group" key={spec.id}>
            <label className="field-label" htmlFor={`wrapup-${spec.id}`}>
              {spec.label}
              {spec.unit ? ` (${spec.unit})` : ""}
            </label>
            {spec.type === "choice" && spec.choices ? (
              <select
                id={`wrapup-${spec.id}`}
                className="field-select"
                value={formValues[spec.id] ?? ""}
                onChange={(e) => handleFieldChange(spec.id, e.target.value)}
                data-testid={`wrapup-field-${spec.id}`}
              >
                {spec.choices.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id={`wrapup-${spec.id}`}
                type={spec.type === "number" ? "number" : "text"}
                className="field-input"
                value={formValues[spec.id] ?? ""}
                placeholder={spec.placeholder}
                onChange={(e) => handleFieldChange(spec.id, e.target.value)}
                data-testid={`wrapup-field-${spec.id}`}
              />
            )}
          </div>
        ))}
          </div>
        </details>
      </form>
    </section>
  );
}
