// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, Instant};
use std::{env, fs, io, process};

use json::Value;

use crate::check::PAUSE;
use crate::commands;
use crate::goals::{answer, hover, read_report, Insert, Report, Status, Verdict};
use crate::lexer::{lex, Kind};
use crate::lookup::{completions, definitions, Found};
use crate::place::{path_of, uri_of, Lines};
use crate::report::{problems, Place};
use crate::shadow::Shadow;
use crate::source::Source;
use crate::symbols::{symbols, Symbol};
use crate::uses::{references, rename};
use crate::workspace::Workspace;
use crate::{frame, run, Server};

/// Where the cursor is in a test's text.
const CURSOR: &str = "<|>";

/// A folder that is deleted at the end of its test.
struct Folder(PathBuf);

impl Folder {
    fn new(files: &[(&str, &str)]) -> Folder {
        static COUNT: AtomicU32 = AtomicU32::new(0);
        let name = format!("lsp tests {} {}", process::id(), COUNT.fetch_add(1, Ordering::Relaxed));
        fs::create_dir(env::temp_dir().join(&name)).unwrap();
        let folder = Folder(env::temp_dir().join(&name).canonicalize().unwrap());
        for (path, text) in files {
            let path = folder.0.join(path);
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(path, text).unwrap();
        }
        folder
    }

    fn uri(&self, path: &str) -> String {
        uri_of(&self.0.join(path)).unwrap()
    }
}

