// Client-side effectiveness reports for the existing `l9/telemetry/report`
// request (src/l9_debt_lsp/server.py). Pure functions only, with no `vscode`
// import, so they run under `node --test` without an editor.
//
// The client reports two outcomes the server cannot observe on its own:
//
// - `quick_fix_applied`: the user applied an L9 quick fix. The server's code
//   action carries `data.provenance` (`l9.code-action-data/v1`); that
//   provenance is what the server's telemetry expects.
// - `diagnostic_dismissed`: the user dismissed an L9 diagnostic. Only the
//   diagnostic's `data` is sent; that is all the server reads.
//
// Consent is unchanged: the client sends nothing unless the user enabled
// `l9CiDebt.telemetry.enabled` (default false), and the server still persists
// nothing unless its own consent policy is granted (it answers `refused`).

/** The language server's diagnostic `source` (.l9/diagnostic-contract.yaml). */
export const L9_DIAGNOSTIC_SOURCE = "l9-ci-debt";

/** The server's code-action `data` schema (actions/lsp_types.py). */
export const CODE_ACTION_DATA_SCHEMA = "l9.code-action-data/v1";

export const TELEMETRY_REQUEST = "l9/telemetry/report";

export type Plain = Record<string, unknown>;

export interface QuickFixAppliedReport {
  event: "quick_fix_applied";
  provenance: Plain;
}

export interface DiagnosticDismissedReport {
  event: "diagnostic_dismissed";
  diagnostic: { data: Plain };
}

function isPlain(value: unknown): value is Plain {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * The provenance of an L9 quick fix, or undefined for any other code action.
 *
 * Only an action whose `data` is the server's `l9.code-action-data/v1` with a
 * provenance object qualifies, so a code action from another extension is
 * never reported.
 */
export function quickFixProvenance(action: unknown): Plain | undefined {
  if (!isPlain(action)) {
    return undefined;
  }
  const data = action["data"];
  if (!isPlain(data) || data["schema_version"] !== CODE_ACTION_DATA_SCHEMA) {
    return undefined;
  }
  const provenance = data["provenance"];
  return isPlain(provenance) ? provenance : undefined;
}

/** The `data` of an L9 diagnostic, or undefined for any other diagnostic. */
export function l9DiagnosticData(diagnostic: unknown): Plain | undefined {
  if (!isPlain(diagnostic) || diagnostic["source"] !== L9_DIAGNOSTIC_SOURCE) {
    return undefined;
  }
  const data = diagnostic["data"];
  return isPlain(data) ? data : undefined;
}

export function quickFixAppliedReport(
  provenance: Plain,
): QuickFixAppliedReport {
  return { event: "quick_fix_applied", provenance };
}

export function diagnosticDismissedReport(
  data: Plain,
): DiagnosticDismissedReport {
  return { event: "diagnostic_dismissed", diagnostic: { data } };
}

/**
 * Whether the client may send a report: only when the user explicitly enabled
 * `l9CiDebt.telemetry.enabled`. Anything other than `true` sends nothing.
 */
export function telemetryEnabled(setting: unknown): boolean {
  return setting === true;
}
