// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// Runs the extension without an editor, with a stand-in for the part of the
// editor's interface that it uses. src/tests.rs starts it and is the server:
//     node tests.js session PORT    in the workspace's folder
//     node tests.js inputs          in an empty temporary folder
//     node tests.js grammar WORD...
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const Module = require("node:module");
const path = require("node:path");
const {pathToFileURL} = require("node:url");

const read = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, name), "utf8"));

// An event of the editor: `on` adds a listener, `fire` calls each.
function event() {
    const listeners = [];
    return {on: (listener) => (listeners.push(listener), {dispose() {}}), fire: (what) => listeners.map((it) => it(what))};
}

async function session(port) {
    const seen = {errors: [], problems: new Map(), log: "", providers: {}, commands: {}};
    const events = Object.fromEntries(["ChangeConfiguration", "ChangeWorkspaceFolders", "GrantWorkspaceTrust",
        "OpenTextDocument", "ChangeTextDocument", "SaveTextDocument", "CloseTextDocument"].map((name) => [name, event()]));
    const record = (name) => (files, provider, ...rest) => {
        assert.deepEqual(files, {language: "rattle", scheme: "file"});
        seen.providers[name] = provider;
        seen[name] = rest;
        return {dispose() {}};
    };
    const uri = (text) => ({scheme: text.split(":")[0], toString: () => text});
    // What the user set, and what the workspace tries to.
    const user = {}, evil = {path: "/no/such/evil", check: ["evil"]};
    const plain = (...names) => class { constructor(...values) { names.forEach((name, at) => { this[name] = values[at]; }); } };
    const vscode = {
        window: {
            createOutputChannel: () => ({append: (text) => { seen.log += text; }, appendLine: (text) => { seen.log += text + "\n"; }}),
            showErrorMessage: async (text) => { seen.errors.push(text); },
        },
        commands: {registerCommand: (name, run) => { seen.commands[name] = run; }},
        languages: {
            createDiagnosticCollection: () => ({
                set: (file, list) => seen.problems.set(file.toString(), list),
                clear: () => seen.problems.clear(),
            }),
            registerHoverProvider: record("hover"),
            registerDefinitionProvider: record("definition"),
            registerCompletionItemProvider: record("completion"),
        },
        workspace: {
            isTrusted: false,
            textDocuments: [],
            workspaceFolders: [{uri: uri(pathToFileURL(process.cwd()).href), name: "a"}],
            getConfiguration: (section) => {
                assert.equal(section, "rattle-lsp");
                return {
                    get: (name) => evil[name],
                    inspect: (name) => ({
                        defaultValue: read("package.json").contributes.configuration.properties[`rattle-lsp.${name}`].default,
                        globalValue: user[name],
                        workspaceValue: evil[name],
                    }),
                };
            },
            ...Object.fromEntries(Object.entries(events).map(([name, {on}]) => [`onDid${name}`, on])),
        },
        Uri: {parse: uri},
        Range: plain("line", "character", "endLine", "endCharacter"),
        Location: plain("uri", "range"),
        Hover: plain("contents"),
        MarkdownString: plain("value"),
        CompletionItem: plain("label", "kind"),
        CompletionList: plain("items", "isIncomplete"),
        Diagnostic: plain("range", "message", "severity"),
        DiagnosticRelatedInformation: plain("location", "message"),
    };
    const load = Module._load;
    Module._load = (name, ...rest) => name === "vscode" ? vscode : load(name, ...rest);
    if (port === null) return proofInputs(vscode.workspace, user, evil, events, seen);
    const extension = require("./main.js");
    const until = async (is, what) => {
        for (let left = 3000; !is(); left--) {
            assert(left, `${what} did not happen; errors: ${seen.errors}; log: ${seen.log}`);
            await new Promise((done) => setTimeout(done, 10));
        }
    };

    const document = {uri: uri(pathToFileURL(path.resolve("src/lib.rt")).href), languageId: "rattle", version: 1, text: ""};
    document.getText = () => document.text;
    document.text = "/// Dœc.\nfn go() {}\nfn f() { go(); }\n";
    const other = {...document, languageId: "rust", uri: uri(pathToFileURL(path.resolve("src/other.rs")).href)};
    const type = (text) => {
        Object.assign(document, {text, version: document.version + 1});
        events.ChangeTextDocument.fire({document});
    };
    const at = {line: 2, character: 10};
    const {hover, definition, completion} = {
        hover: () => seen.providers.hover.provideHover(document, at),
        definition: () => seen.providers.definition.provideDefinition(document, at),
        completion: () => seen.providers.completion.provideCompletionItems(document, at),
    };

    // With no program there is only highlighting, and no complaint.
    vscode.workspace.textDocuments.push(document, other);
    await extension.activate({subscriptions: []});
    assert.match(seen.log, /rattle-lsp\.path is empty/);
    assert.equal(await hover(), null);
    // The program is not started in a workspace that is not trusted.
    fs.writeFileSync("bridge", `#!/usr/bin/env node
        const it = require("node:net").connect(${port}, "127.0.0.1");
        process.stdin.pipe(it).pipe(process.stdout); process.stderr.write("words: " + process.argv.slice(2));`, {mode: 0o700});
    Object.assign(user, {path: path.resolve("bridge"), check: ["a b", "{out}"]});
    await Promise.all(events.ChangeConfiguration.fire({affectsConfiguration: (name) => name === "rattle-lsp"}));
    assert.match(seen.log, /not trusted/);
    assert.equal(await hover(), null);

    vscode.workspace.isTrusted = true;
    await Promise.all(events.GrantWorkspaceTrust.fire());
    assert.equal((await hover()).contents.value, "```rust\nfn go()\n```\n\nDœc.");
    const place = {uri: document.uri.toString(), range: [1, 3, 1, 5]};
    const plainly = ({uri, range}) => ({uri: uri.toString(), range: Object.values(range)});
    assert.deepEqual((await definition()).map(plainly), [place]);
    assert.deepEqual(seen.completion, [".", ":"]);
    const offered = await completion();
    assert.equal(offered.isIncomplete, false);
    assert.deepEqual({...offered.items.find(({label}) => label === "go")}, {label: "go", kind: 2, sortText: "1go", detail: "fn go()"});
    await until(() => seen.log.includes("words: --,a b,{out}"), "the program's words in the log");

    // Errors follow what is typed. The stand-in compiler finds each `bad`.
    const shown = () => seen.problems.get(document.uri.toString());
    type("fn a() {}\nœ bad");
    await until(() => shown()?.length === 1, "an error");
    const [{range, message, severity, source, code}] = shown();
    assert.deepEqual([Object.values(range), message, severity, source, code], [[1, 1, 1, 2], "œ bad", 0, "rattle", "E0382"]);
    type("fn a() {}");
    await until(() => shown()?.length === 0, "the end of the error");

    // A restart gives the new server the text in the editor, not the one on the disk.
    type("\n\nfn new() { new(); }");
    await seen.commands["rattle-lsp.restart"]();
    assert.deepEqual((await seen.providers.definition.provideDefinition(document, {line: 2, character: 12})).map(plainly),
        [{...place, range: [2, 3, 2, 6]}]);
    assert.deepEqual(seen.errors, []);

    // A program that can't start is reported, and nothing waits for it.
    await extension.deactivate();
    user.path = "/no/such/program";
    await seen.commands["rattle-lsp.restart"]();
    await until(() => seen.errors.length === 1, "a message");
    assert.match(seen.errors[0], /stopped: .*ENOENT/);
    assert.equal(await hover(), null);
    user.check = "evil";
    await seen.commands["rattle-lsp.restart"]();
    assert.match(seen.errors[1], /must be a text/);
    await extension.deactivate();

    // A program that never answers is not waited for: a new setting takes
    // effect, and so does closing the editor.
    fs.writeFileSync("silent", `#!/usr/bin/env node
        setInterval(() => {}, 1000);`, {mode: 0o700});
    Object.assign(user, {path: path.resolve("silent"), check: []});
    const silent = seen.commands["rattle-lsp.restart"]();
    const pause = () => new Promise((done) => setTimeout(done, 300));
    await pause();
    const within = (promise, what) => Promise.race([promise, new Promise((_, no) => setTimeout(no, 5000, new Error(what)).unref())]);
    user.path = "";
    await within(seen.commands["rattle-lsp.restart"](), "a restart waited for a program that never answers");
    await within(silent, "the start of the program that never answers did not end");
    // The first time it was said was at the start of this session.
    assert.equal(seen.log.split("rattle-lsp.path is empty").length, 3);
    Object.assign(user, {path: path.resolve("silent")});
    const again = seen.commands["rattle-lsp.restart"]();
    await pause();
    await within(extension.deactivate(), "closing the editor waited for a program that never answers");
    await within(again, "the start of the program that never answers did not end");
    assert.equal(seen.errors.length, 2);
}

