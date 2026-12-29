// Copyright 2026 Open Rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! Open proof goals. A command that the editor's settings give, such as
//! `cargo rattle prove --message-format json`, runs when a file is saved, one at
//! a time, and it can be stopped. What it prints on standard output is read as
//! the lines that `stack/cargo-rattle/PROVE-JSON.md` describes.

use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use json::Value;

use crate::shadow::Shadow;
use crate::place::units;
use crate::workspace::{SavedInputs, Workspace};

/// The version of the lines that this reads. A line of another one is not read.
const VERSION: u32 = 1;

/// The most of a run's output that is read: a report, and the end of what it said on standard error.
const MAX_REPORT: u64 = 8 << 20;
const MAX_SAID: u64 = 8 << 10;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Status {
    Open,
    Refused,
    TimedOut,
}

impl Status {
    pub fn words(self) -> &'static str {
        match self {
            Status::Open => "open",
            Status::Refused => "refused",
            Status::TimedOut => "timed out",
        }
    }
}

/// A text that the compiler says to put into `proofs/`.
#[derive(Clone, Debug, PartialEq)]
pub struct Paste {
    pub purpose: String,
    /// As the compiler names it: `proofs/` stands for any file there.
    pub file: String,
    pub text: String,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Goal {
    pub status: Status,
    pub declaration: String,
    pub name: String,
    pub message: String,
    pub file: String,
    /// From 1, and the column in characters from 1.
    pub line: usize,
    pub column: usize,
    pub facts: Vec<(String, String)>,
    pub notes: Vec<String>,
    pub paste: Vec<Paste>,
    // Read-only Markdown, never a source for an answer edit.
    unfolding: Option<String>,
}

/// An error or warning of a step that is not about a goal.
#[derive(Clone, Debug, PartialEq)]
pub struct Other {
    pub is_error: bool,
    pub message: String,
    pub place: Option<(String, usize, usize)>,
}

#[derive(Debug, Default, PartialEq)]
pub struct Report {
    pub goals: Vec<Goal>,
    pub others: Vec<Other>,
    /// The `verdict` and `message` of the last line, if the report has one.
    pub end: Option<(String, Option<String>)>,
    /// How many lines were not read: not JSON, or of a version or a reason that is not known.
    pub skipped: usize,
    exit_status: Option<i32>,
    problem: Option<&'static str>,
}

#[derive(Debug, PartialEq)]
pub enum Verdict {
    Proved,
    Refused,
}

impl Report {
    /// Only a complete report from the command that actually ran can supply editor actions.
    pub fn verdict(&self, code: Option<i32>) -> Result<Verdict, String> {
        if let Some(problem) = self.problem {
            return Err(problem.to_owned());
        }
        let Some((verdict, message)) = &self.end else {
            return Err("the run ended without its last line".to_owned());
        };
        if code.is_none() || code != self.exit_status {
            return Err("the command's exit status disagrees with the report".to_owned());
        }
        match verdict.as_str() {
            "proved" if code == Some(0) && self.goals.is_empty() && !self.others.iter().any(|o| o.is_error) => Ok(Verdict::Proved),
            "proved" => Err("the report claims success despite a failure or open goals".to_owned()),
            // 101 is an ordinary refusal and 3 a compiler limit. A changed
            // input (4) or an older driver's crash (102) cannot supply edits.
            "refused" if matches!(code, Some(101 | 3)) => Ok(Verdict::Refused),
            "refused" => Err("the command did not exit with a proof refusal or compiler limit".to_owned()),
            _ => Err(match message {
                Some(why) => format!("the run says {verdict}: {why}"),
                None => format!("the run says {verdict}"),
            }),
        }
    }
}

fn too_large() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "the full proof stream exceeds the editor's 8 MiB limit. Run the proof command separately to inspect its complete output")
}

