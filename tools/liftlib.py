"""Shared x86 -> C lifting machinery (pcrecomp lift32 with project checks).

Derived from The Void port's tools/lift_game.py (the reference workspace
E:/static_recompilation/the_void): the CheckedLifter fixes, bounded decoding,
call-graph closure and EH-owner completion are the same; the project adds the
MSVC 2022 handler stubs (/GS cookie check before `mov eax, FuncInfo; jmp
__CxxFrameHandler3`) and drops The Void's FirstRun gate.
"""
import hashlib
import bisect
from dataclasses import replace
import json
import os
import re
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
from prepare_dependencies import prepare
prepare("pcrecomp")
sys.path.insert(0, str(ROOT / "reference/pcrecomp"))
from tools.pe.pe_analyze import analyze_pe, build_iat_map
from tools.disasm.disasm32 import Disassembler, Instruction
from tools.lift.lift32 import Lifter
from tools.lift.generate import lift_function_linear as _vendor_lift_function_linear
from sse_ext import lift_ext
import tools.lift.eh32 as _eh32
from tools.lift.eh32 import resume_points, catch_funclets, funclet_returns, PROLOGUE_WINDOW, EH_MAGICS
from capstone.x86 import (X86_OP_IMM, X86_OP_MEM, X86_OP_REG, X86_REG_XMM0,
                         X86_REG_XMM7, X86_REG_EBP, X86_REG_ESP)


def funcinfo(read, handler):
    """FuncInfo VA a C++ EH handler stub names, or None.

    VC6..VC2003 stubs are `mov eax, FuncInfo; jmp __CxxFrameHandler`. With /GS
    (VC2005 and later, all of this game) the stub first checks the frame's
    cookie: `mov edx, [esp+8]; lea eax, [edx+0Ch]; mov ecx, [edx-N]; xor ecx,
    eax; call __security_check_cookie; [mov ecx, [edx-M]; xor ecx, eax; call
    ...]; mov eax, FuncInfo; jmp __CxxFrameHandler3`. Scan a short window for
    the `B8 imm32` + `E9`/`FF 25` pair naming a FuncInfo with an MSVC magic."""
    code = read(handler, 0x40)
    if not code:
        return None
    for at in range(0, len(code) - 10):
        if code[at] != 0xB8 or not (code[at + 5] == 0xE9 or code[at + 5:at + 7] == bytes((0xFF, 0x25))):
            continue
        fi = struct.unpack_from("<I", code, at + 1)[0]
        magic = read(fi, 4)
        if magic and len(magic) == 4 and struct.unpack("<I", magic)[0] in EH_MAGICS:
            return fi
        if at == 0:
            return None
    return None


_eh32.funcinfo = funcinfo   # resume_points reads the module global at call time


