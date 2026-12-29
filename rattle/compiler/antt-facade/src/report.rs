// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! The result of a check.

use std::collections::BTreeSet;
use std::collections::HashMap;
use std::ops::Range;

use antt_elab::elab::error::ElabError;
use antt_elab::elab::error::ElabErrorKind;
use antt_elab::elab::error::Limit;
use antt_elab::matter::Data;
use antt_elab::matter::any_tactic::Finding;
use antt_elab::report::INTERNAL_NOTE;
use antt_elab::report::is_a_warning;
use antt_elab::session::ModuleReport;
use antt_elab::session::Placed;
use antt_elab::session::Status;
use antt_elab::span::Handle;
use antt_elab::span::Span;

use crate::explain::explain;
use crate::explain::explain_hole;
use crate::handles::Handles;
use crate::outline::Names;
use crate::pieces::without_pieces;
use crate::project::JOINER;

/// The location id of an error that isn't in a file, a snippet or a definition.
pub const NO_LOCATION: u32 = u32::MAX;

/// Marks the error for a generated term that cites a missing item.
pub(crate) const UNDEFINED: Handle = Handle(0);

/// A generated term leaves the level of a snippet to antt, so only the author can write it.
const OPEN_LEVEL: &str = "the text here leaves a universe level open";

pub struct Report(pub(crate) Result<Accepted, Vec<Error>>);

#[derive(Default)]
pub(crate) struct Accepted {
    pub(crate) interface: Vec<u8>,
    pub(crate) computed: Vec<Vec<u8>>,
    pub(crate) axioms: Vec<String>,
}

impl Report {
    pub fn is_accepted(&self) -> bool {
        self.0.is_ok()
    }

    /// It is empty only if the check linked the build. Of whole folders, it is the sum of what the cache has.
    pub fn interface(&self) -> &[u8] {
        self.0.as_ref().map_or(&[], |it| it.interface.as_slice())
    }

    pub fn computed_count(&self) -> usize {
        self.0.as_ref().map_or(0, |it| it.computed.len())
    }

    /// It is empty if the definition doesn't compute to some bytes.
    pub fn computed(&self, index: usize) -> &[u8] {
        let bytes = self.0.as_ref().ok().and_then(|it| it.computed.get(index));
        bytes.map_or(&[], Vec::as_slice)
    }

    /// Each accepted axiom's name, where its library is, and its statement. A check gives none.
    pub fn axioms(&self) -> Names {
        Names(self.0.as_ref().map_or(Vec::new(), |it| it.axioms.clone()))
    }

    pub fn error_count(&self) -> usize {
        self.errors().len()
    }

    pub fn error(&self, index: usize) -> Error {
        self.errors()[index].clone()
    }

    fn errors(&self) -> &[Error] {
        self.0.as_ref().err().map_or(&[], Vec::as_slice)
    }
}

/// A limit reported by AnTT. A cause can survive even when its figures are unavailable.
#[derive(Clone, Debug, Hash, PartialEq, Eq)]
pub struct ResourceLimit {
    /// AnTT's report spelling, such as `steps`, `toil` or `memory-limit`.
    pub cause: &'static str,
    /// The bound actually crossed, which may differ from the requested budget.
    pub limit: Option<u64>,
    pub steps: Option<u64>,
    pub bytes: Option<u64>,
}

impl ResourceLimit {
    fn of(error: &ElabError) -> Option<Box<Self>> {
        let cause = error.limit?;
        // A withheld definition requests a retry, not a larger budget.
        if cause == Limit::Body {
            return None;
        }
        let mut result = Self {
            cause: cause.name(),
            limit: None,
            steps: None,
            bytes: None,
        };
        // A nested diagnostic may describe a different task. Only take the
        // direct finding's figures when they agree with the cause of refusal.
        if !error.reclassed()
            && let Some(matter) = error.message.matter()
        {
            matter.fields(&mut |_, field| {
                if let Data::LimitMet(met) = field.data()
                    && met.limit() == cause
                {
                    let figures = met.figures();
                    result.limit = (cause != Limit::Memory).then_some(figures.limit);
                    result.steps = Some(figures.steps);
                    result.bytes =
                        (!matches!(cause, Limit::Arena | Limit::Ids)).then_some(figures.bytes);
                }
            });
        }
        Some(Box::new(result))
    }
}

