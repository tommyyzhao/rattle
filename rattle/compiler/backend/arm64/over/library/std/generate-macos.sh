#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Writes src/os/macos.rt and its proofs from the table of macOS's signatures. It needs antt on the PATH, and runs with
# the bash and tools that macOS has. `generate-linux.sh` does the same for Linux, and this is that script, for macOS.
set -euo pipefail
# Run it as the laid tree's (`layer.py`), whose logic it reads. It writes into `over/`, beside its own file.
out=$(dirname "$(realpath "$0")"); cd "$(dirname "$0")"
[ "$(pwd -P)" != "$out" ] || { echo "run the laid tree's $(basename "$0"), which layer.py makes" >&2; exit 1; }

signatures=$(cd ../../logic/macos/signatures && pwd -P) project=$(mktemp -d)
trap 'rm -r "$project"' EXIT
mkdir "$project/src"
sed "s|: \"\.|: \"$signatures/.|; s|RattleMacosSignatures|Calls|; s|\"mounts\": {|& \"RattleMacosSignatures\": \"$signatures\",|" \
  "$signatures/antt-project.json" > "$project/antt-project.json"
cat > "$project/src/Lib.antt" << END
from Prim.Native.String use String
from RattleMacosSignatures.Shapes use Test, shapes
from RattleMacosSignatures.Signatures use test_of
from RattleSpecs.SystemCalls use CallSignature
from std.List use List, [], map, ◌∷◌
abbrev calls : List (String × CallSignature)
calls = map (λ (it : String × (Test → CallSignature)). (it.0, it.1 (test_of it.0))) shapes
abbrev with_starts : List String
with_starts = []
END