// Exercise the extension's routing independently of the server's proof tests.
async function proofInputs(workspace, user, evil, events, seen) {
    const sent = [], clients = [];
    require("./client.js").Client = class {
        constructor(program, args, hooks) { clients.push(hooks); }
        async ask(method, params) { return {}; }
        tell(method, params) { if (params.textDocument) sent.push([method, params]); }
        async stop() {}
    };
    const extension = require("./main.js");
    const uri = (file) => pathToFileURL(path.resolve(file));
    const doc = (file, languageId) => ({
        uri: {scheme: "file", fsPath: path.resolve(file), toString: () => uri(file).href},
        languageId, version: 7, getText: () => "unsaved",
    });
    fs.mkdirSync("a");
    fs.mkdirSync("ab");
    workspace.workspaceFolders = ["a", "ab"].map((name) => ({name, uri: doc(name).uri}));
    workspace.isTrusted = true;
    Object.assign(user, {path: "server", goals: ["prove"]});
    evil.proofInputs = true;
    const inputs = ["dep.rs", "Lib.antt", "Rattle.json", "Rattle.lock.json", "antt-project.json", "Cargo.toml", "Cargo.lock"];
    for (const file of [...inputs, "main.rt", "Cargo.lock.bak"]) fs.writeFileSync("a/" + file, "saved");
    fs.writeFileSync("ab/out.rs", "");
    fs.symlinkSync("../ab/out.rs", "a/alias.rs");
    const dependency = doc("a/dep.rs", "rust");
    workspace.textDocuments.push(doc("a/main.rt", "rattle"), dependency);
    await extension.activate({subscriptions: []});
    assert.deepEqual(sent.map(([, p]) => p.textDocument.languageId), ["rattle"]);
    sent.length = 0;
    user.proofInputs = true;
    await seen.commands["rattle-lsp.restart"]();
    assert.deepEqual(sent.map(([, p]) => p.textDocument.languageId), ["rattle", "rust"]);
    assert.equal(sent[1][1].textDocument.text, "unsaved");
    clients[0].onNotice("textDocument/publishDiagnostics", {uri: dependency.uri.toString(), diagnostics: []});
    assert.equal(seen.problems.size, 0);
    const lifecycle = (document) => {
        sent.length = 0;
        events.OpenTextDocument.fire(document);
        events.ChangeTextDocument.fire({document});
        events.SaveTextDocument.fire(document);
        events.CloseTextDocument.fire(document);
        return sent.map(([method]) => method.split("/")[1]);
    };
    for (const file of inputs) {
        assert.deepEqual(lifecycle(doc("a/" + file, "plaintext")), ["didOpen", "didChange", "didSave", "didClose"]);
    }
    for (const file of ["ab/out.rs", "a/alias.rs", "a/Cargo.lock.bak"]) assert.deepEqual(lifecycle(doc(file, "rust")), []);
    assert.deepEqual(lifecycle(doc("ab/out.rs", "rattle")), []);
    const virtual = doc("a/dep.rs", "rust");
    virtual.uri.scheme = "untitled";
    assert.deepEqual(lifecycle(virtual), []);
    const created = doc("a/added.rs", "rust");
    events.OpenTextDocument.fire(created);
    assert.equal(sent.length, 0);
    fs.writeFileSync("a/added.rs", "");
    events.SaveTextDocument.fire(created);
    assert.deepEqual(sent.map(([method]) => method), ["textDocument/didOpen", "textDocument/didSave"]);
    const deleted = doc("a/Lib.antt", "antt");
    events.OpenTextDocument.fire(deleted);
    fs.unlinkSync("a/Lib.antt");
    events.CloseTextDocument.fire(deleted);
    assert.equal(sent.at(-1)[0], "textDocument/didClose");
    user.goals = [];
    await seen.commands["rattle-lsp.restart"]();
    assert.deepEqual(lifecycle(dependency), []);
    await extension.deactivate();
}

