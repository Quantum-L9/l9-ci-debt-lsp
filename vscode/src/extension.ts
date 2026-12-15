import * as vscode from "vscode";
import {
  LanguageClient,
  LanguageClientOptions,
  ServerOptions,
  TransportKind,
} from "vscode-languageclient/node";
import {
  Plain,
  TELEMETRY_REQUEST,
  diagnosticDismissedReport,
  l9DiagnosticData,
  quickFixAppliedReport,
  quickFixProvenance,
  telemetryEnabled,
} from "./telemetry";
let client: LanguageClient | undefined;
const REPORT_APPLIED = "l9CiDebt.reportQuickFixApplied";
const DISMISS = "l9CiDebt.dismissDiagnostic";
// Report one effectiveness event through the server's existing
// `l9/telemetry/report`, only when the user enabled telemetry. The server
// still applies its own consent policy. Telemetry never blocks the editor, so
// a failed report is dropped.
async function report(payload: Plain): Promise<void> {
  const enabled = vscode.workspace
    .getConfiguration("l9CiDebt")
    .get<boolean>("telemetry.enabled", false);
  if (client === undefined || !telemetryEnabled(enabled)) {
    return;
  }
  try {
    await client.sendRequest(TELEMETRY_REQUEST, payload);
  } catch {
    // Dropped by design: telemetry must never block or fail an edit.
  }
}
// VS Code applies a code action's edit first, then runs its command. Attaching
// a report command to each L9 quick fix (the server's actions carry
// `l9.code-action-data/v1` provenance and no command) therefore reports
// `quick_fix_applied` exactly when the user applied it. A "dismiss" action is
// offered for each L9 diagnostic in range; it edits nothing and only reports
// `diagnostic_dismissed`.
function withTelemetry(
  actions: (vscode.Command | vscode.CodeAction)[] | null | undefined,
  context: vscode.CodeActionContext,
): (vscode.Command | vscode.CodeAction)[] | null | undefined {
  const result = [...(actions ?? [])];
  for (const action of result) {
    if (!(action instanceof vscode.CodeAction) || action.command !== undefined) {
      continue;
    }
    const provenance = quickFixProvenance(action);
    if (provenance !== undefined) {
      action.command = {
        command: REPORT_APPLIED,
        title: "Report L9 quick fix applied",
        arguments: [provenance],
      };
    }
  }
  for (const diagnostic of context.diagnostics) {
    const data = l9DiagnosticData(diagnostic);
    if (data === undefined) {
      continue;
    }
    const dismiss = new vscode.CodeAction(
      `L9 CI Debt: dismiss ${String(diagnostic.code ?? "finding")}`,
      vscode.CodeActionKind.QuickFix,
    );
    dismiss.diagnostics = [diagnostic];
    dismiss.command = {
      command: DISMISS,
      title: "Dismiss L9 finding",
      arguments: [data],
    };
    result.push(dismiss);
  }
  return result.length === 0 ? actions : result;
}
export async function activate(
  context: vscode.ExtensionContext,
): Promise<void> {
  const configuration = vscode.workspace.getConfiguration(
    "l9CiDebt",
  );
  const pythonPath = configuration.get<string>(
    "server.pythonPath",
    "python3",
  );
  const serverModule = configuration.get<string>(
    "server.module",
    "l9_debt_lsp.server",
  );
  const serverOptions: ServerOptions = {
    command: pythonPath,
    args: ["-m", serverModule],
    transport: TransportKind.stdio,
  };
  const clientOptions: LanguageClientOptions = {
    documentSelector: [
      { scheme: "file", language: "python" },
      { scheme: "file", language: "yaml" },
      { scheme: "file", language: "toml" },
    ],
    synchronize: {
      configurationSection: "l9CiDebt",
    },
    middleware: {
      provideCodeActions: async (document, range, codeContext, token, next) =>
        withTelemetry(
          await next(document, range, codeContext, token),
          codeContext,
        ),
    },
  };
  client = new LanguageClient(
    "l9CiDebt",
    "L9 CI Debt",
    serverOptions,
    clientOptions,
  );
  context.subscriptions.push(
    vscode.commands.registerCommand(REPORT_APPLIED, async (provenance: Plain) => {
      await report({ ...quickFixAppliedReport(provenance) });
    }),
    vscode.commands.registerCommand(DISMISS, async (data: Plain) => {
      await report({ ...diagnosticDismissedReport(data) });
    }),
    vscode.commands.registerCommand(
      "l9CiDebt.showServerCapabilities",
      async () => {
        if (client === undefined) {
          await vscode.window.showErrorMessage(
            "L9 CI Debt language server is not running.",
          );
          return;
        }
        const capabilities = await client.sendRequest(
          "l9/serverCapabilities",
          {},
        );
        const document = await vscode.workspace.openTextDocument({
          language: "json",
          content: JSON.stringify(capabilities, null, 2),
        });
        await vscode.window.showTextDocument(document);
      },
    ),
  );
  await client.start();
}
export async function deactivate(): Promise<void> {
  if (client !== undefined) {
    await client.stop();
    client = undefined;
  }
}