// A JSON number already checked for syntax. Never let rounding turn a
// fraction into a valid version, count or exit status. All supported values
// fit in u32, since even a one-byte record counts against MAX_REPORT.
fn exact_count(token: &str) -> Option<u32> {
    if let Ok(n) = token.parse::<u32>() {
        return Some(n);
    }
    let (mantissa, exponent) = token.split_once(['e', 'E']).unwrap_or((token, "0"));
    if !mantissa.bytes().any(|b| matches!(b, b'1'..=b'9')) {
        return Some(0);
    }
    if mantissa.starts_with('-') {
        return None;
    }
    let fraction = mantissa.split_once('.').map_or(0, |(_, digits)| digits.len());
    let power = exponent.parse::<i64>().ok()?.checked_sub(fraction as i64)?;
    // A negative power is exact only if every discarded digit is zero.
    let mut digits = mantissa.bytes().filter(|&b| b != b'.');
    for _ in power..0 {
        if digits.next_back()? != b'0' {
            return None;
        }
    }
    let n = digits.try_fold(0u32, |n, b| n.checked_mul(10)?.checked_add((b - b'0') as u32))?;
    n.checked_mul(10u32.checked_pow(power.max(0).try_into().ok()?)?)
}

/// Stage the whole verdict before publishing any diagnostics. Count bytes,
/// including line endings and blank lines, even if the file grew after stat.
pub fn read_report(input: impl Read) -> io::Result<Report> {
    let mut input = BufReader::new(input.take(MAX_REPORT + 1));
    let mut buffer = String::new();
    let mut bytes = 0;
    let mut read = Report::default();
    let mut previews = Previews::default();
    loop {
        buffer.clear();
        let count = input.read_line(&mut buffer)?;
        if count == 0 {
            break;
        }
        bytes += count as u64;
        if bytes > MAX_REPORT {
            return Err(too_large());
        }
        if buffer.trim().is_empty() {
            continue;
        }
        if read.end.is_some() {
            read.problem = Some("more output followed the final proof verdict");
            break;
        }
        let (mut version, mut goals, mut errors, mut status, mut suggestions) = (None, None, None, None, None);
        let Ok(line) = json::decode_with_number_fields(&buffer, &mut |key, raw| match key {
            "version" => version = exact_count(raw),
            "goals" => goals = exact_count(raw),
            "errors" => errors = exact_count(raw),
            "exit_status" => status = exact_count(raw),
            "unfold_suggestions" => suggestions = exact_count(raw),
            _ => {}
        }) else {
            read.skipped += 1;
            read.problem = Some("the proof report contains invalid JSON");
            continue;
        };
        if version != Some(VERSION) {
            read.skipped += 1;
            read.problem = Some("the proof report has an unsupported version");
            continue;
        }
        let reason = line.get("reason").and_then(Value::as_str);
        if matches!(reason, Some("goal" | "error")) {
            previews.diagnostic(&line, reason == Some("goal"), read.goals.len());
        }
        match reason {
            Some("unfold-suggestion") => {
                if previews.broken || previews.attach(&line, &mut read.goals).is_none() {
                    previews.broken = true;
                    read.skipped += 1;
                } else {
                    previews.count += 1;
                }
            }
            Some("goal") => match goal(&line) {
                Some(goal) => read.goals.push(goal),
                None => {
                    read.skipped += 1;
                    read.problem = Some("the proof report contains an unreadable goal");
                }
            },
            Some("error") => match other(&line) {
                Some(other) => read.others.push(other),
                None => {
                    read.skipped += 1;
                    read.problem = Some("the proof report contains an unreadable diagnostic");
                }
            },
            Some("prove-finished") => {
                if line.get("unfold_suggestions").is_some() {
                    if suggestions != Some(previews.count as u32) || previews.invocation.is_none() {
                        previews.broken = true;
                    }
                    previews.counted = true;
                }
                let Some(verdict) = text(&line, "verdict") else {
                    read.problem = Some("the final line lacks a verdict");
                    break;
                };
                if goals != Some(read.goals.len() as u32) || errors != Some(read.others.len() as u32)
                {
                    read.problem = Some("the final counts disagree with the proof report");
                }
                read.exit_status = status.filter(|&n| n <= 255).map(|n| n as i32);
                read.end = Some((verdict, text(&line, "message")));
            }
            Some(_) => read.skipped += 1,
            None => {
                read.skipped += 1;
                read.problem = Some("a proof record lacks a reason");
            }
        }
    }
    // A later duplicate can make a previously accepted link ambiguous.
    if previews.broken || (previews.invocation.is_some() && !previews.counted) {
        for goal in &mut read.goals {
            goal.unfolding = None;
        }
    }
    Ok(read)
}

