// Client telemetry witnesses (CICV-M61 L-1). Run with `npm test`
// (tsc, then `node --test`); no editor is needed.

import { strict as assert } from "node:assert";
import { test } from "node:test";

import {
  CODE_ACTION_DATA_SCHEMA,
  L9_DIAGNOSTIC_SOURCE,
  diagnosticDismissedReport,
  l9DiagnosticData,
  quickFixAppliedReport,
  quickFixProvenance,
  telemetryEnabled,
} from "./telemetry";

const provenance = {
  rule_pack_id: "pack",
  rule_pack_version: "1.0.0",
  canonical_rule_id: "L9-PYTHON-BROAD-EXCEPT",
  template_id: "t1",
};

test("an L9 quick fix yields its provenance", () => {
  const action = {
    title: "Fix",
    data: {
      schema_version: CODE_ACTION_DATA_SCHEMA,
      preview: "…",
      provenance,
      requires_explicit_user_approval: true,
    },
  };
  assert.deepEqual(quickFixProvenance(action), provenance);
  assert.deepEqual(quickFixAppliedReport(provenance), {
    event: "quick_fix_applied",
    provenance,
  });
});

test("other code actions are never reported", () => {
  for (const action of [
    undefined,
    null,
    "fix",
    { title: "Fix" },
    { data: { provenance } },
    { data: { schema_version: "other/v1", provenance } },
    { data: { schema_version: CODE_ACTION_DATA_SCHEMA } },
    { data: { schema_version: CODE_ACTION_DATA_SCHEMA, provenance: "x" } },
    { data: { schema_version: CODE_ACTION_DATA_SCHEMA, provenance: [1] } },
  ]) {
    assert.equal(quickFixProvenance(action), undefined);
  }
});

test("an L9 diagnostic dismissal sends only its data", () => {
  const data = { finding_id: "f1", canonical_rule_id: "L9-X" };
  const diagnostic = {
    source: L9_DIAGNOSTIC_SOURCE,
    code: "L9-X",
    message: "source text must not be sent",
    data,
  };
  assert.deepEqual(l9DiagnosticData(diagnostic), data);
  const report = diagnosticDismissedReport(data);
  assert.deepEqual(report, {
    event: "diagnostic_dismissed",
    diagnostic: { data },
  });
  assert.ok(!JSON.stringify(report).includes("source text"));
});

test("diagnostics from other sources are never reported", () => {
  for (const diagnostic of [
    undefined,
    { source: "pylint", data: { finding_id: "f1" } },
    { source: L9_DIAGNOSTIC_SOURCE },
    { source: L9_DIAGNOSTIC_SOURCE, data: "x" },
  ]) {
    assert.equal(l9DiagnosticData(diagnostic), undefined);
  }
});

test("nothing is sent unless the user explicitly enabled telemetry", () => {
  assert.equal(telemetryEnabled(true), true);
  for (const setting of [false, undefined, null, "true", 1]) {
    assert.equal(telemetryEnabled(setting), false);
  }
});
