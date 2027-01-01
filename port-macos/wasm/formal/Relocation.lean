-- SPDX-License-Identifier: Apache-2.0
-- ARM64 baseline virtual call. The return address is after the signed
-- literal. The direct branch is four words before that return address.
namespace Relocation
open Branches

def signed32 (field : Int) := if field ≥ 2^31 then field - 2^32 else field

def branch (delta : Int) : Int := 0x14000000 + (delta/4) % 2^26

theorem encode (delta : Int) (lo : -(2^27) ≤ delta) (hi : delta < 2^27)
    (aligned : delta % 4 = 0) :
    branch delta / 2^26 = 5 ∧ displacement (branch delta) 26 = delta := by
  simp [branch,displacement]
  constructor
  · omega
  · split <;> omega

theorem literal (target ret : Int) (lo : -(2^31) ≤ target-ret)
    (hi : target-ret < 2^31) : ret + signed32 ((target-ret)%2^32) = target := by
  unfold signed32
  split <;> omega

theorem directCall (pc target lr : Int) (lo : -(2^27) ≤ target-(pc+8))
    (hi : target-(pc+8) < 2^27) (aligned : (target-(pc+8))%4 = 0) :
    let ret := pc+24
    let raw := branch (target-(pc+8))
    let field := (target-ret)%2^32
    ret + signed32 field = target ∧ raw / 2^26 = 5 ∧
    direct (pc+8) raw target lr false = some (target,lr) := by
  dsimp only
  obtain ⟨op,dest⟩ := encode _ lo hi aligned
  refine ⟨literal _ _ (by omega) (by omega),op,?_⟩
  rw [direct,signed _ 26 (by decide),dest,ite_eq_left (by omega)]
  rfl

-- Certified shape of the six-word near call before and after relaxation.
-- The embedded signed literal and the unreachable indirect suffix remain.
def original : List Int :=
  [0x100000d0,0x98000091,0x8b110211,0xf81f8c90,0xd61f0220,0]

def relaxed (pc target : Int) : List Int :=
  [0x100000d0,0xf81f8c90,branch (target-(pc+8)),0xf81f8c90,0xd61f0220,(target-(pc+24))%2^32]

def accepts (pc target symbol reference : Int) (before after : List Int) : Bool :=
  decide (symbol = reference ∧ before = original ∧ after = relaxed pc target ∧
    -(2^27) ≤ target-(pc+8) ∧ target-(pc+8) < 2^27 ∧ (target-(pc+8))%4 = 0)

theorem checked {pc target symbol reference : Int} {before after : List Int}
    (ok : accepts pc target symbol reference before after = true) (lr : Int) :
    symbol = reference ∧ before = original ∧
    ∃ raw field, after = [0x100000d0,0xf81f8c90,raw,0xf81f8c90,0xd61f0220,field] ∧
      pc+24 + signed32 field = target ∧ raw / 2^26 = 5 ∧
      direct (pc+8) raw target lr false = some (target,lr) := by
  obtain ⟨same,src,dst,lo,hi,aligned⟩ := of_decide_eq_true ok
  exact ⟨same,src,_,_,dst,directCall pc target lr lo hi aligned⟩

#print axioms encode
#print axioms literal
#print axioms directCall
#print axioms checked
end Relocation
