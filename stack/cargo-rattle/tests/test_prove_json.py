# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `prove --message-format json` (stack/cargo-rattle/PROVE-JSON.md): the lines that it prints for
the goals that the compiler prints as text.

The compiler is a stand-in, as in test_prove.py. What these tests keep: the page's example is what `prove`
prints for the page's text, every field of a line is named in the page's table, the status of a goal, its
place and its facts are read from the text and not guessed, and the last line says how `prove` ended.
`Controls` plants each fault in the reader and shows that its test would then fail.

Run: python3 -m unittest discover -s tests -v
"""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import Exec, ProveBase, seal

PAGE = SCRIPT.parent / "PROVE-JSON.md"


def fences(name):
    """The blocks of the page that start with ```NAME, as text."""
    return re.findall(r"```%s\n(.*?)```" % name, PAGE.read_text(encoding="utf-8"), re.S)


def lines_of(out):
    return [json.loads(line) for line in out.splitlines()]


class Says(Exec):
    """The stand-in, with the text that the failing step prints."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.fail_on = "theorem"

    def __call__(self, command, cwd, env, what):
        status, out, err = super().__call__(command, cwd, env, what)
        if status == 0:
            return status, out, err
        text = self.text(command) if callable(self.text) else self.text
        return 1, "", text


class JsonBase(ProveBase):
    def setUp(self):
        super().setUp()
        self.pkg = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})

    def says(self, text):
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", Says(text))
        patcher.start()
        self.addCleanup(patcher.stop)

    def json(self, *extra):
        return self.prove(self.pkg, "--message-format", "json", *extra)

    def source(self, text, rel="src/main.rt"):
        write(self.pkg / rel, text)


OPEN = """\
error: `double` has goals that proofs/ doesn't answer
 --> src/main.rt:4:1
  |
4 | fn double(x: u8) -> u8
  | ^
      this-call : ThisCall
      args : { x : ℕ; }
      requires : ⟦x < 128⟧ where x = args.x
      ranges : { x : args.x < (2 ^ 8); }
    goal overflow_add-result, line 8 : (args.x + args.x) < (2 ^ 8)
    goal returns, line 9 : ⟦result ≡ x + x⟧ where x = args.x, result = args.x + args.x
    to have the default tactic try every goal, put this line in proofs/Lib.antt:
      pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic
    or answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.mid.crate.needs use double-overflow_add-result-goal
      pub double-overflow_add-result {𝓁} : double-overflow_add-result-goal {𝓁}
      double-overflow_add-result known = grind_qf
"""

DOUBLE = "".join("// line %d\n" % n for n in range(1, 4)) + "fn double(x: u8) -> u8 {\n" + \
    "".join("// line %d\n" % n for n in range(5, 8)) + "\t  x + x\n    x\n}\n"


# What the compiler printed for a loop with no invariant (copied from a run of the proof kit).
LOOP = """\
error: `count_above` has goals that its tactic doesn't prove
  --> src/main.rt:21:1
   |
21 | fn count_above(readings: &[u32], limit: u32) -> usize
   | ^
    given loop-x : count_above-loop-x → Type κ
      -- count_above-loop-x is { this-call : ThisCall; args : { readings : slice-RefSlice-Value ℕ; limit : ℕ; }; readings : slice-RefSlice-Value ℕ; limit : ℕ; count : ℕ; count-initial : ℕ; x-iterator : slice-iter-Iter-Value ℕ; x-iterator-initial : slice-iter-Iter-Value ℕ; target : Target; }
      -- each loop's invariant is ⊤ until Invariants.antt gives these
      this-call : ThisCall
      args : { readings : slice-RefSlice-Value ℕ; limit : ℕ; }
      target : Target
      target-width : address_space target ≡ 2 ^ usize_bits
      ranges : { readings-length : (2 * (length args.readings.now)) < (address_space target); readings-items : EachItem ℕ (λ item. item < (2 ^ 32)) args.readings.now; limit : args.limit < (2 ^ 32); }
      into_iter : { result : slice-iter-Iter-Value ℕ; ensures : { value : ⟦into_iter_gives self result⟧ where self = args.readings, result = into_iter.result; }; }
      loop-x : { count : ℕ; x-iterator : slice-iter-Iter-Value ℕ; is-finite : ((slice-iter-impl-Iterator-for-Iter-a-T-members ℕ).remaining.at_most loop-x.x-iterator) < endless; invariant : ⊤; }
      ranges-loop-x : { count : loop-x.count < (address_space target); }
      borrow-next : { new : slice-iter-Iter-Value ℕ; }
      next : { result : option-Option-Value (RefValue ℕ); ensures : { value : ⟦next_gives self.old result self.new⟧ where self = { old = loop-x.x-iterator; new = borrow-next.new; }, result = next.result; }; range-variants : { Some : (this-field-0 : RefValue ℕ) → (next.result ≡ option-Option-make-Some (RefValue ℕ) this-field-0) → this-field-0.now < (2 ^ 32); }; }
      in-Some : { field-0 : RefValue ℕ; is : next.result ≡ option-Option-make-Some (RefValue ℕ) in-Some.field-0; }
      ranges-x : { x : in-Some.field-0.now < (2 ^ 32); }
      if-x-limit : { is : args.limit < in-Some.field-0.now; }
    goal overflow_add-count, line 27 : (loop-x.count + 1) < (address_space target)
      -- a `usize` may have 32 bits here, unless the crate has #![targets("x86_64-linux")]
      -- no longer known: if-x-limit
      if-x-limit : { count : ℕ; branch :
      | inl way
        if-x-limit : { is : args.limit < in-Some.field-0.now; }
        count : { result : ℕ; is : count.result ≡ loop-x.count + 1; range : count.result < (address_space target); }
        count-is : if-x-limit.count ≡ count.result
      | inr way
        if-x-limit : { is : in-Some.field-0.now ≤ args.limit; }
        count-is : if-x-limit.count ≡ loop-x.count
      }
      ranges-if-x-limit : { count : if-x-limit.count < (address_space target); }
      -- no longer known: in-Some, ranges-x, if-x-limit, ranges-if-x-limit
      in-None : { is : next.result ≡ option-Option-make-None (RefValue ℕ); }
      drop-x-iterator : ⟦dropped self⟧ where self = borrow-next.new
    goal returns, line 30 : ⟦result ≡ specs.above limit readings.now⟧ where readings = args.readings, limit = args.limit, result = loop-x.count
    give those in proofs/Invariants.antt, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod invariants ⦃this_target : ThisTarget⦄ where
      from Rattle.probe.crate.given use count_above-given
      abbrev pub count_above {𝓁} : count_above-given {𝓁, _}
      count_above = record { loop-x = ..; }
    if a goal is false, fix the code, its contract or an invariant
    otherwise answer each goal in proofs/, like this:
      from RattleGenerated.Prelude use ThisTarget
      mod proofs ⦃this_target : ThisTarget⦄ where
      from Rattle.probe.crate.needs use count_above-overflow_add-count-goal
      pub count_above-overflow_add-count {𝓁} : count_above-overflow_add-count-goal {𝓁}
      -- A tactic sees inside an `unfoldable` spec only with the line `unfolding NAME` here.
      count_above-overflow_add-count known = grind_qf
"""
LOOP_SOURCE = "".join("    // line %d\n" % n for n in range(1, 21)) + "fn count_above() {\n" + \
    "".join("    // line %d\n" % n for n in range(22, 27)) + "            count += 1;\n" + \
    "".join("    // line %d\n" % n for n in range(28, 30)) + "    count\n}\n"


class TheoremResources(JsonBase):
    def setUp(self):
        super().setUp()
        self.exec.fail_on = "theorem"
        self.row = dict(error_index=0, cause="steps", limit=10, steps=7, bytes=0)
        self.data = dict(version=1, scope="direct-theorem-errors", crate="mid", tests=True,
                         error_count=1, limits=[self.row])

    def emit(self, n):
        command, _ = self.exec.calls[-1]
        if command[1] != "theorem":
            self.assertNotIn("--resource-json", command)
            return
        self.assertEqual(command.count("--resource-json"), 1)
        path = Path(self.exec.words(-1, "--output")[0] + ".resources.json")
        self.assertFalse(path.exists())
        if self.data is not None:
            path.write_text(json.dumps(self.data))

    def end(self):
        self.exec.after = self.emit
        status, out, err = self.json("--resource-json", "--step-limit", "123")
        self.assertEqual(status, 101, err)
        end = lines_of(out)[-1]
        self.assertEqual(end["verdict"], "refused")
        return end

    def test_actual_figures_and_mixed_causes(self):
        end = self.end()
        self.assertEqual(end["theorem_resources"], self.data)
        self.assertEqual(end["resource_limit"], dict(source="compiler", cause="steps", unit="steps",
                                                     limit=10, used=7))
        self.data.update(error_count=2)
        self.assertNotIn("resource_limit", self.end())
        self.data["limits"].append(dict(self.row, error_index=1))
        self.assertEqual(self.end()["resource_limit"], dict(source="compiler", cause="steps", unit="steps",
                                                            limit=10, used=None))
        self.data["limits"][1]["limit"] = 9
        self.assertIsNone(self.end()["resource_limit"]["limit"])
        self.data["limits"].pop()
        self.data["limits"].append(dict(error_index=1, cause="memory", limit=None, steps=None, bytes=2**64-1))
        end = self.end()
        self.assertEqual(end["theorem_resources"], self.data)
        self.assertNotIn("resource_limit", end)
        self.data.update(limits=[])
        self.assertNotIn("resource_limit", self.end())

    def test_unavailable_is_not_a_limit(self):
        original = self.data
        for data in (None, dict(original, tests=False), dict(original, crate="other"),
                     dict(original, limits=[dict(self.row, steps=True)]),
                     dict(original, limits=[dict(self.row, limit=2**64)]),
                     dict(original, limits=[dict(self.row, cause="memory")]),
                     dict(original, limits=[dict(self.row, cause="unknown-cause")]),
                     dict(original, limits=[self.row, self.row])):
            self.data = data
            end = self.end()
            self.assertNotIn("resource_limit", end)
            self.assertEqual(end["theorem_resources"]["status"], "unavailable")

    def test_ignore_resource_report_after_interruption(self):
        self.exec.after = self.emit
        for child in (-9, 137):
            with self.subTest(child=child):
                self.exec.fail_status = child
                status, out, err = self.json("--resource-json")
                end = lines_of(out)[-1]
                self.assertEqual((status, end["verdict"], end["compiler_returncode"]), (102, "failed", child), err)
                self.assertNotIn("theorem_resources", end)
                self.assertNotIn("resource_limit", end)

    def test_wall_timeout_after_report_is_still_a_driver_timeout(self):
        def expire(n):
            self.emit(n)
            if self.exec.calls[-1][0][1] == "theorem":
                raise cargo_rattle.StepTimedOut("the theorem took more than 3600 seconds")

        self.exec.after = expire
        status, out, err = self.json("--resource-json", "--step-limit", "123")
        end = lines_of(out)[-1]
        self.assertEqual((status, end["verdict"]), (1, "timed_out"), err)
        self.assertNotIn("theorem_resources", end)
        self.assertNotIn("compiler_returncode", end)
        self.assertEqual(end["resource_limit"], dict(source="driver", cause="wall", unit="seconds",
                                                     limit=3600, used=None))


class TheoremTactics(JsonBase):
    def setUp(self):
        super().setUp()
        self.exec.fail_on = "theorem"
        self.exec.after = self.emit
        self.row = dict(error_index=0, cause="tactic-ceiling", unit="steps",
                        reported_ceiling=0, effective_limit=None, used=None)
        self.data = dict(version=1, scope="direct-theorem-errors", crate="mid", tests=True,
                         error_count=1, tactics=[self.row])
        self.resources = None

    def emit(self, n):
        command, _ = self.exec.calls[-1]
        if command[1] != "theorem":
            self.assertNotIn("--tactic-json", command)
            return
        self.assertEqual(command.count("--tactic-json"), 1)
        base = self.exec.words(-1, "--output")[0]
        path = Path(base + ".tactics.json")
        self.assertFalse(path.exists())
        if self.data is not None:
            path.write_text(json.dumps(self.data))
        if self.resources is not None:
            self.assertIn("--resource-json", command)
            Path(base + ".resources.json").write_text(json.dumps(self.resources))

    def refusal(self, *flags):
        status, out, err = self.json("--tactic-json", *flags)
        self.assertEqual(status, 101, err)
        end = lines_of(out)[-1]
        self.assertEqual(end["verdict"], "refused")
        return end

    def end(self, *flags):
        end = self.refusal(*flags)
        self.assertNotIn("resource_limit", end)
        return end

    def test_direct_and_mixed(self):
        self.assertEqual(self.end()["theorem_tactics"], self.data)
        self.row["reported_ceiling"] = 2**64 - 1
        self.data["error_count"] = 2
        self.resources = {k: v for k, v in self.data.items() if k != "tactics"}
        self.resources["limits"] = [dict(error_index=1, cause="steps", limit=11, steps=10, bytes=0)]
        end = self.end("--resource-json")
        self.assertEqual(end["theorem_tactics"], self.data)
        self.assertEqual(end["theorem_resources"], self.resources)
        for count, index in [(3, 1), (2, 0)]:
            self.resources["error_count"] = count
            self.resources["limits"][0]["error_index"] = index
            end = self.end("--resource-json")
            for name in ("theorem_tactics", "theorem_resources"):
                self.assertEqual(end[name]["status"], "unavailable")

    def test_one_missing_report_keeps_the_other_observations(self):
        end = self.end("--resource-json")
        self.assertEqual(end["theorem_resources"]["status"], "unavailable")
        self.assertEqual(end["theorem_tactics"], self.data)
        self.resources = {k: v for k, v in self.data.items() if k != "tactics"}
        self.resources["limits"] = [dict(error_index=0, cause="steps", limit=11, steps=10, bytes=0)]
        self.data = None
        end = self.refusal("--resource-json")
        self.assertEqual(end["theorem_tactics"]["status"], "unavailable")
        self.assertEqual(end["theorem_resources"], self.resources)
        self.assertEqual(end["resource_limit"]["used"], 10)

    def test_reports_cover_the_final_errors_beyond_the_display_cap(self):
        # Identical printed prefixes can end in different, undisplayed findings.
        step = dict(cause="steps", limit=11, steps=10, bytes=0)
        for count, last in ((99, "step"), (100, "step"), (101, "step"), (101, "tactic"), (101, "open")):
            with self.subTest(count=count, last=last):
                text = "error: checker refused\n\n" * min(count, 100) + f"found {count} errors\n"
                self.exec = Says(text)
                self.exec.after = self.emit
                tactics = [dict(self.row, error_index=count - 1)] if last == "tactic" else []
                self.data.update(error_count=count, tactics=tactics)
                self.resources = {k: v for k, v in self.data.items() if k != "tactics"}
                steps = count if last == "step" else count - 1
                self.resources["limits"] = [dict(step, error_index=i) for i in range(steps)]
                with mock.patch.object(cargo_rattle, "_prove_exec", self.exec):
                    end = self.refusal("--resource-json")
                self.assertEqual(end["theorem_resources"], self.resources)
                self.assertEqual(end["theorem_tactics"], self.data)
                if last == "step":
                    self.assertEqual(end["resource_limit"], dict(source="compiler", cause="steps", unit="steps",
                                                                limit=11, used=None))
                else:
                    self.assertNotIn("resource_limit", end)

    def test_missing_invalid_and_empty(self):
        original = self.data
        for bad in (None, dict(original, tests=False), dict(original, crate="other"),
                    dict(original, tactics=[self.row, self.row]),
                    *(dict(original, tactics=[dict(self.row, **change)]) for change in (
                        dict(used=0), dict(effective_limit=10), dict(unit="rows"), dict(error_index=1),
                        dict(reported_ceiling=True), dict(reported_ceiling=2**64), dict(cause="steps")))):
            self.data = bad
            self.assertEqual(self.end()["theorem_tactics"]["status"], "unavailable")
        self.data = dict(original, tactics=[])
        self.assertEqual(self.end()["theorem_tactics"], self.data)

    def test_interruption(self):
        self.exec.fail_status = -9
        status, out, err = self.json("--tactic-json")
        self.assertEqual(status, 102, err)
        self.assertNotIn("theorem_tactics", lines_of(out)[-1])


class BodyEnvironment(JsonBase):
    @staticmethod
    def sample(name):
        lookup = dict(name="ABSENT", optional=True, present=False)
        frames = [dict(batch=0, crate=name, path=name + "::f", lookups=[lookup, lookup])]
        return dict(version=1, crate=name, target="x86_64-linux", tests=False, whole_program=False,
                    scope="retained-headers-and-completed-mir-expansions", header_env_lookups=[],
                    count=2, frames=frames, truncated=False, unresolved_owner=False)

    def observe(self, n):
        command, _ = self.exec.calls[-1]
        if command[1] != "bodies":
            self.assertNotIn("--body-env-json", command)
            return
        self.assertEqual(command.count("--body-env-json"), 1)
        name = command[command.index("--crate-name") + 1]
        path = Path(command[command.index("--output") + 1] + ".env.json")
        self.assertFalse(path.exists())
        data = self.sample(name)
        if name != "liba":
            data.update(count=0, frames=[])
        path.write_text(json.dumps(data))

    def test_shared_dependency_observed_once_per_run_and_saved(self):
        self.pkg = self.package(self.work / "both", {"liba": ("lib", ["std"], {}),
                                                    "app": ("bin", ["liba"], {}),
                                                    "other": ("bin", ["liba"], {})})
        self.exec.after = self.observe
        for flags in ([], [], ["--no-cache"]):
            self.exec.calls.clear()
            status, out, err = self.json("--observe-body-env", *flags)
            self.assertEqual(status, 0, err)
            evidence = lines_of(out)[-1]["body_env"]
            record = json.loads((self.pkg / "target/prove/record.json").read_text())
            self.assertEqual(record["body_env"], evidence)
            self.assertFalse(evidence["whole_program"])
            self.assertIn("std", evidence["kit_unobserved"])
            for name in ("app", "other"):
                self.assertEqual(evidence["programs"][name][-2:], ["liba", name])
                self.assertEqual(evidence["project"][name]["report"]["count"], 0)
            self.assertEqual(self.exec.steps().count("bodies"), 3)
            entry = evidence["project"]["liba"]
            self.assertEqual(entry["status"], "observed")
            self.assertEqual(entry["report"], self.sample("liba"))
            self.assertEqual(len(entry["bodies_sha256"]), 64)
            self.assertEqual(len(entry["inputs_sha256"]), 64)

    def test_stale_report_removed_and_partial_observations_kept(self):
        def partial(n):
            command, _ = self.exec.calls[-1]
            if command[1] == "interface":
                output = Path(self.exec.words(-1, "--output")[0])
                output.with_suffix(".rtb.env.json").write_text("stale")
            if command[1] == "bodies":
                path = Path(self.exec.words(-1, "--output")[0] + ".env.json")
                self.assertFalse(path.exists())
                path.write_text(json.dumps(dict(self.sample("mid"), truncated=True)))

        self.exec.after = partial
        status, out, err = self.json("--observe-body-env")
        self.assertEqual(status, 0, err)
        entry = lines_of(out)[-1]["body_env"]["project"]["mid"]
        self.assertEqual(entry["status"], "incomplete")
        self.assertEqual(entry["report"]["count"], 2)

    def test_disabled_and_standalone(self):
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        self.assertNotIn("body_env", lines_of(out)[-1])
        self.assertFalse(any("--body-env-json" in c for c, _ in self.exec.calls))
        self.pkg = self.package(self.work / "alone", {"liba": ("lib", ["std"], {})})
        status, out, err = self.json("--observe-body-env")
        self.assertEqual(status, 0, err)
        self.assertEqual(lines_of(out)[-1]["body_env"]["project"], {"liba": {"status": "not-run"}})

    def test_missing_failed_and_changed_outputs(self):
        def change(n):
            self.observe(n)
            if self.exec.steps()[-1] == "verdict":
                Path(self.exec.words(-1, "--bodies")[-1]).write_bytes(b"changed")

        def edit(n):
            self.observe(n)
            command, cwd = self.exec.calls[-1]
            if command[1] == "bodies":
                (cwd / command[-2]).write_text("fn other() {}")

        for after, fail in ((None, None), (self.observe, "bodies"), (change, None), (edit, None)):
            self.exec.after, self.exec.fail_on = after, fail
            status, out, err = self.json("--observe-body-env")
            self.assertNotEqual(status, 0, err)
            self.assertEqual(lines_of(out)[-1]["body_env"]["project"]["mid"], {"status": "unavailable"})
            self.assertFalse((self.pkg / "target/prove/record.json").exists())

    def test_closed_schema(self):
        path = self.work / "sidecar"

        def parse(text):
            path.write_text(text)
            return cargo_rattle._body_report("env", path, "mid", "x86_64-linux", ["mid", "core"])

        data = self.sample("mid")
        self.assertIsNone(parse('{"version":1,' + json.dumps(data)[1:]))
        for change in (dict(count=True), dict(count=1), dict(tests=0), dict(version=True), dict(scope="all"),
                       dict(target="aarch64-macos"), dict(crate="wrong"), dict(whole_program=True),
                       dict(truncated=0), dict(unresolved_owner=True), dict(header_env_lookups=[{}])):
            self.assertIsNone(parse(json.dumps(dict(data, **change))))
        frame = data["frames"][0]
        for change in (dict(batch=-1), dict(batch=True), dict(crate="core"), dict(path=None),
                       dict(crate="other", path="other::f"), dict(lookups=[]),
                       dict(lookups=[dict(r, value="private") for r in frame["lookups"]])):
            self.assertIsNone(parse(json.dumps(dict(data, frames=[dict(frame, **change)]))))
        frame.update(crate=None, path=None)
        data.update(unresolved_owner=True, truncated=True)
        self.assertEqual(parse(json.dumps(data)), data)


class BodyFiles(JsonBase):
    def sample(self, name):
        frame = dict(crate=name, path=name + "::read", include_str=1, include_bytes=2)
        return dict(version=1, crate=name, target="x86_64-linux", tests=False, whole_program=False,
                    scope="retained-header-expansions", count=6, frames=[frame, frame],
                    truncated=False, unresolved_owner=False)

    def observe(self, n):
        command, _ = self.exec.calls[-1]
        if command[1] != "bodies":
            self.assertNotIn("--body-files-json", command)
            return
        self.assertEqual(command.count("--body-files-json"), 1)
        name = command[command.index("--crate-name") + 1]
        path = Path(command[command.index("--output") + 1] + ".files.json")
        self.assertFalse(path.exists())
        data = self.sample(name)
        if name != "mid":
            data.update(count=0, frames=[])
        path.write_text(json.dumps(data))
        if "--body-env-json" in command:
            env = Path(command[command.index("--output") + 1] + ".env.json")
            env.write_text(json.dumps(BodyEnvironment.sample(name)))

    def test_kit_has_no_project_observations(self):
        status, _, err = self.json("--observe-body-files", "--check-kit")
        self.assertNotEqual(status, 0)
        self.assertIn("does not run project bodies", err)
        self.assertEqual(self.exec.calls, [])

    def test_shared_reports_in_two_diamonds(self):
        self.pkg = self.package(self.work / "pair", {
            "mid": ("lib", ["std"], {}), "a": ("lib", ["mid"], {}), "b": ("lib", ["mid"], {}),
            "one": ("bin", ["a", "b"], {}), "two": ("bin", ["a", "b"], {})})
        self.exec.after = self.observe
        status, out, err = self.json("--observe-body-env", "--observe-body-files", "--no-cache")
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps().count("bodies"), 5)
        end = lines_of(out)[-1]
        record = json.loads((self.pkg / "target/prove/record.json").read_text())
        files, env = end["body_files"], end["body_env"]
        self.assertEqual(record["body_files"], files)
        self.assertEqual(record["body_env"], env)
        self.assertFalse(files["whole_program"])
        self.assertIn("std", files["kit_unobserved"])
        self.assertEqual(files["programs"], env["programs"])
        self.assertEqual(files["kit_unobserved"], env["kit_unobserved"])
        for name in ("mid", "a", "b", "one", "two"):
            for key in ("inputs_sha256", "bodies_sha256"):
                self.assertEqual(files["project"][name][key], env["project"][name][key])
        for root in ("one", "two"):
            self.assertEqual(files["programs"][root].count("mid"), 1)
            self.assertEqual(files["project"][root]["report"]["count"], 0)
            # Both roots see the same two frames once each, despite two paths through the diamond.
            frames = [frame for name in files["programs"][root] if name in files["project"]
                      for frame in files["project"][name]["report"]["frames"]]
            self.assertEqual(frames, self.sample("mid")["frames"])
        shared = files["project"]["mid"]
        self.assertEqual(shared["report"], self.sample("mid"))
        self.assertEqual(shared["status"], "observed")

    def test_shared_missing_file_report_preserves_only_the_observed_sibling(self):
        self.pkg = self.package(self.work / "pair", {
            "mid": ("lib", ["std"], {}), "one": ("bin", ["mid"], {}), "two": ("bin", ["mid"], {})})

        def omit_files(n):
            self.observe(n)
            if self.exec.steps()[-1] == "bodies" and self.exec.words(-1, "--crate-name") == ["mid"]:
                Path(self.exec.words(-1, "--output")[0] + ".files.json").unlink()

        self.exec.after = omit_files
        status, out, err = self.json("--observe-body-env", "--observe-body-files", "--no-cache")
        self.assertNotEqual(status, 0, err)
        end = lines_of(out)[-1]
        files, env = end["body_files"], end["body_env"]
        self.assertEqual(files["programs"], env["programs"])
        for root in ("one", "two"):
            self.assertEqual(files["programs"][root].count("mid"), 1)
            # Both binaries ran their own bodies steps before the shared dependency.
            self.assertEqual(files["project"][root]["status"], "observed")
            self.assertEqual(files["project"][root]["report"]["count"], 0)
            self.assertEqual(env["project"][root]["status"], "observed")
        self.assertEqual(files["project"]["mid"], {"status": "unavailable"})
        self.assertEqual(env["project"]["mid"]["report"], BodyEnvironment.sample("mid"))
        self.assertFalse((self.pkg / "target/prove/record.json").exists())

    def test_files_only_and_incomplete(self):
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        self.assertNotIn("body_files", lines_of(out)[-1])
        self.assertFalse(any("--body-files-json" in c for c, _ in self.exec.calls))

        def observe(n):
            self.observe(n)
            if self.exec.steps()[-1] == "bodies":
                path = Path(self.exec.words(-1, "--output")[0] + ".files.json")
                data = self.sample("mid")
                data["frames"][0].update(crate=None, path=None)
                data.update(unresolved_owner=True, truncated=True)
                path.write_text(json.dumps(data))

        self.exec.after = observe
        status, out, err = self.json("--observe-body-files")
        self.assertEqual(status, 0, err)
        self.assertNotIn("body_env", lines_of(out)[-1])
        entry = lines_of(out)[-1]["body_files"]["project"]["mid"]
        self.assertEqual(entry["status"], "incomplete")
        self.assertEqual(entry["report"]["count"], 6)

    def test_pair_failure_and_invalidated_body(self):
        def change(n):
            step = self.exec.steps()[-1]
            if step == "interface":
                output = Path(self.exec.words(-1, "--output")[0])
                output.with_suffix(".rtb.files.json").write_text(json.dumps(self.sample("mid")))
            self.observe(n)
            if step == "bodies":
                path = Path(self.exec.words(-1, "--output")[0] + ".files.json")
                if fault == "missing":
                    path.unlink()
                if fault == "wrong":
                    path.write_text(json.dumps(self.sample("other")))
                if fault == "source":
                    command, cwd = self.exec.calls[-1]
                    self.assertEqual(command[-2:], ["--body-env-json", "--body-files-json"])
                    (cwd / command[-3]).write_text("fn changed() {}")
            if step == "verdict" and fault == "edit":
                Path(self.exec.words(-1, "--bodies")[-1]).write_bytes(b"changed")

        for fault in ("missing", "wrong", "edit", "source", "failed"):
            with self.subTest(fault=fault):
                self.exec.after = change
                self.exec.fail_on = "bodies" if fault == "failed" else None
                status, out, err = self.json("--observe-body-files", "--observe-body-env")
                self.assertNotEqual(status, 0, err)
                end = lines_of(out)[-1]
                self.assertEqual(end["body_files"]["project"]["mid"], {"status": "unavailable"})
                env = end["body_env"]["project"]["mid"]
                if fault in ("missing", "wrong"):
                    self.assertEqual(env["status"], "observed")
                else:
                    self.assertEqual(env, {"status": "unavailable"})
                self.assertFalse((self.pkg / "target/prove/record.json").exists())

    def test_file_counts_and_owners(self):
        path = self.work / "files.json"

        def parse(data):
            path.write_text(data if isinstance(data, str) else json.dumps(data))
            return cargo_rattle._body_report("files", path, "mid", "x86_64-linux", {"mid", "std"})

        data = self.sample("mid")
        self.assertEqual(parse(data), data)
        self.assertIsNone(parse('{"count":6,' + json.dumps(data)[1:]))
        self.assertIsNone(parse(" " * (8 << 20) + json.dumps(data)))
        for change in (dict(count=5), dict(count=True), dict(whole_program=True), dict(tests=True),
                       dict(scope="all"), dict(target="aarch64-macos"), dict(unresolved_owner=True),
                       dict(header_env_lookups=[]), dict(count=0, frames=[{}])):
            self.assertIsNone(parse(dict(data, **change)))
        frame = data["frames"][0]
        for change in (dict(include_str=True), dict(include_str=-1, include_bytes=4),
                       dict(include_str=0, include_bytes=0), dict(include_bytes=2**64),
                       dict(crate=None), dict(crate="other", path="other::f"), dict(path="mid::"),
                       dict(path="std::f"), dict(filename="file")):
            self.assertIsNone(parse(dict(data, count=3, frames=[dict(frame, **change)])))
        for size in (4096, 4097):
            report = dict(data, count=size * 3, frames=[frame] * size)
            self.assertEqual(parse(report), report if size == 4096 else None)
        maximum = 2**64 - 1
        saturated = dict(data, count=maximum, frames=[dict(frame, include_str=maximum)])
        self.assertEqual(parse(saturated), saturated)


class ContractLint(JsonBase):
    def report(self, command, cwd, env, what):
        result = self.exec(command, cwd, env, what)
        if command[1] != "theorem":
            self.assertNotIn("--lint-contracts-json", command)
            return result
        self.assertIn("--lint-contracts", command)
        self.assertIn("--lint-contracts-json", command)
        tests = "--tests" in command
        path = Path(command[command.index("--output") + 1] + ".lints.json")
        self.assertFalse(path.exists())
        finding = dict(file="src/main.rt", function="f", code="always_true", clause=0, start=3, length=5)
        data = dict(version=1, crate=command[command.index("--crate-name") + 1], tests=tests,
                    mode="more" if "--lint-contracts-more" in command else "basic",
                    status="no-tests" if tests else "completed",
                    count=0 if tests else 1, findings=[] if tests else [finding])
        path.write_text(json.dumps(data))
        return result

    def test_fresh_reports_on_normal_and_warm_library_and_binary_proofs(self):
        self.pkg = self.package(self.work / "both", {"liba": ("lib", ["std"], {}), "app": ("bin", ["liba"], {})})
        with mock.patch.object(cargo_rattle, "_prove_exec", self.report):
            for mode in ("basic", "basic", "more"):
                status, out, err = self.json("--lint-contracts", mode)
                self.assertEqual(status, 0, err)
                end = lines_of(out)[-1]
                self.assertEqual(end["verdict"], "proved")
                steps = end["contract_lint"]["steps"]
                record = json.loads((self.pkg / "target/prove/record.json").read_text())
                self.assertEqual(record["contract_lint"], end["contract_lint"])
                self.assertEqual([(s["crate"], s["status"], s["count"]) for s in steps],
                                 [(c, status, count) for c in ("liba", "app")
                                  for status, count in (("no-tests", 0), ("completed", 1))])
                self.assertTrue(all(s["mode"] == mode for s in steps))

    def test_missing_report_refuses_success_but_keeps_failure_status(self):
        for fail in (None, "theorem"):
            self.exec.fail_on = fail
            status, out, err = self.json("--lint-contracts", "basic")
            self.assertNotEqual(status, 0, err)
            end = lines_of(out)[-1]
            self.assertEqual(end["verdict"], "refused")
            self.assertEqual(end["contract_lint"]["steps"], [
                {"crate": "mid", "tests": True, "status": "unavailable"}])

    def test_completed_findings_survive_a_later_refusal(self):
        self.exec.fail_on = "verdict"
        with mock.patch.object(cargo_rattle, "_prove_exec", self.report):
            status, out, err = self.json("--lint-contracts", "basic")
        self.assertNotEqual(status, 0)
        step = lines_of(out)[-1]["contract_lint"]["steps"][-1]
        self.assertEqual(step["findings"][0]["code"], "always_true")

    def test_invalid_or_mismatched_reports_are_never_clean(self):
        path = self.work / "report"
        valid = dict(version=1, crate="a", mode="basic", status="completed", tests=False, count=0, findings=[])
        def read(text):
            path.write_text(text)
            return cargo_rattle._contract_lint_report(path, "a", False, "basic", str)
        self.assertEqual(read(json.dumps(valid)), valid)
        for bad in (dict(crate="b"), dict(version=True), dict(count=False), dict(count=1),
                    dict(tests=0), dict(mode="more"), dict(status="no-tests"), dict(status="unknown"),
                    dict(count=1, findings=[{}]), dict(findings=None)):
            self.assertIsNone(read(json.dumps({**valid, **bad})))
        self.assertIsNone(read('{"count":0,' + json.dumps(valid)[1:]))
        self.assertIsNone(read(json.dumps(valid)[:-1]))
        row = dict(file="a.rt", function="f", code="always_true", clause=1, start=0, length=4)
        for bad in (dict(code="unknown"), dict(code="unmentioned_result", clause=None), dict(clause=None),
                    dict(length=-1), dict(start=True), dict(file=""), dict(function=[])):
            self.assertIsNone(read(json.dumps(dict(valid, count=1, findings=[{**row, **bad}]))))
        repeated = dict(valid, count=2, findings=[row, row])
        self.assertEqual(read(json.dumps(repeated)), repeated)
        for extra in (dict(path=None, file_start=None), dict(path="a::m::f", file_start=0),
                      dict(path="a::m::f", file_start=3)):
            report = dict(valid, count=1, findings=[dict(row, **extra)])
            self.assertEqual(read(json.dumps(report)), report)
        for bad in (dict(path="a::f"), dict(file_start=0), dict(path="a::", file_start=0),
                    dict(path="b::f", file_start=0), dict(path=[], file_start=None),
                    dict(path=None, file_start=False), dict(path=None, file_start=2)):
            self.assertIsNone(read(json.dumps(dict(valid, count=1, findings=[dict(row, **bad)]))))


class Page(JsonBase):
    def test_the_example_of_the_page_is_what_prove_prints_for_its_text(self):
        (source,), (text,), (example,) = fences("rattle"), fences("text"), fences("json")
        self.source(source)
        self.says(text)
        status, out, err = self.json()
        self.assertEqual(status, 101, err)
        self.assertEqual(lines_of(out), lines_of(example))

    def test_every_field_that_a_line_has_is_in_the_pages_table(self):
        page = PAGE.read_text(encoding="utf-8")
        (source,), (text,) = fences("rattle"), fences("text")
        self.source(source)
        self.says(text + "\nerror: another\n --> src/main.rt:2:3\n")
        goal, error, end = lines_of(self.json()[1])
        for line in (goal, error, end):
            for key in line:
                self.assertIn("`%s`" % key, page, "%s is not in the page" % key)
        for key in ("name", "text", "given", "purpose", "file", "line", "column"):
            self.assertIn("`%s`" % key, page)

    def test_a_line_is_one_object_that_is_plain_ascii_and_has_a_version(self):
        self.source(DOUBLE)
        self.says(OPEN)
        out = self.json()[1]
        self.assertTrue(out.isascii())
        for line in lines_of(out):
            self.assertEqual(line["version"], 1)
            self.assertIn(line["reason"], ("goal", "error", "prove-finished"))
        self.assertEqual([x["id"] for x in lines_of(out)[:-1]], [0, 1])


class Goals(JsonBase):
    def test_a_given_and_a_later_fact_of_the_same_name_are_both_kept(self):
        self.source(LOOP_SOURCE)
        self.says(LOOP)
        first, second, _ = lines_of(self.json()[1])
        names = [(f["name"], f["given"]) for f in first["facts"]]
        self.assertEqual(names.count(("loop-x", True)), 1)
        self.assertEqual(names.count(("loop-x", False)), 1)
        self.assertEqual([f["name"] for f in first["facts"] if f["given"]], ["loop-x"])
        self.assertEqual([f["name"] for f in second["facts"] if f["given"]], ["loop-x"])
        self.assertTrue(any("each loop's invariant is" in note for note in first["notes"]))
        self.assertEqual((first["name"], first["line"], first["column"]), ("overflow_add-count", 27, 13))
        self.assertEqual((second["name"], second["line"], second["column"]), ("returns", 30, 5))

    def test_a_goal_without_an_answer_is_open_and_gets_the_text_to_paste(self):
        self.source(DOUBLE)
        self.says(OPEN)
        first, second, end = lines_of(self.json()[1])
        self.assertEqual((first["status"], second["status"]), ("open", "open"))
        self.assertEqual(first["provenance"], {"status": "text_heading", "values": None, "replay": None})
        self.assertEqual((first["name"], second["name"]), ("overflow_add-result", "returns"))
        self.assertEqual(first["declaration"], "double")
        self.assertEqual(second["message"], "⟦result ≡ x + x⟧ where x = args.x, result = args.x + args.x")
        purposes = lambda goal: [p["purpose"] for p in goal["paste"]]
        self.assertEqual(purposes(first), ["default_tactic", "answer"])
        self.assertEqual(purposes(second), ["default_tactic"])  # only the first goal has its answer printed
        answer = first["paste"][1]
        self.assertEqual(answer["file"], "proofs/")
        self.assertTrue(answer["text"].startswith("from RattleGenerated.Prelude use ThisTarget\n"))
        self.assertTrue(answer["text"].endswith("double-overflow_add-result known = grind_qf\n"))
        self.assertEqual(first["paste"][0]["text"], "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n")
        self.assertEqual(end["goals"], 2)

    def test_a_goal_that_a_tactic_refused_is_refused_and_one_that_it_gave_up_on_timed_out(self):
        self.source(DOUBLE)
        text = OPEN.replace("proofs/ doesn't answer", "its tactic doesn't prove")
        text = text.replace("(2 ^ 8)\n", "(2 ^ 8)\n      -- `grind_qf`: the goal does not follow.\n", 1)
        text = text.replace("result = args.x + args.x\n",
                            "result = args.x + args.x\n"
                            "      -- `omega` then went on past its bounds, and gave up: for that it has 9 steps in a call\n", 1)
        self.says(text)
        first, second, end = lines_of(self.json()[1])
        self.assertEqual(first["status"], "refused")
        self.assertEqual(first["notes"], ["`grind_qf`: the goal does not follow."])
        self.assertEqual(second["status"], "timed_out")
        self.assertEqual(first["provenance"]["status"], "text_fallback")
        self.assertEqual(second["provenance"]["status"], "text_limit_words")
        self.assertNotIn("resource_limit", end)
        self.assertEqual(len(second["notes"]), 1)

    def test_the_place_is_the_line_of_the_goal_and_its_first_character_that_is_not_blank(self):
        self.source(DOUBLE)
        self.says(OPEN)
        first, second, _ = lines_of(self.json()[1])
        self.assertEqual((first["file"], first["line"], first["column"]), ("src/main.rt", 8, 4))  # a tab and two spaces
        self.assertEqual((second["line"], second["column"]), (9, 5))
        self.assertEqual(first["declaration_at"], {"line": 4, "column": 1})

    def test_a_goal_with_no_line_or_a_line_that_is_not_there_is_at_the_function(self):
        self.source(DOUBLE)
        self.says(OPEN.replace(", line 8 :", " :").replace(", line 9 :", ", line 99 :"))
        first, second, _ = lines_of(self.json()[1])
        self.assertEqual((first["line"], first["column"]), (4, 1))
        self.assertEqual((second["line"], second["column"]), (4, 1))

    def test_a_source_that_can_not_be_read_gives_the_place_of_the_compiler(self):
        self.says(OPEN.replace("src/main.rt:4:1", "src/other.rt:4:7"))
        first, _, _ = lines_of(self.json()[1])
        self.assertEqual((first["file"], first["line"], first["column"]), ("src/other.rt", 4, 7))

    def test_a_fact_is_what_is_printed_above_the_goal_and_not_yet_gone(self):
        self.source(DOUBLE)
        text = OPEN.replace(
            "    goal returns, line 9",
            "      -- no longer known: ranges, this-call\n      extra : { a : ℕ;\n        | inl way\n        b : ℕ; }\n"
            "    goal returns, line 9")
        self.says(text)
        first, second, _ = lines_of(self.json()[1])
        self.assertEqual([f["name"] for f in first["facts"]], ["this-call", "args", "requires", "ranges"])
        self.assertEqual([f["name"] for f in second["facts"]], ["args", "requires", "extra"])
        self.assertEqual(second["facts"][2]["text"], "{ a : ℕ;\n  | inl way\n  b : ℕ; }")
        self.assertEqual(first["facts"][0], {"name": "this-call", "text": "ThisCall", "given": False})

    def test_a_given_is_a_fact_that_says_so(self):
        self.source(DOUBLE)
        self.says(OPEN.replace("      this-call", "    given f : ℕ → ℕ\n      this-call", 1))
        first, _, _ = lines_of(self.json()[1])
        self.assertEqual(first["facts"][0], {"name": "f", "text": "ℕ → ℕ", "given": True})

    def test_the_path_of_the_copy_that_the_step_read_is_the_crates_own(self):
        self.source(DOUBLE, "crates/mid/src/main.rt")
        self.says(lambda command: OPEN.replace("src/main.rt", command[-1]))
        first, _, _ = lines_of(self.json()[1])
        self.assertEqual((first["file"], first["line"], first["column"]), ("crates/mid/src/main.rt", 8, 4))


class Other(JsonBase):
    def test_an_error_that_is_not_about_goals_is_a_line_with_the_whole_text(self):
        text = ("error: the function around this uses `std::fmt::printing::output::impl-Arguments::begin`, "
                "which may do any IO\n  --> src/main.rs:12:5\n   |\n12 |     println!(\"x\");\n   |     ^^^\n"
                "    mark the function `#[unconfined]`\n\nfound 1 error\n")
        self.says(text)
        status, out, err = self.json()
        error, end = lines_of(out)
        self.assertEqual((error["reason"], error["kind"], error["severity"], error["code"]), ("error", "error", "error", None))
        self.assertEqual((error["file"], error["line"], error["column"]), ("src/main.rs", 12, 5))
        self.assertTrue(error["message"].startswith("the function around this uses"))
        self.assertIn("mark the function `#[unconfined]`", error["rendered"])
        self.assertIn("found 1 error", err)  # not in a block: standard error
        self.assertEqual((end["errors"], end["goals"]), (1, 0))

    def test_a_warning_with_a_code_has_its_severity_and_code(self):
        self.says("warning[W1]: unused\n --> src/main.rs:1:2\n")
        error, _ = lines_of(self.json()[1])
        self.assertEqual((error["severity"], error["code"]), ("warning", "W1"))

    def test_the_text_is_not_printed_twice(self):
        self.source(DOUBLE)
        self.says(OPEN)
        status, out, err = self.json()
        self.assertNotIn("has goals that", err)
        status, out, err = self.prove(self.pkg)
        self.assertEqual(out, "")
        self.assertIn("has goals that proofs/ doesn't answer", err)  # without the flag, as it was


