const vscode = require("vscode");
const cp = require("child_process");
const path = require("path");
const readline = require("readline");

let out, status, panel, busy = false;

const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function render() {
  if (!panel) return;
  const root = vscode.workspace.workspaceFolders?.[0]?.uri;
  let history = [], tests = [];
  if (root) {
    try {
      const raw = await vscode.workspace.fs.readFile(vscode.Uri.joinPath(root, ".codeimmunity", "audit.jsonl"));
      history = Buffer.from(raw).toString().trim().split("\n").map(l => JSON.parse(l)).reverse();
    } catch {}
    try { tests = await vscode.workspace.fs.readDirectory(vscode.Uri.joinPath(root, ".codeimmunity", "tests")); } catch {}
  }
  const rows = history.map(h => `<section><h3>${esc(h.file)} : ${esc(h.function)}</h3><p>${esc(h.cause)}</p>
<p>RAG sources: ${esc((h.sources || []).join(", ") || "koi nahi")}</p><small>${esc(h.time)}</small></section>`).join("");
  panel.webview.html = `<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<style>body{background:#1A1A2E;color:#00FFFF;font-family:"Courier New",monospace;padding:1.5rem}
h1{color:#FF3D8B;text-transform:uppercase;text-shadow:0 0 20px #FF006E}h2,h3{color:#FF10F0}p,small{color:#C0C0C0}
section{border:2px solid #00FFFF;box-shadow:0 0 16px rgba(0,255,255,.3);padding:0 1rem 1rem;margin:1rem 0}
button{font:inherit;background:transparent;color:#fff;border:2px solid #00FFFF;padding:.6rem 1rem;margin-right:.5rem;cursor:pointer}
button:focus-visible{outline:3px solid #FFD700}</style>
<h1>CodeImmunity</h1><p>${tests.length} antibodies active. ${history.length} fixes applied, unme se ${history.filter(h => h.sources?.includes("memory")).length} memory se.</p>
<button data-c="gate">Run gatekeeper</button><button data-c="health">Health check</button>
<h2>Fix history</h2>${rows || "<p>Abhi koi fix nahi. Kisi function par Immunize chalao.</p>"}
<script>const api = acquireVsCodeApi();
document.querySelectorAll("button").forEach(b => b.onclick = () => api.postMessage(b.dataset.c));</script>`;
}

function dashboard(context) {
  if (panel) return panel.reveal();
  panel = vscode.window.createWebviewPanel("codeimmunity", "CodeImmunity", vscode.ViewColumn.One, { enableScripts: true });
  panel.onDidDispose(() => { panel = undefined; }, null, context.subscriptions);
  panel.webview.onDidReceiveMessage(c => {
    if (c === "gate" || c === "health") vscode.commands.executeCommand("codeimmunity." + c);
  });
  render();
}
const docs = new Map();

function engine(context, root, args, onEvent) {
  const cfg = vscode.workspace.getConfiguration("codeimmunity");
  const python = cfg.get("python") || (process.platform === "win32" ? "python" : "python3");
  const child = cp.spawn(python, [path.join(context.extensionPath, "engine.py"), args[0], root, ...args.slice(1)],
    { env: { ...process.env, PYTHONUTF8: "1", MODEL: cfg.get("model"), REASONER: cfg.get("reasoningModel") } });
  return new Promise(resolve => {
    let last = { result: "Engine band ho gaya. Output dekho." };
    const send = msg => child.stdin.write(JSON.stringify(msg) + "\n");
    readline.createInterface({ input: child.stdout }).on("line", line => {
      const e = JSON.parse(line);
      if (e.type === "log") out.appendLine(e.text);
      else if (e.type === "done") { last = e; out.appendLine(e.result); }
      else onEvent(e, send);
    });
    child.stderr.on("data", d => out.append(String(d)));
    child.on("error", err => { last = { result: "Python nahi chala: " + err.message }; resolve(last); });
    child.on("close", () => resolve(last));
    if (onEvent) onEvent({ type: "start" }, send);
  });
}