#[derive(PartialEq)]
struct Invocation {
    step: u64,
    command: String,
    tests: bool,
    crate_name: Option<String>,
}

fn invocation(line: &Value) -> Option<Invocation> {
    let context = line.get("invocation")?;
    let step = context.get("step")?.as_f64()?;
    let command = text(context, "command")?;
    let Value::Bool(tests) = context.get("tests")? else { return None };
    // JSON numbers in this reader are doubles. Keep step identity exact.
    if step < 1.0 || step >= 9007199254740992.0 || step.fract() != 0.0 || command.is_empty() {
        return None;
    }
    Some(Invocation { step: step as u64, command, tests: *tests, crate_name: text(line, "crate") })
}

fn digest(value: &Value) -> Option<&str> {
    let s = value.as_str()?;
    if s.len() != 64 || !s.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return None;
    }
    Some(s)
}

/// IDs count goals and diagnostics together, from zero. Each theorem step
/// emits its goals first, followed by its ordered series of unfolding probes.
#[derive(Default)]
struct Previews {
    by_id: Vec<Option<(usize, String)>>,
    first: usize,
    prior: Vec<usize>,
    invocation: Option<Invocation>,
    occurrences: HashMap<(String, String), usize>,
    base: Option<String>,
    count: usize,
    counted: bool,
    broken: bool,
}

impl Previews {
    fn diagnostic(&mut self, line: &Value, is_goal: bool, index: usize) {
        if line.get("invocation").is_some() {
            let Some(next) = invocation(line) else {
                self.broken = true;
                return;
            };
            if let Some(current) = &self.invocation {
                if next.step < current.step || (next.step == current.step && (next != *current || !self.prior.is_empty())) {
                    self.broken = true;
                }
            } else if !self.by_id.is_empty() {
                self.broken = true;
            }
            if self.invocation.as_ref() != Some(&next) {
                self.first = self.by_id.len();
                self.prior.clear();
                self.occurrences.clear();
                self.invocation = Some(next);
            }
            if is_goal {
                if let (Some(declaration), Some(name)) = (text(line, "declaration"), text(line, "name")) {
                    *self.occurrences.entry((declaration, name)).or_insert(0) += 1;
                }
            }
        } else if self.invocation.is_some() {
            self.broken = true;
        } else if !self.prior.is_empty() {
            // Older streams have only the boundary after a series of probes.
            self.first = self.by_id.len();
            self.prior.clear();
        }
        if line.get("id").and_then(Value::as_f64) != Some(self.by_id.len() as f64) {
            self.broken = true;
        }
        self.by_id.push(if is_goal { text(line, "crate").map(|name| (index, name)) } else { None });
    }