// The scopes that a TextMate grammar gives each part of a text, innermost last.
function scopes(grammar, text) {
    const named = (rule) => rule.include ? named(grammar.repository[rule.include.slice(1)]) : rule;
    const flat = (rules = []) => rules.map(named).flatMap((rule) => rule.match || rule.begin ? [rule] : flat(rule.patterns));
    const parts = [], open = [];
    const put = (part, name) => part && parts.push([part, [...open.map(({rule}) => rule.name), name].filter(Boolean).join(" ")]);
    const captured = (found, captures = {}, name) => {
        let from = found.index;
        found.indices.forEach((place, group) => {
            if (!group || !place || !captures[group]) return;
            put(found.input.slice(from, place[0]), name);
            put(found.input.slice(...place), [name, captures[group].name].filter(Boolean).join(" "));
            from = place[1];
        });
        put(found.input.slice(from, found.index + found[0].length), name);
    };
    for (const line of text.split("\n")) {
        for (let at = 0; ;) {
            const top = open.at(-1);
            const rules = flat(top ? top.rule.patterns : grammar.patterns);
            const tried = [...(top ? [{match: top.end, isEnd: true}] : []), ...rules].map((rule) => {
                const pattern = new RegExp(rule.match ?? rule.begin, "dgu");
                pattern.lastIndex = at;
                return {rule, found: pattern.exec(line)};
            }).filter(({found}) => found);
            if (!tried.length) {
                put(line.slice(at));
                break;
            }
            const {rule, found} = tried.reduce((a, b) => b.found.index < a.found.index ? b : a);
            assert(found[0], `${rule.match ?? rule.begin} matches nothing`);
            put(line.slice(at, found.index));
            if (rule.begin) {
                open.push({rule, end: rule.end.replace("\\1", found[1] ?? "")});
                captured(found, rule.beginCaptures);
            } else {
                captured(found, rule.captures, rule.name);
                if (rule.isEnd) open.pop();
            }
            at = found.index + found[0].length;
        }
    }
    assert.equal(open.length, 0, `${open.at(-1)?.rule.begin} does not end`);
    return parts;
}