impl Drop for Folder {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// Looks up the cursor of the first file.
fn at_cursor<T>(files: &[(&str, &str)], ask: impl FnOnce(&mut Workspace, &Path, usize) -> T) -> T {
    let (path, text) = files[0];
    let cursor = text.find(CURSOR).expect("a cursor");
    let mut files = files.to_vec();
    let text = text.replace(CURSOR, "");
    files[0].1 = &text;
    let folder = Folder::new(&files);
    let mut workspace = Workspace::default();
    workspace.root = folder.0.clone();
    ask(&mut workspace, &folder.0.join(path), cursor)
}

fn found(files: &[(&str, &str)]) -> Vec<Found> {
    at_cursor(files, definitions)
}

/// The line, from 1, of the only thing that the cursor's name means.
fn line_of(text: &str) -> usize {
    let found = found(&[("src/lib.rt", text)]);
    let [one] = found.as_slice() else {
        panic!("one place in {text}: {found:?}");
    };
    text.replace(CURSOR, "")[..one.at.start].matches('\n').count() + 1
}

fn offered(files: &[(&str, &str)]) -> Vec<String> {
    let (offers, cut) = at_cursor(files, completions);
    assert!(!cut);
    offers.into_iter().filter(|o| !o.keyword).map(|o| o.name).collect()
}

#[test]
fn a_message_is_read_back_and_a_bad_header_is_refused() {
    let message = json::decode(r#"{"id":1,"text":"\u00e9"}"#).unwrap();
    let mut bytes = Vec::new();
    frame::write(&mut bytes, &message).unwrap();
    // The length is in bytes, not characters.
    assert_eq!(String::from_utf8_lossy(&bytes), "Content-Length: 20\r\n\r\n{\"id\":1,\"text\":\"é\"}");
    let mut input = io::Cursor::new(bytes);
    let body = frame::read(&mut input).unwrap().unwrap();
    assert_eq!(json::decode(std::str::from_utf8(&body).unwrap()).unwrap(), message);
    assert!(frame::read(&mut input).unwrap().is_none());

    let long = format!("Content-Length: {}\r\n\r\n", frame::MAX_BODY + 1);
    let endless = "a".repeat(10_000);
    for bad in ["\r\n", "Content-Length: x\r\n\r\n", "no colon\r\n\r\n", "Content-Length: 5\r\n\r\nabc", &long, &endless] {
        assert!(frame::read(&mut io::Cursor::new(bad.as_bytes())).is_err(), "{bad:.40}");
    }
}

#[test]
fn columns_count_utf_16_units() {
    let text = "a\r\né𝄞z\n";
    let lines = Lines::new(text);
    let z = text.find('z').unwrap();
    assert_eq!(lines.place(text, z), (1, 3));
    assert_eq!(lines.offset(text, 1, 3), z);
    assert_eq!(lines.line(text, 0), "a");
    // Past the end of a line, and of the file.
    assert_eq!(lines.offset(text, 0, 99), 1);
    assert_eq!(lines.offset(text, 99, 0), text.len());
}

#[test]
fn a_uri_and_its_path_give_each_other() {
    let path = Path::new("/a b/ü%.rt");
    assert_eq!(uri_of(path).unwrap(), "file:///a%20b/%C3%BC%25.rt");
    assert_eq!(path_of("file:///a%20b/%C3%BC%25.rt").unwrap(), path);
    assert_eq!(path_of("file://localhost/a/./b/../c").unwrap(), Path::new("/a/c"));
    for bad in ["http://a/b", "file://host/a", "file:///%2", "file:///%+1", "file:///%FF", "untitled:1"] {
        assert_eq!(path_of(bad), None, "{bad}");
    }
}

#[test]
fn no_name_is_read_in_a_string_or_a_comment() {
    let text = r##"a /* b /* c */ d */ "e \" f" r#"g " h"# '\'' 'i' 'j r#k 1.5 b"l" // m
        /// n
        1..o"##;
    let lexed = lex(text);
    let words: Vec<&str> = lexed.tokens.iter().filter(|t| t.kind == Kind::Word).map(|t| &text[t.start..t.end]).collect();
    assert_eq!(words, ["a", "k", "o"]);
    assert_eq!(lexed.docs.iter().map(|(_, line)| line.as_str()).collect::<Vec<_>>(), ["n"]);
    // What does not end reaches the end.
    for open in ["\"a", "/* a", "r#\"a\"", "'\\", "b'", "r#", "é\u{301}"] {
        assert!(lex(open).tokens.iter().all(|t| t.end <= open.len()), "{open}");
    }
}

#[test]
fn a_variable_is_the_closest_one_that_is_live() {
    for (text, line) in [
        ("fn f(x: u8) {\nlet x = <|>x;\n}", 1),
        ("fn f(x: u8) {\nlet x = 1;\n<|>x;\n}", 2),
        ("fn f(x: u8) {\n{ let x = 1; }\nx<|>;\n}", 1),
        ("fn f(x: u8) {\nif let Some(x) = x {\n}\n<|>x;\n}", 1),
        ("fn f(x: u8) {\nif let Some(x) = x {\n<|>x;\n}\n}", 2),
        ("fn f(x: u8) {\nif let Some(x) = x\n&& <|>x > 1 {}\n}", 2),
        ("fn f(x: u8) {\nfor x in <|>x {}\n}", 1),
        ("fn f(x: u8) {\nfor x in y {\n<|>x;\n}\n}", 2),
        ("fn f(x: u8) {\nmatch y {\nA { x } => {}\nB => <|>x,\n}\n}", 1),
        ("fn f(x: u8) {\nmatch y {\nA => { x }\nB => <|>x,\n}\n}", 1),
        ("fn f(x: u8) {\nmatch y {\nB => {}\nA { a: x } if x > 1 => <|>x,\n}\n}", 4),
        ("fn f(x: u8) {\nmatch y {\nA(x)\nif <|>x > 1 => 1,\n}\n}", 3),
        ("fn f(x: u8) {\ng(|x| 1,\n<|>x);\n}", 1),
        ("fn f(x: u8) {\ng(\n|x: B<C, D>| <|>x);\n}", 3),
        // The end of one closure's parameters is not the start of another.
        ("fn f(x: u8) {\ng(|y: B<C>| z,\n<|>x);\n}", 1),
        ("fn f(x: u8) {}\nfn g(\nx: u8) { <|>x }", 3),
        ("fn f() {\nlet (a, Point { x: b, .. }): C =\nd;\n<|>b }", 2),
        // The name itself.
        ("fn f(x: u8) {\nlet <|>x = 1;\n}", 2),
        // The braces of a contract are not the body, and it can name parameters.
        ("fn f(x: u8)\nrequires { a }\nensures* same { b }\n{\n<|>x }", 1),
        ("fn f(x: u8)\nrequires { a }\nghost g: { b } = { <|>x.now }\nspec { c }\n{}", 1),
        ("fn f(x: u8) {\nprove! { let x = 1 in x };\n<|>x }", 1),
        ("fn f(spec: u8) {\nmatch spec {\nx => <|>x }}", 3),
    ] {
        assert_eq!(line_of(text), line, "{text}");
    }
}

#[test]
fn a_name_of_antt_is_not_taken_for_one_of_the_program() {
    for text in [
        "fn f(x: u8) requires { <|>x-new } {}",
        "fn f(x: u8) requires { specs.<|>x } {}",
        "fn x() {} fn f() requires { <|>x } {}",
        "fn x() {} ghost { from A use <|>x };",
        "fn x() {} macro_rules! m { ($<|>x:expr) => {} }",
    ] {
        assert_eq!(found(&[("src/lib.rt", text)]), [], "{text}");
    }
}

/// The lines, from 1, of each place that the cursor's name has, with `!` at a declaration.
fn used(files: &[(&str, &str)]) -> Vec<String> {
    at_cursor(files, |workspace, path, offset| {
        let line = |workspace: &mut Workspace, path: &Path, at| {
            let source = workspace.source(path).unwrap();
            source.lines.place(&source.text, at).0 + 1
        };
        let uses = references(workspace, path, offset);
        let shown = uses.iter().map(|u| {
            let name = u.path.strip_prefix(&workspace.root).unwrap().display().to_string();
            format!("{name}:{}{}", line(workspace, &u.path, u.at.start), if u.is_declaration { "!" } else { "" })
        });
        shown.collect()
    })
}

#[test]
fn references_are_the_places_that_mean_the_same() {
    let text = "fn f(<|>x: u8)\nensures { x }\n{\nx;\nlet x = x + 1;\nx; }\nfn g(x: u8) { x; }";
    assert_eq!(used(&[("src/lib.rt", text)]), ["src/lib.rt:1!", "src/lib.rt:2", "src/lib.rt:4", "src/lib.rt:5"]);
    let files = [
        ("a/src/lib.rt", "mod part;\nuse part::{\n<|>go, stay};\nfn f() { go(); \"go\"; }\n// go"),
        ("a/src/part.rt", "pub fn go() {}\nfn stay() { go(); }\nmod other { fn f(go: u8) {\ngo; } }"),
        ("b/src/lib.rt", "fn f() {\ngo(); }"),
        ("c/src/lib.rt", "fn go() {\ngo(); }"),
    ];
    let all = ["a/src/lib.rt:3", "a/src/lib.rt:4", "a/src/part.rt:1!", "a/src/part.rt:2", "b/src/lib.rt:2"];
    assert_eq!(used(&files), all);
    // What is not public is looked for in its crate only.
    let mut private = files;
    private[1].1 = "pub(crate) fn go() {}\nfn stay() { go(); }";
    assert_eq!(used(&private), all[..4]);
    let own = "struct P;\nimpl P {\nfn new() -> <|>Self { P }\n}";
    assert_eq!(used(&[("src/lib.rt", own)]), ["src/lib.rt:1!", "src/lib.rt:2", "src/lib.rt:3"]);
}

/// The files after the cursor's name is changed to `new`, or why it is not.
fn renamed(files: &[(&str, &str)], new: &str) -> Result<Vec<String>, String> {
    at_cursor(files, |workspace, path, offset| {
        let edits = rename(workspace, path, offset, Some(new))?;
        let mut texts = Vec::new();
        for (path, _) in files.iter().filter(|(path, _)| !path.ends_with(".antt")) {
            let path = workspace.root.join(path);
            let mut text = workspace.source(&path).unwrap().text.clone();
            for at in edits.iter().filter(|(of, _)| *of == path).flat_map(|(_, places)| places.iter().rev()) {
                text.replace_range(at.clone(), new);
            }
            texts.push(text);
        }
        Ok(texts)
    })
}

#[test]
fn a_rename_changes_each_place_and_no_other() {
    for (old, new) in [
        ("fn f(<|>x: u8) requires { x.now } { x; let x = x; x }", "fn f(n: u8) requires { n.now } { n; let x = n; x }"),
        ("fn f(x: u8) { P { x: <|>x }; a.x; x::y; }", "fn f(n: u8) { P { x: n }; a.x; x::y; }"),
        ("fn f(<|>b: u8) { b == b'b' && b != b'\\''; b }", "fn f(n: u8) { n == b'b' && n != b'\\''; n }"),
        ("struct <|>P; use std::a::{P as Q}; fn f(p: std::a::P) { P; }", "struct n; use std::a::{P as Q}; fn f(p: std::a::P) { n; }"),
        ("struct P; impl P { fn <|>go() { std::a::P::go(); P::go(); } }", "struct P; impl P { fn n() { std::a::P::go(); P::n(); } }"),
        ("mod std { pub fn <|>go() {} } fn f() { std::go(); }", "mod std { pub fn n() {} } fn f() { std::n(); }"),
        ("struct <|>P { x: u8 } impl P { fn f(p: P) -> P { P { x: 1 } } }", "struct n { x: u8 } impl n { fn f(p: n) -> n { n { x: 1 } } }"),
        ("struct P { <|>x: u8 } impl P { fn f(&self, x: u8) { self.x; P { x: x } } }", "struct P { n: u8 } impl P { fn f(&self, x: u8) { self.n; P { n: x } } }"),
        ("enum E { <|>A, B } fn f() { E::A; B; }", "enum E { n, B } fn f() { E::n; B; }"),
        ("struct P; impl P { fn <|>go(&self) { self.go(); P::go(&P); go(); } }", "struct P; impl P { fn n(&self) { self.n(); P::n(&P); go(); } }"),
        ("macro_rules! <|>m { () => {} } fn m() { m!(); m(); }", "macro_rules! n { () => {} } fn m() { n!(); m(); }"),
    ] {
        assert_eq!(renamed(&[("src/lib.rt", old)], "n").as_deref(), Ok([new.to_owned()].as_slice()), "{old}");
    }
    let files = [("src/lib.rt", "mod part; use part::{<|>go}; fn f() { go(); part::go(); }"), ("src/part.rt", "pub fn go() {}")];
    let new = ["mod part; use part::{n}; fn f() { n(); part::n(); }", "pub fn n() {}"];
    assert_eq!(renamed(&files, "n").unwrap(), new);
}

#[test]
fn a_rename_that_is_not_sure_is_refused() {
    for (text, why) in [
        ("fn f(<|>x: u8) { let n = 1; x }", "already used"),
        ("fn <|>f() { let n = 1; }", "already used"),
        ("fn f(<|>x: u8) { P { x } }", "a field's name"),
        ("struct P { <|>x: u8 } fn f(p: P) { let P { x } = p; }", "a field's name"),
        ("struct P { <|>x: u8 } fn f(p: P) { p.x; }", "only the types"),
        ("fn f(<|>x: u8) { p!(\"{x:?}\"); }", "a string"),
        ("const <|>X: u8 = 1; fn f() { p!(\"{X}\"); }", "a string"),
        ("fn f() { match a { A(<|>x) | B(x) => x } }", "a second pattern"),
        ("fn f(<|>x: u8) ensures { (x : Nat) } {}", "of its own"),
        ("fn f(<|>x: u8) ensures { x-new } {}", "a contract"),
        ("fn <|>go() {} fn f() ensures { go } {}", "a contract"),
        ("fn <|>go() {} #[a(go)] fn f() {}", "an attribute"),
        ("trait T { fn <|>go(); }", "a trait"),
        ("impl T for P { fn <|>go() {} }", "a trait"),
        ("impl T for () { fn <|>go() {} }", "a trait"),
        ("struct P; impl P { fn <|>go() {} } m! { a(go) }", "not clear"),
        ("fn <|>tt() {} macro_rules! m { ($a:tt) => {} }", "a macro"),
        ("fn <|>go() {} mod a { fn go() {} } fn f() { go(); }", "may mean something else"),
        ("fn go() {} mod a { fn go() {} } fn f() { <|>go(); }", "2 places"),
        ("struct P; impl P { fn <|>go() {} } type Q = P; fn f() { Q::go(); }", "not clear"),
        ("<|>go();", "not declared"),
        ("<|>fn f() {}", "word of the language"),
        ("use a::go as <|>x;", "not a name of the program"),
    ] {
        let error = renamed(&[("src/lib.rt", text)], "n").expect_err(text);
        assert!(error.contains(why), "{text}: {error}");
    }
    for new in ["", "_", "1a", "a b", "a-b", "fn", "Self"] {
        assert!(renamed(&[("src/lib.rt", "fn <|>f() {}")], new).unwrap_err().contains("can't be a name"), "{new}");
    }

    let go = ("a/src/part.rt", "pub fn <|>go() {}");
    for (path, text, why) in [
        ("a/src/lib.rt", "fn f() {\ngo(); }", "a/src/lib.rt:2 it may mean something else"),
        ("a/src/lib.rt", "fn f() { b::go(); }", "not clear"),
        ("b/src/lib.rt", "fn f() { go(); }", "another crate"),
        ("a/src/part/go.rt", "fn f() { part::go(); let n = 1; }", "already used"),
        ("a/specs/Lib.antt", "a = go-always", "a/specs/Lib.antt:1 a proof or spec has it"),
        ("a/specs/Lib.antt", "a = Go", "a proof or spec has it"),
    ] {
        let lib = ("a/src/lib.rt", "mod part;");
        let error = renamed(&[go, lib, (path, text)], "n").expect_err(text);
        assert!(error.contains(why), "{text}: {error}");
    }
    let proof = |text| renamed(&[("src/lib.rt", "fn f(<|>x: u8) {}"), ("specs/Lib.antt", text)], "n");
    assert!(proof("a = known.x").unwrap_err().contains("a proof or spec"));
    assert_eq!(proof("a = x + go_x").unwrap(), ["fn f(n: u8) {}"]);
    // A file of another crate can't stop it.
    let files = [("a/src/lib.rt", "fn <|>go() {}"), ("b/specs/Lib.antt", "go"), ("b/src/lib.rt", "")];
    assert_eq!(renamed(&files, "n").unwrap()[0], "fn n() {}");
}

#[test]
fn symbols_are_inside_what_declares_them() {
    fn shown(symbols: &[Symbol]) -> String {
        let each = symbols.iter().map(|s| if s.inside.is_empty() { s.name.clone() } else { format!("{}({})", s.name, shown(&s.inside)) });
        each.collect::<Vec<_>>().join(" ")
    }
    let text = "#[a]\npub struct P {\nx: u8,\nghost g: { b },\ny: u8 }\nimpl<T>\n  Go for P {\nfn go() ensures { a } { fn deep() {} } }\n\
                enum E { A { z: u8 }, B }\nmod m { const C: u8 = 1; }\nmod far;\nfn last() {}";
    let source = Source::new(text.to_owned());
    let all = symbols(&source);
    assert_eq!(shown(&all), "P(x y) impl<T> Go for P(go(deep)) E(A(z) B) m(C) far last");
    assert_eq!(&text[all[0].whole.clone()], &text[..text.find("\nimpl").unwrap()]);
    assert!(all[1].inside[0].is_method && !all[1].inside[0].inside[0].is_method);
}

#[test]
fn an_item_is_found_by_how_it_is_named() {
    let text = "struct Point {\nx: Map<u8, u8>,\npub(crate) y: u8,\n}\n\
                impl Point {\nfn new() -> Self { Self::zero() }\nfn zero() {}\n}\n\
                impl<T> Shape<T> for Circle<T> {\nfn new() {}\nfn area(&self) { self.x; }\n}\n\
                enum Side {\n#[a] Left(u8),\nRight { far: u8 },\n}\n\
                macro_rules! point {\n() => {} }\nmod inner {\npub const unsafe fn deep() {}\n}\n";
    for (code, line) in [
        ("Point::<|>new()", 6),
        ("Circle::<|>new()", 10),
        ("<|>Point::new()", 1),
        ("a.<|>y", 3),
        ("a.b().<|>x", 2),
        ("a.<|>area()", 11),
        ("Side::<|>Right", 15),
        ("<|>Left(1)", 14),
        ("Point { <|>x: 1 }", 2),
        ("Side::Right { <|>far: 1 }", 15),
        ("<|>point!()", 17),
        ("inner::<|>deep()", 20),
        ("inner<|>::deep()", 19),
    ] {
        assert_eq!(line_of(&format!("{text}fn main() {{ {code}; }}")), line, "{code}");
    }
    // Nothing here says what these are.
    for code in ["Vec::<|>new()", "Vec::<Point>::<|>new()", "<|>area()", "a.<|>Right", "<|>1", "Point::<|>y", "\"<|>Point\""] {
        let text = format!("{text}fn main() {{ {code}; }}");
        assert_eq!(found(&[("src/lib.rt", &text)]), [], "{code}");
    }
    assert_eq!(line_of(&text.replace("Self::zero", "Self::<|>zero")), 7);
    assert_eq!(line_of(&text.replace("-> Self", "-> <|>Self")), 1);
}

#[test]
fn a_crate_comes_before_the_rest_of_the_workspace() {
    let files = [
        ("a/src/lib.rt", "mod part;\nfn f() { part::<|>go(); }"),
        ("a/src/part.rt", "pub fn go() {}"),
        ("a/src/other.rt", "pub fn go() {}"),
        ("b/src/lib.rt", "pub fn go() {}\npub fn far() {}"),
        ("a/target/x.rs", "pub fn far() {}"),
    ];
    let paths = |text: &'static str| -> Vec<String> {
        let mut files = files;
        files[0].1 = text;
        let found = found(&files);
        found.iter().map(|f| f.path.components().rev().take(3).map(|c| c.as_os_str().to_str().unwrap()).collect::<Vec<_>>().join("<")).collect()
    };
    assert_eq!(paths("fn f() { part::<|>go(); }"), ["part.rt<src<a"]);
    assert_eq!(paths("fn f() { <|>go(); }"), ["other.rt<src<a", "part.rt<src<a"]);
    assert_eq!(paths("fn f() { <|>far(); }"), ["lib.rt<src<b"]);
    // A module is its file.
    assert_eq!(paths("mod <|>part;"), ["part.rt<src<a"]);
    assert_eq!(paths("mod part; fn f() { <|>part::go(); }"), ["part.rt<src<a"]);
    assert_eq!(paths("mod part; fn go() {} fn f() { <|>go(); }"), ["lib.rt<src<a"]);
}

#[test]
fn hover_has_the_declaration_and_its_docs() {
    let text = "/// Not this.\nfn a() {}\n\n/// Adds.\n#[inline]\n/// Twice.\npub fn add(\n    x: u8,\n) -> u8 { <|>add(x) }";
    let found = found(&[("src/lib.rt", text)]);
    assert_eq!(found[0].code, "pub fn add(\n    x: u8,\n) -> u8");
    assert_eq!(found[0].docs, "Adds.\nTwice.");
    // The comma in `<>` does not end the field.
    let field = "struct P {\n    /// Both.\n    x: Map<u8, u8>,\n    y: u8,\n}\nfn f() { p.<|>x; }";
    let found = self::found(&[("src/lib.rt", field)]);
    assert_eq!((found[0].code.as_str(), found[0].docs.as_str()), ("x: Map<u8, u8>", "Both."));
    let nested = "mod m {\n    struct P {\n        x: u8,\n    }\n    fn f() { <|>P; }\n}";
    assert_eq!(self::found(&[("src/lib.rt", nested)])[0].code, "struct P {\n    x: u8,\n}");
}

#[test]
fn completion_offers_what_can_be_named_there() {
    let types = "struct Point { x: u8 }\nimpl Point { fn len(&self) {} }\nstruct Line { y: u8 }\nenum Side { Left }\n";
    let ask = |code: &str| offered(&[("src/lib.rt", &format!("{types}{code}"))]);
    assert_eq!(ask("fn f(p: Point) { let old = 1; <|> }"), ["old", "p", "Point", "Line", "Side", "f"]);
    assert_eq!(ask("fn f(p: Point) { p.<|> }"), ["x", "len", "y"]);
    assert_eq!(ask("fn f(p: Point) { p.l<|> }"), ["x", "len", "y"]);
    assert_eq!(ask("fn f() { Side::<|> }"), ["Left"]);
    assert_eq!(ask("impl Point { fn f(&self) { self.<|> } }"), ["x", "len", "f"]);
    assert_eq!(ask("impl Line { fn f() { Self::<|> } }"), ["f"]);
    assert_eq!(ask("fn f() { Vec::<|> }"), [""; 0]);
    for code in ["// a.<|>", "fn f() { \"a.<|>\" }", "/* <|> */"] {
        assert_eq!(ask(code), [""; 0], "{code}");
    }
}

#[test]
fn any_text_can_be_read() {
    let text = include_str!("source.rs");
    let odd = "fn f( { let x = ; match { => } } impl for { struct A { x: , } enum B { , | |a| } ) ] } let é = 'a mod";
    // Every start of a text, as when it is typed, and every end.
    for text in [&text[..4000], odd] {
        for (at, _) in text.char_indices() {
            for part in [&text[..at], &text[at..]] {
                let source = crate::source::Source::new(part.to_owned());
                assert!(source.binds.iter().all(|b| b.live.start <= b.live.end && b.live.end <= part.len()));
                assert!(source.decls.iter().all(|d| part[d.shown.clone()].contains(&d.name)), "{part}");
            }
        }
    }
    let deep = "mod a {".repeat(50_000);
    crate::source::Source::new(deep);
}

const REPORT: &str = "\
error[E0382]: `x` is used after it was moved
  --> src/lib.rt:12:5
   |
12 |     xy
   |     ^^
note: the move is at src/lib.rt:9:1
  |
9 | f(x);
  | ^
note: you may mean `a::x`

warning: unused variable: `y` [unused_variables]
 --> src/a:b.rt:1:2
  |
1 | y
  | ^

error: this needs `--unproved`
found 2 errors";

#[test]
fn a_report_gives_each_problem_with_its_place() {
    let found = problems(REPORT);
    let place = |path: &str, line, column, width| Place { path: path.to_owned(), line, column, width };
    assert_eq!(found.len(), 2);
    assert!(found[0].is_error);
    assert_eq!(found[0].code.as_deref(), Some("E0382"));
    assert_eq!(found[0].message, "`x` is used after it was moved\nyou may mean `a::x`");
    assert_eq!(found[0].place, place("src/lib.rt", 12, 5, 2));
    assert_eq!(found[0].notes, [("the move is".to_owned(), place("src/lib.rt", 9, 1, 1))]);
    assert!(!found[1].is_error);
    assert_eq!(found[1].message, "unused variable: `y` [unused_variables]");
    assert_eq!(found[1].place, place("src/a:b.rt", 1, 2, 1));
    assert_eq!(problems("error: a\n --> src/lib.rt:0:1\n --> x\n"), []);
}

#[cfg(unix)]
#[test]
fn the_copy_has_the_open_text_and_leaves_the_workspace_alone() {
    let folder = Folder::new(&[("src/lib.rt", "old"), ("src/a.rt", "a"), ("specs/Lib.antt", "spec")]);
    let texts = [("src/lib.rt", "new"), ("src/b.rt", "b"), ("gone/c.rt", "c")];
    let texts: HashMap<PathBuf, String> = texts.iter().map(|(p, t)| (folder.0.join(p), (*t).to_owned())).collect();
    let shadow = Shadow::new(&folder.0, &texts).unwrap();
    let root = shadow.root();
    for (path, text) in [("src/lib.rt", "new"), ("src/a.rt", "a"), ("src/b.rt", "b"), ("specs/Lib.antt", "spec")] {
        assert_eq!(fs::read_to_string(root.join(path)).unwrap(), text, "{path}");
    }
    use std::os::unix::fs::PermissionsExt;
    assert_eq!(fs::metadata(root.parent().unwrap()).unwrap().permissions().mode() & 0o777, 0o700);

    let original = |path: &Path| shadow.original(&folder.0, path);
    assert_eq!(original(Path::new("./src/lib.rt")), folder.0.join("src/lib.rt"));
    assert_eq!(original(&root.join("src/lib.rt")), folder.0.join("src/lib.rt"));
    assert_eq!(original(Path::new("/lib/core.rt")), Path::new("/lib/core.rt"));

    drop(shadow);
    assert!(!root.parent().unwrap().exists());
    assert_eq!(fs::read_to_string(folder.0.join("src/lib.rt")).unwrap(), "old");
    assert_eq!(fs::read_to_string(folder.0.join("specs/Lib.antt")).unwrap(), "spec");
    assert!(!folder.0.join("src/b.rt").exists());
}

/// An editor that speaks to a server.
struct Editor {
    server: Server,
    folder: Folder,
    now: Instant,
}

impl Editor {
    fn new(check: &[&str], files: &[(&str, &str)]) -> Editor {
        Editor::started(&[], check, files, "{}")
    }

