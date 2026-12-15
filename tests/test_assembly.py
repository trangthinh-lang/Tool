"""Tests for Many-to-N transpilation from 10 source languages to N Assembly ISAs."""

from __future__ import annotations

import json
import unittest

from Tool import (
    ASSEMBLY_ALL_TARGET,
    ASSEMBLY_TARGETS,
    SOURCE_LANGUAGES,
    convert_between_languages,
    convert_between_languages_multi,
)
from service.routes.conversion import convert_and_respond
from service.routes.ui import ui_html
from tests.test_portable import SOURCE_EXAMPLES


class ManyToNAssemblyTests(unittest.TestCase):
    def test_all_10_sources_convert_to_all_5_assembly_isas(self) -> None:
        """Every one of the 10 source languages compiles to every one of the 5 Assembly ISAs (incl. MIPS32)."""
        self.assertEqual(len(SOURCE_LANGUAGES), 10)
        self.assertEqual(len(ASSEMBLY_TARGETS), 5)

        isa_signatures = {
            "asm_mips": (".data", ".asciiz", ".text", ".globl main", "addi $sp, $sp,", "li $v0, 4", "syscall", "li $v0, 10"),
            "asm_x86_64": ("section .text", "global main", "push rbp", "call printf"),
            "asm_arm64": (".text", ".global main", "stp x29, x30", "bl printf"),
            "asm_riscv64": (".text", ".globl main", "addi sp, sp,", "call printf"),
            "asm_x86": ("section .text", "global main", "push ebp", "call printf"),
        }

        for src_lang, code in SOURCE_EXAMPLES.items():
            for asm_target, markers in isa_signatures.items():
                with self.subTest(source=src_lang, target=asm_target):
                    asm = convert_between_languages(code, src_lang, asm_target)
                    for marker in markers:
                        self.assertIn(marker, asm)
                    self.assertIn("VietOps", asm)
                    if asm_target == "asm_mips":
                        # MARS/SPIM does not allow labels starting with `.L`
                        self.assertNotIn(".L", asm)

    def test_single_pass_many_to_n_convert_to_targets(self) -> None:
        """One source program compiles in a single IR pass into all N Assembly ISAs."""
        py_recursive = (
            "def fact(n: int) -> int:\n"
            "    if n <= 1:\n"
            "        return 1\n"
            "    return n * fact(n - 1)\n\n"
            "total = 0\n"
            "for i in range(1, 6):\n"
            "    total += fact(i)\n"
            "print(total)\n"
        )
        outputs = convert_between_languages_multi(
            py_recursive, "python", [ASSEMBLY_ALL_TARGET]
        )
        self.assertEqual(set(outputs.keys()), set(ASSEMBLY_TARGETS.keys()))

        # MIPS32 checks: O32 ABI, jal/jr $ra, mul, syscall 1 (print_int), MARS-safe labels
        self.assertIn("fact:", outputs["asm_mips"])
        self.assertIn("jal fact", outputs["asm_mips"])
        self.assertIn("mul $v0, $t0, $v0", outputs["asm_mips"])
        self.assertIn("jr $ra", outputs["asm_mips"])
        self.assertIn("li $v0, 1", outputs["asm_mips"])
        self.assertNotIn(".L", outputs["asm_mips"])

        # x86-64 checks: function label, recursion, multiply, loop, printf
        self.assertIn("fact:", outputs["asm_x86_64"])
        self.assertIn("call fact", outputs["asm_x86_64"])
        self.assertIn("imul rax, rcx", outputs["asm_x86_64"])
        self.assertIn(".L_for_cond_", outputs["asm_x86_64"])

        # ARM64 checks
        self.assertIn("fact:", outputs["asm_arm64"])
        self.assertIn("bl fact", outputs["asm_arm64"])
        self.assertIn("mul x0, x1, x0", outputs["asm_arm64"])
        self.assertIn("cset x0, le", outputs["asm_arm64"])

        # RISC-V 64 checks
        self.assertIn("fact:", outputs["asm_riscv64"])
        self.assertIn("call fact", outputs["asm_riscv64"])
        self.assertIn("mul a0, t0, a0", outputs["asm_riscv64"])

        # x86 32-bit checks
        self.assertIn("fact:", outputs["asm_x86"])
        self.assertIn("call fact", outputs["asm_x86"])
        self.assertIn("imul eax, ecx", outputs["asm_x86"])

    def test_aliases_resolve_to_assembly_targets(self) -> None:
        src = "x = 10 + 20\nprint(x)"
        self.assertEqual(
            convert_between_languages(src, "python", "asm"),
            convert_between_languages(src, "python", "asm_x86_64"),
        )
        self.assertEqual(
            convert_between_languages(src, "python", "arm64"),
            convert_between_languages(src, "python", "asm_arm64"),
        )
        self.assertEqual(
            convert_between_languages(src, "python", "riscv64"),
            convert_between_languages(src, "python", "asm_riscv64"),
        )
        self.assertEqual(
            convert_between_languages(src, "python", "mips"),
            convert_between_languages(src, "python", "asm_mips"),
        )
        self.assertEqual(
            convert_between_languages(src, "python", "mips32"),
            convert_between_languages(src, "python", "asm_mips"),
        )
        self.assertEqual(
            convert_between_languages(src, "python", "x86"),
            convert_between_languages(src, "python", "asm_x86"),
        )

    def test_classes_switch_bitwise_and_power_to_assembly(self) -> None:
        js_src = (
            "class Counter {\n"
            "    constructor(start) { this.value = start; }\n"
            "    add(delta) { this.value += delta; return this.value; }\n"
            "}\n"
            "let c = new Counter(10);\n"
            "let r = c.add(5) + (2 ** 3);\n"
            "console.log(r);\n"
        )
        outputs = convert_between_languages_multi(
            js_src, "js", ["asm_mips", "asm_x86_64", "asm_arm64", "asm_riscv64", "asm_x86"]
        )
        for key, asm in outputs.items():
            with self.subTest(target=key):
                self.assertIn("Counter_init:", asm)
                self.assertIn("Counter_add:", asm)
                self.assertIn("__vops_ipow:", asm)
        self.assertIn("li $v0, 9", outputs["asm_mips"])  # sbrk heap alloc in MARS/SPIM

    def test_mips_read_input_and_print_syscalls(self) -> None:
        cpp_src = (
            "#include <iostream>\n"
            "using namespace std;\n"
            "int main() {\n"
            "    int n;\n"
            "    cin >> n;\n"
            "    cout << n * 2;\n"
            "    return 0;\n"
            "}\n"
        )
        mips = convert_between_languages(cpp_src, "cpp", "mips")
        self.assertIn("li $v0, 5", mips)   # read_int syscall
        self.assertIn("mul $v0, $t0, $v0", mips)
        self.assertIn("li $v0, 1", mips)   # print_int syscall
        self.assertIn("li $v0, 10", mips)  # exit syscall
        self.assertNotIn(".L", mips)

    def test_ui_exposes_all_assembly_targets_and_multi_target_option(self) -> None:
        page_vi = ui_html("vi")
        self.assertIn(f'<option value="{ASSEMBLY_ALL_TARGET}">', page_vi)
        for key in ASSEMBLY_TARGETS:
            self.assertIn(f'<option value="{key}">', page_vi)
        self.assertIn('id="multi-tabs"', page_vi)