/// A tactic can stop without exhausting the enclosing task. Do not attach the
/// task's counters to a finding, as retries can replace the diagnostic alone.
fn tactic_ceiling(error: &ElabError) -> Option<u64> {
    if error.reclassed() || error.limit.is_some() {
        return None;
    }
    match error.message.matter()?.by_a_tactic()?.as_a::<Finding>()? {
        Finding::BrokeOffAtItsCeiling { ceiling, .. } => Some(*ceiling),
        _ => None,
    }
}

#[derive(Clone, Debug, Hash, PartialEq, Eq)]
pub struct Error {
    location_id: u32,
    /// The bytes at fault, if the error is in a file or a snippet.
    range: Option<Range<u32>>,
    is_undefined: bool,
    resource_limit: Option<Box<ResourceLimit>>,
    tactic_ceiling: Option<u64>,
    message: String,
}

impl Error {
    pub fn location_id(&self) -> u32 {
        self.location_id
    }

    pub fn has_range(&self) -> bool {
        self.range.is_some()
    }

    pub fn start(&self) -> u32 {
        self.range.as_ref().map_or(0, |range| range.start)
    }

    pub fn end(&self) -> u32 {
        self.range.as_ref().map_or(0, |range| range.end)
    }

    pub fn is_undefined(&self) -> bool {
        self.is_undefined
    }

    pub fn message(&self) -> &str {
        &self.message
    }

    pub fn resource_limit(&self) -> Option<&ResourceLimit> {
        self.resource_limit.as_deref()
    }

    /// A separate ABI from run limits. Word zero indicates the presence of
    /// the diagnostic's step ceiling, and word one holds its full value.
    pub fn tactic_word_v1(&self, word: u8) -> u64 {
        match word {
            0 => u64::from(self.tactic_ceiling.is_some()),
            1 => self.tactic_ceiling.unwrap_or_default(),
            _ => 0,
        }
    }

    /// Scalar ABI for the compiler's borrowed Error. Word zero holds the cause
    /// in bits 8..15 and presence bits for words 1 (bound), 2 (steps), 3 (bytes).
    /// A zero header means no limit. No numeric value is reserved as a sentinel.
    pub fn resource_word_v1(&self, word: u8) -> u64 {
        let Some(info) = self.resource_limit() else {
            return 0;
        };
        match word {
            0 => {
                let cause: u64 = match info.cause {
                    "steps" => 1,
                    "toil" => 2,
                    "memory-limit" => 3,
                    "rows" => 4,
                    "stack" => 5,
                    "ids" => 6,
                    "term-arena" => 7,
                    "memory" => 8,
                    _ => 255,
                };
                (cause << 8)
                    | u64::from(info.limit.is_some())
                    | (u64::from(info.steps.is_some()) << 1)
                    | (u64::from(info.bytes.is_some()) << 2)
            }
            1 => info.limit.unwrap_or_default(),
            2 => info.steps.unwrap_or_default(),
            3 => info.bytes.unwrap_or_default(),
            _ => 0,
        }
    }

    pub(crate) fn has_location(&self) -> bool {
        self.location_id != NO_LOCATION
    }

    pub(crate) fn in_file(location_id: u32, range: Range<u32>, message: &str) -> Error {
        Error {
            location_id,
            range: Some(range),
            is_undefined: false,
            resource_limit: None,
            tactic_ceiling: None,
            message: message.to_string(),
        }
    }

    pub(crate) fn without_location(message: String) -> Error {
        Error {
            location_id: NO_LOCATION,
            range: None,
            is_undefined: false,
            resource_limit: None,
            tactic_ceiling: None,
            message,
        }
    }
}