# One line for each call: its name, its kind, whether it takes any arguments or only some, and its parameters.
calls=$(antt nf --whole "$project/src/Lib.antt" calls | sed 's/("/\n&/g' |
  sed -E '/^$/d; s/([A-Za-z0-9_]+\.)+([A-Za-z0-9_])/\2/g; s/\[\]\)? \(λ [A-Za-z0-9_]+\. true\).*/]any/; s/\[\]\)? \(λ.*/]some/; s/(stops_program|takes_buffers|takes_header|takes_attribute).*/\1 ]any/
    s/\("([A-Za-z0-9_]+)", ([A-Za-z0-9_]+) (.*)\]([A-Za-z0-9_]+)/\1 \2 \4\n\3/' | while read -r head && read -r rest; do
  echo "$head $(sed -E 's/[()]//g; s/ ∷ ?/,/g; s/ /:/g; s/,/ /g' <<< "$rest")"
done)
with_starts=$(antt nf --whole "$project/src/Lib.antt" with_starts)
has_start() { [[ $with_starts = *\"$call\"* ]]; }

joined() { local all=$(printf "%s$1" "${@:2}"); echo "${all%"$1"}"; }
list() { if (($#)); then echo "[ $(joined ', ' "$@") ]"; else echo '[]'; fi; }
nested() { if (($#)); then echo "($1, $(nested "${@:2}"))"; else echo tt; fi; }
each() { local one; for one in "${@:2}"; do printf "$1\n" "$one"; done; }

# Like list, but an item between question marks is a list itself.
flattened() {
  local all=$(list "$@" | sed -E 's/\?([^?]*)\?/] ++ \1 ++ [/g; s/, \]/ ]/g; s/\[, /[ /g; s/\[ \] \+\+ | \+\+ \[ \]//g')
  if [[ $* = *\?* ]]; then echo "($all)"; else echo "$all"; fi
}

# ---- Each kind of parameter adds to the wrapper's text, and to its proof's steps.

require() { requires+="
    requires $1 { $2 }"; }

add_number() {
  local name=number_$((index + 1))
  inputs+=("$name: $1") operands+=("$name: $1") passed+=("$name") numbers+=("$name")
  models+=("n$index")
  steps+="
    let n$index = nth_number a.models $index
    typed ← typing $index refl
    is ← learn [ \"$index\" ] (scalar_out _ _ _)
    rewriting $index refl ($1_is typed is)"
}

the_lent() { echo "nth_lent (a.ghost.0 $lifetimes) a.models a.values $index"; }

add_slice() {
  local type=$1 start="$name.$3()" slice=$(the_lent)
  case $mode in
  maybe) type="Option<$1>" start="match $name { Some(it) => it.$3(), None => 0 as $2 }" ;;
  some) slice="inside ($slice)" ;;
  empty) slice="or_empty ($slice)" ;;
  esac

  inputs+=("$name: $type") operands+=("$name: $2") passed+=("${name}_start")
  body+="
    let ${name}_start = $start;"
  steps+="
    let s$index = $slice
    let lasts$index = outlives_nth a.ghost.0 $slice_count B.witnesses.during $lifetimes refl lasts"
  lifetimes=$((lifetimes + 1))
}

enter_arm() {
  reads+="
    rewriting $index refl case$index.0
    assigning refl
    switching refl
    assigning refl"
}

name_parts() {
  local parts="let parts$index = slice_is $2 $bytes s$index
      (declared_variants (K.has_types core_types.slice-$1-head.id _ refl) (to_args [ int_type u8 ]) refl) typed is$index"
  if [ "$mode" = some ]; then
    enter_arm
    reads+="
    typed ← typing_latest refl
    $parts
    rewriting_latest refl parts$index.0"
  else
    steps+="
    typed ← typing $index refl
    $parts
    rewriting $index refl parts$index.0"
  fi
}

# read_field CALLEE TYPE
read_field() {
  [ $bytes = sent_bytes ] || reads+=$(printf '\n    assigning refl%.0s' 1 2 3)
  reads+="
    _ ← invoking τ t ($1 G B (has $1_use refl) partly) (as_slice $2 $bytes s$index) [] \"field\" refl
      ⊑_static (passed_on B t _ suits) (calls_down B 1) itself
    is ← obtain \"field\" itself
    rewriting_latest refl is"
}

add_sent() {
  name=$1_$((index + 1)) bytes=sent_bytes
  size="length $name.now" sent+=("$name.now") shared+=($index) roles+=("(sends, s$index)")
  add_slice '&[u8]' '*const u8' as_ptr
  steps+="
    is$index ← learn [ \"$index\" ] (measured s$index)"
  name_parts RefSlice shared_bytes
  read_field the_ptr shared_bytes
}

# add_filled fills|updates
add_filled() {
  name=buffer_$((index + 1)) bytes=old_bytes
  size="length $name.old" buffers+=("($name.old, $name.new)") mutable+=($index) roles+=("($1, s$index)")
  [ $1 = fills ] || sent+=("$name.old")
  add_slice '&mut [u8]' '*mut u8' as_mut_ptr
  steps+="
    update [ \"$index\", \"alive\" ] [ \"$index\" ] (measuring τ s$index lasts$index)
    is$index ← obtain \"$index\" itself
    have [ \"$index\" ] [ \"$index\", \"alive\" ] itself"
  name_parts MutSlice mutable_bytes
  read_field the_mut_ptr mutable_bytes
}

measure() {
  body+="
    let ${name}_size = $name.len();"
  read_field the_len shared_bytes
  arguments+=("$1 (span $bytes s$index).start (span $bytes s$index).size")
}

add_size() {
  measure $1
  operands+=("${name}_size: usize") passed+=("${name}_size") numbers+=("$size")
  models+=("length ($bytes s$index)")
  if [ "$mode" != empty ]; then
    not_empty+=("inl asked.$name") && require $name "0 < $size"
    [ $1 = sending ] || room+=("asked.$name")
    return
  fi

  local parts="(span $bytes s$index).start (span $bytes s$index).size"
  body+="
    let ${name}_start: ${operands[${#operands[@]}-2]#*: } = crate::io::start_for(${name}_start, ${name}_size);"
  reads+="
    past_copies refl
    _ ← asking (ptr (start_for $parts)) (to_start_for G B τ t suits (has start_use refl) (z.1).1 $parts) refl
    past_copies refl"
  arguments[${#arguments[@]}-1]="$1 (start_for $parts) (span $bytes s$index).size" not_empty+=("may_start $parts")
  [ $1 = sending ] || room+=(tt)
}

# Only these take an empty slice. Given one, getxattr would answer with a size that it didn't fill.
if_empty() { case $call in read | write | pread | pwrite | sendto | recvfrom*) echo empty ;; esac; }

# add_items ROLE ARGUMENT SIZE BYTES [NULLABLE]: a slice of a fixed size, or of a number of items.
add_items() {
  local nullable=${5:-} count=$4 model=$4 items=0 positive=omega slice
  if [ $3 = previous_u32 ]; then add_number u32 && items=n$index && index=$((index + 1)); fi
  if [ $1 = sends ]; then add_sent bytes; else add_filled $1; fi
  slice=$index
  if [ -n "$nullable" ]; then numbers+=(1) models+=(1); fi
  if [[ $3 = next_* ]]; then index=$((index + 1)) && add_number ${3#next_} && items=n$index; fi

  if [ $3 != fixed_size ]; then
    count="number_$((${items#n} + 1)) * $4" model="$items * $4" positive="omega only asked.${name}_not_empty"
    require ${name}_not_empty "0 < ${count% \* *}"
  fi
  require $name "$size ≡ ${count% \* 1}"
  steps+="
    let size$slice : (span $bytes s$slice).size ≡ $model = omega only asked.$name"
  [ $1 = sends ] || room+=("has_room size$slice ($positive)")
  sizes+=(size$slice) not_empty+=("($positive${nullable:+, parts$slice.1})")

  local argument=${2/START/(span $bytes s$slice).start}
  arguments+=("${argument/ITEMS/$items}")
}

# add_none ARGUMENT SIZE. Its number of items, if it has one, is 0.
add_none() {
  local count= slice
  if [ $2 = previous_u32 ]; then add_number u32 && count=$index models[${#models[@]}-1]=0 index=$((index + 1)); fi
  enter_arm
  slice=$index models+=(0) arguments+=("$1") lifetimes=$((lifetimes + 1))
  if [[ $2 = next_* ]]; then index=$((index + 1)) && add_number ${2#next_} && count=$index models[${#models[@]}-1]=0; fi

  [ -z "$count" ] || zeros+=" $count " steps+="
    let zero$count = asked.${names[slice]}_not_empty
    rewriting $count refl (is_zero zero$count)"
}

# Rewrites what a slice adds to the clauses, so that it is about an `Option`.
add_option() {
  local earlier=$requires slice=$index flag=${#numbers[@]} sent_before=${#sent[@]} filled_before=${#buffers[@]} count=
  case $1 in
  *:next_*) count=number_$((index + 2)) ;;
  *:previous_*) count=number_$((index + 1)) slice=$((index + 1)) flag=$((flag + 1)) ;;
  esac
  options+=("$slice $([[ $1 = sends* ]] && echo shared || echo mutable) $(index=$slice the_lent)")
  requires=
  mode=maybe add_parameter $1

  local name=${inputs[slice]%%:*}
  requires=$earlier$(sed -E "s/$name\./it./; s/\{ (.*) \}/{ elim $name [ Some it ↦ \1 | None ↦ ⊤ ] }/
    /_not_empty/ { s/Some it/Some _/; s/⊤/$count ≡ 0/; }" <<< "$requires")
  numbers[flag]="specs.macos.flag $name"
  ((sent_before == ${#sent[@]})) || sent[${#sent[@]}-1]="?specs.macos.if_any $name (λ it. ${sent[${#sent[@]}-1]//$name/it})?"
  ((filled_before == ${#buffers[@]})) || buffers[${#buffers[@]}-1]="?specs.macos.if_any $name (λ it. ${buffers[${#buffers[@]}-1]//$name/it})?"
}

# add_queued ROLE ARGUMENT TYPE..: a queue's message, and then the numbers after it. The first is its text's size.
add_queued() {
  local slice=$index given= ty text_size=$((index + 1))
  if [ $1 = sends ]; then add_sent message && numbers+=(1) models+=(1); else add_filled fills; fi
  for ty in "${@:3}"; do index=$((index + 1)) && add_number $ty && given+=" n$index"; done

  require ${name}_not_empty "0 < number_$((text_size + 1))"
  require $name "$size ≡ 8 + number_$((text_size + 1))"
  operands+=("${name}_text: *mut u8") passed+=("${name}_text")
  body+="
    let ${name}_text = crate::intrinsics::with_addr(${name}_start, crate::intrinsics::addr(${name}_start) + 8);"

  if [ $1 = sends ]; then
    numbers+=(1) models+=(1) shared=(_type _text) sent_as="(specs.macos.as_parts $name.now)"
    reads+="
    cut ← obtain \"$slice\" (cut_shared s$slice n$text_size asked.$name)
    have [ \"$slice\" ] [ \"_type\", \"_text\", \"_\" ] itself"
  else
    mutable=(_type _text) filled_as="(specs.macos.in_parts $name.old $name.new)" whole=s$slice
    room=("has_room cut.1.type_length omega" "has_room cut.1.text_length asked.${name}_not_empty")
    reads+="
    update [ \"$slice\", \"alive\" ] [ \"$slice\" ] (cut_mutable τ s$slice n$text_size lasts$slice asked.$name)
    cut ← obtain \"$slice\" itself
    have [ \"$slice\" ] [ \"$slice\", \"alike\", \"alive\" ] itself
    have [ \"$slice\" ] [ \"_type\", \"_text\", \"_\" ] itself
    assigning refl
    assigning refl"
  fi
  reads+="
    let lasts_type = lasts$slice
    let lasts_text = lasts$slice
    assigning refl
    computing refl (usize_result _ cut.1.in_space)
    assigning refl"
  roles=("($1, its_type cut.0)" "($1, its_text cut.0)") sizes+=(cut.1.spans)
  arguments+=("$2 (span $bytes s$slice).start$given") not_empty+=("(asked.${name}_not_empty, parts$slice.1)")
}

# A parameter that may be null starts with maybe_ for the text, and with some_ or none_ for a case of the proof.
add_parameter() {
  local name bytes size kind first second third
  IFS=: read -r kind first second third <<< "$1"
  case $kind in
  maybe_*) add_option ${1#maybe_} && return ;;
  some_*) mode=some add_parameter ${1#some_} && reads+=$'\n    past_copies refl' && return ;;
  none_sends_items) add_none "sending_none ($first $second)" $first ;;
  none_fills_items) add_none "filling_none ($first $second)" $first ;;
  none_updates_struct) add_none "updating_none $first" fixed_size ;;
  takes_*) add_number ${kind#takes_} && arguments+=("with_${kind#takes_} n$index") ;;
  sends_bytes) local mode=$(if_empty) && add_sent bytes && add_size sending ;;
  fills_bytes) local mode=$(if_empty) && add_filled fills && add_size filling ;;
  sends_string)
    add_sent string && measure sending_string
    last_operands+=("${name}_size: usize") last_passed+=("${name}_size")
    forms+=("(a_string _ asked.$name).0") not_empty+=("(a_string _ asked.$name).1")
    require $name "specs.macos.is_string $name.now ≡ true"
    ;;
  fills_struct) add_items fills "filling_struct START $first" fixed_size $first ;;
  sends_items) add_items sends "sending_items ($first $second) START ITEMS" $first $second nullable ;;
  fills_items) add_items fills "filling_items ($first $second) $third START ITEMS" $first $second ${third/true/} ;;
  updates_struct) add_items updates "updating_struct START $first" fixed_size $first nullable ;;
  updates_room) add_items updates 'updating_room START' fixed_size 128 && unset "not_empty[$((${#not_empty[@]}-1))]" ;;
  sends_queued) add_queued sends sending_queued usize u32 ;;
  fills_queued) add_queued fills filling_queued usize usize u32 ;;
  updates_entries)
    add_items updates 'updating_entries START ITEMS' next_u32 8
    forms+=("asked.${name}_form") && require ${name}_form "specs.macos.AreUnanswered $name.old"
    ;;
  updates_size)
    add_items updates "updating_size START $first" fixed_size 4 && unset "not_empty[$((${#not_empty[@]}-1))]"
    forms+=("asked.${name}_form") && require ${name}_form "$name.old ≡ [ $((first % 256)), $((first / 256)), 0, 0 ]"
    ;;
  esac
  index=$((index + 1))
}

# ---- The text

unsafety() { case $call in close | close_range | dup2 | dup3) printf 'unsafe ' ;; esac; }

# Only Signals::new blocks signals, since it knows that no thread has started.
if_private() { [ $call != rt_sigprocmask_block ] || printf "$1"; }

# collect FUNCTION PARAMETER..: calls the function with what the parameters add.
collect() {
  local inputs=() operands=() passed=() last_operands=() last_passed=() numbers=() sent=() buffers=() options=()
  local models=() arguments=() shared=() mutable=() roles=() room=() forms=() not_empty=() sizes=()
  local requires= body= steps= reads= zeros= mode= lifetimes=0 index=0 parameter sent_as= filled_as= whole=
  for parameter in "${@:2}"; do add_parameter $parameter; done
  if has_start; then
    require may_start "specs.macos.may_start \"$call\" $(list ${sent[@]+"${sent[@]}"}) ≡ true"
    arguments=("starting_as (start_of \"$call\")" ${arguments[@]+"${arguments[@]}"}) forms=(asked.may_start ${forms[@]+"${forms[@]}"})
  fi
  $1
}

ending() { case $1 in 0) echo itself ;; 1) echo alone ;; *) echo "mono itself ($(ending $(($1 - 1))))" ;; esac }

# along ENDS TERM: a path from a term of the contract to what it is in this case.
along() {
  local index value binders= term=${2//Some/some}
  for index in "${!names[@]}"; do
    case ${types[index]} in
    Option*) value="case$index.1 $1 i" ;;
    '&mut'*) value="lent_as_seen $1 s$index.model" ;;
    '&'*) value="as_seen $1 s$index.model" ;;
    *) if [[ $zeros = *" $index "* ]]; then value="zero$index i"; else value="nth_number a.models $index"; fi ;;
    esac
    [[ $2 != *${names[index]}* ]] || binders+="let ${names[index]} = $value in "
  done
  term=${term//None/none}
  local unit='Unit {0}'  # bash 3.2 would keep a backslash before the brace
  echo "(λ i. $binders${term//⊤/$unit})"
}

prove_case() {
  local filled="(each_after $(list $(each s%s ${mutable[@]+"${mutable[@]}"})))" rule=on_numbers lent=refl name clause carried= text rejoin=
  [ -z "$whole" ] || filled="(parts_after $whole)" rejoin='
    have [ "alike", "ends" ] [ "ends" ] (rejoined cut.0 r.0)'
  if ((slice_count)); then
    ((${#sizes[@]} == 0)) || lent="(cc only ($(joined ', ' ${sizes[@]+"${sizes[@]}"})))"
    rule=lending lent="$(list ${roles[@]+"${roles[@]}"}) $lent"
    lent+=" $(nested ${room[@]+"${room[@]}"}) ($(nested $(each lasts%s ${shared[@]+"${shared[@]}"})), $(nested $(each lasts%s ${mutable[@]+"${mutable[@]}"})))"
  fi

  local passes=$passes plain=plain io=io post="plainly G _ $filled answer r" may='may_append x.1 (a.ghost.1).1 _ z.1.0.1'
  local limit=as_named
  case $call in
  read) [ -z "$suffix" ] || rule=lending_within may='λ call is fits. may_append_within x.1 (a.ghost.1).1 _ _ z.1.0.1 call is fits.0' ;;
  write) limit=as_on ;;
  esac
  if ((${#splits[@]})); then
    local made="specs.macos.Made $request $changed (result_of answer)"
    local gave="(it : specs.macos.Appends $request (a.ghost.1).1 (log_after io.0)) × specs.macos.Gave it.call $changed (result_of answer)"
    plain="transport⁻¹ $(along π "$made") plain" io="transport⁻¹ $(along π "$gave") io"
    post="plainly_as G _ $filled answer r _ λ π plain. $plain"
    may="may_append_as x.1 (a.ghost.1).1 z.1.0.1 $(along z.0 "$request")"
  fi
  while read -r name clause; do
    if [[ $clause = elim* ]]; then
      carried+="
    let asked-$name = transport $(zeros= along z.0 "$clause") asked.$name"
    elif [[ $clause = *macos.flag* ]]; then
      passes="(transport $(along z.0 "$clause") $passes)"
    fi
  done < <(sed -nE 's/ *requires ([A-Za-z0-9_]+) \{ (.*) \}/\1 \2/p' <<< "$clauses")

  local why='(free_right λ call. granted.calls call refl)'
  if [ -n "$suffix" ]; then
    why='(own_right x.1 (a.ghost.1).1)' may="($may)"
    post="appending G _ $filled answer r _ x.1 (a.ghost.1).1 λ π plain io. record { plain = $plain; io = $io }"
  else
    may='λ _ _. tt'
  fi

  text="$steps$reads
    have $(list $(each '"%s"' ${shared[@]+"${shared[@]}"})) [ \"sent\" ] ($(ending ${#shared[@]}))
    have $(list $(each '"%s"' ${mutable[@]+"${mutable[@]}"})) [ \"filled\" ] ($(ending ${#mutable[@]}))
    let can = fact (makes_system_call \"$call\" (named \"$call\")) refl
    answer ← performing [ \"sent\", \"filled\", \"permit\", \"alive\", \"thread\" ] \"after\" refl (by_intrinsic refl) (
      ${sent_as:+with_sent τ $why _ _ _ cut.1.bytes (}$rule can τ $why $(list ${arguments[@]+"${arguments[@]}"}) ⦃allowed = (z.1).2 (system_call \"$call\" _) ${limit}⦄
        $(list ${models[@]+"${models[@]}"}) refl $(nested ${not_empty[@]+"${not_empty[@]}"}) $passes
        can.stops (may_rest B t suits (z.1).1) $lent $(nested ${forms[@]+"${forms[@]}"})${sent_as:+)} $may)
    r ← obtain \"after\" itself
    have [ \"after\" ] [ \"permit\", \"ends\", \"alive\", \"thread\" ] itself$rejoin
    receiving refl refl (int_typed _ answer r.1)
    past_copies refl
    returning refl
    leaving [ \"permit\", \"ends\" ] refl ($post)"
  for name in $(grep -oE 'let asked-[A-Za-z0-9_]+' <<< "$carried" | sed 's/^let asked-//'); do text=${text//asked.$name/asked-$name}; done
  echo "$carried$text"
}

# prove_cases PARAMETERS OPTION..
prove_cases() {
  if (($# == 1)); then collect prove_case $1 && return; fi
  local index kind lent
  read -r index kind lent <<< "$2"
  echo "
    cases \"$index\" (${kind}_cases (has options_use refl) ($lent)) do
      case$index ← obtain \"$index\" itself$(prove_cases "${1/maybe_/some_}" "${@:3}" | sed 's/^./  &/')
    case$index ← learn [ \"$index\" ] itself$(prove_cases "${1/maybe_/none_}" "${@:3}")"
}

# prove SUFFIX: the proof of the plain contract, or of the one named io.
prove() {
  local suffix=$1 f=os-macos-$call asked=z.1.0 seen='asked_possible _'
  local pre='have [ "pre" ] [ "arguments", "requires" ] itself
    have [] [ "permit" ] itself'
  if [ -n "$1" ]; then
    asked=z.1.0.0.plain seen='io_asked_possible _ _'
    pre='have [ "pre" ] [ "arguments", "requires", "permit" ] itself'
  fi
  [ -n "$requires" ] || seen='observed_possible _'

  local text="
pub $f$1-by_hand : goals.$f$1
$f$1-by_hand G B x uses _ granted =
  let fact = fact_among G B.callees goals.$f-uses uses in
  let K = known_by G B.callees goals.$f-uses uses in
  let instance builtins = G.runtime.builtins in
  let instance calls = host_calls (fact (of_the_host 6 SupportsSystemCalls) refl) in$( ((slice_count)) && echo "
  let has = use_among G B.callees goals.$f-uses uses in
  let instance slices = slices_used G B.callees goals.$f-uses uses refl in")
  implementing src.$f [] (goal_contract $(if_private private_)contracts.$f$1-contract none B x) K refl refl λ (a, _) τ t lasts suits. do
    let instance calm = entered B t suits
    $pre
    have [ \"arguments\" ] $(list $(each '"%s"' "${!inputs[@]}" _)) itself
    z ← learn [ \"requires\" ] ($seen)
${requires:+    let asked = $asked
}    let partly = is_false B.wanted.is_total (z.1).1$(prove_cases "$rest" ${splits[@]+"${splits[@]}"})"
  sed 's/^./  &/' <<< "$text"
}

wrap() {
  local request="(specs.macos.request \"$call\" $(list ${numbers[@]+"${numbers[@]}"}) ${sent_as:-$(flattened ${sent[@]+"${sent[@]}"})})"
  local changed=${filled_as:-$(flattened ${buffers[@]+"${buffers[@]}"})} passes=refl
  if [ $takes = some ]; then
    require may_pass "specs.macos.may_pass \"$call\" $(list ${numbers[@]+"${numbers[@]}"}) ≡ true"
    passes=asked.may_pass
  fi

  # io's read and write are written over these two, which therefore say more.
  local limit="λ _$(for _ in ${inputs[@]+"${inputs[@]}"}; do printf ' _'; done). call_named \"$call\"" step="Appends $request"
  case $call in
  read) step="AppendsWithin $request (length buffer_2.old)" ;;
  write) limit='λ _ number_1 _. call_on "write" number_1' ;;
  esac

  declarations+="

    #[system_call = \"$call\"]
    pub unsafe fn $call($(joined ', ' ${operands[@]+"${operands[@]}"} ${last_operands[@]+"${last_operands[@]}"})) -> isize;"
  wrappers+="

#[partial]
#[unconfined]
pub$(if_private '(crate)') $(unsafety)fn $call($(joined ', ' ${inputs[@]+"${inputs[@]}"})) -> isize$requires
    ensures { specs.macos.Made $request $changed result }
    panics_only_if { ⊥ }
    spec { λ run. limited_to ($limit) this-clauses run }

    always io { specs.io.Own (specs.macos.$step io.old) io.log }
    ensures io {
        (it : specs.macos.Appends $request io.old io.new)
        × specs.macos.Gave it.call $changed result
    }
{$body
    unsafe { raw::$call($(joined ', ' ${passed[@]+"${passed[@]}"} ${last_passed[@]+"${last_passed[@]}"})) }
}"

  local names=("${inputs[@]%%:*}") types=("${inputs[@]#*: }") splits=(${options[@]+"${options[@]}"}) clauses=$requires
  proofs+="$(prove '')
$(prove -io)
"
}

sized='(fixed_size|next_u32|next_usize|previous_u32):[0-9]+'
known="takes_u32|takes_usize|(sends|fills)_bytes|sends_string|(fills|updates)_struct:[0-9]+|updates_(entries|size:[0-9]+|room)"
known+="|(sends|fills)_queued|sends_items:$sized|fills_items:$sized:(true|false)"
wrappers= declarations= proofs= skipped=()
while read -r call kind takes rest; do
  # `core` declares `report`, a panic's message.
  [ "$call" != report ] || continue
  if ! [[ "$call $kind $takes" =~ ^[a-z0-9_]+\ [a-z_]+\ (any|some)$ ]]; then
    echo "can't read the signature of $call" >&2
    exit 1
  fi

  if [[ $kind = returns_* && $rest =~ ^(($known)( |$))*$ ]]; then
    # The table's tests refuse a null buffer whose size is passed by pointer.
    rest=$(sed -E 's/sends_items|fills_items[^ ]*false|updates_struct/maybe_&/g; s/maybe_([^ ]* updates_size)/\1/' <<< "$rest")
    # A tested buffer can't be null either, and an empty set of descriptors does for a null one.
    if has_start; then rest=${rest//maybe_/}; else rest=${rest//maybe_updates_struct:128/updates_struct:128}; fi
    slice_count=$(each %s $rest | grep -vc takes_ || true)
    collect wrap $rest
  elif [[ $kind = returns_* ]]; then
    skipped+=($call)
  fi
done <<< "$calls"

# write FILE HEAD TEXT: the file, as this script has it.
write() {
  mkdir -p "$(dirname "$out/$1")"
  printf '%s%s\n' "$2" "$3" > "$out/$1"
}

source_head=$(cat << 'END'
// SPDX-License-Identifier: Apache-2.0

//! macOS's functions, which a program calls through `libSystem`. Each function here makes one call, with the
//! arguments in the order of the table in `logic/macos/calls`, and returns its answer. An answer from -4095 to -1 is
//! minus an error's number, as macOS numbers them. Any call may wait forever.
//!
//! A slice stands for a pointer. If its length is among the request's numbers, as in `read`, it stands for that
//! size too. `None` is a null pointer, whose number of items has to be 0; macOS may answer it with `EFAULT`. A slice
//! can't be empty, but for the data that `read`, `write` and the like move. A string ends with its only zero, and a
//! negative number is passed wrapped. A socket's option is read into 128 bytes, and the last buffer starts as that
//! size, which macOS replaces with the number of bytes that it filled.
//!
//! `may_pass` is the test of the row in `logic/macos/calls`: an open needs `O_NOCTTY`, and a command of `fcntl` or
//! `ioctl` has its own name here.
//!
//! The clauses named `io` are a second contract, for a caller that says which calls its program makes.
//!
//! A call that closes a descriptor is `unsafe`, since something else may own it. Nothing here protects a `File`'s
//! descriptor, or 0 to 2. A claim whose `always io` includes `AreFiles` allows no raw `close`.

pub mod fs;

/// Ends the process with this status, and runs nothing first, as `_exit` does in C.
/// Only unconfined code can call this.
#[partial]
#[unconfined]
pub fn exit(status: u8) -> !
    panics_only_if { ⊥ }
{
    unsafe { raw_exit(status) };
    crate::intrinsics::abort()
}

#[system_call = "exit"]
unsafe fn raw_exit(status: u8) -> isize;

// generate-macos.sh wrote the rest of this file.
END
)
proofs_head=$(cat << 'END'
-- SPDX-License-Identifier: Apache-2.0

-- The proofs of `os/macos.rt`.
from RattleGenerated.Prelude use ThisTarget
mod Wrappers {𝓁} ⦃this_target : ThisTarget⦄ where
from Prim.Native.Nat use ℕ, ◌*◌, ◌<◌
from Rattle.core.specs.Lemmas.Steps.ByHand {𝓁} use
    calls_down, nth_number, rewriting_latest, typing_latest
from Rattle.core.specs.Lemmas.Steps.Calling {𝓁} use asking
from Rattle.core.specs.Lemmas.Steps.Entering {𝓁} use entered, passed_on
from Rattle.core.specs.Lemmas.Steps.Invoking use invoking
from Rattle.core.specs.Lemmas.Unsafe.Slices {𝓁} use slices_used
from Rattle.core.specs.Lemmas.Steps.Unlimited {𝓁} use implementing_plain, may_call_system
from Rattle.core.specs.Lemmas.Written use asked_possible, fact_among, io_asked_possible
from RattleContracts.Steps use implementing
from RattleDenotation.Operations use system_call
from RattleStatements.Proofs.Calls {𝓁} use goal_contract
use Rattle.core.types {𝓁} as core_types
use Rattle.std.contracts {𝓁} as contracts
use Rattle.std.crate.contracts {𝓁} as private_contracts
use Rattle.std.crate.goals {𝓁} as goals
from Rattle.std.crate.proofs.System.Io.Start {𝓁} use may_start, start_for, start_use, to_start_for
from Rattle.std.crate.proofs.System.Io.Steps {𝓁} use
    is_false, may_rest, shared_bytes, the_len, the_len_use, the_mut_ptr, the_mut_ptr_use, the_ptr,
    the_ptr_use
from Rattle.std.crate.proofs.System.Linux.Options {𝓁} use
    as_seen, inside, is_zero, lent_as_seen, log_after, may_append_as, mutable_cases, options_use,
    plainly_as, shared_cases
from Rattle.std.crate.proofs.System.Linux.Queues {𝓁} use
    cut_mutable, cut_shared, its_text, its_type, parts_after, rejoined, with_sent
from Rattle.std.crate.proofs.System.Linux.Rule {𝓁} use
    a_string, fills, lending, lending_within, measuring, mutable_bytes, old_bytes, on_numbers,
    or_empty, sends, sent_bytes, span, updates
from Rattle.std.crate.proofs.System.Linux.Steps {𝓁} use
    appending, as_named, as_on, as_slice, each_after, has_room, may_append, may_append_within,
    measured, nth_lent, outlives_nth, plainly, result_of, slice_is, u32_is, u8_is, usize_is
use Rattle.std.crate.src
use Rattle.std.specs as specs
from Rattle.std.specs.System.Macos use request
from RattleAssertions.Assertion {𝓁} use Resources
from RattleContracts.Steps {𝓁, 𝓁} use leaving
from RattleDescriptions.Linking.HostFacts {𝓁} use SupportsSystemCalls, makes_system_call
from RattleDescriptions.Use {𝓁} use of_the_host
from RattleLanguage.Syntax use u8
from RattleLanguage.Types use to_args
from RattleLanguage.Value use ptr
from RattleMacosSignatures.Signatures use named
from RattleOwnership.Proofs.Lifetime use ⊑_static
from RattleOwnership.Setting {𝓁} use
    Setting, the_base, the_declarations, the_lifetimes, the_machine, the_notes
from RattleOwnership.Values use int_type
from RattleSep.Obtaining use learn
from RattleSep.Operations.SystemCalls {𝓁} use exit_rule, exits_freely, with_no_spec
from RattleSep.Places.Typing use declared_variants, int_typed
from RattleSep.Statements.Copies {𝓁} use past_copies
from RattleSep.Statements.Effects {𝓁} use by_intrinsic, performing
from RattleSep.Statements.Scalars use usize_result
from RattleSep.Statements.Steps {𝓁} use
    assigning, computing, receiving, returning, rewriting, switching, typing
from RattleSpecs.Contract {𝓁} use the_logic
from RattleSpecs.Proofs.SepAssertion {𝓁} use alone, itself, mono
from RattleSpecs.Proofs.SepObtaining use obtain
from RattleSpecs.Proofs.SepScript {𝓁} use cases, have, update, ◌>>=◌, ◌>>◌
from RattleSpecs.SystemCalls use
    filling, filling_items, filling_none, filling_queued, filling_struct, fixed_size, next_u32,
    next_usize, previous_u32, sending, sending_items, sending_none, sending_queued, sending_string,
    starting_as, updating_entries, updating_none, updating_room, updating_size, updating_struct,
    with_u32, with_usize
from RattleStatements.Proofs.Calls {𝓁} use known_by
from RattleStatements.Proofs.HostFacts {𝓁} use host_calls
from RattleStatements.Proofs.Sessions {𝓁} use free_right, own_right
from RattleTypes.Builtin.Owned {𝓁} use scalar_out
from RattleTypes.Observing use observed_possible
from RattleTyping.Givens {𝓁} use use_among
from native.List use length
from std.Bool use false, true
from std.List use [], ◌++◌, ◌∷◌
from std.Logic use inl
from std.Option use none, some
from std.Path use refl, transport, transport⁻¹, ◌≡◌

mod _ ⦃R : Resources⦄ ⦃S : Setting⦄ where
  pub os-macos-exit-by_hand : goals.os-macos-exit
  os-macos-exit-by_hand G B x uses _ granted =
      let fact = fact_among G B.callees goals.os-macos-exit-uses uses in
      let instance builtins = G.runtime.builtins in
      let instance calls = host_calls (fact (of_the_host 6 SupportsSystemCalls) refl) in
      implementing_plain src.os-macos-exit [] contracts.os-macos-exit-contract none B x
        (known_by G B.callees goals.os-macos-exit-uses uses) refl refl
        λ no_limit (a, _) τ t _ suits. do
          let instance unlimited = no_limit
          let instance calm = entered B t suits
          typed ← typing 0 refl
          rewriting 0 refl (u8_is typed)
          let can = fact (makes_system_call "exit" (named "exit")) refl
          _ ← performing [] "after" refl (by_intrinsic refl) (
              exit_rule can _ ⦃allowed = may_call_system B.wanted _ _⦄ with_no_spec
                (granted.calls _ refl) itself (exits_freely _ granted refl))
          impossible ← learn [ "after" ] itself
          absurd impossible

-- generate-macos.sh wrote the rest of this file.
END
)

write src/os/macos.rt "$source_head" "$wrappers

mod raw {${declarations#?}
}${skipped:+

// These take a kind of parameter that has no wrapper here: $(joined ', ' ${skipped[@]+"${skipped[@]}"}).}"
write proofs/System/Macos/Wrappers.antt "$proofs_head" "
mod _ ⦃R : Resources⦄ ⦃S : Setting⦄ where$proofs"
cd "$out"
names=$(grep -oE '^ *pub [A-Za-z0-9_-]+-by_hand' proofs/System/Macos/Wrappers.antt | sed -E 's/^ *pub //')
python3 - proofs/Lib.antt "$(joined ', ' $names)" << 'END'
import re, sys
path, names = sys.argv[1:]
text = open(path).read()
if "Macos.Wrappers" not in text: sys.exit(0)  # not yet a part of std
text = re.sub(r"(Macos\.Wrappers \{𝓁\} use)[^\n]*(\n [^\n]*)*", lambda m: m[1] + " " + names, text)
open(path, "w").write(text)
END
! grep -q Macos.Wrappers proofs/Lib.antt || antt fmt proofs/Lib.antt