    /// An editor with a command for goals as well, and what it says that it can do.
    fn started(goals: &[&str], check: &[&str], files: &[(&str, &str)], capabilities: &str) -> Editor {
        let words = |words: &[&str]| words.iter().map(|w| (*w).to_owned()).collect::<Vec<_>>();
        let server = Server::new(words(check)).with_goals(words(goals));
        let mut editor = Editor { server, folder: Folder::new(files), now: Instant::now() };
        let root = uri_of(&editor.folder.0).unwrap();
        let answer = editor.ask("initialize", &format!(r#"{{"rootUri":"{root}","capabilities":{capabilities}}}"#));
        assert!(answer.contains(r#""change":1"#), "{answer}");
        editor
    }

    /// The answer to a request, as text.
    fn ask(&mut self, method: &str, params: &str) -> String {
        let message = format!(r#"{{"jsonrpc":"2.0","id":"a","method":"{method}","params":{params}}}"#);
        let answers = self.server.read(message.as_bytes());
        assert_eq!(answers.len(), 1);
        assert_eq!(answers[0].get("id"), Some(&Value::String("a".to_owned())));
        json::encode(&answers[0])
    }

    fn tell(&mut self, method: &str, path: &str, rest: &str) {
        let uri = self.folder.uri(path);
        let message = format!(r#"{{"jsonrpc":"2.0","method":"{method}","params":{{"textDocument":{{"uri":"{uri}"{rest}}}}}"#);
        assert_eq!(self.server.read(message.as_bytes()), []);
        self.now = Instant::now();
    }

    fn open(&mut self, path: &str, text: &str) {
        let text = json::encode(&Value::String(text.to_owned()));
        self.tell("textDocument/didOpen", path, &format!(r#","text":{text}}}"#));
    }

    fn change(&mut self, path: &str, text: &str) {
        let text = json::encode(&Value::String(text.to_owned()));
        self.tell("textDocument/didChange", path, &format!(r#"}},"contentChanges":[{{"text":"no"}},{{"text":{text}}}]"#));
    }

    /// Starts the check that is due.
    fn start(&mut self) {
        assert_eq!(self.server.tick(self.now), [], "nothing starts before the pause");
        self.now += PAUSE + Duration::from_secs(1);
        self.server.tick(self.now);
    }

    /// What the check that is due led to, as text.
    fn check(&mut self) -> Vec<String> {
        self.now += PAUSE + Duration::from_secs(1);
        let end = Instant::now() + Duration::from_secs(30);
        while Instant::now() < end {
            let messages = self.server.tick(self.now);
            if !messages.is_empty() {
                return messages.iter().map(json::encode).collect();
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        panic!("the check did not end");
    }
}

/// A stand-in for the compiler: each line with `bad` is an error, and it fails then.
#[cfg(unix)]
const COMPILER: [&str; 3] = [
    "sh",
    "-c",
    "awk '/bad/ { print \"error[E0382]: \" $0 \"\\n --> src/lib.rt:\" NR \":2\\n\" }' src/lib.rt > '{out}'
     cat '{out}'
     ! grep -q error '{out}'",
];

#[cfg(unix)]
#[test]
fn errors_come_from_the_text_in_the_editor_and_go_with_it() {
    let mut editor = Editor::new(&COMPILER, &[("src/lib.rt", "fine")]);
    let uri = editor.folder.uri("src/lib.rt");
    editor.open("src/lib.rt", "fine\n𝄞bad");
    let messages = editor.check();
    assert_eq!(messages.len(), 1);
    assert!(messages[0].contains(&format!(r#""uri":"{uri}""#)), "{}", messages[0]);
    assert!(messages[0].contains(r#""message":"𝄞bad","code":"E0382""#), "{}", messages[0]);
    // Column 2 of characters is after a character of two units.
    let range = r#""range":{"start":{"line":1,"character":2},"end":{"line":1,"character":3}}"#;
    assert!(messages[0].contains(range), "{}", messages[0]);

    editor.change("src/lib.rt", "fine");
    let messages = editor.check();
    assert!(messages[0].contains(r#""diagnostics":[]"#), "{messages:?}");
    assert_eq!(fs::read_to_string(editor.folder.0.join("src/lib.rt")).unwrap(), "fine");
}

#[cfg(unix)]
#[test]
fn a_change_stops_the_check_of_the_old_text() {
    let check = ["sh", "-c", "grep -q slow src/lib.rt && sleep 30; echo \"error: $(cat src/lib.rt)\"; echo ' --> src/lib.rt:1:1'; exit 1"];
    let mut editor = Editor::new(&check, &[("src/lib.rt", "")]);
    editor.open("src/lib.rt", "slow");
    editor.start();
    let begin = Instant::now();
    editor.change("src/lib.rt", "quick");
    let messages = editor.check();
    assert!(messages[0].contains(r#""message":"quick""#), "{messages:?}");
    assert!(begin.elapsed() < Duration::from_secs(20));
}

#[cfg(unix)]
#[test]
fn a_check_that_can_not_run_says_so() {
    let mut editor = Editor::new(&["/no/such/program"], &[("src/lib.rt", "")]);
    editor.open("src/lib.rt", "");
    let messages = editor.check();
    assert!(messages[0].contains("window/showMessage") && messages[0].contains("could not run"), "{messages:?}");

    // A failure with no place is passed on, and is not taken for a crate without errors.
    let mut editor = Editor::new(&["sh", "-c", "echo 'error: no such crate: core'; exit 1"], &[("src/lib.rt", "")]);
    editor.open("src/lib.rt", "");
    let messages = editor.check();
    assert!(messages[0].contains("window/logMessage") && messages[0].contains("no such crate: core"), "{messages:?}");
}

#[test]
fn a_session_answers_each_request() {
    let mut editor = Editor::new(&[], &[("src/lib.rt", "")]);
    let uri = editor.folder.uri("src/lib.rt");
    let text = "/// Doc.\nfn go() {}\nfn f() { go(); }";
    editor.open("src/lib.rt", text);
    // With no check command, nothing is run.
    assert!(editor.server.tick(editor.now + PAUSE * 2).is_empty());
    let place = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":2,"character":10}}}}"#);
    let range = r#""range":{"start":{"line":1,"character":3},"end":{"line":1,"character":5}}"#;
    let answer = editor.ask("textDocument/definition", &place);
    assert!(answer.contains(&format!(r#""result":[{{"uri":"{uri}",{range}}}]"#)), "{answer}");
    let answer = editor.ask("textDocument/hover", &place);
    assert!(answer.contains("```rust\\nfn go()\\n```\\n\\nDoc."), "{answer}");
    let answer = editor.ask("textDocument/completion", &place);
    assert!(answer.contains(r#"{"label":"go","kind":3,"sortText":"1go","detail":"fn go()"}"#), "{answer}");

    assert!(editor.ask("textDocument/hover", "{}").contains(r#""result":null"#));
    let asked = |more: &str| format!("{},{more}}}", place.strip_suffix('}').unwrap());
    let used = r#""range":{"start":{"line":2,"character":9},"end":{"line":2,"character":11}}"#;
    let answer = editor.ask("textDocument/references", &place);
    assert!(answer.contains(range) && answer.contains(used), "{answer}");
    let answer = editor.ask("textDocument/references", &asked(r#""context":{"includeDeclaration":false}"#));
    assert!(!answer.contains(range) && answer.contains(used), "{answer}");
    let answer = editor.ask("textDocument/prepareRename", &place);
    assert!(answer.contains(&used.replace("\"range\"", "\"result\"")), "{answer}");
    let answer = editor.ask("textDocument/rename", &asked(r#""newName":"r#run""#));
    let edits = format!(r#""result":{{"changes":{{"{uri}":[{{{range},"newText":"run"}},{{{used},"newText":"run"}}]}}}}"#);
    assert!(answer.contains(&edits), "{answer}");
    for more in [r#""newName":"f""#, r#""newName":1"#] {
        let answer = editor.ask("textDocument/rename", &asked(more));
        assert!(answer.contains("-32803"), "{answer}");
    }
    // This editor has not said that it knows trees.
    let answer = editor.ask("textDocument/documentSymbol", &place);
    let whole = r#""range":{"start":{"line":1,"character":0},"end":{"line":1,"character":10}}"#;
    assert!(answer.contains(&format!(r#"{{"name":"go","kind":12,"location":{{"uri":"{uri}",{whole}}}}}"#)), "{answer}");
    let tree = r#"{"capabilities":{"textDocument":{"documentSymbol":{"hierarchicalDocumentSymbolSupport":true}}}}"#;
    let mut other = Editor { server: Server::new(Vec::new()), folder: Folder::new(&[]), now: Instant::now() };
    other.ask("initialize", tree);
    other.open("a.rt", text);
    let answer = other.ask("textDocument/documentSymbol", &format!(r#"{{"textDocument":{{"uri":"{}"}}}}"#, other.folder.uri("a.rt")));
    let selection = range.replace("\"range\"", "\"selectionRange\"");
    assert!(answer.contains(&format!(r#"{{"name":"go","kind":12,{whole},{selection},"children":[]}}"#)), "{answer}");

    assert!(editor.ask("textDocument/foldingRange", "{}").contains("-32601"));
    let answer = json::encode(&editor.server.read(b"{")[0]);
    assert!(answer.contains("-32700") && answer.contains(r#""id":null"#), "{answer}");
    assert!(editor.ask("shutdown", "null").contains(r#""result":null"#));
    assert!(editor.ask("textDocument/hover", &place).contains("-32600"));
}

#[cfg(unix)]
#[test]
fn a_copy_never_writes_to_the_workspace() {
    let folder = Folder::new(&[("src/lib.rt", "old")]);
    // The second is the same file where the disk takes capitals and small letters
    // for the same.
    for name in ["src/lib.rt", "src/LIB.rt"] {
        let texts = HashMap::from([(folder.0.join(name), "new".to_owned())]);
        let shadow = Shadow::new(&folder.0, &texts).unwrap();
        assert_eq!(fs::read_to_string(shadow.root().join(name)).unwrap(), "new");
        assert_eq!(fs::read_to_string(folder.0.join("src/lib.rt")).unwrap(), "old");
        // Many at once each get a folder of their own.
        std::thread::scope(|scope| {
            for _ in 0..8 {
                scope.spawn(|| (0..50).for_each(|_| drop(Shadow::new(&folder.0, &texts).unwrap())));
            }
        });
    }
}

#[cfg(unix)]
#[test]
fn nothing_outside_the_workspace_is_read_for_a_request() {
    use std::os::unix::fs::symlink;
    let other = Folder::new(&[("a.rt", "fn go() {}"), ("b/c.rt", "fn stay() {}")]);
    let mut editor = Editor::new(&[], &[("src/lib.rt", "fn go() {}")]);
    symlink(&other.0, editor.folder.0.join("linked")).unwrap();
    symlink(other.0.join("a.rt"), editor.folder.0.join("src/a.rt")).unwrap();
    let inside = editor.folder.uri("src/lib.rt");
    let out = [other.uri("a.rt"), editor.folder.uri("linked/a.rt"), editor.folder.uri("src/a.rt"), format!("{inside}/../../../{}", other.0.join("a.rt").display())];
    let ask = |editor: &mut Editor, method: &str, uri: &str| {
        editor.ask(&format!("textDocument/{method}"), &format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":0,"character":3}}}}"#))
    };
    for method in ["hover", "definition", "references", "completion", "documentSymbol"] {
        assert!(!ask(&mut editor, method, &inside).contains(r#""result":null"#), "{method}");
        for uri in &out {
            assert!(ask(&mut editor, method, uri).contains(r#""result":null"#), "{method} {uri}");
        }
    }
    // The editor has given the text of an open one, but not of what is beside it.
    let text = "fn go() { stay(); }";
    let open = format!(r#"{{"method":"textDocument/didOpen","params":{{"textDocument":{{"uri":"{}","text":"{text}"}}}}}}"#, out[0]);
    editor.server.read(open.as_bytes());
    assert!(ask(&mut editor, "hover", &out[0]).contains("fn go()"));
    let of_stay = format!(r#"{{"textDocument":{{"uri":"{}"}},"position":{{"line":0,"character":12}}}}"#, out[0]);
    assert!(editor.ask("textDocument/definition", &of_stay).contains(r#""result":null"#));
}

/// Asks for a rename to `new` of the name at the start of a line's column.
fn ask_rename(editor: &mut Editor, uri: &str, character: usize) -> String {
    let place = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":0,"character":{character}}},"newName":"new"}}"#);
    let first = editor.ask("textDocument/prepareRename", &place);
    let answer = editor.ask("textDocument/rename", &place);
    // The editor hears of a refusal before the user has typed a name.
    assert_eq!(first.contains("-32803"), answer.contains("-32803"), "{first} {answer}");
    answer
}

#[cfg(unix)]
#[test]
fn a_rename_stays_in_the_workspace_and_off_unsaved_text() {
    use std::os::unix::fs::symlink;
    let refused = |answer: String, why: &str| assert!(answer.contains("-32803") && answer.contains(why), "{answer}");
    // An open file outside, whose folder has another one with the name.
    let other = Folder::new(&[("lib.rt", "fn go() {}"), ("b.rt", "fn f() { crate::go(); }")]);
    let mut editor = Editor::new(&[], &[("src/lib.rt", "")]);
    let open = |editor: &mut Editor, uri: &str, text: &str| {
        let open = format!(r#"{{"method":"textDocument/didOpen","params":{{"textDocument":{{"uri":"{uri}","text":"{text}"}}}}}}"#);
        editor.server.read(open.as_bytes());
    };
    open(&mut editor, &other.uri("lib.rt"), "fn go() {}");
    refused(ask_rename(&mut editor, &other.uri("lib.rt"), 3), "not a file of the workspace");
    // A variable too, which is only ever in one file.
    open(&mut editor, &other.uri("lib.rt"), "fn go(x: u8) {}");
    refused(ask_rename(&mut editor, &other.uri("lib.rt"), 6), "not a file of the workspace");

    // The same through a link in the workspace.
    symlink(&other.0, editor.folder.0.join("linked")).unwrap();
    let linked = editor.folder.uri("linked/lib.rt");
    open(&mut editor, &linked, "fn go() {}");
    refused(ask_rename(&mut editor, &linked, 3), "not a file of the workspace");

    // An open file that the editor reached by a link, here one in a hidden folder,
    // which is not searched: its text is not the disk's.
    let mut editor = Editor::new(&[], &[("src/lib.rt", "pub fn go() {}"), ("src/a.rt", "")]);
    symlink(editor.folder.0.join("src"), editor.folder.0.join(".other")).unwrap();
    editor.open(".other/a.rt", "fn f() { crate::go(); }");
    let lib = editor.folder.uri("src/lib.rt");
    refused(ask_rename(&mut editor, &lib, 7), ".other/a.rt");
    // Also when the unsaved text no longer has the name.
    editor.open(".other/a.rt", "");
    fs::write(editor.folder.0.join("src/a.rt"), "fn f() { crate::go(); }").unwrap();
    refused(ask_rename(&mut editor, &lib, 7), ".other/a.rt");
    editor.tell("textDocument/didClose", ".other/a.rt", "}");
    fs::remove_file(editor.folder.0.join(".other")).unwrap();
    assert!(ask_rename(&mut editor, &lib, 7).contains(&editor.folder.uri("src/a.rt")));
    // Where the disk takes capitals and small letters for the same.
    if editor.folder.0.join("SRC").exists() {
        editor.open("SRC/a.rt", "");
        refused(ask_rename(&mut editor, &lib, 7), "SRC/a.rt");
    }
}

#[cfg(unix)]
#[test]
fn a_rename_is_refused_if_a_file_could_not_be_looked_at() {
    use std::os::unix::fs::{symlink, PermissionsExt};
    let other = Folder::new(&[("go.rt", "fn f() { go(); }"), ("no.rt", "fn f() {}"), ("go.antt", "a = go")]);
    let mut editor = Editor::new(&[], &[("src/lib.rt", "pub fn go() {}"), ("specs/Lib.antt", ""), ("src/deep/a.rt", "")]);
    let (root, lib) = (editor.folder.0.clone(), editor.folder.uri("src/lib.rt"));
    let mut check = |why: Option<&str>| {
        let answer = ask_rename(&mut editor, &lib, 7);
        match why {
            Some(why) => assert!(answer.contains("-32803") && answer.contains(why), "{why}: {answer}"),
            None => assert!(answer.contains(r#""newText":"new""#), "{answer}"),
        }
    };
    check(None);
    fs::write(root.join("src/b.rt"), b"// \xff\nfn f() { go(); }").unwrap();
    check(Some("src/b.rt"));
    // Without the name in it, it does not matter.
    fs::write(root.join("src/b.rt"), b"// \xff").unwrap();
    check(None);
    fs::File::create(root.join("src/b.rt")).unwrap().set_len((8 << 20) + 1).unwrap();
    check(Some("src/b.rt"));
    fs::remove_file(root.join("src/b.rt")).unwrap();

    symlink(other.0.join("no.rt"), root.join("src/b.rt")).unwrap();
    check(None);
    symlink(other.0.join("go.rt"), root.join("src/c.rt")).unwrap();
    check(Some("src/c.rt"));
    fs::remove_file(root.join("src/c.rt")).unwrap();
    symlink(other.0.join("go.antt"), root.join("specs/C.antt")).unwrap();
    check(Some("specs/C.antt"));
    fs::remove_file(root.join("specs/C.antt")).unwrap();
    symlink(&other.0, root.join("src/more")).unwrap();
    check(Some("src/more/go"));
    fs::remove_file(root.join("src/more")).unwrap();
    // A link that leads around, and one that leads nowhere.
    symlink(&root, root.join("src/around")).unwrap();
    symlink(root.join("gone.rt"), root.join("src/gone.rt")).unwrap();
    check(Some("src/around"));
    fs::remove_file(root.join("src/around")).unwrap();
    check(None);

    let deep = root.join("src/deep");
    fs::set_permissions(&deep, fs::Permissions::from_mode(0)).unwrap();
    // The superuser can read it all the same.
    let is_closed = fs::read_dir(&deep).is_err();
    if is_closed {
        check(Some("src/deep"));
    }
    fs::set_permissions(&deep, fs::Permissions::from_mode(0o700)).unwrap();
    check(None);
}

#[test]
fn a_rename_goes_by_the_unsaved_text_of_a_proof() {
    let mut editor = Editor::new(&[], &[("src/lib.rt", "fn go() {}"), ("specs/Lib.antt", "a = go")]);
    let lib = editor.folder.uri("src/lib.rt");
    assert!(ask_rename(&mut editor, &lib, 3).contains("a proof or spec has it"));
    editor.open("specs/Lib.antt", "a = b");
    assert!(ask_rename(&mut editor, &lib, 3).contains(r#""newText":"new""#));
    fs::write(editor.folder.0.join("specs/Lib.antt"), "a = b").unwrap();
    editor.open("specs/Lib.antt", "a = b\nb = go");
    assert!(ask_rename(&mut editor, &lib, 3).contains("specs/Lib.antt:2 a proof or spec has it"));
}

#[test]
fn a_rename_says_which_text_it_is_for() {
    let files = [("src/lib.rt", "pub fn go() {}"), ("src/a.rt", "fn f() { crate::go(); }"), ("src/b.rt", "fn f() { crate::go(); }")];
    let mut editor = Editor { server: Server::new(Vec::new()), folder: Folder::new(&files), now: Instant::now() };
    let root = uri_of(&editor.folder.0).unwrap();
    let can = r#"{"workspace":{"workspaceEdit":{"documentChanges":true}}}"#;
    editor.ask("initialize", &format!(r#"{{"rootUri":"{root}","capabilities":{can}}}"#));
    editor.tell("textDocument/didOpen", "src/lib.rt", r#","version":3,"text":"pub fn go() {}"}"#);
    // An editor that gives no version gets none back.
    editor.open("src/a.rt", "fn f() { crate::go(); }");
    let of = |editor: &Editor, path: &str, version: &str| format!(r#"{{"textDocument":{{"uri":"{}","version":{version}}},"edits":[{{"#, editor.folder.uri(path));
    let lib = editor.folder.uri("src/lib.rt");
    let answer = ask_rename(&mut editor, &lib, 7);
    for (path, version) in [("src/lib.rt", "3"), ("src/a.rt", "null"), ("src/b.rt", "null")] {
        assert!(answer.contains(&of(&editor, path, version)), "{path}: {answer}");
    }
    assert!(answer.contains(r#""result":{"documentChanges":[{"#) && !answer.contains(r#""changes""#), "{answer}");
    editor.tell("textDocument/didChange", "src/lib.rt", r#","version":4},"contentChanges":[{"text":"pub fn go() { }"}]"#);
    assert!(ask_rename(&mut editor, &lib, 7).contains(&of(&editor, "src/lib.rt", "4")));
}

/// Runs editor/tests.js in a folder.
#[cfg(unix)]
fn node(folder: &Path, words: &[&str]) {
    // This file is lsp/src/tests.rs; the extension is in lsp/editor.
    let script = Path::new(file!()).ancestors().nth(2).unwrap().join("editor/tests.js").canonicalize().unwrap();
    let mut node = process::Command::new("node");
    let out = node.arg(script).args(words).current_dir(folder).output().expect("node runs (the stack tests need Node.js)");
    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
}

#[cfg(unix)]
#[test]
fn the_editor_reports_proof_inputs_only_when_requested() {
    let folder = Folder::new(&[]);
    node(&folder.0, &["inputs"]);
}

#[cfg(unix)]
#[test]
fn the_editor_extension_shows_what_the_server_says() {
    let folder = Folder::new(&[("src/lib.rt", "")]);
    let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let port = listener.local_addr().unwrap().port().to_string();
    // The extension starts a script that passes its input and output on to here.
    let (sender, receiver) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let stream = stream.unwrap();
            let input = io::BufReader::new(stream.try_clone().unwrap());
            let server = Server::new(COMPILER.iter().map(|w| (*w).to_owned()).collect());
            sender.send(run(input, stream, server).unwrap()).unwrap();
        }
    });
    node(&folder.0, &["session", &port]);
    // It started two servers, and each was shut down as the protocol asks.
    for _ in 0..2 {
        assert_eq!(receiver.recv_timeout(Duration::from_secs(10)), Ok(true));
    }
    assert!(receiver.try_recv().is_err());
}

#[cfg(unix)]
#[test]
fn the_editor_grammar_knows_the_words_of_the_language() {
    let words: Vec<&str> = ["grammar"].into_iter().chain(crate::source::KEYWORDS).collect();
    node(Path::new("."), &words);
}

#[test]
fn the_server_ends_as_the_editor_asks() {
    let message = |text: &str| format!("Content-Length: {}\r\n\r\n{text}", text.len());
    let early = message(r#"{"id":1,"method":"textDocument/hover"}"#);
    let start = message(r#"{"id":2,"method":"initialize","params":{}}"#);
    let shutdown = message(r#"{"id":3,"method":"shutdown"}"#);
    let exit = message(r#"{"method":"exit"}"#);
    for (input, was_shut_down, answers) in [
        (format!("{early}{start}{shutdown}{exit}{start}"), true, 3),
        (format!("{start}{exit}"), false, 1),
        (start.clone(), false, 1),
    ] {
        let mut output = Vec::new();
        let ended = run(io::Cursor::new(input.into_bytes()), &mut output, Server::new(Vec::new())).unwrap();
        assert_eq!(ended, was_shut_down);
        let output = String::from_utf8(output).unwrap();
        assert_eq!(output.matches("Content-Length").count(), answers, "{output}");
        assert_eq!(output.contains("-32002"), answers == 3);
    }
}

#[test]
fn text_that_looks_ahead_from_each_word_is_read_in_one_pass() {
    // Each of these makes every word look for the end of a statement, an arm or a pattern, which is not
    // there: n words cost n * n steps, and a file of a megabyte kept the server busy for minutes.
    let n = 40_000;
    for word in ["fn ", "let ", "for ", "=> ", "a => ", "where ", "if let "] {
        let text = word.repeat(n);
        let (tell, hear) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            let source = crate::source::Source::new(text);
            let _ = tell.send(source.tokens.len());
        });
        let tokens = hear.recv_timeout(std::time::Duration::from_secs(20));
        assert!(tokens.is_ok(), "{word:?} repeated {n} times was not read in 20 seconds");
    }
    // Code that someone wrote is nowhere near the limit.
    let code = "fn f(x: u8) {\nlet y = 1;\nfor z in x { match z { A(w) => w, _ => y } }\n}\n".repeat(2_000);
    let source = crate::source::Source::new(code);
    assert_eq!(source.binds.len(), 2_000 * 4, "x, y, z and w of each copy are found");
}

#[test]
fn hover_over_a_declaration_with_wide_blanks_does_not_cut_one() {
    // The first line is indented by one byte, the second starts with a blank of three: moving the text
    // left by one byte cut that blank in two, and the server stopped.
    let text = "struct P {\n x: Map<u8,\n\u{3000}u8>,\n}\nfn f() { p.<|>x; }";
    let hovered = found(&[("src/lib.rt", text)]);
    assert_eq!(hovered.len(), 1);
    assert_eq!(hovered[0].code, "x: Map<u8,\n\u{3000}u8>");
    let text = "struct P {\n\tx: Map<u8,\n\u{a0}\u{a0}u8>,\n}\nfn f() { p.<|>x; }";
    assert_eq!(found(&[("src/lib.rt", text)])[0].code, "x: Map<u8,\n\u{a0}\u{a0}u8>");
}

// Open goals.

fn read(report: &str) -> Report {
    read_report(report.as_bytes()).unwrap()
}

/// The line of a run that says that a goal is not proved.
fn goal_line(file: &str, line: usize, column: usize, status: &str, name: &str, answer: bool) -> String {
    let paste = "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃this_target : ThisTarget⦄ where\nfrom Rattle.c.crate.needs use f-NAME-goal\npub f-NAME {𝓁} : f-NAME-goal {𝓁}\nf-NAME known = grind_qf\n".replace("NAME", name);
    let paste = Value::String(paste);
    let paste = if answer { format!(r#"{{"purpose":"answer","file":"proofs/","text":{}}}"#, json::encode(&paste)) } else { String::new() };
    format!(
        r#"{{"reason":"goal","version":1,"id":0,"kind":"goal","severity":"error","code":"rattle.open-goal","status":"{status}","crate":"c","declaration":"f","declaration_at":{{"line":1,"column":1}},"name":"{name}","message":"a + 1 < 256","file":"{file}","line":{line},"column":{column},"facts":[{{"name":"requires","text":"a < 255","given":false}}],"notes":["`grind_qf`: the goal does not follow."],"paste":[{paste}]}}"#
    )
}

fn finished(verdict: &str) -> String {
    let (status, goals) = match verdict {
        "refused" => (101, 1),
        "proved" => (0, 0),
        _ => (1, 0),
    };
    format!(r#"{{"reason":"prove-finished","version":1,"verdict":"{verdict}","exit_status":{status},"goals":{goals},"errors":0,"message":null}}"#)
}

const LIB: &str = "fn f(a: u8) -> u8 {\n    a + 1\n}\n";

/// A stand-in for `cargo rattle prove --message-format json`: it counts its runs and prints `goals.jsonl`.
#[cfg(unix)]
const PROVE: [&str; 3] = ["sh", "-c", r#"echo run >> ran; cat goals.jsonl
case "$(tail -n 1 goals.jsonl)" in
    *'"exit_status":101,'*) exit 101 ;;
    *'"exit_status":1,'*) exit 1 ;;
esac"#];

#[cfg(unix)]
fn write(editor: &Editor, path: &str, text: &str) {
    let path = editor.folder.0.join(path);
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

/// Everything that a check and a run say until both have ended, as texts.
#[cfg(unix)]
fn run_ends(editor: &mut Editor) -> Vec<String> {
    let (end, mut all) = (Instant::now() + Duration::from_secs(30), Vec::new());
    loop {
        editor.now += PAUSE + Duration::from_secs(1);
        all.extend(editor.server.tick(editor.now).iter().map(json::encode));
        if editor.server.is_idle() {
            return all;
        }
        assert!(Instant::now() < end, "the run did not end");
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// The problems that the editor was last told of for a file.
#[cfg(unix)]
fn last_shown(messages: &[String]) -> &String {
    messages.iter().rev().find(|m| m.contains("publishDiagnostics")).expect("a list of problems")
}

#[cfg(unix)]
fn session_with_a_goal(capabilities: &str, status: &str) -> Editor {
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", LIB), ("goals.jsonl", "")], capabilities);
    let goals = format!("{}\n{}\n", goal_line("src/lib.rt", 2, 5, status, "overflow_add-result", true), finished("refused"));
    write(&editor, "goals.jsonl", &goals);
    editor.open("src/lib.rt", LIB);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    editor
}

#[cfg(unix)]
#[test]
fn a_run_for_goals_starts_when_a_file_is_saved_and_never_while_typing() {
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", LIB), ("goals.jsonl", "")], "{}");
    let goals = format!("{}\n{}\n", goal_line("src/lib.rt", 2, 5, "open", "overflow_add-result", true), finished("refused"));
    write(&editor, "goals.jsonl", &goals);
    editor.open("src/lib.rt", LIB);
    for text in ["//", "// a", "// ab"] {
        editor.change("src/lib.rt", &format!("{LIB}{text}"));
        editor.now += PAUSE * 4;
        assert_eq!(editor.server.tick(editor.now), [], "typing starts nothing");
    }
    std::thread::sleep(Duration::from_millis(200));
    assert!(!editor.folder.0.join("ran").exists());

    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let messages = run_ends(&mut editor);
    assert_eq!(fs::read_to_string(editor.folder.0.join("ran")).unwrap(), "run\n");
    let shown = messages.iter().find(|m| m.contains("publishDiagnostics")).unwrap();
    // Line 2 from 1 is line 1 from 0. The column 5 from 1 is 4. The range ends where the text ends.
    assert!(shown.contains(r#""range":{"start":{"line":1,"character":4},"end":{"line":1,"character":9}}"#), "{shown}");
    assert!(shown.contains(r#""severity":1,"source":"rattle","code":"overflow_add-result""#), "{shown}");
    assert!(shown.contains(r#""message":"f: the goal overflow_add-result is open\na + 1 < 256""#), "{shown}");
    assert!(messages.iter().any(|m| m.contains("window/logMessage") && m.contains("1 open goals")), "{messages:?}");
    // Nothing runs again by itself.
    editor.now += PAUSE * 4;
    assert_eq!(editor.server.tick(editor.now), []);
    assert_eq!(fs::read_to_string(editor.folder.0.join("ran")).unwrap(), "run\n");
}

#[cfg(unix)]
#[test]
fn a_save_that_the_goals_do_not_depend_on_starts_nothing() {
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", LIB), ("notes.txt", "")], "{}");
    editor.tell("textDocument/didSave", "notes.txt", "}");
    run_ends(&mut editor);
    assert!(!editor.folder.0.join("ran").exists(), "a note is not proved");
    // With no command, nothing starts either.
    let mut editor = Editor::new(&[], &[("src/lib.rt", LIB)]);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    assert!(editor.server.is_idle());
}

/// A run that starts a process of its own, which writes a file after two seconds if it is still there.
#[cfg(unix)]
const SLOW: [&str; 3] = ["sh", "-c", "echo started >> started; (sleep 2; echo late >> late) & wait"];

#[cfg(unix)]
fn lines_of(editor: &Editor, file: &str) -> usize {
    fs::read_to_string(editor.folder.0.join(file)).map_or(0, |text| text.lines().count())
}

#[cfg(unix)]
fn tick_until(editor: &mut Editor, what: impl Fn(&Editor) -> bool) {
    let end = Instant::now() + Duration::from_secs(30);
    while !what(editor) {
        assert!(Instant::now() < end, "it did not happen");
        editor.server.tick(editor.now);
        std::thread::sleep(Duration::from_millis(10));
    }
}

#[cfg(unix)]
#[test]
fn one_run_at_a_time_and_a_new_save_ends_the_old_one_with_all_it_started() {
    let mut editor = Editor::started(&SLOW, &[], &[("src/lib.rt", LIB)], "{}");
    editor.open("src/lib.rt", LIB);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    tick_until(&mut editor, |e| lines_of(e, "started") == 1);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    // The second run starts at once: the first, which would end after two seconds, is not waited for.
    let soon = Instant::now() + Duration::from_millis(1500);
    while lines_of(&editor, "started") < 2 {
        assert!(Instant::now() < soon, "the second run waited for the first");
        editor.server.tick(editor.now);
        std::thread::sleep(Duration::from_millis(10));
    }
    // The second run's process writes after two seconds. The first run's would have written before it.
    tick_until(&mut editor, |e| lines_of(e, "late") >= 1);
    std::thread::sleep(Duration::from_millis(1000));
    editor.server.tick(editor.now);
    assert_eq!(lines_of(&editor, "started"), 2, "one run for each save");
    assert_eq!(lines_of(&editor, "late"), 1, "only the second run's process was left to write");
}

#[cfg(unix)]
#[test]
fn a_run_can_be_stopped_and_says_so() {
    let mut editor = Editor::started(&SLOW, &[], &[("src/lib.rt", LIB)], "{}");
    editor.open("src/lib.rt", LIB);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    tick_until(&mut editor, |e| lines_of(e, "started") == 1);
    let answer = editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.stop"}"#);
    assert!(answer.contains(r#""result":true"#), "{answer}");
    let said: Vec<String> = editor.server.tick(editor.now).iter().map(json::encode).collect();
    assert!(said.iter().any(|m| m.contains("The proof run was stopped.")), "{said:?}");
    std::thread::sleep(Duration::from_millis(2600));
    assert_eq!(lines_of(&editor, "late"), 0, "what the run started is gone too");
    assert!(editor.server.is_idle());
    // There is nothing to stop now, and a command that is not known is refused.
    assert!(editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.stop"}"#).contains(r#""result":false"#));
    assert!(editor.ask("workspace/executeCommand", r#"{"command":"other"}"#).contains("-32803"));
    // The editor can ask for a run without saving.
    assert!(editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.run"}"#).contains(r#""result":null"#));
    tick_until(&mut editor, |e| lines_of(e, "started") == 2);
}

#[cfg(unix)]
#[test]
fn a_goal_has_a_hover_and_an_action_that_adds_its_answer() {
    let caps = r#"{"workspace":{"workspaceEdit":{"documentChanges":true,"resourceOperations":["create"]}}}"#;
    let mut editor = session_with_a_goal(caps, "refused");
    run_ends(&mut editor);
    let uri = editor.folder.uri("src/lib.rt");
    let line = |n: usize| format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":{n},"character":6}}}}"#);
    let answer = editor.ask("textDocument/hover", &line(1));
    assert!(answer.contains("Goal `overflow_add-result` of `f` is refused."), "{answer}");
    assert!(answer.contains("a + 1 < 256") && answer.contains("`requires` : ` a < 255 `") && answer.contains("does not follow"), "{answer}");
    assert!(!editor.ask("textDocument/hover", &line(0)).contains("Goal"), "no goal on the first line");

    // The proof file is not there yet, so the action makes it.
    let range = |from: usize, to: usize| format!(r#"{{"textDocument":{{"uri":"{uri}"}},"range":{{"start":{{"line":{from},"character":0}},"end":{{"line":{to},"character":0}}}},"context":{{"diagnostics":[]}}}}"#);
    let answer = editor.ask("textDocument/codeAction", &range(1, 1));
    let proofs = editor.folder.uri("proofs/Lib.antt");
    assert!(answer.contains("Add the answer of goal overflow_add-result to proofs/Lib.antt"), "{answer}");
    assert!(answer.contains(&format!(r#"{{"kind":"create","uri":"{proofs}","options":{{"ignoreIfExists":true}}}}"#)), "{answer}");
    assert!(answer.contains(r#""newText":"from RattleGenerated.Prelude use ThisTarget\nmod proofs"#), "{answer}");
    assert!(answer.contains(r#"f-overflow_add-result known = grind_qf\n"}]"#), "{answer}");
    assert!(editor.ask("textDocument/codeAction", &range(2, 2)).contains(r#""result":[]"#), "no goal there");
    assert!(editor.ask("textDocument/codeAction", &range(0, 5)).contains("Add the answer"), "a range over the line counts");

    // With a file that is there, the imports go after its `mod` line and the rest to its end.
    write(&editor, "proofs/Lib.antt", "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃this_target : ThisTarget⦄ where\n\npub a {𝓁} : a-goal {𝓁}\n");
    let answer = editor.ask("textDocument/codeAction", &range(1, 1));
    assert!(!answer.contains("create"), "{answer}");
    assert!(answer.contains(r#"{"range":{"start":{"line":2,"character":0},"end":{"line":2,"character":0}},"newText":"from Rattle.c.crate.needs use f-overflow_add-result-goal\n"}"#), "{answer}");
    assert!(answer.contains(r#""start":{"line":4,"character":0}"#), "{answer}");

    // An editor that can't make a file gets no action for a file that is not there.
    let mut other = session_with_a_goal("{}", "open");
    run_ends(&mut other);
    let uri = other.folder.uri("src/lib.rt");
    let asked = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"range":{{"start":{{"line":1,"character":0}},"end":{{"line":1,"character":0}}}},"context":{{"diagnostics":[]}}}}"#);
    assert!(other.ask("textDocument/codeAction", &asked).contains(r#""result":[]"#));
    write(&other, "proofs/Lib.antt", "");
    assert!(other.ask("textDocument/codeAction", &asked).contains(r#""changes":{"#), "an empty file is only written to");
}

#[cfg(unix)]
#[test]
fn a_dependency_edit_withholds_answers_even_when_a_disk_run_finishes() {
    let mut editor = session_with_a_goal("{}", "refused");
    write(&editor, "proofs/Lib.antt", "");
    write(&editor, "dep/src/lib.rt", "old");
    editor.open("dep/src/lib.rt", "old");
    let uri = editor.folder.uri("src/lib.rt");
    let at = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":1,"character":6}}}}"#);
    let range = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"range":{{"start":{{"line":1}},"end":{{"line":1}}}}}}"#);
    let available = |editor: &mut Editor, yes: bool| {
        assert_eq!(editor.ask("textDocument/hover", &at).contains("Goal `overflow_add-result`"), yes);
        assert_eq!(editor.ask("textDocument/codeAction", &range).contains("Add the answer"), yes);
    };
    run_ends(&mut editor);
    available(&mut editor, true);
    editor.change("dep/src/lib.rt", "new");
    available(&mut editor, false);
    assert!(last_shown(&run_ends(&mut editor)).contains("saved files"));
    assert_eq!(lines_of(&editor, "ran"), 1, "typing must not run the prover");

    // A save elsewhere cannot establish that every open buffer was proved.
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    assert!(last_shown(&run_ends(&mut editor)).contains("saved files"));
    available(&mut editor, false);
    write(&editor, "dep/src/lib.rt", "new");
    editor.tell("textDocument/didSave", "dep/src/lib.rt", "}");
    available(&mut editor, false);
    run_ends(&mut editor);
    available(&mut editor, true);

    // A cancelled replacement must not leave the previous answer available.
    editor.tell("textDocument/didSave", "dep/Rattle.json", "}");
    editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.stop"}"#);
    available(&mut editor, false);
    assert!(last_shown(&run_ends(&mut editor)).contains(r#""diagnostics":[]"#));
    editor.tell("textDocument/didSave", "dep/Rattle.json", "}");
    run_ends(&mut editor);
    available(&mut editor, true);

    // Restored unsaved buffers can arrive already edited, with no didChange.
    editor.open("dep/Rattle.lock.json", "unsaved");
    available(&mut editor, false);
    editor.tell("textDocument/didClose", "dep/Rattle.lock.json", "}");
    available(&mut editor, true);
}

#[cfg(unix)]
#[test]
fn a_pending_proof_uses_saved_positions_and_cannot_offer_edits_to_changed_text() {
    let mut editor = session_with_a_goal("{}", "refused");
    // The proof reads a two-line file. The editor no longer has line two.
    editor.change("src/lib.rt", "one line");
    let run = run_ends(&mut editor);
    let shown = last_shown(&run);
    assert!(shown.contains("[saved files]") && shown.contains("overflow_add-result"), "{shown}");
    editor.tell("textDocument/didClose", "src/lib.rt", "}");
    let restored = run_ends(&mut editor);
    let shown = last_shown(&restored);
    assert!(shown.contains("overflow_add-result") && !shown.contains("[saved files]"), "{shown}");
    editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.run"}"#);
    editor.ask("workspace/executeCommand", r#"{"command":"rattle.goals.stop"}"#);
    assert!(last_shown(&run_ends(&mut editor)).contains(r#""diagnostics":[]"#));
}

#[cfg(unix)]
#[test]
fn goals_and_the_problems_of_the_check_share_a_file_and_leave_each_other_alone() {
    let mut editor = Editor::started(&PROVE, &COMPILER, &[("src/lib.rt", "fine"), ("goals.jsonl", "")], "{}");
    let refused = format!("{}\n{}\n", goal_line("src/lib.rt", 1, 1, "open", "g", false), finished("refused"));
    editor.open("src/lib.rt", "fine\nbad");
    let first = run_ends(&mut editor);
    assert!(last_shown(&first).contains(r#""code":"E0382""#), "{first:?}");

    write(&editor, "goals.jsonl", &refused);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let both = run_ends(&mut editor);
    let shown = last_shown(&both);
    assert!(shown.contains(r#""code":"E0382""#) && shown.contains(r#""code":"g""#), "{shown}");

    // The proof ends: the check's problem stays.
    write(&editor, "goals.jsonl", &format!("{}\n", finished("proved")));
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let after = run_ends(&mut editor);
    let shown = last_shown(&after);
    assert!(shown.contains(r#""code":"E0382""#) && !shown.contains(r#""code":"g""#), "{shown}");

    // The check ends: the goal stays.
    write(&editor, "goals.jsonl", &refused);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    run_ends(&mut editor);
    editor.change("src/lib.rt", "fine");
    let cleared = run_ends(&mut editor);
    let shown = last_shown(&cleared);
    assert!(shown.contains(r#""code":"g""#) && !shown.contains("E0382"), "{shown}");
}

#[cfg(unix)]
#[test]
fn a_proof_that_is_done_or_that_did_not_say_clears_the_goals_and_says_why() {
    let mut editor = session_with_a_goal("{}", "open");
    let goal = goal_line("src/lib.rt", 2, 5, "open", "overflow_add-result", true);
    assert!(last_shown(&run_ends(&mut editor)).contains(r#""code":"overflow_add-result""#));
    let then = |editor: &mut Editor, text: String| {
        write(editor, "goals.jsonl", &text);
        editor.tell("textDocument/didSave", "src/lib.rt", "}");
        run_ends(editor)
    };
    let proved = then(&mut editor, format!("{}\n", finished("proved")));
    assert!(last_shown(&proved).contains(r#""diagnostics":[]"#) && !proved.iter().any(|m| m.contains("showMessage")), "{proved:?}");
    assert!(proved.iter().any(|m| m.contains("reported success for the saved inputs")), "{proved:?}");

    // A run that was cut off, one that has no verdict that is known, and one that stopped at a limit: each
    // shows no goal, and says that it does not tell what is proved.
    let limit = finished("timed_out").replace(r#""message":null"#, r#""message":"a step took too long""#);
    for (text, why) in [
        (goal.clone(), "ended without its last line"),
        (finished("maybe"), "the run says maybe"),
        (limit, "the run says timed_out: a step took too long"),
    ] {
        then(&mut editor, format!("{goal}\n{}\n", finished("refused")));
        let said = then(&mut editor, format!("{text}\n"));
        assert!(said.iter().any(|m| m.contains("showMessage") && m.contains("did not tell what is proved") && m.contains(why)), "{why}: {said:?}");
        assert!(last_shown(&said).contains(r#""diagnostics":[]"#), "{why}: {said:?}");
    }
}

#[test]
fn the_report_limit_counts_every_byte_before_publishing() {
    // Exercise the reader even when there is no file length to check first.
    let footer = finished("refused");
    let goal = goal_line("src/lib.rt", 2, 5, "open", "g", true);
    let mut bytes = format!("\r\n{goal}\r\n{footer}").into_bytes();
    bytes.resize(8 << 20, b' ');
    let report = read_report(bytes.as_slice()).unwrap();
    assert_eq!(report.verdict(Some(101)), Ok(Verdict::Refused));
    assert_eq!(report.goals[0].paste.len(), 1);
    bytes.push(b'\n');
    let error = read_report(bytes.as_slice()).unwrap_err();
    assert_eq!(error.kind(), io::ErrorKind::InvalidData);
    assert!(error.to_string().contains("8 MiB"));

    let mut late = format!("{goal}\n{footer}\n").into_bytes();
    late.push(0xff);
    assert_eq!(read_report(late.as_slice()).unwrap_err().kind(), io::ErrorKind::InvalidData);
    let repeated = footer.replace(r#""goals":1"#, r#""goals":0,"goals":1"#);
    assert!(read(&format!("{goal}\n{repeated}")).verdict(Some(101)).is_err());
}

#[cfg(unix)]
#[test]
fn only_a_consistent_final_report_can_publish_a_proof_result() {
    let proved = finished("proved");
    let goal = goal_line("src/lib.rt", 2, 5, "open", "g", true);
    let refused = format!("{goal}\n{}", finished("refused"));
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", LIB)], "{}");
    for text in [
        format!("{proved}\n{proved}"),
        format!("{proved}\n{goal}"),
        format!("{refused}\n{proved}"),
        format!("{refused}\n{{"),
        format!("bad json\n{proved}"),
        format!("{}\n{proved}", goal.replace(r#""version":1"#, r#""version":2"#)),
        format!("{goal}\n{}", proved.replace(r#""goals":0"#, r#""goals":1"#)),
        proved.replace(r#""errors":0"#, r#""errors":1"#),
        proved.replace(r#""goals":0"#, r#""goals":false"#),
        proved.replace(r#""exit_status":0"#, r#""exit_status":1"#),
        refused.replace(r#""goals":1"#, r#""goals":2"#),
        format!("{goal}\n{}", finished("refused").replace(r#""version":1"#, r#""version":1.00000000000000001"#)),
    ] {
        write(&editor, "goals.jsonl", &text);
        editor.tell("textDocument/didSave", "src/lib.rt", "}");
        let messages = run_ends(&mut editor);
        assert!(messages.iter().any(|m| m.contains("did not tell what is proved")), "{text}: {messages:?}");
        assert!(!messages.iter().any(|m| m.contains("reported success") || m.contains("The proof run ended:") ||
            m.contains("publishDiagnostics")), "{messages:?}");
    }
}

#[cfg(unix)]
#[test]
fn a_command_that_fails_after_reporting_success_cannot_claim_a_proof() {
    let mut editor = Editor::started(&["sh", "-c", "cat goals.jsonl; exit 1"], &[], &[("src/lib.rt", LIB)], "{}");
    write(&editor, "goals.jsonl", &finished("proved"));
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let messages = run_ends(&mut editor);
    assert!(messages.iter().any(|m| m.contains("did not tell what is proved")), "{messages:?}");
    assert!(!messages.iter().any(|m| m.contains("reported success")), "{messages:?}");
}

#[test]
fn unfolding_previews_follow_goal_ids_and_keep_edits_separate() {
    let first = goal_line("a.rt", 1, 1, "open", "g", false);
    let second = first.replace(r#""id":0"#, r#""id":2"#).replace("a.rt", "b.rt");
    let warning = r#"{"version":1,"reason":"error","severity":"warning","id":1,"message":"note"}"#;
    let block = r#"{"reason":"unfold-suggestion","version":1,"goal_id":0,"crate":"c","declaration":"f","name":"g","spec":"foo","module":"M","file":"proofs/Lib.antt","text":"first ``` block\n","requires_goal_ids":[],"provenance":{"probe":"remaining_goals_text"}}"#;
    let next = block.replace("first", "second").replace("remaining_goals_text", "exit_zero")
        .replace(r#""goal_id":0"#, r#""goal_id":2"#).replace("[]", "[0]");
    let end = finished("refused").replace(r#""goals":1,"errors":0"#, r#""goals":2,"errors":1"#);
    let stream = format!("{first}\n{warning}\n{second}\n{block}\n{next}\n{end}");
    let report = read(&stream);
    assert_eq!(report.verdict(Some(101)), Ok(Verdict::Refused));
    assert_eq!(report.skipped, 0);
    assert!(report.goals.iter().all(|g| g.paste.is_empty()));
    let a = hover(&report.goals[0]);
    let b = hover(&report.goals[1]);
    assert!(a.contains("remaining_goals_text") && a.contains("````\nfirst") && !a.contains("second"), "{a}");
    assert!(b.contains("exit_zero") && b.contains("second") && b.contains("Requires goal IDs in order: 0"), "{b}");
    for bad in [
        next.replace("[0]", "[1]"), next.replace("[0]", "[0,0]"), next.replace("[0]", "[]"),
        next.replace("[0]", "[2]"), next.replace("[0]", "[0.5]"), next.replace("[0]", "[99]"),
        next.replace(r#""goal_id":2"#, r#""goal_id":0"#), next.replace(r#""goal_id":2"#, r#""goal_id":1"#),
        next.replace("Lib.antt", "Else.antt"), next.replace(r#""crate":"c""#, r#""crate":"d""#),
        next.replace("foo", " "), next.replace(r#""module":"M""#, r#""module":"""#),
        next.replace(r#""name":"g""#, r#""name":"h""#), next.replace(r#""declaration":"f""#, r#""declaration":"e""#),
    ] {
        let report = read(&stream.replace(&next, &bad));
        assert_eq!(report.verdict(Some(101)), Ok(Verdict::Refused));
        assert!(report.goals.iter().all(|g| !hover(g).contains("second")), "{bad}");
    }
    let legacy = block.split(r#","requires_goal_ids""#).next().unwrap();
    let report = read(&format!("{first}\n{legacy}}}"));
    let old = hover(&report.goals[0]);
    assert!(old.contains("Prerequisites unknown") && old.contains("Probe unknown"), "{old}");

    let third = second.replace(r#""id":2"#, r#""id":3"#).replace("b.rt", "c.rt");
    let last = next.replace(r#""goal_id":2"#, r#""goal_id":3"#).replace("[0]", "[0,2]");
    let ordered = format!("{first}\n{warning}\n{second}\n{third}\n{block}\n{next}\n{last}");
    assert!(hover(&read(&ordered).goals[2]).contains("Requires goal IDs in order: 0, 2"));
    let reversed = read(&ordered.replace("[0,2]", "[2,0]"));
    assert!(reversed.goals.iter().all(|g| !hover(g).contains("Unfolding preview")));

    // A later step reuses both names, but not the goal ID or prior imports.
    let in_d = |s: &str| s.replace(r#""crate":"c""#, r#""crate":"d""#);
    let other = in_d(&second);
    let independent = in_d(&next).replace("[0]", "[]");
    let separate = format!("{first}\n{block}\n{warning}\n{other}\n{independent}\n{end}");
    let report = read(&separate);
    assert_eq!(report.skipped, 0);
    assert!(hover(&report.goals[0]).contains("first"));
    assert!(hover(&report.goals[1]).contains("second"));
    for malformed in [
        separate.replace(&independent, &in_d(&next)),
        separate.replace(&other, &other.replace(r#""id":2"#, r#""id":0"#)),
        separate.replace(&block, &format!("{block}\n{block}")),
        separate.replace(&first, &format!("{block}\n{first}")),
        format!("{first}\n{warning}\n{other}\n{block}\n{}\n{end}", in_d(&next)),
    ] {
        let report = read(&malformed);
        assert_eq!(report.verdict(Some(101)), Ok(Verdict::Refused));
        assert!(report.goals.iter().all(|g| !hover(g).contains("Unfolding preview")), "{malformed}");
    }
}

#[test]
fn contextual_previews_require_the_same_step_and_a_complete_series() {
    let step = r#""invocation":{"step":3,"command":"theorem","tests":false}"#;
    let with = |row: &str, fields: &str| row.replacen('{', &format!("{{{fields},"), 1);
    let first = with(&goal_line("a.rt", 1, 1, "open", "g", true), step);
    let second = with(&goal_line("a.rt", 2, 1, "open", "h", false), step).replace(r#""id":0"#, r#""id":1"#);
    let block = with(r#"{"reason":"unfold-suggestion","version":1,"goal_id":0,"crate":"c","declaration":"f","name":"g","spec":"foo","module":"M","file":"proofs/Lib.antt","text":"first","requires_goal_ids":[],"provenance":{"probe":"remaining_goals_text"},"base_sha256":null,"probe_sha256":"HASH"}"#, step)
        .replace("HASH", &"a".repeat(64));
    let next = block.replace("first", "second").replace(r#""goal_id":0"#, r#""goal_id":1"#)
        .replace(r#""name":"g""#, r#""name":"h""#).replace("[]", "[0]");
    let end = with(&finished("refused"), r#""unfold_suggestions":2"#).replace(r#""goals":1"#, r#""goals":2"#);
    let stream = format!("{first}\n{second}\n{block}\n{next}\n{end}");
    let check = |data: &str, expected: bool| {
        let r = read(data);
        assert_eq!(r.verdict(Some(101)), Ok(Verdict::Refused));
        assert_eq!(r.goals.len(), 2);
        assert_eq!(r.goals[0].paste.len(), 1);
        assert!(r.goals.iter().all(|g| hover(g).contains("Unfolding preview") == expected), "{data}");
    };
    check(&stream, true);
    let later = |row: &str| row.replace(r#""step":3"#, r#""step":8"#);
    let independent = later(&next).replace("[0]", "[]");
    check(&format!("{first}\n{block}\n{}\n{independent}\n{end}", later(&second)), true);
    // The first step can be silent after its diagnostics. Step 8 may not link back to it.
    check(&format!("{first}\n{}\n{}\n{}\n{end}", later(&second), later(&block), later(&next)), false);
    check(&stream.replace(&next, ""), false);
    check(&stream.replace(r#""unfold_suggestions":2,"#, ""), false);
    check(&stream.replace(r#""unfold_suggestions":2"#, r#""unfold_suggestions":true"#), false);
    check(&stream.replace(r#""unfold_suggestions":2"#, r#""unfold_suggestions":2.00000000000000001"#), false);
    check(&stream.replace("theorem", "interface"), false);
    check(&stream.replace(r#""step":3"#, r#""step":0"#), false);
    check(&stream.replace(r#""name":"h""#, r#""name":"g""#), false);
    for bad in [
        later(&next), next.replace("false", "true"), next.replace("false", "0"),
        next.replace(&format!("{step},"), ""), next.replace("null", &format!("\"{}\"", "b".repeat(64))),
        next.replace(&"a".repeat(64), "short"), next.replace(r#""requires_goal_ids":[0],"#, ""),
        next.replace("remaining_goals_text", "unknown"),
    ] {
        check(&stream.replace(&next, &bad), false);
    }
    check(&format!("{first}\n{block}\n{second}\n{}\n{end}", next.replace("[0]", "[]")), false);
    check(&format!("{}\n{}\n{second}\n{}\n{end}", later(&first), later(&block), next.replace("[0]", "[]")), false);
}

#[test]
fn a_report_counts_repeated_goal_names_and_keeps_distinct_answers() {
    let first = goal_line("a.rt", 2, 3, "open", "g", true).replace("a < 255", "∀x:ℕ. x ≥ 0");
    let second = goal_line("b.rt", 2, 3, "open", "g", false).replace(r#""id":0"#, r#""id":1"#);
    let extra = r#"{"reason":"future-event","version":1}"#;
    let end = finished("refused").replace(r#""goals":1"#, r#""goals":2"#);
    let stream = format!("{first}\n{second}\n{extra}\n{end}\n\n");
    let report = read(&stream);
    assert_eq!(report.verdict(Some(101)), Ok(Verdict::Refused));
    assert_eq!(report.skipped, 1);
    assert_eq!(report.goals[0].facts[0].1, "∀x:ℕ. x ≥ 0");
    assert_eq!(report.goals[0].paste.len(), 1);
    assert!(report.goals[1].paste.is_empty());
    assert_eq!(report.goals[1].file, "b.rt");
    assert!(report.verdict(None).is_err());
    assert!(report.verdict(Some(0)).is_err());
    for status in [3, 4, 102] {
        let changed = stream.replace(r#""exit_status":101"#, &format!(r#""exit_status":{status}"#));
        assert_eq!(read(&changed).verdict(Some(status)).is_ok(), status == 3);
    }
}

#[test]
fn proof_verdict_numbers_must_match_before_rounding() {
    let goal = goal_line("a.rt", 2, 3, "open", "g", true);
    let end = finished("refused");
    for (field, wrong) in [
        (r#""version":1"#, "1.00000000000000001"),
        (r#""goals":1"#, "0.99999999999999999"),
        (r#""errors":0"#, "1e-500"),
        (r#""exit_status":101"#, "101.000000000000001"),
    ] {
        let (key, _) = field.split_once(':').unwrap();
        let bad = end.replace(field, &format!("{key}:{wrong}"));
        assert!(read(&format!("{goal}\n{bad}")).verdict(Some(101)).is_err(), "{bad}");
    }
    let future = r#"{"reason":"future","ver\u0073ion":1.00000000000000001}"#;
    assert!(read(&format!("{goal}\n{future}\n{end}")).verdict(Some(101)).is_err());
    let success = finished("proved");
    for token in ["1e-999999999999999999999", "-1e-999", "0.0000000000001"] {
        let bad = success.replace(r#""goals":0"#, &format!(r#""goals":{token}"#));
        assert!(read(&bad).verdict(Some(0)).is_err(), "{bad}");
    }
    let extra = r#"{"reason":"future","version":10e-1,"goals":0.1,"extra":{"version":2}}"#;
    let exact = end.replace(":101,", ":1.0100e2,").replace(":0,", ":-0.0e900,");
    assert_eq!(read(&format!("{goal}\n{extra}\n{exact}")).verdict(Some(101)), Ok(Verdict::Refused));
}

#[test]
fn proof_success_allows_counted_warnings_but_no_errors() {
    let warning = r#"{"reason":"error","version":1,"severity":"warning","message":"unused"}"#;
    let end = finished("proved").replace(r#""errors":0"#, r#""errors":1"#);
    let report = format!("{warning}\n{end}");
    assert_eq!(read(&report).verdict(Some(0)), Ok(Verdict::Proved));
    assert!(read(&report.replace("warning", "error")).verdict(Some(0)).is_err());
    assert!(read(&report.replace(r#""severity":"warning""#, r#""severity":"unknown""#)).verdict(Some(0)).is_err());
}

#[cfg(unix)]
#[test]
fn a_goal_that_is_outside_the_workspace_or_has_no_text_is_not_shown() {
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", LIB), ("goals.jsonl", "")], "{}");
    let lines = [
        goal_line("../outside.rt", 1, 1, "open", "far", false),
        goal_line("src/lib.rt", 9, 1, "open", "past", false),
        goal_line("src/lib.rt", 1, 5, "refused", "near", false),
        // An error of a step with a place is a problem, and one with none is only said.
        r#"{"reason":"error","version":1,"id":1,"kind":"error","severity":"warning","code":null,"message":"unused","file":"src/lib.rt","line":1,"column":4,"rendered":""}"#.to_owned(),
        r#"{"reason":"error","version":1,"id":2,"kind":"error","severity":"error","code":null,"message":"no place","file":null,"line":null,"column":null,"rendered":""}"#.to_owned(),
        finished("refused").replace(r#""goals":1,"errors":0"#, r#""goals":3,"errors":2"#),
    ];
    write(&editor, "goals.jsonl", &format!("{}\n", lines.join("\n")));
    editor.open("src/lib.rt", LIB);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let messages = run_ends(&mut editor);
    let shown: Vec<&String> = messages.iter().filter(|m| m.contains("publishDiagnostics")).collect();
    assert_eq!(shown.len(), 1, "{messages:?}");
    assert!(shown[0].contains(r#""code":"near""#) && shown[0].contains(r#""severity":2"#), "{}", shown[0]);
    assert!(!shown[0].contains(r#""code":"far""#) && !shown[0].contains(r#""code":"past""#), "{}", shown[0]);
    assert!(messages.iter().any(|m| m.contains("far in ../outside.rt: the place is not in the workspace")), "{messages:?}");
    assert!(messages.iter().any(|m| m.contains("past in src/lib.rt: the place is not in the workspace")), "{messages:?}");
    assert!(messages.iter().any(|m| m.contains("no place")), "{messages:?}");
}

#[cfg(unix)]
#[test]
fn a_column_counts_characters_and_the_protocol_units() {
    let text = "fn f(a: u8) -> u8 {\n    let 𝄞 = a + 1;\n}\n";
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", text), ("goals.jsonl", "")], "{}");
    // The `a` after the `=` is the 13th character of line 2, and the 14th unit: the sign before it has two.
    let goals = format!("{}\n{}\n", goal_line("src/lib.rt", 2, 13, "open", "g", false), finished("refused"));
    write(&editor, "goals.jsonl", &goals);
    editor.open("src/lib.rt", text);
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let shown = run_ends(&mut editor).into_iter().find(|m| m.contains("publishDiagnostics")).unwrap();
    assert!(shown.contains(r#""range":{"start":{"line":1,"character":13},"end":{"line":1,"character":19}}"#), "{shown}");
}

#[test]
fn proof_inputs_track_creation_and_removal_even_after_close() {
    let folder = Folder::new(&[]);
    let mut workspace = Workspace::default();
    workspace.root = folder.0.clone();
    let path = folder.0.join("Rattle.lock.json");
    let open = || crate::workspace::Open {
        uri: folder.uri("Rattle.lock.json"),
        version: Value::Null,
        source: std::rc::Rc::new(Source::new("{}".to_owned())),
    };
    workspace.open.insert(path.clone(), open());
    let absent = workspace.proof_inputs().unwrap();
    workspace.open.clear();
    assert!(workspace.unchanged(&absent));
    fs::write(&path, "{}").unwrap();
    assert!(!workspace.unchanged(&absent));

    workspace.open.insert(path.clone(), open());
    let present = workspace.proof_inputs().unwrap();
    workspace.open.clear();
    assert!(workspace.unchanged(&present));
    fs::remove_file(&path).unwrap();
    assert!(!workspace.unchanged(&present));
    fs::create_dir(&path).unwrap();
    assert!(!workspace.unchanged(&absent));
    workspace.open.insert(path, open());
    assert!(workspace.proof_inputs().is_err());
}

#[test]
fn proof_publication_reuses_saved_text_only_after_checking_every_byte() {
    let folder = Folder::new(&[]);
    let mut workspace = Workspace::default();
    workspace.root = folder.0.clone();
    let path = folder.0.join("lib.rt");
    let mut text = vec![b' '; 65537];
    fs::write(&path, &text).unwrap();
    workspace.open.insert(path.clone(), crate::workspace::Open {
        uri: folder.uri("lib.rt"),
        version: Value::Null,
        source: std::rc::Rc::new(Source::new("unsaved".to_owned())),
    });
    let inputs = workspace.proof_inputs().unwrap();
    let saved = inputs[&path].as_ref().unwrap();
    assert!(workspace.unchanged(&inputs));
    assert_eq!(workspace.source(&path).unwrap().text, "unsaved");
    workspace.open.clear();
    assert!(workspace.unchanged(&inputs));
    assert!(std::rc::Rc::ptr_eq(&workspace.source(&path).unwrap(), saved));
    for index in [0, 65535, 65536] {
        text[index] = b'x';
        fs::write(&path, &text).unwrap();
        assert!(!workspace.unchanged(&inputs));
        assert_eq!(workspace.source(&path).unwrap().text.as_bytes(), text);
        text[index] = b' ';
    }
    fs::write(&path, &text[..65536]).unwrap();
    assert!(!workspace.unchanged(&inputs));
    text.push(b' ');
    fs::write(&path, &text).unwrap();
    assert!(!workspace.unchanged(&inputs));
    text.pop();
    text[65536] = 0xff;
    fs::write(&path, &text).unwrap();
    assert!(!workspace.unchanged(&inputs));
    assert!(workspace.source(&path).is_none());
}

#[cfg(unix)]
#[test]
fn proof_ranges_distinguish_same_named_files_and_mixed_unicode() {
    let (a, b) = ("a/src/lib.rt", "b/src/lib.rt");
    let text = "\t𝄞e\u{301} X \r\n\r\nend";
    let mut editor = Editor::started(&PROVE, &[], &[(a, text), (b, "short"), ("goals.jsonl", "")], "{}");
    editor.open(a, text);
    editor.open(b, "short");
    let goal = goal_line(a, 1, 6, "refused", "mixed", false);
    write(&editor, "goals.jsonl", &format!("{goal}\n{}\n", finished("refused")));
    editor.tell("textDocument/didSave", a, "}");
    let messages = run_ends(&mut editor);
    let shown: Vec<_> = messages.iter().filter(|m| m.contains("publishDiagnostics")).collect();
    assert_eq!(shown.len(), 1, "{messages:?}");
    assert!(shown[0].contains(&editor.folder.uri(a)), "{messages:?}");
    assert!(shown[0].contains(r#""range":{"start":{"line":0,"character":6},"end":{"line":0,"character":7}}"#), "{messages:?}");
}

#[cfg(unix)]
#[test]
fn changing_a_saved_input_during_the_command_retires_the_entire_proof_report() {
    // Change a file after the command read it, without sending didChange or didSave.
    // The new text has the same byte count and timestamp but different UTF-16 columns.
    let old = "//abcd!";
    let new = "//😀!";
    assert_eq!(old.len(), new.len());
    for (target, verdict) in [("src/lib.rt", "refused"), ("dep/src/lib.rt", "refused"), ("dep/src/lib.rt", "proved")] {
        let script = r#"cat goals.jsonl
if test -f change; then
    cp -p "$1" stamp && cat change > "$1" && touch -r stamp "$1" || exit 2
fi
exit "$2""#;
        let status = if verdict == "proved" { "0" } else { "101" };
        let command = ["sh", "-c", script, "prove", target, status];
        let files = [("src/lib.rt", old), ("dep/src/lib.rt", old), ("change", new), ("proofs/Lib.antt", "")];
        let mut editor = Editor::started(&command, &[], &files, "{}");
        let mut report = String::new();
        if verdict == "refused" {
            report.push_str(&goal_line("src/lib.rt", 1, 4, "refused", "stale", true));
            report.push('\n');
        }
        write(&editor, "goals.jsonl", &format!("{report}{}\n", finished(verdict)));
        for file in ["src/lib.rt", "dep/src/lib.rt"] {
            editor.open(file, old);
        }
        let path = editor.folder.0.join(target);
        let time = fs::metadata(&path).unwrap().modified().unwrap();
        editor.tell("textDocument/didSave", "src/lib.rt", "}");
        let messages = run_ends(&mut editor);
        assert_eq!(fs::read_to_string(&path).unwrap(), new);
        assert_eq!(fs::metadata(&path).unwrap().modified().unwrap(), time);
        let uri = editor.folder.uri("src/lib.rt");
        let range = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"range":{{"start":{{"line":0}},"end":{{"line":0}}}}}}"#);
        let at = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"position":{{"line":0,"character":3}}}}"#);
        assert!(!messages.iter().any(|m| m.contains("reported success") || m.contains(r#""code":"stale""#)), "{messages:?}");
        assert!(messages.iter().any(|m| m.contains("changed during the proof run")), "{messages:?}");
        assert!(!editor.ask("textDocument/hover", &at).contains("Goal "));
        assert!(editor.ask("textDocument/codeAction", &range).contains(r#""result":[]"#));

        // A fresh run can publish results again.
        fs::remove_file(editor.folder.0.join("change")).unwrap();
        editor.change(target, new);
        editor.tell("textDocument/didSave", target, "}");
        let messages = run_ends(&mut editor);
        if verdict == "proved" {
            assert!(messages.iter().any(|m| m.contains("reported success")), "{messages:?}");
        } else {
            assert!(last_shown(&messages).contains(r#""code":"stale""#), "{messages:?}");
            assert!(editor.ask("textDocument/codeAction", &range).contains("Add the answer"));
        }
    }
}

#[cfg(unix)]
#[test]
fn proof_ranges_end_at_the_saved_line_boundary() {
    let text = "e\u{301}😀\r\n\r\nend";
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", text), ("goals.jsonl", "")], "{}");
    editor.open("src/lib.rt", text);
    for (line, column, units) in [(1, 4, 4), (2, 1, 0), (3, 4, 3)] {
        let goal = goal_line("src/lib.rt", line, column, "open", "end", false);
        write(&editor, "goals.jsonl", &format!("{goal}\n{}\n", finished("refused")));
        editor.tell("textDocument/didSave", "src/lib.rt", "}");
        let messages = run_ends(&mut editor);
        let at = format!(r#"{{"line":{},"character":{units}}}"#, line - 1);
        let expected = format!(r#""range":{{"start":{at},"end":{at}}}"#);
        assert!(last_shown(&messages).contains(&expected), "{messages:?}");
    }
}

#[cfg(unix)]
#[test]
fn a_goal_past_the_saved_column_cannot_offer_an_answer() {
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", "😀"), ("goals.jsonl", "")], "{}");
    let goal = goal_line("src/lib.rt", 1, 3, "open", "past", true);
    write(&editor, "goals.jsonl", &format!("{goal}\n{}\n", finished("refused")));
    editor.open("src/lib.rt", "😀");
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let messages = run_ends(&mut editor);
    let uri = editor.folder.uri("src/lib.rt");
    let range = format!(r#"{{"textDocument":{{"uri":"{uri}"}},"range":{{"start":{{"line":0}},"end":{{"line":0}}}}}}"#);
    assert!(editor.ask("textDocument/codeAction", &range).contains(r#""result":[]"#));
    assert!(messages.iter().any(|m| m.contains("past in src/lib.rt")), "{messages:?}");
    assert!(!messages.iter().any(|m| m.contains(r#""code":"past""#)));
}

#[cfg(unix)]
#[test]
fn proof_positions_refresh_even_when_a_save_preserves_size_and_timestamp() {
    let (old, new) = ("//abcd!", "//😀!");
    assert_eq!(old.len(), new.len());
    let mut editor = Editor::started(&PROVE, &[], &[("src/lib.rt", old), ("goals.jsonl", "")], "{}");
    editor.open("src/lib.rt", old);
    let path = editor.folder.0.join("src/lib.rt");
    let stamp = fs::metadata(&path).unwrap().modified().unwrap();
    editor.change("src/lib.rt", new);
    write(&editor, "src/lib.rt", new);
    fs::File::options().write(true).open(&path).unwrap().set_modified(stamp).unwrap();
    assert_eq!(fs::metadata(&path).unwrap().modified().unwrap(), stamp);
    let goal = goal_line("src/lib.rt", 1, 4, "open", "fresh", false);
    write(&editor, "goals.jsonl", &format!("{goal}\n{}\n", finished("refused")));
    editor.tell("textDocument/didSave", "src/lib.rt", "}");
    let messages = run_ends(&mut editor);
    assert!(last_shown(&messages).contains(r#""range":{"start":{"line":0,"character":4},"end":{"line":0,"character":5}}"#), "{messages:?}");
}

#[test]
fn the_lines_of_the_page_are_read_and_what_is_not_understood_is_counted() {
    let page = include_str!("../../cargo-rattle/PROVE-JSON.md");
    let example = page.split("```json\n").nth(1).unwrap().split("```").next().unwrap();
    let report = read(example);
    assert_eq!(report.skipped, 0);
    assert_eq!(report.end, Some(("refused".to_owned(), None)));
    let [goal] = report.goals.as_slice() else { panic!("{report:?}") };
    assert_eq!((goal.status, goal.declaration.as_str(), goal.name.as_str()), (Status::Refused, "midpoint", "overflow_add-result"));
    assert_eq!((goal.file.as_str(), goal.line, goal.column), ("src/main.rt", 8, 5));
    assert_eq!(goal.facts[0], ("this-call".to_owned(), "ThisCall".to_owned()));
    assert_eq!(goal.facts.len(), 4);
    assert!(goal.notes[0].contains("does not follow"));
    assert_eq!(goal.paste[0].purpose, "answer");
    assert!(goal.paste[0].text.ends_with("midpoint-overflow_add-result known = grind_qf\n"));

    let first = example.lines().next().unwrap();
    for (bad, what) in [
        (first.replace(r#""version":1"#, r#""version":2"#), "another version"),
        (first.replace(r#""reason":"goal""#, r#""reason":"new""#), "another reason"),
        (first.replace(r#""status":"refused""#, r#""status":"maybe""#), "another status"),
        (first.replace(r#""line":8"#, r#""line":0"#), "a line that is not one"),
        ("not json".to_owned(), "not JSON"),
    ] {
        let report = read(&bad);
        assert_eq!((report.skipped, report.goals.len()), (1, 0), "{what}");
    }
    assert_eq!(read("\n\n"), Default::default());
}

#[test]
fn an_answer_goes_into_the_proof_file_without_its_header_and_only_once() {
    let paste = "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃t : ThisTarget⦄ where\nfrom R.needs use f-g-goal\npub f-g {𝓁} : f-g-goal {𝓁}\nf-g known = grind_qf\n";
    let at = |line, column, text: &str| Insert { line, column, text: text.to_owned() };
    // No file, or an empty one: all of it.
    assert_eq!(answer(None, paste), Some(vec![at(0, 0, paste)]));
    assert_eq!(answer(Some(" \n"), paste), Some(vec![at(0, 0, paste)]));
    let body = "pub f-g {𝓁} : f-g-goal {𝓁}\nf-g known = grind_qf\n";
    let file = "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃t : ThisTarget⦄ where\nfrom R.needs use other\n\npub h {𝓁} : h-goal {𝓁}\n";
    assert_eq!(answer(Some(file), paste), Some(vec![at(2, 0, "from R.needs use f-g-goal\n"), at(5, 0, &format!("\n{body}"))]));
    // The import that is there is not added again, and a file with no break at its end gets one.
    let with = "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃t : ThisTarget⦄ where\nfrom R.needs use f-g-goal\npub h {𝓁} : h-goal {𝓁}";
    assert_eq!(answer(Some(with), paste), Some(vec![at(3, "pub h {𝓁} : h-goal {𝓁}".chars().map(char::len_utf16).sum(), &format!("\n\n{body}"))]));
    // A file with no `mod` line, such as the one with only the default tactic, gets the compiler's two lines
    // and the imports at its start (which is where it wants them), and the rest at its end.
    let plain = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n";
    let start = "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃t : ThisTarget⦄ where\nfrom R.needs use f-g-goal\n";
    assert_eq!(answer(Some(plain), paste), Some(vec![at(0, 0, start), at(1, 0, &format!("\n{body}"))]));
    // An answer that is there is not given twice.
    assert_eq!(answer(Some(&format!("{file}{body}")), paste), None);
}

#[test]
fn hover_has_the_goal_the_facts_and_what_the_compiler_said() {
    let report = read(&goal_line("src/lib.rt", 2, 5, "open", "g", false));
    let text = hover(&report.goals[0]);
    assert!(text.starts_with("Goal `g` of `f` is open.\n\n```\na + 1 < 256\n```"), "{text}");
    assert!(text.contains("What may be used:\n\n- `requires` : ` a < 255 `"), "{text}");
    assert!(text.ends_with("`grind_qf`: the goal does not follow."), "{text}");
}

#[test]
fn the_words_after_lsp_are_goals_and_a_check() {
    let words = |text: &str| text.split_whitespace().map(str::to_owned).collect::<Vec<_>>();
    let both = |text: &str| commands(&words(text));
    assert_eq!(both(""), Ok((vec![], vec![])));
    assert_eq!(both("-- rattle mir"), Ok((vec![], words("rattle mir"))));
    assert_eq!(both("--goals cargo rattle prove --message-format json"), Ok((words("cargo rattle prove --message-format json"), vec![])));
    assert_eq!(both("--goals cargo rattle prove -- rattle mir x"), Ok((words("cargo rattle prove"), words("rattle mir x"))));
    for bad in ["--goals", "--goals --", "--goals a --", "-- ", "rattle mir", "--goals a b c rattle"] {
        let got = both(bad);
        // `--goals a b c rattle` has no `--`, so all of it is the command: it is the only one of these that is read.
        assert_eq!(got.is_err(), bad != "--goals a b c rattle", "{bad}: {got:?}");
    }
}