const mem = new Map();
const changed = new vscode.EventEmitter();
const memfs = {
  onDidChangeFile: changed.event,
  watch: () => new vscode.Disposable(() => {}),
  stat: u => ({ type: vscode.FileType.File, ctime: 0, mtime: Date.now(), size: (mem.get(u.path) || []).length }),
  readFile: u => mem.get(u.path) || new Uint8Array(),
  writeFile: (u, data) => { mem.set(u.path, data); },
  readDirectory: () => [], createDirectory: () => {}, delete: u => { mem.delete(u.path); }, rename: () => {}
};

async function closeOurTabs() {
  const ours = u => u && (u.scheme === "codeimmunity" || u.scheme === "cimem");
  const tabs = vscode.window.tabGroups.all.flatMap(g => g.tabs)
    .filter(t => ours(t.input?.uri) || ours(t.input?.modified));
  if (tabs.length) await vscode.window.tabGroups.close(tabs);
}

async function review(e, send) {
  const id = Date.now(), name = path.basename(e.file);
  const before = vscode.Uri.parse(`codeimmunity:/before/${id}/${name}`);
  const after = vscode.Uri.parse(`codeimmunity:/after/${id}/${name}`);
  docs.set(before.toString(), e.before);
  docs.set(after.toString(), e.after);
  await vscode.commands.executeCommand("vscode.diff", before, after, name + ": proposed fix", { preview: true });
  let test;
  while (true) {
    const items = ["Approve fix", "Reject fix", test ? "Re-run edited test" : "View / edit test"];
    const pick = await vscode.window.showQuickPick(items,
      { title: e.warning || "Fix padho, phir chuno", placeHolder: e.cause, ignoreFocusOut: true });
    if (pick === "View / edit test") {
      const uri = vscode.Uri.parse(`cimem:/${id}/proposed_test.py`);
      mem.set(uri.path, Buffer.from(e.test));
      test = await vscode.workspace.openTextDocument(uri);
      await vscode.window.showTextDocument(test, { viewColumn: vscode.ViewColumn.Beside });
      continue;
    }
    let msg = { action: pick === "Approve fix" ? "approve" : "reject" };
    if (pick === "Re-run edited test") {
      msg = { action: "rerun", test: test.getText() };
      await test.save();
    }
    await closeOurTabs();
    send(msg);
    return;
  }
}

async function task(context, title, args, onEvent) {
  const root = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  if (!root) return vscode.window.showErrorMessage("Pehle ek folder kholo.");
  if (busy) return vscode.window.showWarningMessage("CodeImmunity abhi kaam kar raha hai.");
  busy = true;
  status.text = "$(sync~spin) " + title;
  try {
    return await engine(context, root, args, onEvent);
  } finally {
    busy = false;
    status.text = "$(shield) CodeImmunity";
    render();
  }
}

async function immunize(context, found) {
  const trace = found?.trace || await vscode.env.clipboard.readText();
  const hasTrace = /File ".+?", line \d+/.test(trace);
  const editor = vscode.window.activeTextEditor;
  const report = found?.auto ? found.report : await vscode.window.showInputBox({ ignoreFocusOut: true, value: found?.report || "",
    prompt: "Kya galat hua aur kya hona chahiye tha?" + (hasTrace ? " (clipboard ka stack trace use hoga)" : "") });
  if (!report) return;
  await vscode.workspace.saveAll(false);
  const request = { report, trace: hasTrace ? trace : "" };
  if (found?.line) {
    request.file = found.file;
    request.line = found.line;
    request.trace = found.trace || "";
  } else if (!hasTrace && editor) {
    request.file = editor.document.uri.fsPath;
    request.line = editor.selection.active.line + 1;
  }
  out.show(true);
  const done = await task(context, "Agents kaam kar rahe hain", ["run"], (e, send) => {
    if (e.type === "start") send(request);
    if (e.type === "review") review(e, send).catch(err => { out.appendLine(String(err)); send({ action: "reject" }); });
  });
  if (!done?.result) return;
  const actions = done.files ? ["Git commit", "Undo"] : [];
  const pick = await vscode.window.showInformationMessage(done.result, ...actions);
  if (pick === "Undo") vscode.commands.executeCommand("codeimmunity.undo");
  if (pick === "Git commit") {
    const opts = { cwd: vscode.workspace.workspaceFolders[0].uri.fsPath };
    cp.execFile("git", ["add", "--", ...done.files], opts, addErr => {
      const fail = m => vscode.window.showErrorMessage("Git: " + m);
      if (addErr) return fail(addErr.message);
      cp.execFile("git", ["commit", "-m", "fix: add CodeImmunity antibody", "--", ...done.files], opts,
        err => err ? fail(err.message) : vscode.window.showInformationMessage("Commit ho gaya"));
    });
  }
}