class StepSettings(JsonBase):
    def test_recipe_and_project_options_match_the_actual_commands(self):
        path = self.kit / "recipe.json"
        recipe = json.loads(path.read_text())
        logic = next(step for step in recipe if step["args"][0] == "logic")
        logic["args"].extend(["--threads", "8", "--step-limit", "99"])
        path.write_text(json.dumps(recipe))
        seal(self.compiler)
        status, out, err = self.json("--diagnostic-context", "--recheck", "-j", "6", "--step-limit", "123")
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        report = end["step_settings"]
        self.assertEqual(report["version"], 1)
        self.assertEqual(report["started"], report["completed"])
        self.assertEqual(report["wall_seconds_per_step"], cargo_rattle._BUILD_SECONDS)
        saved = json.loads((self.pkg / "target/prove/record.json").read_text())
        self.assertEqual(report, saved["step_settings"])
        steps = report["steps"]
        self.assertEqual(len(steps), len(self.exec.calls))
        self.assertEqual(len(steps), report["started"])
        for i, step in enumerate(steps):
            self.assertEqual(step["step"], i + 1)
            self.assertEqual(step["scope"], "recipe" if i < len(recipe) else "project")
            self.assertEqual(step["crate"], None if i < len(recipe) else "mid")
            self.assertEqual(step["command"], self.exec.calls[i][0][1])
            self.assertEqual(step["threads_args"], self.exec.words(i, "--threads"))
            self.assertEqual(step["step_limit_args"], self.exec.words(i, "--step-limit"))
            self.assertEqual((step["state"], step["returncode"]), ("completed", 0))
        self.assertEqual(steps[recipe.index(logic)]["step_limit_args"], ["99", "123"])
        self.assertEqual(steps[0]["threads_args"], [])
        self.assertEqual(steps[len(recipe)]["threads_args"], ["1"])
        self.assertEqual(steps[-1]["threads_args"], ["6"])

    def test_shared_library_bodies_belong_to_the_library_and_run_once(self):
        pkg = self.package(self.work / "several", {
            "shared": ("lib", ["std"], {}),
            "first": ("bin", ["shared"], {}),
            "second": ("bin", ["shared"], {}),
        })
        code, out, err = self.prove(pkg, "--message-format", "json", "--diagnostic-context")
        self.assertEqual(code, 0, err)
        steps = lines_of(out)[-1]["step_settings"]["steps"]
        self.assertEqual(len(steps), len(self.exec.calls))
        for i, step in enumerate(steps):
            self.assertEqual([step["crate"]], self.exec.words(i, "--crate-name"))
        self.assertCountEqual([s["crate"] for s in steps if s["command"] == "bodies"], ["first", "second", "shared"])
        self.assertCountEqual([s["crate"] for s in steps if s["command"] == "verdict"], ["first", "second"])

    def test_diamond_steps_and_each_programs_verdict_inputs(self):
        crates = {
            "alpha": ("bin", ["top"], {}), "beta": ("bin", ["top"], {}),
            "top": ("lib", ["mid", "side"], {}), "mid": ("lib", ["leaf"], {}),
            "side": ("lib", ["leaf"], {}), "leaf": ("lib", ["std"], {}),
            "spare": ("lib", ["std"], {}),
        }
        kit = ["core", "os", "access", "global", "alloc", "heap", "std"]
        shared = ["leaf", "mid", "side", "top"]
        # Select roots independently of the driver. A self-consistent trace can omit a whole crate.
        for label, flags, early, programs in [
            ("all", [], shared + ["alpha", "beta", "spare"], ["alpha", "beta"]),
            ("one", ["--bin", "alpha"], shared + ["alpha"], ["alpha"]),
            ("libs", ["--lib"], ["leaf", "mid", "side", "spare", "top"], []),
            ("refusal", [], shared + ["alpha", "beta", "spare"], ["alpha", "beta"]),
        ]:
            with self.subTest(label=label):
                expected = []
                for name in early:
                    phases = (["interface", "bodies", "tests", "theorem"] if name in programs else
                              ["interface", "tests", "contracts", "theorem", "typing"])
                    expected.extend((name, phase) for phase in phases)
                if programs:
                    expected.extend((name, "bodies") for name in shared)
                    expected.extend((name, "verdict") for name in programs)
                self.exec.calls.clear()
                self.exec.fail_at = None
                if label == "refusal":
                    expected = expected[:expected.index(("mid", "bodies")) + 1]
                    self.exec.fail_at = len(expected)
                pkg = self.package(self.work / label, crates)
                code, out, err = self.prove(pkg, "--message-format", "json", "--diagnostic-context", *flags)
                self.assertEqual(code, 101 if label == "refusal" else 0, err)
                end = lines_of(out)[-1]
                steps = end["step_settings"]["steps"]
                self.assertEqual([(s["crate"], s["command"], s["tests"]) for s in steps],
                                 [(name, "theorem" if phase == "tests" else phase, phase == "tests")
                                  for name, phase in expected])
                self.assertEqual(len(steps), len(self.exec.calls))
                if label == "refusal":
                    self.assertEqual((end["verdict"], steps[-1]["state"]), ("refused", "returned"))
                for i, (name, phase) in enumerate(expected):
                    args = self.exec.calls[i][0]
                    self.assertEqual(self.exec.words(i, "--crate-name"), [name])
                    self.assertEqual((args[1], "--tests" in args), (steps[i]["command"], steps[i]["tests"]))
                    if phase == "verdict":
                        self.assertEqual([Path(w).name for w in self.exec.words(i, "--bodies")],
                                         [c + ".rtb" for c in kit + shared + [name]])
                        self.assertEqual([Path(w).name for w in args if w.endswith((".theorem", ".typing"))],
                                         [c + ".theorem" for c in kit] + [c + ".typing" for c in shared]
                                         + [name + ".theorem"])

    def test_nonzero_return_and_missing_output_cannot_count_as_completed(self):
        for status in (0, 1):
            self.exec.calls.clear()
            self.exec.silent_on = "theorem" if status == 0 else None
            self.exec.fail_on = "theorem" if status == 1 else None
            code, out, err = self.json("--diagnostic-context")
            self.assertNotEqual(code, 0, err)
            end = lines_of(out)[-1]
            self.assertNotIn("proof_validation", end)
            report = end["step_settings"]
            self.assertEqual((report["started"], report["completed"]), (3, 2))
            last = report["steps"][-1]
            self.assertEqual((last["state"], last["returncode"]), ("returned", status))
            self.assertTrue(last["tests"])
            self.assertEqual(last["step_limit_args"], [])

    def test_interruption_retains_only_the_attempted_prefix(self):
        def interrupt(number):
            if number == 3:
                raise KeyboardInterrupt
        self.exec.after = interrupt
        code, out, err = self.json("--diagnostic-context")
        self.assertNotEqual(code, 0, err)
        report = lines_of(out)[-1]["step_settings"]
        self.assertEqual((report["started"], report["completed"]), (3, 2))
        last = report["steps"][-1]
        self.assertEqual((last["state"], last["returncode"]), ("attempted", None))