    fn attach(&mut self, line: &Value, goals: &mut [Goal]) -> Option<()> {
        let n = line.get("goal_id")?.as_f64()?;
        if n < self.first as f64 || n.fract() != 0.0 {
            return None;
        }
        let id = n as usize;
        let (index, crate_name) = self.by_id.get(id)?.as_ref()?;
        let goal = goals.get_mut(*index)?;
        if let Some(current) = &self.invocation {
            if current.command != "theorem" || invocation(line).as_ref() != Some(current)
                || self.occurrences.get(&(goal.declaration.clone(), goal.name.clone())) != Some(&1)
            {
                return None;
            }
            // Check metadata consistency only. A preview never authorizes a file edit.
            let base = match line.get("base_sha256")? {
                Value::Null => None,
                hash => Some(digest(hash)?.to_owned()),
            };
            digest(line.get("probe_sha256")?)?;
            if self.prior.is_empty() {
                self.base = base;
            } else if base != self.base {
                return None;
            }
        } else if line.get("invocation").is_some() || line.get("base_sha256").is_some() || line.get("probe_sha256").is_some() {
            return None;
        }
        if goal.unfolding.is_some() || crate_name.is_empty() || line.get("crate")?.as_str()? != crate_name
            || line.get("declaration")?.as_str()? != goal.declaration || line.get("name")?.as_str()? != goal.name
            || line.get("file")?.as_str()? != "proofs/Lib.antt"
        {
            return None;
        }
        let context = match line.get("requires_goal_ids") {
            None if self.invocation.is_none() => "Prerequisites unknown.".to_owned(),
            Some(Value::Array(ids)) => {
                if ids.len() != self.prior.len() {
                    return None;
                }
                for (given, &expected) in ids.iter().zip(&self.prior) {
                    if given.as_f64()? != expected as f64 || &self.by_id[expected].as_ref()?.1 != crate_name {
                        return None;
                    }
                }
                if ids.is_empty() {
                    "No earlier blocks required.".to_owned()
                } else {
                    let names = self.prior.iter().map(usize::to_string).collect::<Vec<_>>().join(", ");
                    format!("Requires goal IDs in order: {names}.")
                }
            }
            _ => return None,
        };
        let probe = match line.get("provenance").and_then(|p| p.get("probe")).and_then(Value::as_str) {
            Some("exit_zero") => "Probe exit_zero.",
            Some("remaining_goals_text") => "Probe remaining_goals_text (inferred from diagnostics).",
            _ if self.invocation.is_none() => "Probe unknown.",
            _ => return None,
        };
        let module = line.get("module")?.as_str()?;
        let spec = line.get("spec")?.as_str()?;
        let block = line.get("text")?.as_str()?;
        if module.trim().is_empty() || spec.trim().is_empty() || block.trim().is_empty() {
            return None;
        }
        let (module, spec) = (one_line(module), one_line(spec));
        let fence = "`".repeat(3.max(longest_run(block) + 1));
        goal.unfolding = Some(format!(
            "Unfolding preview for goal ID {id} in {}. Spec {spec} from {module}. {probe} {context}\n\n{fence}\n{block}\n{fence}",
            one_line(crate_name)
        ));
        self.prior.push(id);
        Some(())
    }
}

fn text(line: &Value, name: &str) -> Option<String> {
    line.get(name).and_then(Value::as_str).map(str::to_owned)
}

fn number(line: &Value, name: &str) -> Option<usize> {
    line.get(name).and_then(Value::as_f64).filter(|n| *n >= 1.0 && n.fract() == 0.0).map(|n| n as usize)
}

fn list<'a>(line: &'a Value, name: &str) -> &'a [Value] {
    match line.get(name) {
        Some(Value::Array(all)) => all,
        _ => &[],
    }
}

fn goal(line: &Value) -> Option<Goal> {
    let status = match line.get("status").and_then(Value::as_str)? {
        "open" => Status::Open,
        "refused" => Status::Refused,
        "timed_out" => Status::TimedOut,
        _ => return None,
    };
    let facts = list(line, "facts").iter().filter_map(|fact| Some((text(fact, "name")?, text(fact, "text")?))).collect();
    let notes = list(line, "notes").iter().filter_map(|note| note.as_str().map(str::to_owned)).collect();
    let paste = list(line, "paste")
        .iter()
        .filter_map(|paste| Some(Paste { purpose: text(paste, "purpose")?, file: text(paste, "file")?, text: text(paste, "text")? }))
        .collect();
    Some(Goal {
        status,
        declaration: text(line, "declaration")?,
        name: text(line, "name")?,
        message: text(line, "message")?,
        file: text(line, "file")?,
        line: number(line, "line")?,
        column: number(line, "column")?,
        facts,
        notes,
        paste,
        unfolding: None,
    })
}

fn other(line: &Value) -> Option<Other> {
    let place = match (text(line, "file"), number(line, "line"), number(line, "column")) {
        (Some(file), Some(line), Some(column)) => Some((file, line, column)),
        _ => None,
    };
    Some(Other { is_error: line.get("severity").and_then(Value::as_str) != Some("warning"), message: text(line, "message")?, place })
}