/// antt's names of the libraries. An author knows a library by its path.
pub(crate) struct Paths {
    positions: HashMap<String, usize>,
    lengths: BTreeSet<usize>,
    /// Each name begins with one of these.
    starts: BTreeSet<String>,
}

impl Paths {
    pub(crate) fn of<'a>(names: impl Iterator<Item = &'a String>) -> Paths {
        let joined = Vec::from_iter(names.filter(|it| it.contains(JOINER)));
        let start = |name: &&String| name.split_inclusive(JOINER).next().map(String::from);
        Paths {
            lengths: joined.iter().map(|it| it.len()).collect(),
            starts: joined.iter().filter_map(start).collect(),
            positions: joined.into_iter().cloned().zip(0..).collect(),
        }
    }

    /// It goes in the libraries' order, since one's name may begin another's.
    fn put_in(&self, message: String) -> String {
        let mut found = BTreeSet::new();
        for (at, _) in self.starts.iter().flat_map(|it| message.match_indices(it)) {
            let names = self.lengths.iter().filter_map(|it| message.get(at..at + it));
            let known = names.filter_map(|it| self.positions.get_key_value(it));
            found.extend(known.map(|(name, position)| (position, name)));
        }
        let by_path = |text: String, name: &String| text.replace(name, &name.replace(JOINER, "."));
        found.into_iter().map(|it| it.1).fold(message, by_path)
    }
}

/// Returns the errors in `module`, but not those that only follow from others. `file` is the
/// module's location id, if it is a file.
pub(crate) fn errors_in(
    module: &ModuleReport,
    file: Option<u32>,
    libraries: &Paths,
    handles: &Handles,
) -> Vec<Error> {
    let (is_own, file) = (file.is_some(), file.unwrap_or(NO_LOCATION));
    let error_at = |span: Span, message: String| {
        let (location_id, range) = match module.placed(span) {
            Placed::Host(handle) => (handles.location_id(handle.0), None),
            Placed::Written { stretch, bytes } => (handles.location_id(stretch.0), Some(bytes)),
            Placed::Text(bytes) => (file, Some(bytes)),
            Placed::Nowhere => (file, Some(0..0)),
        };
        let message = match location_id {
            NO_LOCATION => format!("in `{}`: {message}", module.name),
            _ => message,
        };
        let message = libraries.put_in(without_pieces(&message));
        Error {
            location_id,
            range,
            ..Error::without_location(message)
        }
    };

    let mut errors = Vec::new();

    let found = module.decls.iter().flat_map(|decl| &decl.errors);
    for error in found.chain(&module.stopped).filter(|error| is_cause(error)) {
        errors.push(Error {
            is_undefined: error.hosts() == Some(UNDEFINED),
            resource_limit: ResourceLimit::of(error),
            tactic_ceiling: tactic_ceiling(error),
            ..error_at(error.span, explain(error))
        });
    }

    for goal in module.decls.iter().flat_map(|decl| &decl.goals) {
        errors.push(error_at(goal.span, explain_hole(goal)));
    }

    for decl in module
        .decls
        .iter()
        .filter(|decl| decl.status == Status::Unsolved)
    {
        for blank in &decl.obligations {
            let what = &blank.origin.describe;
            let written = match module.placed(blank.span) {
                Placed::Host(handle) if is_level(what) => handles.written_in(handle.0),
                _ => None,
            };
            errors.push(match written {
                Some(location_id) => Error {
                    location_id,
                    ..Error::without_location(OPEN_LEVEL.to_string())
                },
                None => error_at(blank.span, format!("can't infer {what}")),
            });
        }
        if decl.obligations.is_empty() {
            let message = format!(
                "can't infer a `_` or an implicit argument in `{}`",
                decl.name
            );
            errors.push(error_at(decl.span, message));
        }
    }

    if is_own {
        let refused = notes_of(module).filter(|(_, note)| is_refused(note));
        errors.extend(refused.map(|(span, note)| error_at(*span, note.clone())));
    }

    for axiom in &module.not_accepted {
        let message = format!("this rests on the axiom `{}`", axiom.whole_name());
        errors.push(error_at(Span::default(), message));
    }

    errors
}