class AssemblyRouteTests(unittest.IsolatedAsyncioTestCase):
    async def _call(self, payload: dict) -> tuple[int, dict]:
        sent = []

        async def send(msg):
            sent.append(msg)

        await convert_and_respond(send, payload, "req-asm", "vi")
        return sent[0]["status"], json.loads(sent[1]["body"])

    async def test_api_single_assembly_and_alias(self) -> None:
        status, body = await self._call(
            {
                "action": "convert",
                "input": {
                    "code": SOURCE_EXAMPLES["cpp"],
                    "sourceLanguage": "cpp",
                    "target": "asm",
                },
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["output"]["language"], "asm_x86_64")
        self.assertIn("push rbp", body["output"]["code"])

    async def test_api_many_to_n_all_assembly_targets(self) -> None:
        status, body = await self._call(
            {
                "action": "convert",
                "input": {
                    "code": SOURCE_EXAMPLES["rust"],
                    "sourceLanguage": "rust",
                    "target": ASSEMBLY_ALL_TARGET,
                },
            }
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["output"]["language"], ASSEMBLY_ALL_TARGET)
        targets = body["output"]["targets"]
        self.assertEqual(set(targets.keys()), set(ASSEMBLY_TARGETS.keys()))
        for key in ASSEMBLY_TARGETS:
            self.assertTrue(targets[key]["code"].strip())
            self.assertIn("VietOps", targets[key]["code"])

    async def test_api_custom_targets_list_many_to_n(self) -> None:
        status, body = await self._call(
            {
                "action": "convert_multi",
                "input": {
                    "code": SOURCE_EXAMPLES["java"],
                    "sourceLanguage": "java",
                    "targets": ["asm_arm64", "asm_riscv64"],
                },
            }
        )
        self.assertEqual(status, 200)
        targets = body["output"]["targets"]
        self.assertEqual(set(targets.keys()), {"asm_arm64", "asm_riscv64"})
        self.assertIn("stp x29, x30", targets["asm_arm64"]["code"])
        self.assertIn("addi sp, sp,", targets["asm_riscv64"]["code"])


if __name__ == "__main__":
    unittest.main()