async function solve(context, file) {
  file = file || vscode.window.activeTextEditor?.document.uri.fsPath;
  if (!file) return vscode.window.showErrorMessage("Pehle Python file kholo.");
  await vscode.workspace.saveAll(false);
  out.show(true);
  const done = await task(context, "Reasoning agent soch raha hai", ["solve"], (e, send) => {
    if (e.type === "start") send({ file });
    if (e.type === "review") review(e, send).catch(err => { out.appendLine(String(err)); send({ action: "reject" }); });
  });
  if (!done?.result) return;
  const pick = await vscode.window.showInformationMessage(done.result, ...(done.files ? ["Undo"] : []));
  if (pick === "Undo") vscode.commands.executeCommand("codeimmunity.undo");
}

async function runFile(context) {
  const doc = vscode.window.activeTextEditor?.document;
  if (!doc || doc.languageId !== "python") return vscode.window.showErrorMessage("Pehle Python file kholo.");
  await vscode.workspace.saveAll(false);
  const file = doc.uri.fsPath;
  const python = vscode.workspace.getConfiguration("codeimmunity").get("python") || (process.platform === "win32" ? "python" : "python3");
  cp.execFile(python, [file], { cwd: path.dirname(file), timeout: 60000, env: { ...process.env, PYTHONUTF8: "1" } },
    async (err, stdout, stderr) => {
      out.appendLine(`--- Run: ${path.basename(file)} ---\n${stdout}${stderr}`);
      out.show(true);
      if (!err) return vscode.window.showInformationMessage("Run ho gaya, koi error nahi.");
      const last = stderr.trim().split("\n").pop() || err.message;
      const pick = await vscode.window.showErrorMessage("CodeImmunity ne error pakda",
        { modal: true, detail: last }, "Solve");
      if (pick) solve(context, file);
    });
}

async function addCI(context) {
  const root = vscode.workspace.workspaceFolders?.[0]?.uri;
  if (!root) return vscode.window.showErrorMessage("Pehle ek folder kholo.");
  const fs = vscode.workspace.fs;
  const ci = vscode.Uri.joinPath(root, ".codeimmunity", "ci");
  const flows = vscode.Uri.joinPath(root, ".github", "workflows");
  await fs.createDirectory(ci);
  await fs.createDirectory(flows);
  for (const f of ["engine.py", "Dockerfile"])
    await fs.copy(vscode.Uri.joinPath(context.extensionUri, f), vscode.Uri.joinPath(ci, f), { overwrite: true });
  const yml = `name: CodeImmunity
on: [push, pull_request]
jobs:
  gatekeeper:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker build -t codeimmunity-sandbox .codeimmunity/ci
      - run: python3 .codeimmunity/ci/engine.py gate .
`;
  await fs.writeFile(vscode.Uri.joinPath(flows, "codeimmunity.yml"), Buffer.from(yml));
  vscode.window.showInformationMessage("CI ready. .github aur .codeimmunity folder commit karke push karo.");
}

function parseError(text, cwd) {
  const clean = text.replace(/\x1b\][^\x07\x1b]*(\x07|\x1b\\)/g, "").replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "").replace(/\r/g, "");
  const frames = [];
  for (const m of clean.matchAll(/File "(.+?)", line (\d+)|^([^\s:][^:\n]*\.py):(\d+):/gm))
    frames.push(`File "${path.resolve(cwd, m[1] || m[3])}", line ${m[2] || m[4]}`);
  if (!frames.length) return;
  const errors = clean.match(/^(E\s+)?\w*(Error|Exception)\b.*$/gm);
  const error = errors ? errors[errors.length - 1] : "Error";
  return { trace: frames.join("\n"), report: error + " aaya. Is input par code crash ya fail nahi hona chahiye." };
}

