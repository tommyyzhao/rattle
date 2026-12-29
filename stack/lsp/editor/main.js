// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// The editor's side of the Rattle language server: starts the program that the
// user's own settings name, and shows its errors, hovers, definitions and
// completions. It has no other parts, downloads nothing and sends nothing.
"use strict";

const vscode = require("vscode");
const {Client} = require("./client.js");
const fs = require("node:fs");
const path = require("node:path");

const FILES = {language: "rattle", scheme: "file"};

let log, problems;
// The server that runs now, and whether it knows the open files.
let client = null, isReady = false;
let proofRoot = null;
const openedFiles = new Set();
// The end of the last start or stop, so that two never overlap.
let last = Promise.resolve();

function activate(context) {
    log = vscode.window.createOutputChannel("Rattle language server");
    problems = vscode.languages.createDiagnosticCollection("rattle-lsp");
    const {workspace, languages} = vscode;
    context.subscriptions.push(
        log,
        problems,
        vscode.commands.registerCommand("rattle-lsp.restart", restart),
        vscode.commands.registerCommand("rattle-lsp.runProof", () => proof("rattle.goals.run")),
        vscode.commands.registerCommand("rattle-lsp.stopProof", () => proof("rattle.goals.stop")),
        workspace.onDidChangeConfiguration((change) => change.affectsConfiguration("rattle-lsp") && restart()),
        workspace.onDidChangeWorkspaceFolders(restart),
        workspace.onDidGrantWorkspaceTrust(restart),
        workspace.onDidOpenTextDocument(opened),
        workspace.onDidChangeTextDocument(({document}) => tell("didChange", document)),
        workspace.onDidSaveTextDocument((document) => tell("didSave", document)),
        workspace.onDidCloseTextDocument((document) => tell("didClose", document)),
        languages.registerHoverProvider(FILES, {provideHover: hover}),
        languages.registerDefinitionProvider(FILES, {provideDefinition: definition}),
        languages.registerCompletionItemProvider(FILES, {provideCompletionItems: completion}, ".", ":"),
    );
    return restart();
}

function deactivate() {
    giveUpWaiting();
    return next(stop);
}

// A program that has not answered `initialize` yet would hold up each step
// behind it for good, so a start that waits for it is ended first.
function giveUpWaiting() {
    if (!isReady) client?.abort();
}

function restart() {
    giveUpWaiting();
    return next(async () => {
        await stop();
        await start();
    });
}

function next(step) {
    last = last.then(step).catch((error) => log.appendLine(String(error)));
    return last;
}

async function stop() {
    const old = client;
    client = null;
    isReady = false;
    openedFiles.clear();
    problems.clear();
    await old?.stop();
}

// A setting from the user's own settings: a workspace never chooses what runs.
function setting(name) {
    const found = vscode.workspace.getConfiguration("rattle-lsp").inspect(name);
    return found?.globalValue ?? found?.defaultValue;
}

async function start() {
    const program = setting("path"), check = setting("check") ?? [], goals = setting("goals") ?? [];
    if (!program || !vscode.workspace.isTrusted) {
        log.appendLine(program ? "No server: the workspace is not trusted." : "No server: rattle-lsp.path is empty.");
        return;
    }
    const words = (list) => Array.isArray(list) && list.every((word) => typeof word === "string");
    if (typeof program !== "string" || !words(check) || !words(goals)) {
        vscode.window.showErrorMessage("Rattle: rattle-lsp.path must be a text, and rattle-lsp.check and rattle-lsp.goals lists of texts.");
        return;
    }
    const args = [...(goals.length ? ["--goals", ...goals] : []), ...(check.length ? ["--", ...check] : [])];
    const started = new Client(program, args, {
        onNotice: (method, params) => {
            if (client === started) notice(method, params);
        },
        onText: (text) => log.append(text),
        onEnd: (why) => ended(started, why),
    });
    client = started;
    const workspace = vscode.workspace.workspaceFolders ?? [];
    const folders = workspace.map(({uri, name}) => ({uri: uri.toString(), name}));
    const root = workspace[0]?.uri;
    proofRoot = null;
    if (goals.length && setting("proofInputs") === true && root?.scheme === "file") {
        proofRoot = {path: root.fsPath, real: null};
        try {
            proofRoot.real = fs.realpathSync.native(root.fsPath);
        } catch {
            log.appendLine("Cannot resolve the proof workspace. Restart after the folder becomes available.");
        }
    }
    const answer = await started.ask("initialize", {
        processId: process.pid,
        rootUri: folders[0]?.uri ?? null,
        workspaceFolders: folders,
        capabilities: {},
    });
    if (!answer || client !== started) return;
    started.tell("initialized", {});
    isReady = true;
    vscode.workspace.textDocuments.forEach(opened);
}

