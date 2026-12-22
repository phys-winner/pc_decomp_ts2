"""PS split-block flags and canonical checked math emission."""
from liftlib import CheckedLifter


class PetStoriesLifter(CheckedLifter):
    def lift_instruction(self, instruction):
        # 007688F0 loads the IID, then 00403C83 compares it with [01CCA384]
        # and tail-jumps here. Linear emission visits a cold XOR AL,AL first;
        # its TEST tuple describes that cold path, not this entry's CMP.
        # Use the runtime lazy-flags tag at this original JE, never a fixed
        # guessed predecessor. Other PS instructions retain their lowering.
        if instruction.address == 0x007688F9:
            if instruction.bytes != bytes.fromhex("740c") or instruction.mnemonic != "je":
                raise ValueError("Pinned PS incoming-flags boundary 007688F9 changed")
            self._flag_state = None
        emitted = super().lift_instruction(instruction)
        # CheckedLifter's remainder helper already has the correct semantics;
        # the W16 canonical replay encloses its shadow invalidation and call
        # in one block. Preserve that exact form when a PS bucket is reemitted.
        if instruction.mnemonic in ("fprem", "fprem1") and not instruction.operands:
            if len(emitted) == 1 and emitted[0].startswith("g_st_i64[0] = 0;"):
                emitted = ["{ " + emitted[0] + " }"]
        return emitted