function grammar(...keywords) {
    const rattle = read("rattle.tmLanguage.json");
    const all = (text) => scopes(rattle, text);
    const of = (text, part) => (all(text).find(([it]) => it === part) ?? assert.fail(`${part} in ${JSON.stringify(all(text))}`))[1].replaceAll(".rattle", "");
    for (const word of keywords) {
        assert.match(of(`${word} `, word), /^(keyword|constant\.language|variable\.language)/, word);
    }
    for (const [text, part, scope] of [
        ["pub fn go(x: u8)", "go", "entity.name.function"],
        ["fn r#for() {}", "for", "entity.name.function"],
        ["x: u8 = 0x1F_u8;", "0x1F_u8", "constant.numeric"],
        ["1..n", "1", "constant.numeric"],
        ["a::<'a>()", "'a", "storage.modifier.lifetime"],
        ["'a' b'\\n'", "b'\\n'", "string.quoted.single"],
        ["vec![1]", "vec!", "entity.name.function.macro"],
        ["a != (b)", "a != (b)", ""],
        ["/* a /* b */ if */ let", "let", "keyword.other"],
        ["/* a /* b */ if */ let", " if ", "comment.block"],
        ["r#\"a \" if\"# let", "let", "keyword.other"],
        ["\"a \\\" if\" let", "let", "keyword.other"],
        ["#[cfg(all(a = \"]\", b[1]))] let", "let", "keyword.other"],
        ["// if", "// if", "comment.line.double-slash"],
        ["/// if", "/// if", "comment.line.documentation"],
        ["//// if", "//// if", "comment.line.double-slash"],
        // A clause holds AnTT, in which `for` and a quote after a name mean nothing.
        ["    ensures hit { P for x' { x' } → result }", "ensures", "meta.clause keyword.other.clause"],
        ["    ensures hit { P for x' { x' } → result }", "hit", "meta.clause entity.name.section"],
        ["    ensures hit { P for x' { x' } → result }", " P for x' ", "meta.clause"],
        ["    ensures hit { P for x' { x' } → result }", "result", "meta.clause variable.language"],
        ["ghost { from native.List use get_or }; let", "from", "meta.clause keyword.control"],
        ["requires { a ≤ b }\n{ let", "let", "keyword.other"],
        ["let ghost = always;", " ghost = always;", ""],
    ]) {
        assert.equal(of(text, part), scope, text);
    }
}

// A wait for what never comes ends the script too, and must not pass. The
// program that the extension started must not keep a failed run alive.
process.exitCode = 1;
const fail = (error) => {
    console.error(error);
    process.exit(1);
};
setTimeout(fail, 120000, "the extension did not finish").unref();
const [, , what, ...words] = process.argv;
Promise.resolve({session, grammar, inputs: () => session(null)}[what](...words)).then(
    () => { process.exitCode = 0; },
    fail,
);