/// A text for hover: the goal, what may be used for it, and what the compiler said under it.
pub fn hover(goal: &Goal) -> String {
    let fence = "`".repeat(3.max(longest_run(&goal.message) + 1));
    let mut text = format!("Goal `{}` of `{}` is {}.\n\n{fence}\n{}\n{fence}", goal.name, goal.declaration, goal.status.words(), goal.message);
    if !goal.facts.is_empty() {
        text.push_str("\n\nWhat may be used:\n");
        for (name, claim) in &goal.facts {
            text.push_str(&format!("\n- `{name}` : {}", one_line(claim)));
        }
    }
    if !goal.notes.is_empty() {
        text.push_str(&format!("\n\n{}", goal.notes.join("\n\n")));
    }
    if let Some(preview) = &goal.unfolding {
        text.push_str("\n\n");
        text.push_str(preview);
    }
    text
}

/// A claim on one line, in backticks that its own do not end.
fn one_line(claim: &str) -> String {
    let flat = claim.split_whitespace().collect::<Vec<_>>().join(" ");
    let fence = "`".repeat(longest_run(&flat) + 1);
    format!("{fence} {flat} {fence}")
}

/// The most backticks in a row.
fn longest_run(text: &str) -> usize {
    text.split(|c| c != '`').map(str::len).max().unwrap_or(0)
}

/// Where a text goes into a file: before this column of this line, in UTF-16 units.
#[derive(Debug, PartialEq)]
pub struct Insert {
    pub line: usize,
    pub column: usize,
    pub text: String,
}

/// What puts an answer that the compiler printed into the text of `proofs/Lib.antt`, or `None` if it has the
/// answer already. A file with a `mod` line has the compiler's own two lines: they are left out, the imports go
/// after the `mod` line, and the rest goes to the end. A file with none (one that only has the line for the
/// default tactic) gets the two lines and the imports at its start, which is where the compiler wants them.
pub fn answer(existing: Option<&str>, paste: &str) -> Option<Vec<Insert>> {
    let paste = if paste.ends_with('\n') { paste.to_owned() } else { format!("{paste}\n") };
    let Some(existing) = existing.filter(|text| !text.trim().is_empty()) else {
        return Some(vec![Insert { line: 0, column: 0, text: paste }]);
    };
    let name = paste.lines().find_map(|line| line.strip_prefix("pub ")?.split_whitespace().next());
    if let Some(name) = name
        && existing.lines().any(|line| line.strip_prefix("pub ").and_then(|rest| rest.split_whitespace().next()) == Some(name))
    {
        return None;
    }
    let is_header = |line: &str| line.starts_with("from RattleGenerated.Prelude use ThisTarget") || (line.starts_with("mod ") && line.trim_end().ends_with("where"));
    let (mut imports, mut body) = (String::new(), String::new());
    let header = existing.lines().position(|line| line.starts_with("mod ") && line.trim_end().ends_with("where"));
    for line in paste.lines().filter(|line| !is_header(line)) {
        let is_import = line.starts_with("from ") || line.starts_with("use ");
        if is_import {
            if !existing.lines().any(|have| have.trim() == line.trim()) {
                imports.push_str(&format!("{line}\n"));
            }
        } else {
            body.push_str(&format!("{line}\n"));
        }
    }
    let mut inserts = Vec::new();
    if let Some(header) = header {
        if !imports.is_empty() {
            inserts.push(Insert { line: header + 1, column: 0, text: imports });
        }
    } else {
        let start: String = paste.lines().filter(|line| is_header(line)).map(|line| format!("{line}\n")).collect();
        inserts.push(Insert { line: 0, column: 0, text: format!("{start}{imports}") });
    }
    if !body.trim().is_empty() {
        let lines: Vec<&str> = existing.split('\n').collect();
        // After the last line break there is the empty rest of the file, or the last line without a break.
        let (line, last) = (lines.len() - 1, lines[lines.len() - 1].trim_end_matches('\r'));
        let before = if last.is_empty() { "\n" } else { "\n\n" };
        inserts.push(Insert { line, column: units(last), text: format!("{before}{body}") });
    }
    Some(inserts)
}

/// A program that is stopped, with whatever it started, when this is dropped.
struct Program(Child);

