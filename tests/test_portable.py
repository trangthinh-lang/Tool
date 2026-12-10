import contextlib
import io
import json
import unittest

from Tool import PORTABLE_TARGETS, SOURCE_LANGUAGES, convert_between_languages
from portable import ConversionError
from service.routes.conversion import convert_and_respond
from service.routes.ui import ui_html


SOURCE_EXAMPLES = {
    "python": 'name = "VietOps"\nprint(name)',
    "js": 'let name = "VietOps";\nconsole.log(name);',
    "ts": 'const name: string = "VietOps";\nconsole.log(name);',
    "java": (
        "class Main {\n"
        "    public static void main(String[] args) {\n"
        '        String name = "VietOps";\n'
        "        System.out.println(name);\n"
        "    }\n"
        "}"
    ),
    "csharp": (
        "using System;\n"
        "class Program {\n"
        "    static void Main() {\n"
        '        string name = "VietOps";\n'
        "        Console.WriteLine(name);\n"
        "    }\n"
        "}"
    ),
    "go": (
        'package main\nimport "fmt"\nfunc main() {\n'
        '    name := "VietOps"\n    fmt.Println(name)\n}'
    ),
    "cpp": (
        "#include <iostream>\nint main() {\n"
        '    auto name = "VietOps";\n'
        "    std::cout << name << std::endl;\n"
        "    return 0;\n}"
    ),
    "rust": ('fn main() {\n    let name = "VietOps";\n' '    println!("{}", name);\n}'),
    "php": '<?php\n$name = "VietOps";\necho $name;',
    "kotlin": 'fun main() {\n    val name = "VietOps"\n    println(name)\n}',
}


class PortableConversionTests(unittest.TestCase):
    def test_selected_languages_have_a_portable_conversion_path(self):
        self.assertEqual(set(SOURCE_EXAMPLES), set(SOURCE_LANGUAGES))
        for source_language, source in SOURCE_EXAMPLES.items():
            for target in PORTABLE_TARGETS:
                with self.subTest(source=source_language, target=target):
                    self.assertTrue(
                        convert_between_languages(source, source_language, target)
                    )

    def test_each_source_converts_to_executable_python(self):
        for source_language, source in SOURCE_EXAMPLES.items():
            with self.subTest(source=source_language):
                converted = convert_between_languages(source, source_language, "python")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    exec(converted, {})
                self.assertEqual(output.getvalue(), "VietOps\n")

    def test_expression_rewrites_leave_string_contents_untouched(self):
        source = 'const label = "x&&true";\nconsole.log(label);'
        converted = convert_between_languages(source, "js", "python")
        self.assertEqual(converted, 'label = "x&&true"\nprint(label)\n')

    def test_javascript_requires_strict_equality(self):
        source = (
            'const value = "yes";\n'
            'const matched = value === "yes";\n'
            "console.log(matched);"
        )
        converted = convert_between_languages(source, "js", "python")
        self.assertIn('matched = (value == "yes")', converted)
        with self.assertRaises(ConversionError):
            convert_between_languages(
                'const matched = 1 == "1";\nconsole.log(matched);', "js", "python"
            )

    def test_numeric_arithmetic_and_string_concatenation(self):
        source = 'name = "VietOps"\ncount = 1 + 2\nprint(name + "!")\nprint(count)'
        converted = convert_between_languages(source, "python", "php")
        self.assertIn("$name = 'VietOps';", converted)
        self.assertIn("($name . '!')", converted)
        self.assertIn("$count = (1 + 2);", converted)

    def test_static_targets_reject_type_changes_and_preserve_float_division(self):
        with self.assertRaises(ConversionError):
            convert_between_languages('value = 1\nvalue = "text"', "python", "ts")
        java_div = convert_between_languages("value = 5 / 2\nprint(value)", "python", "java")
        self.assertIn("((double) 5 / 2)", java_div)

    def test_unsupported_syntax_returns_a_conversion_error(self):
        with self.assertRaises(ConversionError):
            convert_between_languages("if value:\n    print(value)", "python", "ts")

    def test_python_only_targets_are_not_enabled_for_other_sources(self):
        with self.assertRaises(ConversionError):
            convert_between_languages("console.log(1);", "js", "julia")

    def test_ui_lists_the_supported_source_languages(self):
        page = ui_html("vi")
        for language in SOURCE_LANGUAGES:
            with self.subTest(language=language):
                self.assertIn(f'<option value="{language}">', page)


class ConversionRouteTests(unittest.IsolatedAsyncioTestCase):
    async def _convert(self, input_data):
        sent = []

        async def send(message):
            sent.append(message)

        await convert_and_respond(
            send, {"action": "convert", "input": input_data}, "test", "vi"
        )
        return sent[0]["status"], json.loads(sent[1]["body"])

    async def test_source_language_selects_a_local_adapter(self):
        status, body = await self._convert(
            {"code": SOURCE_EXAMPLES["js"], "sourceLanguage": "js", "target": "java"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["output"]["language"], "java")
        self.assertIn("JavaScript", body["summary"])

    async def test_legacy_requests_still_default_to_python(self):
        status, body = await self._convert(
            {"code": 'print("old client")', "target": "js"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["output"]["language"], "js")

    async def test_python_only_target_is_rejected_for_other_sources(self):
        status, _ = await self._convert(
            {"code": SOURCE_EXAMPLES["js"], "sourceLanguage": "js", "target": "julia"}
        )
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