function ended(which, why) {
    if (client !== which) return;
    client = null;
    isReady = false;
    openedFiles.clear();
    problems.clear();
    vscode.window.showErrorMessage(`The Rattle language server stopped: ${why}`, "Restart")
        .then((pressed) => pressed && restart());
}

function opened(document) {
    tell("didOpen", document);
}

function inside(root, file) {
    const relative = path.relative(root, file);
    return relative !== "" && !path.isAbsolute(relative) && relative !== ".." && !relative.startsWith(".." + path.sep);
}

function reports(document) {
    const rattle = document.languageId === FILES.language;
    if (!proofRoot) return rattle;
    // Match is_proved_file in server.rs. Only the first folder runs the proof.
    const file = document.uri.fsPath;
    if (!rattle && ![".rt", ".rs", ".antt"].includes(path.extname(file)) &&
        !["Rattle.json", "Rattle.lock.json", "antt-project.json", "Cargo.toml", "Cargo.lock"].includes(path.basename(file))) {
        return false;
    }
    try {
        return proofRoot.real && inside(proofRoot.path, file) && inside(proofRoot.real, fs.realpathSync.native(file));
    } catch {
        return false;
    }
}

function tell(what, document) {
    if (!isReady || document.uri.scheme !== FILES.scheme) return;
    const uri = document.uri.toString();
    // Closing must still clear the server's unsaved state after a deletion.
    if (what === "didClose") {
        if (!openedFiles.delete(uri)) return;
    } else if (!reports(document)) {
        return;
    } else if (what !== "didOpen" && !openedFiles.has(uri)) {
        // A newly created file may first become resolvable at save.
        opened(document);
        if (!openedFiles.has(uri)) return;
    }
    const params = {textDocument: {uri}};
    if (what === "didOpen") {
        openedFiles.add(uri);
        Object.assign(params.textDocument, {languageId: document.languageId, version: document.version, text: document.getText()});
    } else if (what === "didChange") {
        params.textDocument.version = document.version;
        params.contentChanges = [{text: document.getText()}];
    }
    client.tell(`textDocument/${what}`, params);
}

// Runs the command for goals now, or stops it. It also runs on each save.
function proof(command) {
    return isReady ? client.ask("workspace/executeCommand", {command}) : null;
}

function ask(what, document, {line, character}) {
    if (!isReady || !reports(document)) return null;
    return client.ask(`textDocument/${what}`, {textDocument: {uri: document.uri.toString()}, position: {line, character}});
}

async function hover(document, position) {
    const found = await ask("hover", document, position);
    // Not trusted, so that a link in a doc comment can't run an editor command.
    return found && new vscode.Hover(new vscode.MarkdownString(found.contents.value));
}

async function definition(document, position) {
    return (await ask("definition", document, position))?.map(place);
}

async function completion(document, position) {
    const found = await ask("completion", document, position);
    if (!found) return null;
    const items = found.items.map(({label, kind, sortText, detail}) => {
        // The protocol counts kinds from 1, the editor from 0.
        const item = new vscode.CompletionItem(label, kind - 1);
        return Object.assign(item, {sortText, detail});
    });
    return new vscode.CompletionList(items, found.isIncomplete);
}

function notice(method, params) {
    if (method === "textDocument/publishDiagnostics") {
        problems.set(vscode.Uri.parse(params.uri), params.diagnostics.map(problem));
    } else if (method === "window/showMessage") {
        vscode.window.showErrorMessage(`Rattle: ${params.message}`);
    } else if (method === "window/logMessage") {
        log.appendLine(params.message);
    }
}

function problem({range: where, severity, source, message, code, relatedInformation = []}) {
    const {Diagnostic, DiagnosticRelatedInformation} = vscode;
    // The protocol counts severities from 1, the editor from 0.
    return Object.assign(new Diagnostic(range(where), message, severity - 1), {
        source,
        code,
        relatedInformation: relatedInformation.map((note) => new DiagnosticRelatedInformation(place(note.location), note.message)),
    });
}

function place({uri, range: where}) {
    return new vscode.Location(vscode.Uri.parse(uri), range(where));
}

function range({start, end}) {
    return new vscode.Range(start.line, start.character, end.line, end.character);
}

module.exports = {activate, deactivate};