class Ending(JsonBase):
    def fail_step(self, step, crate):
        def fail(i):
            if self.exec.steps()[-1] == step and self.exec.words(i - 1, "--crate-name") == [crate]:
                self.exec.fail_at = i
        self.exec.after = fail

    def test_verdict_error_names_the_program_that_failed(self):
        self.pkg = self.package(self.work / "bins", {
            name: ("bin", ["std"], {}) for name in ("alpha", "beta", "gamma")
        })
        self.fail_step("verdict", "beta")
        self.exec.fail_status = 3
        status, out, err = self.json()
        self.assertEqual(status, 3, err)
        attempted = [self.exec.words(i, "--crate-name") for i, step in enumerate(self.exec.steps())
                     if step == "verdict"]
        self.assertEqual(attempted, [["alpha"], ["beta"]])
        error, end = lines_of(out)
        self.assertEqual((error["reason"], error["crate"]), ("error", "beta"))
        self.assertEqual((end["verdict"], end["exit_status"]), ("refused", 3))

    def test_late_bodies_error_names_the_dependency(self):
        self.pkg = self.package(self.work / "deps", {
            "helper": ("lib", ["std"], {}),
            "app": ("bin", ["helper", "std"], {}),
        })
        self.fail_step("bodies", "helper")
        status, out, err = self.json()
        self.assertEqual(status, 101, err)
        self.assertNotIn("verdict", self.exec.steps())
        error, end = lines_of(out)
        self.assertEqual((error["reason"], error["crate"]), ("error", "helper"))
        self.assertEqual(end["verdict"], "refused")
        self.assertNotIn("proof_validation", end)

    def test_a_proof_ends_with_one_line_that_says_proved(self):
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        (end,) = lines_of(out)
        self.assertEqual(end.pop("proof_validation")["version"], 1)
        self.assertNotIn("step_settings", end)
        self.assertEqual(end, {"reason": "prove-finished", "version": 1, "verdict": "proved", "exit_status": 0,
                               "foreign_scan": {"mid": {"state": "observed", "names": [],
                                                        "macros": 0, "problems": 0}},
                               "goals": 0, "errors": 0, "message": None})
        self.assertIn("Proved `mid`", err)  # the status lines stay where they were

    def test_a_proof_of_a_program_with_foreign_functions_says_that_it_rests_on_them(self):
        self.source('unsafe extern "C" { pub fn getpid() -> i32; pub fn write(); }\nfn main() {}\n',
                    "crates/mid/src/main.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        (end,) = lines_of(out)
        self.assertEqual(end["verdict"], "proved")
        self.assertEqual(end["assumed"], ["mid::getpid", "mid::write"])
        self.assertEqual(end["foreign_scan"]["mid"]["names"], end["assumed"])
        status, out, err = self.prove(self.pkg)
        self.assertIn("proved up to assumptions: 2 foreign functions (mid::getpid, mid::write) are taken on trust", err)

    def test_initial_bom_does_not_hide_foreign_items_in_roots_or_modules(self):
        self.source('\ufeffunsafe extern "C" { fn getpid(); }\nmod child;\nfn main() {}\n',
                    "crates/mid/src/main.rt")
        self.source('\ufeffextern "C" { fn invoke(cb: extern "C" fn()); }\n'
                    'extern "Rattle" { fn linked(); }\n', "crates/mid/src/child.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        scan = end["foreign_scan"]["mid"]
        self.assertEqual(scan["state"], "observed")
        self.assertEqual(end["assumed"], ["mid::child::invoke", "mid::getpid"])
        self.assertEqual([d["line"] for d in scan["declarations"]], [1, 1])

    def test_foreign_declarations_keep_paths_and_abis_even_on_the_same_line(self):
        self.source('mod a { extern "C" { #[link_name = "native"] fn f(); } } '
                    'mod b { extern /* abi */          "Rust" { fn f(); } }\n'
                    'extern\n            "Rattle" { fn linked(); }\nfn main() {}\n', "crates/mid/src/main.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        scan = end["foreign_scan"]["mid"]
        self.assertEqual(scan["state"], "observed")
        self.assertEqual(scan["names"], ["mid::a::f", "mid::b::f"])
        self.assertEqual(scan["declarations"], [
            {"name": "mid::a::f", "file": "src/main.rt", "line": 1, "abi": "C", "uncertain": False},
            {"name": "mid::b::f", "file": "src/main.rt", "line": 1, "abi": "Rust", "uncertain": False}])
        record = json.loads((self.pkg / "target/prove/record.json").read_text())
        self.assertEqual(record["foreign_scan"], end["foreign_scan"])

    def test_repeated_foreign_paths_cannot_identify_one_declaration(self):
        # The stand-in accepts even duplicate declarations. Never infer which one
        # an expanded contract describes, even when both observations are identical.
        self.source('extern "C" { fn f(); fn f(); fn g(); } extern "Rust" { fn g(); }\nfn main() {}\n',
                    "crates/mid/src/main.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        scan = end["foreign_scan"]["mid"]
        self.assertEqual(scan["state"], "incomplete")
        self.assertIn("foreign function scan incomplete", err)
        self.assertEqual(scan["names"], ["mid::f", "mid::f", "mid::g", "mid::g"])
        self.assertEqual(end["assumed"], scan["names"])
        self.assertEqual([d["abi"] for d in scan["declarations"]], ["C", "C", "C", "Rust"])
        self.assertEqual(scan["declarations"][0], scan["declarations"][1])
        record = json.loads((self.pkg / "target/prove/record.json").read_text())
        self.assertEqual(record["foreign_scan"], end["foreign_scan"])

    def test_conditional_module_path_with_a_clean_default_is_incomplete(self):
        self.source('mod sys;\nfn main() {}\n', "crates/mid/src/main.rt")
        self.source('unsafe extern "C" { fn hidden(); }\n', "crates/mid/src/other.rs")
        self.source("", "crates/mid/src/sys/child.rs")
        self.source("", "crates/mid/src/sys/inline/child.rs")
        self.source('extern "C" { fn hidden(); }\n', "crates/mid/src/other/child.rs")
        for item in ('#[cfg_attr(unix, path = "other.rs")] mod child;',
                     '#[cfg_attr(any(), path = "other.rs")] mod child;',
                     '#[cfg_attr(unix, cfg_attr(unix, path = "other.rs"))] mod child;',
                     '#[cfg_attr(unix, path = "other")] mod inline { mod child; }'):
            with self.subTest(item=item):
                self.source(item + "\n", "crates/mid/src/sys.rs")
                status, out, err = self.json()
                self.assertEqual(status, 0, err)
                scan = lines_of(out)[-1]["foreign_scan"]["mid"]
                self.assertEqual((scan["state"], scan["problems"], scan["names"]), ("incomplete", 1, []))
                self.assertIn("foreign function scan incomplete", err)

    def test_path_as_a_cfg_condition_does_not_redirect_a_module(self):
        self.source("mod sys;\nfn main() {}\n", "crates/mid/src/main.rt")
        self.source("#[cfg_attr(path, inline)] mod child;\n", "crates/mid/src/sys.rs")
        self.source("", "crates/mid/src/sys/child.rs")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        self.assertEqual(lines_of(out)[-1]["foreign_scan"]["mid"]["state"], "observed")

    def test_raw_module_names_use_bare_file_and_folder_names(self):
        self.source("mod sys;\nfn main() {}\n", "crates/mid/src/main.rt")
        self.source("mod r#type;\n", "crates/mid/src/sys.rs")
        self.source("", "crates/mid/src/sys/r#type.rs")
        self.source("mod r#match;\n", "crates/mid/src/sys/type.rs")
        self.source('extern "C" { fn foreign(); }\n', "crates/mid/src/sys/type/match/mod.rs")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        scan = lines_of(out)[-1]["foreign_scan"]["mid"]
        self.assertEqual(scan["state"], "observed")
        self.assertEqual(scan["names"], ["mid::sys::r#type::r#match::foreign"])
        self.assertEqual(scan["declarations"][0]["file"], "src/sys/type/match/mod.rs")

    def test_conditional_foreign_declarations_are_observations_with_uncertain_membership(self):
        self.source('mod sys;\nfn main() {}\n', "crates/mid/src/main.rt")
        self.source('extern "C" { #[cfg(any())] fn maybe(); fn always(); }\n'
                    '#[cfg(test)] extern "C" { fn test_only(); }\n'
                    '#[cfg_attr(any(), path = "other.rs")] mod child;\n'
                    'mod nested { #![cfg(any())] extern "C" { fn inside(); } }\n',
                    "crates/mid/src/sys.rs")
        self.source('extern "C" { fn moved(); }\n', "crates/mid/src/sys/child.rs")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        scan = end["foreign_scan"]["mid"]
        self.assertEqual(scan["state"], "incomplete")
        self.assertEqual((scan["macros"], scan["problems"]), (0, 1))
        self.assertIn("foreign function scan incomplete", err)
        self.assertEqual(end["assumed"], scan["names"])
        self.assertEqual(scan["names"], [d["name"] for d in scan["declarations"]])
        self.assertEqual([(d["name"], d["file"], d["line"], d["uncertain"]) for d in scan["declarations"]], [
            ("mid::sys::maybe", "src/sys.rs", 1, True),
            ("mid::sys::always", "src/sys.rs", 1, False),
            ("mid::sys::test_only", "src/sys.rs", 2, True),
            ("mid::sys::nested::inside", "src/sys.rs", 4, True),
            ("mid::sys::child::moved", "src/sys/child.rs", 1, True)])

    def test_proof_scans_selected_snapshots_and_retains_partial_results(self):
        self.pkg = self.package(self.work / "selected", {
            "app": ("bin", ["std", "sys"], {}),
            "sys": ("lib", ["std"], {"src/lib.rt": 'mod missing;\nunsafe extern "C" { pub fn f(); }\n'}),
            "spare": ("lib", ["std"], {"src/lib.rt": 'unsafe extern "C" { pub fn unused(); }\n'}),
        })
        with mock.patch.object(cargo_rattle, "_scan_crate", wraps=cargo_rattle._scan_crate) as scan:
            status, out, err = self.json("--bin", "app")
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        self.assertEqual(end["assumed"], ["sys::f"])
        evidence = end["foreign_scan"]
        self.assertEqual(set(evidence), {"sys", "app"})
        self.assertEqual(evidence["sys"], {
            "state": "incomplete", "names": ["sys::f"], "macros": 0, "problems": 1,
            "declarations": [{"name": "sys::f", "file": "src/lib.rt", "line": 2,
                              "abi": "C", "uncertain": False}]})
        self.assertIn("foreign function scan incomplete", err)
        for call in scan.call_args_list:
            crate = call.args[0]
            self.assertEqual(crate.folder, self.pkg / "target/prove/in" / crate.name)
        record = json.loads((self.pkg / "target/prove/record.json").read_text())
        self.assertEqual(record["foreign_scan"], evidence)

    def test_library_scan_failure_is_not_an_empty_inventory(self):
        self.pkg = self.package(self.work / "solo", {"solo": ("lib", ["std"], {})})
        for exc in (OSError("read failed"), ValueError("bad input"), SystemExit(1)):
            with self.subTest(error=exc), mock.patch.object(cargo_rattle, "_scan_crate", side_effect=exc):
                status, out, err = self.json()
                self.assertEqual(status, 0, err)
                end = lines_of(out)[-1]
                self.assertEqual(end["alone"], ["solo"])
                self.assertEqual(end["foreign_scan"], {"solo": {"state": "unavailable", "names": None,
                                                               "macros": None, "problems": None}})
                self.assertIn("foreign function scan incomplete", err)

    def test_macro_or_unreadable_text_cannot_report_a_clean_scan(self):
        source = self.pkg / "crates/mid/src/main.rt"
        for data in (b"make_items!();\nfn main() {}\n", b"fn main() {} // \xff\n",
                     b'\xef\xbb\xbf' * 2 + b'extern "C" { fn hidden(); }\n'):
            source.write_bytes(data)
            status, out, err = self.json()
            self.assertEqual(status, 0, err)
            scan = lines_of(out)[-1]["foreign_scan"]["mid"]
            self.assertNotEqual(scan["state"], "observed")
            self.assertIn("foreign function scan incomplete", err)

    def test_qualified_item_macros_leave_the_foreign_scan_incomplete(self):
        self.source('mod inner { dep::make_items!(); crate::other::declare! {} }\n'
                    '::api::items![];\n'
                    'unsafe extern "C" { fn known(); }\n'
                    'fn main() { dep::run!(); }\n', "crates/mid/src/main.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        self.assertEqual(end["foreign_scan"]["mid"], {
            "state": "incomplete", "names": ["mid::known"], "macros": 3, "problems": 0,
            "declarations": [{"name": "mid::known", "file": "src/main.rt", "line": 3,
                              "abi": "C", "uncertain": False}]})
        self.assertIn("foreign function scan incomplete", err)
        record = json.loads((self.pkg / "target/prove/record.json").read_text())
        self.assertEqual(record["foreign_scan"], end["foreign_scan"])

    def test_callback_types_do_not_declare_foreign_functions(self):
        self.source('unsafe extern "C" {\n'
                    '    safe fn apply(cb: extern "C" fn(u64) -> u64);\n'
                    '    pub fn factory() -> extern "C" fn(u64);\n'
                    '    fn last();\n'
                    '}\nfn main() {}\n', "crates/mid/src/main.rt")
        status, out, err = self.json()
        self.assertEqual(status, 0, err)
        end = lines_of(out)[-1]
        self.assertEqual(end["assumed"], ["mid::apply", "mid::factory", "mid::last"])
        self.assertEqual(end["foreign_scan"]["mid"], {
            "state": "observed", "names": end["assumed"], "macros": 0, "problems": 0,
            "declarations": [{"name": name, "file": "src/main.rt", "line": line,
                              "abi": "C", "uncertain": False}
                             for line, name in enumerate(end["assumed"], 2)]})

    def test_a_proof_with_no_foreign_function_says_nothing_of_assumptions(self):
        status, out, err = self.json()
        self.assertNotIn("assumed", lines_of(out)[-1])
        self.assertNotIn("up to assumptions", err)

    def test_a_refusal_says_refused_and_the_status_of_the_command(self):
        self.says(OPEN)
        status, out, err = self.json()
        self.assertEqual(status, 101)
        self.assertEqual(lines_of(out)[-1]["verdict"], "refused")
        self.assertEqual(lines_of(out)[-1]["exit_status"], 101)
        self.assertIn("so nothing is proved", err)

    def test_a_command_that_cannot_start_says_failed_and_why(self):
        (self.kit / "KIT.json").unlink()
        status, out, err = self.json()
        self.assertEqual(status, 1)
        (end,) = lines_of(out)
        self.assertEqual((end["verdict"], end["exit_status"]), ("failed", 1))
        self.assertIn("no proof kit", end["message"])
        self.assertIn("no proof kit", err)

    def test_a_step_that_runs_too_long_says_timed_out_and_keeps_its_old_words(self):
        def late(command, cwd, env, what):
            raise cargo_rattle.StepTimedOut("the %s took more than 3600 seconds" % what)
        with mock.patch.object(cargo_rattle, "_prove_exec", late):
            status, out, err = self.json()
            plain = self.prove(self.pkg)
        (end,) = lines_of(out)
        self.assertEqual((end["verdict"], end["exit_status"]), ("timed_out", 1))
        self.assertEqual(end["resource_limit"], {"source": "driver", "cause": "wall",
                                                 "unit": "seconds", "limit": 3600, "used": None})
        self.assertIn("took more than 3600 seconds", end["message"])
        self.assertEqual(plain[0], 1)
        self.assertIn("cargo rattle: the interface of `mid` took more than 3600 seconds", plain[2])
        self.assertEqual(plain[1], "")

    def test_an_ordinary_refusal_cannot_supply_a_typed_limit_from_prose(self):
        self.says("error: in its elaboration: stopped at the step limit "
                  "(1 steps a task, where the default is 50000000)\n")
        status, out, _ = self.json("--step-limit", "1")
        end = lines_of(out)[-1]
        self.assertEqual((status, end["verdict"]), (101, "refused"))
        self.assertNotIn("resource_limit", end)

    def test_a_compiler_limit_does_not_imply_the_configured_step_limit(self):
        self.exec.fail_on = "theorem"
        self.exec.fail_status = 3
        status, out, _ = self.json("--step-limit", "12345")
        end = lines_of(out)[-1]
        self.assertEqual((status, end["verdict"]), (3, "refused"))
        self.assertEqual(end["resource_limit"], {"source": "compiler", "cause": "unknown",
                                                 "unit": None, "limit": None, "used": None})

    def test_compiler_crash_is_a_failed_run_even_with_a_step_budget(self):
        self.exec.fail_on = "theorem"
        for child in (-11, -9, 128, 137):
            with self.subTest(child=child):
                self.exec.fail_status = child
                status, out, err = self.json("--step-limit", "12345")
                ends = [line for line in lines_of(out) if line["reason"] == "prove-finished"]
                end, = ends
                self.assertEqual((status, end["exit_status"], end["verdict"]), (102, 102, "failed"))
                self.assertEqual(end["compiler_returncode"], child)
                self.assertIn("crashed", end["message"])
                self.assertIn(end["message"], err)
                self.assertNotIn("resource_limit", end)

    def test_child_exit_102_is_not_the_drivers_crash_status(self):
        self.exec.fail_on = "theorem"
        self.exec.fail_status = 102
        status, out, _ = self.json("--step-limit", "12345")
        end = lines_of(out)[-1]
        self.assertEqual((status, end["exit_status"], end["verdict"]), (101, 101, "refused"))
        self.assertNotIn("compiler_returncode", end)
        self.assertNotIn("resource_limit", end)

    def test_the_flag_has_two_values(self):
        status, out, err = self.prove(self.pkg, "--message-format", "xml")
        self.assertNotEqual(status, 0)
        self.assertIn("invalid choice", err)


class Controls(JsonBase):
    """Each plants a fault in the reader, and shows that the test above it would then fail."""

    def test_if_every_goal_were_refused_an_open_one_would_say_so(self):
        self.source(DOUBLE)
        self.says(OPEN)
        real = cargo_rattle.JsonReport.goal_lines

        def refused(self, block, function, how, goals):
            return real(self, block, function, "its tactic doesn't prove", goals)
        with mock.patch.object(cargo_rattle.JsonReport, "goal_lines", refused):
            first, _, _ = lines_of(self.json()[1])
        self.assertEqual(first["status"], "refused")

    def test_if_the_column_came_from_the_compiler_it_would_miss_the_goal(self):
        self.source(DOUBLE)
        self.says(OPEN)
        with mock.patch.object(cargo_rattle.JsonReport, "place",
                               lambda self, block, wanted=None: (block["place"][0], wanted or 1, 1)):
            first, _, _ = lines_of(self.json()[1])
        self.assertEqual(first["column"], 1)

    def test_if_no_longer_known_were_ignored_a_gone_fact_would_stay(self):
        self.source(DOUBLE)
        self.says(OPEN.replace("    goal returns", "      -- no longer known: ranges\n    goal returns"))
        real = cargo_rattle._parse_goals
        with mock.patch.object(cargo_rattle, "_parse_goals",
                               lambda body, name: real([ln for ln in body if "no longer known" not in ln], name)):
            _, second, _ = lines_of(self.json()[1])
        self.assertIn("ranges", [f["name"] for f in second["facts"]])

    def test_if_the_page_and_the_output_could_differ_the_example_test_would_see_it(self):
        (source,), (text,), (example,) = fences("rattle"), fences("text"), fences("json")
        self.source(source)
        self.says(text)
        with mock.patch.object(cargo_rattle, "PROVE_JSON_VERSION", 2):
            out = self.json()[1]
        self.assertNotEqual(lines_of(out), lines_of(example))


if __name__ == "__main__":
    unittest.main()