impl Program {
    fn stop(&mut self) {
        stop_group(&mut self.0);
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

impl Drop for Program {
    fn drop(&mut self) {
        self.stop();
    }
}

/// The command is started as the first of a group of its own, and `cargo rattle prove` starts the compiler:
/// both have to end, and only the group can say so with no more than the standard library.
#[cfg(unix)]
fn stop_group(child: &mut Child) {
    let _ = Command::new("kill").args(["-KILL", "--"]).arg(format!("-{}", child.id())).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status();
}

#[cfg(not(unix))]
fn stop_group(_: &mut Child) {}

#[cfg(unix)]
fn in_own_group(command: &mut Command) {
    use std::os::unix::process::CommandExt;
    command.process_group(0);
}

#[cfg(not(unix))]
fn in_own_group(_: &mut Command) {}

/// A run that ended, with what it printed.
pub struct Ended {
    pub inputs: SavedInputs,
    pub report: Report,
    pub code: Option<i32>,
    /// The end of what it said on standard error.
    pub said: String,
    pub took: Duration,
}

struct Running {
    program: Program,
    inputs: SavedInputs,
    scratch: Shadow,
    began: Instant,
}

pub struct Goals {
    command: Vec<String>,
    /// Whether a file was saved since the last start.
    wanted: bool,
    running: Option<Running>,
}

impl Goals {
    pub fn new(command: Vec<String>) -> Goals {
        Goals { command, wanted: false, running: None }
    }

    pub fn is_set(&self) -> bool {
        !self.command.is_empty()
    }

    pub fn is_idle(&self) -> bool {
        !self.wanted && self.running.is_none()
    }

    /// Asks for a run, and stops the one that runs, since its files are old.
    pub fn save(&mut self) {
        if self.is_set() {
            self.running = None;
            self.wanted = true;
        }
    }

    /// Stops the run and the wish for one. Whether there was a run.
    pub fn stop(&mut self) -> bool {
        self.wanted = false;
        self.running.take().is_some()
    }

    /// Starts the run that was asked for, if none runs.
    pub fn start(&mut self, workspace: &mut Workspace) -> io::Result<()> {
        if !self.wanted || self.running.is_some() {
            return Ok(());
        }
        self.wanted = false;
        let inputs = workspace.proof_inputs()?;
        let root = &workspace.root;
        let scratch = Shadow::bare()?;
        let (words, out, said) = (&self.command, File::create(scratch.file("out"))?, File::create(scratch.file("said"))?);
        let Some((program, arguments)) = words.split_first() else {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "the command for goals is empty"));
        };
        // A name alone is looked for on PATH; a relative path starts at the workspace.
        let program: PathBuf = if program.contains('/') { root.join(program) } else { PathBuf::from(program) };
        let mut command = Command::new(program);
        command.args(arguments).current_dir(root).stdin(Stdio::null()).stdout(out).stderr(said);
        in_own_group(&mut command);
        let program = Program(command.spawn()?);
        self.running = Some(Running { program, inputs, scratch, began: Instant::now() });
        Ok(())
    }

    /// The run that ended, once.
    pub fn end(&mut self) -> io::Result<Option<Ended>> {
        let Some(running) = &mut self.running else {
            return Ok(None);
        };
        let status = running.program.0.try_wait();
        if let Ok(None) = status {
            return Ok(None);
        }
        let Some(Running { inputs, scratch, began, .. }) = self.running.take() else {
            return Ok(None);
        };
        let code = status?.and_then(|s| s.code());
        let out = File::open(scratch.file("out"))?;
        if out.metadata()?.len() > MAX_REPORT {
            return Err(too_large());
        }
        let report = read_report(out)?;
        let said = stderr_tail(&scratch.file("said"))?;
        Ok(Some(Ended { inputs, report, code, said, took: began.elapsed() }))
    }
}

/// Only the stderr tail may be lossy.
fn stderr_tail(path: &Path) -> io::Result<String> {
    let mut bytes = Vec::new();
    let mut file = File::open(path)?;
    let length = file.metadata()?.len();
    if length > MAX_SAID {
        io::Seek::seek(&mut file, io::SeekFrom::Start(length - MAX_SAID))?;
    }
    file.take(MAX_SAID).read_to_end(&mut bytes)?;
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}