/// Includes the notes that were cached with a module that wasn't checked again.
fn notes_of(module: &ModuleReport) -> impl Iterator<Item = &(Span, String)> {
    let cached = module
        .origin
        .taken_from_its_file()
        .map_or(&[][..], |(_, _, noted)| noted);
    let fresh = module.decls.iter().flat_map(|decl| &decl.notes);
    fresh.chain(cached.iter().flat_map(|decl| &decl.notes))
}

/// antt only warns of a pattern that binds a variable where a constructor was likely meant. After a
/// fault of its own, it may accept a definition and lose that warning.
fn is_refused(note: &str) -> bool {
    is_a_warning(note) || note.starts_with(INTERNAL_NOTE)
}

fn is_level(blank: &str) -> bool {
    blank.starts_with("a level ") || blank.starts_with("the level ")
}

fn is_cause(error: &ElabError) -> bool {
    error.kind != ElabErrorKind::DependsOnUnadmitted
}

#[test]
fn resource_words_keep_empty_zero_and_maximum_separate() {
    let mut error = Error::without_location("steps".to_owned());
    assert!((0..=255).all(|i| error.resource_word_v1(i) == 0));
    let values = [None, Some(0), Some(1), Some(u64::MAX)];
    let causes = [
        (Limit::Steps.name(), 1),
        (Limit::Toil.name(), 2),
        (Limit::Bytes.name(), 3),
        (Limit::Rows.name(), 4),
        (Limit::Stack.name(), 5),
        (Limit::Ids.name(), 6),
        (Limit::Arena.name(), 7),
        (Limit::Memory.name(), 8),
        ("future", 255),
    ];
    for (cause, tag) in causes {
        for limit in values {
            for steps in values {
                for bytes in values {
                    error.resource_limit = Some(Box::new(ResourceLimit {
                        cause,
                        limit,
                        steps,
                        bytes,
                    }));
                    let header = error.resource_word_v1(0);
                    assert_eq!(header >> 8, tag);
                    assert_eq!(header & 0xf8, 0);
                    for (bit, slot, expected) in [(1, 1, limit), (2, 2, steps), (4, 3, bytes)] {
                        let actual = (header & bit != 0).then(|| error.resource_word_v1(slot));
                        assert_eq!(actual, expected);
                    }
                    assert_eq!(error.resource_word_v1(4), 0);
                }
            }
        }
    }
}

#[test]
fn tactic_words_keep_absent_zero_and_maximum_separate() {
    let mut error = Error::without_location("the call's work took more than 10 steps".into());
    assert_eq!(error.tactic_word_v1(0), 0);
    for ceiling in [0, 1, u64::MAX] {
        error.tactic_ceiling = Some(ceiling);
        assert_eq!(error.tactic_word_v1(0), 1);
        assert_eq!(error.tactic_word_v1(1), ceiling);
        assert_eq!(error.tactic_word_v1(2), 0);
        assert_eq!(error.resource_word_v1(0), 0);
    }
}

#[test]
fn limit_figures_are_never_inferred_from_text() {
    let text = "step limit of 100 reached";
    let error = ElabError::new(ElabErrorKind::Scope, Span::default(), text);
    assert_eq!(tactic_ceiling(&error), None);
    assert_eq!(ResourceLimit::of(&error), None);
    let limited = ElabError::new(ElabErrorKind::ResourceLimit, Span::default(), text)
        .limited_by(Some(Limit::Toil));
    let info = ResourceLimit::of(&limited).unwrap();
    assert_eq!(info.cause, "toil");
    assert_eq!((info.limit, info.steps, info.bytes), (None, None, None));
    assert_eq!(
        ResourceLimit::of(&limited.limited_by(Some(Limit::Body))),
        None
    );
}