function watchTerminal(context) {
  const outputs = new Map();
  context.subscriptions.push(
    vscode.window.onDidStartTerminalShellExecution(e => {
      outputs.set(e.execution, (async () => {
        let text = "";
        for await (const chunk of e.execution.read()) text = (text + chunk).slice(-20000);
        return text;
      })());
    }),
    vscode.window.onDidEndTerminalShellExecution(async e => {
      const pending = outputs.get(e.execution);
      outputs.delete(e.execution);
      const mode = vscode.workspace.getConfiguration("codeimmunity").get("autoImmunize");
      const root = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
      if (!pending || !e.exitCode || mode === "off" || !root) return;
      const found = parseError(await pending, e.execution.cwd?.fsPath || root);
      if (!found) return;
      for (let i = 0; busy && i < 120; i++) await new Promise(r => setTimeout(r, 500));
      if (busy) return;
      const script = found.trace.match(/File "(.+?)", line/)[1];
      if (mode === "auto") return solve(context, script);
      const pick = await vscode.window.showWarningMessage("CodeImmunity ne error pakda", "Solve");
      if (pick) solve(context, script);
    }));
}

const lenses = {
  provideCodeLenses: doc => doc.getText().split("\n").flatMap((text, i) =>
    /^def \w+/.test(text) ? [new vscode.CodeLens(new vscode.Range(i, 0, i, 0), {
      title: "$(zap) Immunize", command: "codeimmunity.immunize",
      arguments: [{ file: doc.uri.fsPath, line: i + 1 }] })] : [])
};

exports.activate = context => {
  watchTerminal(context);
  const files = vscode.workspace.getConfiguration("files");
  const hidden = files.inspect("exclude")?.globalValue || {};
  if (!("**/.codeimmunity" in hidden))
    files.update("exclude", { ...hidden, "**/.codeimmunity": true }, vscode.ConfigurationTarget.Global);
  context.subscriptions.push(
    vscode.workspace.registerFileSystemProvider("cimem", memfs),
    vscode.languages.registerCodeLensProvider({ language: "python", scheme: "file" }, lenses));
  out = vscode.window.createOutputChannel("CodeImmunity");
  status = vscode.window.createStatusBarItem();
  status.text = "$(shield) CodeImmunity";
  status.command = "codeimmunity.immunize";
  status.show();
  const command = (name, fn) => context.subscriptions.push(vscode.commands.registerCommand("codeimmunity." + name, fn));
  command("dashboard", () => dashboard(context));
  command("solve", () => solve(context));
  command("ci", () => addCI(context));
  command("run", () => runFile(context));
  command("immunize", arg => immunize(context, arg?.line ? arg : undefined));
  command("gate", async () => { out.show(true); const r = await task(context, "Gatekeeper", ["gate"]); if (r?.result) vscode.window.showInformationMessage(r.result); });
  command("undo", async () => { const r = await task(context, "Undo", ["undo"]); if (r?.result) vscode.window.showInformationMessage(r.result); });
  command("health", async () => { const r = await task(context, "Health check", ["health"]); if (r?.result) vscode.window.showInformationMessage(r.result); });
  command("setup", () => {
    const t = vscode.window.createTerminal({ name: "CodeImmunity setup", cwd: context.extensionPath });
    t.show();
    t.sendText("docker build -t codeimmunity-sandbox .");
    t.sendText("ollama pull " + vscode.workspace.getConfiguration("codeimmunity").get("model"));
    t.sendText("ollama pull nomic-embed-text");
  });
  context.subscriptions.push(out, status,
    vscode.workspace.registerTextDocumentContentProvider("codeimmunity", { provideTextDocumentContent: uri => docs.get(uri.toString()) }),
    vscode.workspace.onDidSaveTextDocument(async doc => {
      if (busy || doc.languageId !== "python" || !vscode.workspace.workspaceFolders) return;
      const tests = await vscode.workspace.findFiles(".codeimmunity/tests/*.py", null, 1);
      if (!tests.length) return;
      const r = await task(context, "Gatekeeper", ["gate", doc.uri.fsPath]);
      if (!r?.blocked) return;
      const actions = r.bad ? ["Fix karo", "Details"] : ["Details"];
      vscode.window.showWarningMessage(`Purana bug wapas aaya${r.bad ? ": " + r.bad.name : ""} (${r.result})`, ...actions).then(pick => {
        if (pick === "Details") out.show(true);
        if (pick === "Fix karo") immunize(context, { ...r.bad, auto: true });
      });
    }));
};