class CheckedLifter(Lifter):
    def _make_condition(self, mnemonic):
        condition = super()._make_condition(mnemonic)
        state = self._flag_state
        if state is None or state[0] not in ("test", "and", "or", "xor"):
            return condition
        # MSVC 14.51 /O1 and /O2 can fold a signed cast of two left-aligned
        # narrow captures to nonnegative. Test the actual x86 sign bit with
        # unsigned arithmetic; the vendor still normalizes jcc/setcc/cmovcc.
        left, right = (part.strip() for part in state[1].split(",", 1))
        value = f"((uint32_t)({left}) & (uint32_t)({right}))"
        sign = f"({value} & 0x80000000u)"
        predicates = {
            f"TEST_S({state[1]})": f"({sign} != 0u)",
            f"TEST_NS({state[1]})": f"({sign} == 0u)",
            f"TEST_G({state[1]})": f"({value} != 0u && {sign} == 0u)",
            f"TEST_LE({state[1]})": f"({value} == 0u || {sign} != 0u)",
        }
        return predicates.get(condition, condition)

    def lift_instruction(self, instruction):
        mnemonic = instruction.mnemonic.split()[-1]
        if (self.computed_ret and not self.dos and mnemonic == 'call'
                and instruction.get_branch_target() == instruction.end_address):
            # CALL $+5 materializes EIP in the guest frame. A native C call
            # would substitute RECOMP_RETADDR, corrupting relative tables.
            return [f'PUSH32(esp, 0x{instruction.end_address:08X}u); '
                    f'/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */']
        if (self.computed_ret and not self.dos and mnemonic == 'call'
                and getattr(instruction, 'needs_original_return', False)):
            # A proven arithmetic-return callee must see the actual source PC,
            # rather than changing the native-call sentinel DEAD0000 + delta.
            # Its continuation is a separate dispatch entry, like call_pop.
            target = getattr(instruction, 'original_call_target', instruction.get_branch_target())
            return [f'PUSH32(esp, 0x{instruction.end_address:08X}u); RECOMP_FLAGS_OUT(); '
                    f'RECOMP_ITAIL(0x{target:08X}u); return; '
                    f'/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */']
        if self.computed_ret and not self.dos and mnemonic == "jmp" and len(instruction.operands) == 1:
            operand = instruction.operands[0]
            if operand.type == X86_OP_MEM and operand.size == 4:
                mem = operand.mem
                slot = mem.disp & 0xFFFFFFFF
                if not (mem.base or mem.index or mem.segment) and slot in self.iat_map:
                    # A C-return import consumes the existing guest frame. Save
                    # its return word before calling the live IAT binding, even
                    # for a thin thunk with no PUSH of its own.
                    # ITAIL reloads registers but not flags. Dispatch a real
                    # guest return with the import's flags, then run the normal
                    # EH/register epilogue (also taken for the synthetic marker).
                    self._flag_state = None
                    return ["{ uint32_t _rt = MEM32(esp);",
                            f"  RECOMP_ITAIL(MEM32(0x{slot:08X}u));",
                            "  RECOMP_FLAGS_IN(); RECOMP_FLAGS_OUT();",
                            "  if (_rt != RECOMP_RETADDR) RECOMP_RET_JUMP(_rt);",
                            f"  return; }} /* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        if not self.dos and mnemonic in ("ret", "retn"):
            # Pop the real guest target and the callee-cleanup bytes before
            # dispatching. Only the synthetic return marker returns straight to C.
            cleanup = (instruction.operands[0].imm & 0xFFFF) if instruction.operands else 0
            return [f"{{ uint32_t _rt = MEM32(esp); esp += {4 + cleanup}; RECOMP_FLAGS_OUT(); "
                    f"if (_rt != RECOMP_RETADDR) RECOMP_RET_JUMP(_rt); return; }} "
                    f"/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        if mnemonic == "pause":
            # Spin-wait hint. The spinning loop's back edge already yields the machine.
            return [f"/* pause */ /* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        if mnemonic in ("fprem", "fprem1"):
            if instruction.operands:
                return [f'void_lift_trap(0x{instruction.address:08X}u, "unsupported FPREM operands");']
            return [f"g_st_i64[0] = 0; /* invalidate FILD shadow */ void_fpu_remainder(0x{instruction.address:08X}u, {int(mnemonic == 'fprem1')}); "
                    f"/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        if mnemonic in ("movsb", "movsw", "movsd"):
            prefixes = []
            for byte in instruction.bytes:
                if byte not in (0xF0, 0xF2, 0xF3, 0x2E, 0x36, 0x3E, 0x26, 0x64, 0x65, 0x66, 0x67):
                    break
                prefixes.append(byte)
            opcode = instruction.bytes[len(prefixes)] if len(prefixes) < len(instruction.bytes) else 0
            if opcode in (0xA4, 0xA5) and any(prefix in (0xF2, 0xF3) for prefix in prefixes):
                if any(prefix in (0x67, 0x64, 0x65) for prefix in prefixes):
                    return [f'void_lift_trap(0x{instruction.address:08X}u, "unsupported REP MOVS address/segment");']
                size = {"movsb": 1, "movsw": 2, "movsd": 4}[mnemonic]
                # Sequential element reads preserve deliberate overlap propagation.
                return [f"while (ecx) {{ MEM{size * 8}(edi) = MEM{size * 8}(esi); "
                        f"esi += _df * {size}; edi += _df * {size}; --ecx; }} "
                        f"/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        if mnemonic == "pmuludq":
            operands = instruction.operands
            if (len(operands) != 2 or operands[0].type != X86_OP_REG or
                    not X86_REG_XMM0 <= operands[0].reg <= X86_REG_XMM7):
                return [f'void_lift_trap(0x{instruction.address:08X}u, "unsupported PMULUDQ operands");']
            destination = operands[0].reg - X86_REG_XMM0
            source = operands[1]
            if source.type == X86_OP_REG and X86_REG_XMM0 <= source.reg <= X86_REG_XMM7:
                value = f"_xmm[{source.reg - X86_REG_XMM0}]"
            elif source.type == X86_OP_MEM and source.size == 16:
                value = f"xmm_ld({self._fmt_mem_addr(source.mem)})"
            else:
                return [f'void_lift_trap(0x{instruction.address:08X}u, "unsupported PMULUDQ operands");']
            return [f"{{ xmm_t _a = _xmm[{destination}], _b = {value}; "
                    f"_xmm[{destination}].u64[0] = (uint64_t)_a.u32[0] * _b.u32[0]; "
                    f"_xmm[{destination}].u64[1] = (uint64_t)_a.u32[2] * _b.u32[2]; }} "
                    f"/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */"]
        ext = lift_ext(self, instruction, mnemonic,
                       f"/* 0x{instruction.address:08X}: {instruction.mnemonic} {instruction.op_str} */")
        if ext is not None:
            return ext
        lines = super().lift_instruction(instruction)
        if mnemonic == "popfd" and not self.dos:
            # Share the vendor's pop, lazy tuple, DF/CF and pairing reset.
            # Older/non-ARM headers retain their existing POPFD lowering.
            lines[1:1] = ["#ifdef recomp_restore_ac_id",
                          "  recomp_restore_ac_id(_fl);", "#endif"]
        unsupported = ("UNIMPLEMENTED:", "unknown reg ", "unknown condition:")
        if any(marker in line for line in lines for marker in unsupported) or instruction.mnemonic == "int3":
            text = instruction.mnemonic + " " + instruction.op_str
            return [f"void_lift_trap(0x{instruction.address:08X}u, {json.dumps(text)});"]
        return lines


def lift_function_linear(*args, **kwargs):
    """Keep vendor generation, but conditions belong to the guest machine."""
    body = _vendor_lift_function_linear(*args, **kwargs)
    declaration = "    int _fpu_cmp = 0;\n"
    if body.count(declaration) != 1:
        raise ValueError("Pinned vendor FPU condition declaration changed")
    return body.replace(declaration, "", 1)


class ReturnTransferCall(Instruction):
    """Original CALL bytes, with a dispatched continuation instead of fallthrough."""
    @property
    def is_call(self):
        return False

    @property
    def is_uncond_jump(self):
        return True

    def get_branch_target(self):
        return None


class BoundedDisassembler(Disassembler):
    """Fail visibly on an excessive decode rather than silently truncate it."""
    max_windows = 16384

    def __init__(self, *args, jump_tables=None, switches=None, function_boundaries=None,
                 computed_ret=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.computed_ret = computed_ret
        self.call_pop_targets = set()
        boundaries = sorted(function_boundaries or [])
        self.function_starts = [start for start, _ in boundaries]
        self.function_ends = [end for _, end in boundaries]
        self.function_entries = set(self.function_starts)
        self._function_scope = None
        self._decoded_ends = {}
        # IDA's switch tables by `jmp` address: (table, entries). Read to the
        # exact size; the base class scans for code addresses, which stops at
        # 256 entries (Sims2EP9's 293-way 0xA006A02C lost its last 37 arms)
        # and runs on into neighbouring tables.
        self.switches = switches or {}
        self.jump_tables = {address: (0, value) if type(value) is int else value
                            for address, value in (jump_tables or {}).items()}
        for address, (first_index, count) in self.jump_tables.items():
            if (type(address) is not int or type(first_index) is not int or type(count) is not int
                    or not -256 <= first_index <= 255 or not 1 <= count <= 256
                    or first_index + count - 1 > 255):
                raise ValueError("Declared jump tables require integer VAs, indices in -256..255 and counts in 1..256")
            self._declared_table(address, first_index, count)

    def _declared_table(self, address, first_index, count):
        raw = self.read_bytes(address + first_index * 4, count * 4)
        if len(raw) != count * 4:
            raise ValueError(f"Truncated declared jump table {address:#x}")
        targets = []
        for index in range(count):
            target = struct.unpack_from("<I", raw, index * 4)[0]
            if target == 0:
                continue
            if not self.is_code_address(target):
                raise ValueError(f"Invalid jump table {address:#x} slot {first_index + index}: {target:#x}")
            targets.append(target)
        return targets

    def jump_table_targets(self, instruction, limit=256):
        # Explicit source declarations can correct IDA's partial table bounds.
        for operand in instruction.operands or ():
            if operand.type == X86_OP_MEM:
                memory = operand.mem
                address = memory.disp & 0xFFFFFFFF
                if not memory.base and memory.index and memory.scale == 4 and address in self.jump_tables:
                    first_index, count = self.jump_tables[address]
                    if count > limit:
                        raise ValueError(f"Declared jump table {address:#x} exceeds scan limit {limit}")
                    return self._declared_table(address, first_index, count)
        switch = self.switches.get(instruction.address)
        if switch:
            table, count = switch
            raw = self.read_bytes(table, count * 4) or b""
            return [t for (t,) in struct.iter_unpack("<I", raw[:len(raw) & ~3]) if self.is_code_address(t)]
        for operand in instruction.operands or ():
            if operand.type != X86_OP_MEM:
                continue
            memory = operand.mem
            address = memory.disp & 0xFFFFFFFF
            if not memory.base and memory.index and memory.scale == 4:
                # MSVC's byte-index table can resemble low image VAs; stop
                # the address table where the preceding movzx reads indices.
                cursor, count = instruction.address, None
                for _ in range(6):
                    previous = self._decoded_ends.get(cursor)
                    if previous is None:
                        break
                    cursor = previous.address
                    if previous.mnemonic == 'ja':
                        for _ in range(4):
                            compare = self._decoded_ends.get(cursor)
                            if compare is None:
                                break
                            cursor = compare.address
                            if compare.mnemonic == 'cmp' and len(compare.operands) == 2:
                                dst, src = compare.operands
                                if (dst.type == X86_OP_REG and dst.reg == memory.index and src.type == X86_OP_IMM
                                        and 0 <= src.imm < 8192):
                                    count = src.imm + 1
                                break
                            if compare.mnemonic not in ('mov', 'lea', 'push', 'pop', 'movzx', 'movsx', 'nop'):
                                break
                            decoded = next(self.md.disasm(compare.bytes, compare.address, count=1), None)
                            if decoded is None or self._writes_register(decoded, memory.index):
                                break
                        break
                    if previous.is_jump or previous.is_call or previous.is_ret:
                        break
                    if previous.mnemonic == 'movzx' and len(previous.operands) == 2:
                        dst, src = previous.operands
                        if (dst.type == X86_OP_REG and dst.reg == memory.index and src.type == X86_OP_MEM
                                and src.size == 1 and not src.mem.index):
                            distance = (src.mem.disp & 0xFFFFFFFF) - address
                            if 0 < distance <= 1024 and distance % 4 == 0:
                                count = distance // 4
                            break
                    decoded = next(self.md.disasm(previous.bytes, previous.address, count=1), None)
                    if decoded is None or self._writes_register(decoded, memory.index):
                        break
                if count:
                    table = self.read_bytes(address, count * 4)
                    if table and len(table) == count * 4:
                        return [target for (target,) in struct.iter_unpack('<I', table)
                                if self.is_code_address(target)]
        return super().jump_table_targets(instruction, limit)

    def _writes_register(self, instruction, register):
        name = self.md.reg_name(register)
        aliases = {name, name[1:]}
        if name in ('eax', 'ebx', 'ecx', 'edx'):
            aliases.update((name[1] + 'l', name[1] + 'h'))
        return any(self.md.reg_name(written) in aliases for written in instruction.regs_access()[1])

    def disassemble_function(self, address, imports=None):
        self._windows = 0
        self._start = address
        self._decoded_ends = {}
        index = bisect.bisect_right(self.function_starts, address) - 1
        owner = (self.function_starts[index] if index >= 0 and address < self.function_ends[index]
                 else address)
        self._function_scope = (address, owner)
        try:
            function = super().disassemble_function(address, imports)
        finally:
            self._function_scope = None
        if self.computed_ret and function is not None:
            # Use unscoped code ranges: a dispatch may target another IDA function.
            function.calls_to.update(i.original_call_target for block in function.blocks.values()
                                     for i in block.instructions if hasattr(i,'original_call_target'))
            function.ret_dispatch_targets = set(self._ret_dispatch_targets(function))
        return function

    def _return_expression(self, target):
        """Catalog a source-defined return word transformed by a thunk.

        Discovery only: the emitted transfer still uses the original guest
        stack and live bindings. Share the bounded, fail-closed proof with the
        whole-image check; do not enter an arbitrary callee to find its return.
        """
        if target is None or not Disassembler.is_code_address(self, target):
            return None
        from types import SimpleNamespace
        from control_flow_targets import trace
        cache = getattr(self, '_continuation_expressions', None)
        if cache is None:
            cache = self._continuation_expressions = {}
            self._return_replacements = set()
        if target not in cache:
            image = SimpleNamespace(
                md=self.md, read=self.read_bytes,
                code=lambda pc: Disassembler.is_code_address(self, pc),
                insn=lambda pc: next(self.md.disasm(self.read_bytes(pc, 15) or b'', pc, count=1), None))
            expression, _, _, reason = trace(image, target)
            cache[target] = expression
            if reason == 'constant return replacement':
                self._return_replacements.add(target)
        return cache[target]

    def _computed_continuation(self, target, saved_return):
        from control_flow_targets import evaluate
        expression = self._return_expression(target)
        if expression is not None:
            continuation = evaluate(expression, saved_return)
            if isinstance(continuation, int) and self.is_code_address(continuation):
                yield continuation

    def _ret_dispatch_targets(self, function):
        """Recognize push/RET calls and push-continuation/JMP calls.

        Only inspect adjacent instructions in reachable blocks. RET still ends
        the decode; the callee and continuation are separate dispatch entries.
        """
        def pushed_code_address(push, successor):
            if push.end_address == successor.address and push.bytes[:1] == b"\x68":
                target = push.operands[0].imm & 0xFFFFFFFF
                if self.is_code_address(target):
                    return target
            return None

        for block in function.blocks.values():
            instructions = block.instructions
            for instruction in instructions:
                if instruction.mnemonic == 'call':
                    from control_flow_targets import depends, RET
                    target = getattr(instruction, 'original_call_target', instruction.get_branch_target())
                    expression = self._return_expression(target)
                    if expression is not None and expression != RET and (
                            depends(expression) or target in self._return_replacements):
                        instruction.needs_original_return = True
                        yield from self._computed_continuation(target, instruction.end_address)
            if len(instructions) < 2:
                continue
            push, branch = instructions[-2:]
            if branch.is_uncond_jump and not getattr(branch, 'needs_original_return', False):
                continuation = pushed_code_address(push, branch)
                if continuation is not None:
                    branch.pushed_continuation = continuation
                    yield continuation
                    yield from self._computed_continuation(branch.get_branch_target(), continuation)
                continue
            if branch.bytes[:1] not in (b"\xC3", b"\xC2"):
                continue
            target = pushed_code_address(push, branch)
            if target is None:
                continue
            yield target
            # With cleanup, the preceding pushed word may be discarded, not
            # left on top as the destination's return address.
            if len(instructions) >= 3 and (not branch.operands or branch.operands[0].imm == 0):
                continuation = pushed_code_address(instructions[-3], push)
                if continuation is not None:
                    yield continuation
                    yield from self._computed_continuation(target, continuation)

    def is_code_address(self, address):
        # A jump into a different IDA function is a tail call, not another block.
        scope = getattr(self, '_function_scope', None)
        if scope and address in self.function_entries and address not in scope:
            return False
        return super().is_code_address(address)

    def disassemble_at(self, va, max_bytes=4096):
        self._windows += 1
        if self._windows > self.max_windows:
            raise ValueError(f"Decode window limit exceeded at {self._start:#x}")
        limit = va + max_bytes
        while va < limit:
            end = va
            for instruction in super().disassemble_at(va, max_bytes=limit - va):
                if self.computed_ret and instruction.mnemonic == 'call':
                    target = instruction.get_branch_target()
                    if target is not None and target != instruction.end_address:
                        from control_flow_targets import depends, RET
                        expression = self._return_expression(target)
                        transfer = target in self.call_pop_targets or (
                            expression is not None and expression != RET and (
                                depends(expression) or target in self._return_replacements))
                        if transfer:
                            original = instruction
                            instruction = ReturnTransferCall(
                                address=original.address, size=original.size, mnemonic=original.mnemonic,
                                op_str=original.op_str, bytes=original.bytes, operands=original.operands)
                            instruction.original_call_target = target
                            instruction.needs_original_return = True
                end = instruction.end_address
                self._decoded_ends[end] = instruction
                yield instruction
            raw = self.read_bytes(end, min(2, limit - end))
            # Intel XED's FSTP_X87_ST0_DFD0/DFD1: register aliases of DD D8+i.
            if not raw or len(raw) != 2 or raw[0] != 0xDF or not 0xD0 <= raw[1] <= 0xDF:
                return
            decoded = next(self.md.disasm(bytes((0xDD, 0xD8 | (raw[1] & 7))), end, count=1))
            instruction = Instruction(address=end, size=2, mnemonic=decoded.mnemonic, op_str=decoded.op_str,
                                      bytes=raw, operands=list(decoded.operands))
            self._decoded_ends[end + 2] = instruction
            yield instruction
            va = end + 2


def function_dispatch_targets(function):
    """Targets which emitted calls/tails can reach outside this body's labels."""
    instructions = {i.address: i for b in function.blocks.values() for i in b.instructions}
    targets = set(function.calls_to) | (set(function.jump_targets) - instructions.keys())
    targets.update(getattr(function, 'ret_dispatch_targets', ()))
    for instruction in instructions.values():
        if hasattr(instruction, 'original_call_target'):
            targets.add(instruction.original_call_target)
        if instruction.is_jump or instruction.is_call:
            target = instruction.get_branch_target()
            if target is not None and target not in instructions:
                targets.add(target)
        if not instruction.is_ret and not instruction.is_uncond_jump and instruction.mnemonic not in ("int3", "hlt"):
            if instruction.end_address not in instructions:
                targets.add(instruction.end_address)
    return targets


def complete_eh_owner(decoder, function, imports):
    """Keep metadata-proven cold catch continuations in their frame's body."""
    if hasattr(function, "eh_resume"):
        return
    instructions = sorted({i.address: i for b in function.blocks.values()
                           for i in b.instructions}.values(), key=lambda i: i.address)
    # An adjustor thunk in front of the body (`sub ecx, [ecx-4]` or `add/sub ecx, imm`, then `jmp body`):
    # MSVC places such thunks right before a method, and when no one enters the body directly the body
    # is lifted into the thunk's function. Its prologue (where the EH frame is installed) is then at the
    # jump target, not at the entry; the thunk leaves ESP alone, so the runtime's entry ESP still holds.
    # Sims2EP9 has 290 such thunk-fronted EH bodies; 5 of them have catch blocks, and without this they had
    # no landing pad: a throw they catch (a mod's material script error, nGZCommandParser::cError caught in
    # 0xA0ACFDEE) ended the game as uncaught.
    # Virtual-base thunks can adjust ECX twice and jump backwards. In that
    # case the method sorts before its thunk (e.g. A0BD16BB -> A0B046B0).
    body = instructions
    opens = bool(body) and body[0].address == function.address
    entry = function.blocks.get(function.address)
    if entry:
        prefix = entry.instructions
        for n in (1, 2):
            if len(prefix) <= n:
                break
            adjust, branch = prefix[n - 1:n + 1]
            if (adjust.mnemonic not in ("sub", "add") or not adjust.op_str.startswith("ecx, ")
                    or branch.address != adjust.end_address):
                break
            if branch.mnemonic == "jmp":
                target = branch.get_branch_target()
                if target in function.blocks:
                    head = next(k for k, i in enumerate(instructions) if i.address == target)
                    body = instructions[head:]
                    opens = True
                break
    scanner_instructions = body
    bias = 0
    if opens and len(body) >= 3 and body[0].mnemonic == "push" and body[0].op_str == "ebp":
        lea, sub = body[1:3]
        if (lea.address == body[0].end_address and sub.address == lea.end_address
                and lea.mnemonic == "lea" and len(lea.operands) == 2
                and lea.operands[0].type == X86_OP_REG and lea.operands[0].reg == X86_REG_EBP
                and lea.operands[1].type == X86_OP_MEM
                and sub.mnemonic == "sub" and len(sub.operands) == 2
                and sub.operands[0].type == X86_OP_REG and sub.operands[0].reg == X86_REG_ESP
                and sub.operands[1].type == X86_OP_IMM):
            memory = lea.operands[1].mem
            if (memory.base == X86_REG_ESP and not memory.index and not memory.segment
                    and 0 < -memory.disp <= 0x1000 and (-memory.disp) % 4 == 0
                    and sub.operands[1].imm == -memory.disp):
                bias = -memory.disp
                # Normalize only the metadata scanner; emitted guest instructions stay exact.
                scanner_instructions = [body[0], replace(lea, mnemonic="mov", op_str="ebp, esp"), *body[2:]]
    fi = None
    if opens and len(body) >= 2:
        first, second = body[:2]
        if (second.address == first.end_address
                and first.mnemonic == "mov" and first.op_str.startswith("eax, 0x")
                and second.mnemonic == "call" and second.op_str == "0xa08248b0"):
            # MSVC's shared __EH_prolog pushes the handler in EAX and sets EBP to entry ESP - 4.
            fi = funcinfo(decoder.read_bytes, int(first.op_str[5:], 16))
    if fi is not None:
        candidates = set().union(*(funclet_returns(decoder.md, decoder.read_bytes, entry)
                                  for entry in catch_funclets(decoder.read_bytes, fi)))
    else:
        candidates = resume_points(decoder.md, decoder.read_bytes, scanner_instructions)
    function.eh_frame_bias = bias if candidates is not None else 0
    function.eh_resume = None if candidates is None else set()
    function.eh_added_instructions = 0
    if candidates is None:
        return
    if fi is None:
        handler = None
        for instruction in body[:PROLOGUE_WINDOW]:
            if instruction.mnemonic == "push" and instruction.op_str.startswith("0x"):
                handler = int(instruction.op_str, 16)
            elif instruction.mnemonic == "mov" and instruction.op_str.endswith("dword ptr fs:[0]") and handler is not None:
                fi = funcinfo(decoder.read_bytes, handler)
                break
    if fi is None:
        raise ValueError(f"EH owner {function.address:#x} has no verified FuncInfo")
    funclets = set(catch_funclets(decoder.read_bytes, fi))
    if len(funclets) > 256 or len(candidates) > 256:
        raise ValueError(f"EH owner {function.address:#x} exceeds bounded catch/resume count")
    # Every catch handler is callable through original EH metadata, including
    # nonreturning handlers which only rethrow. Such handlers have no immediate
    # resume PC and need global entries without an owner landing pad.
    function.calls_to.update(funclets)
    if not candidates:
        return
    returns = set()
    for entry in sorted(funclets):
        catch = decoder.disassemble_function(entry, imports)
        if catch is None or not catch.blocks or catch.num_instructions > 4096:
            raise ValueError(f"Cannot decode bounded EH funclet {entry:#x}")
        reachable = {i.address: i for b in catch.blocks.values() for i in b.instructions}
        ends = {i.end_address: i for i in reachable.values()}
        for instruction in reachable.values():
            previous = ends.get(instruction.address)
            if instruction.is_ret and previous is not None and previous.mnemonic == "mov" and previous.op_str.startswith("eax, 0x"):
                returns.add(int(previous.op_str[5:], 16))
    # The vendor scanner can walk linearly past a RET. Require a reachable RET
    # predecessor in the actual named catch CFG before trusting its return VA.
    verified = candidates & returns
    before = {i.address for i in instructions}
    for entry in sorted(verified):
        if not decoder.is_code_address(entry):
            raise ValueError(f"EH resume {entry:#x} is outside module code")
        if entry not in before:
            resume = decoder.disassemble_function(entry, imports)
            if resume is None or not resume.blocks or resume.num_instructions > 16384:
                raise ValueError(f"Cannot decode bounded EH continuation {entry:#x}")
            function.blocks.update(resume.blocks)
            function.calls_to.update(resume.calls_to)
            function.jump_targets.update(resume.jump_targets)
            if decoder.computed_ret:
                function.ret_dispatch_targets.update(resume.ret_dispatch_targets)
            function.end = max(function.end, resume.end)
        function.eh_resume.add(entry)
    after = {i.address for b in function.blocks.values() for i in b.instructions}
    function.eh_added_instructions = len(after - before)


def collect_functions(binary, catalog, extra_entries=(), *, label="Game", max_entries=100000,
                      jump_tables=None, trusted=None, computed_ret=False):
    """Close a module's call graph, including constructor/vtable/callback seeds.

    `trusted`: when given (IDA's function starts), a code-shaped dword in data
    or an immediate in code becomes an entry only if it is one of them. A
    large image's data is full of 32-bit hashes and IDs that land in .text by
    chance (Sims 2 resource types and instance IDs); decoded as functions they
    only add dead code. Control-flow targets are always followed, including
    proven push/ret targets when `computed_ret` is enabled."""
    raw = binary.read_bytes()
    entries = {f["address"] for f in catalog}
    entries.update(extra_entries)
    catalog_entries = set(entries)
    info = analyze_pe(str(binary))
    entries.add(info.image_base + info.entry_point_rva)
    imports = build_iat_map(info)
    decoder = BoundedDisassembler(raw, info.image_base, info.sections, jump_tables=jump_tables,
                                  computed_ret=computed_ret)
    # CRT constructor arrays and C++ vtables name entries with no direct callers.
    for section in info.sections:
        if section.is_code:
            continue
        data = raw[section.raw_offset:section.raw_offset + section.raw_size]
        for offset in range(0, len(data) - 3, 4):
            pointer = struct.unpack_from("<I", data, offset)[0]
            if decoder.is_code_address(pointer) and (trusted is None or pointer in trusted):
                entries.add(pointer)
    functions = {}
    rejected_entries = []
    pending = sorted(entries)
    print(f"{label}: decoding {len(entries)} initial entries", file=sys.stderr, flush=True)
    while pending:
        if len(entries) > max_entries:
            raise ValueError(f"{label}: entry limit {max_entries} exceeded")
        address = pending.pop()
        if address in functions:
            continue
        function = decoder.disassemble_function(address, imports)
        if function is None or not function.blocks:
            if address not in catalog_entries:
                rejected_entries.append(hex(address))
                continue
            raise ValueError(f"Cannot decode catalog entry {address:#x}")
        complete_eh_owner(decoder, function, imports)
        functions[address] = function
        # Callback/destructor pointers are also computed or pushed in code.
        for block in function.blocks.values():
            for instruction in block.instructions:
                if instruction.is_jump or instruction.is_call:
                    continue
                for operand in instruction.operands or []:
                    pointer = operand.imm if operand.type == X86_OP_IMM else None
                    if instruction.mnemonic == "lea" and operand.type == X86_OP_MEM:
                        memory = operand.mem
                        if not memory.base and not memory.index:
                            pointer = memory.disp & 0xFFFFFFFF
                    if (pointer is not None and decoder.is_code_address(pointer) and pointer not in entries
                            and (trusted is None or pointer in trusted)):
                        entries.add(pointer)
                        pending.append(pointer)
        for target in sorted(function_dispatch_targets(function)):
            if target not in entries and decoder.is_code_address(target):
                entries.add(target)
                pending.append(target)
        if len(functions) % 1000 == 0:
            print(f"{label}: decoded {len(functions)} functions; {len(pending)} pending",
                  file=sys.stderr, flush=True)
    print(f"{label}: decoded {len(functions)} functions", file=sys.stderr, flush=True)
    return info, imports, decoder, functions, rejected_entries


CHUNK_BITS = 15
SUB_NAME = re.compile(r"\bsub_[0-9A-F]{8}\b")


def lift_body(lifter, decoder, imports, function, name):
    """C for one decoded function, with its EH owner completed. Returns the
    body and the number of instructions it lifts."""
    complete_eh_owner(decoder, function, imports)
    instructions = sorted({i.address: i for b in function.blocks.values()
                           for i in b.instructions}.values(), key=lambda i: i.address)
    eh = function.eh_resume
    body = lift_function_linear(lifter, name, instructions, set(function.blocks), function.address,
                                indirect_targets=function.jump_targets, eh_resume=eh)
    if eh and function.eh_frame_bias:
        assert body.count("    RECOMP_EH_ENTER();") == 1
        # The runtime matches EBP+4; longjmp jumps past this initial-only adjustment.
        body = body.replace("    RECOMP_EH_ENTER();", "    RECOMP_EH_ENTER();\n"
                            f"    _ehf.entry_esp -= 0x{function.eh_frame_bias:X}u;")
    return body, len(instructions)


def atomic_generated_text(path, content):
    """Publish a lifter output without changing older snapshot hard links."""
    path = Path(path)
    if path.is_file() and path.read_text() == content:
        return
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     prefix=path.name+'.', suffix='.tmp', delete=False) as stream:
        stream.write(content)
        temporary = stream.name
    os.replace(temporary, path)


def write_chunk(generated, chunk_prefix, bucket, bodies):
    """One 32 KiB bucket's source: the runtime header, a prototype for every
    function the bodies name, the bodies."""
    text = "\n\n".join(bodies)
    referenced = sorted(set(SUB_NAME.findall(text)))
    prologue = ['#define RECOMP_GENERATED_CODE', '#include "recomp_types.h"',
                "void void_lift_trap(uint32_t address, const char *instruction);"]
    prologue += [f"void {name}(void);" for name in referenced]
    filename = f"{chunk_prefix}_{bucket << CHUNK_BITS:08X}.c"
    path = generated / filename
    content = "\n".join(prologue) + "\n\n" + text + "\n"
    # Leave an unchanged chunk alone (its object stays valid in the build cache).
    if not path.is_file() or path.read_text() != content:
        atomic_generated_text(path, content)
    return filename


def write_header(generated, header_name, addresses):
    header = ["#pragma once", '#include "recomp_types.h"',
              "void void_lift_trap(uint32_t address, const char *instruction);"]
    header += [f"void sub_{a:08X}(void);" for a in sorted(addresses)]
    atomic_generated_text(generated / header_name, "\n".join(header) + "\n")


def emit_functions(generated, imports, decoder, functions, *, label="Game",
                   header_name="recomp_funcs.h", chunk_prefix="recomp", additional_entries=()):
    """Emit one source per 32 KiB of the image (by function entry): a changed
    catalog or lifter rule then rewrites only the chunks it touches, and each
    chunk declares just the functions it names instead of including the
    module header (110,000 prototypes for Sims2EP9.exe), so the object cache
    keys on the chunk alone. Names are full live VAs for cross-module calls."""
    generated.mkdir(parents=True, exist_ok=True)
    addresses = sorted(functions)
    all_addresses = sorted(set(functions) | set(additional_entries))
    lifter = CheckedLifter(iat_map=imports, lifted=set(all_addresses),
                           precise_sbb=True, precise_carry=True, computed_ret=decoder.computed_ret)
    write_header(generated, header_name, all_addresses)
    emitted = 0
    traps = []
    sources = []
    buckets = {}
    for address in addresses:
        buckets.setdefault(address >> CHUNK_BITS, []).append(address)
    for chunk, bucket in enumerate(sorted(buckets)):
        bodies = []
        for address in buckets[bucket]:
            body, count = lift_body(lifter, decoder, imports, functions[address], f"sub_{address:08X}")
            bodies.append(body)
            emitted += count
            if "void_lift_trap(" in body:
                traps.append(hex(address))
        sources.append(write_chunk(generated, chunk_prefix, bucket, bodies))
        if chunk % 50 == 0 or chunk == len(buckets) - 1:
            print(f"{label}: emitted chunk {chunk + 1}/{len(buckets)}", file=sys.stderr, flush=True)
    return {"functions": len(addresses), "emitted_instructions_with_overlap": emitted,
            "eh_owners": sum(bool(f.eh_resume) for f in functions.values()),
            "cold_eh_added_instructions": sum(f.eh_added_instructions for f in functions.values()),
            "functions_containing_traps": traps, "sources": sources}


def emit_dispatch(destination, addresses, headers):
    addresses = list(addresses)
    if len(set(addresses)) != len(addresses):
        raise ValueError("Duplicate live VAs in merged dispatch")
    table = [f'#include "{header}"' for header in headers]
    table.append("const recomp_dispatch_entry_t recomp_dispatch_table[] = {")
    table += [f"    {{0x{a:08X}u, sub_{a:08X}}}," for a in sorted(addresses)]
    table += ["};", f"const uint32_t recomp_dispatch_count = {len(addresses)};"]
    atomic_generated_text(destination, "\n".join(table) + "\n")
