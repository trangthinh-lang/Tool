"""Comprehensive deterministic transpilation tests (algorithms, OOP, Express JS, runtime execution)."""

from __future__ import annotations

import ast
import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from Tool import PORTABLE_TARGETS, convert_between_languages
from portable import ConversionError, convert_portable


def _run_python(code: str) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(code, {})
    return buf.getvalue()


def _run_node(code: str) -> str:
    proc = subprocess.run(
        ["node", "-e", code],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return proc.stdout


def _run_cpp(code: str) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "prog.cpp"
        exe = Path(tmp) / "prog.exe"
        src.write_text(code, encoding="utf-8")
        subprocess.run(
            ["g++", "-std=c++17", str(src), "-o", str(exe)],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        proc = subprocess.run(
            [str(exe)],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        return proc.stdout


class ComplexTranspilationTests(unittest.TestCase):
    def test_recursive_algorithm_across_all_ten_languages_and_execute(self):
        py_src = """
def fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

nums = [1, 2, 3, 4, 5, 6]
total = 0
for x in nums:
    total += fib(x)
print(total)
"""
        for target in PORTABLE_TARGETS:
            with self.subTest(target=target):
                out = convert_portable(py_src, "python", target)
                self.assertTrue(out.strip())

        # Execute Python -> JS with Node and Python -> C++ with g++
        if shutil.which("node"):
            js_code = convert_between_languages(py_src, "python", "js")
            self.assertEqual(_run_node(js_code).strip(), "20")
        if shutil.which("g++"):
            cpp_code = convert_portable(py_src, "python", "cpp")
            self.assertEqual(_run_cpp(cpp_code).strip(), "20")

    def test_classes_constructors_methods_and_state(self):
        py_src = """
class Counter:
    def __init__(self, start: int):
        self.value = start

    def add(self, delta: int) -> int:
        self.value += delta
        return self.value

c = Counter(10)
c.add(5)
print(c.add(7))
"""
        for target in PORTABLE_TARGETS:
            with self.subTest(target=target):
                out = convert_portable(py_src, "python", target)
                self.assertIn("Counter", out)

        if shutil.which("node"):
            js_out = convert_between_languages(py_src, "python", "js")
            self.assertEqual(_run_node(js_out).strip(), "22")
        if shutil.which("g++"):
            cpp_out = convert_portable(py_src, "python", "cpp")
            self.assertEqual(_run_cpp(cpp_out).strip(), "22")

    def test_control_flow_loops_hoisting_ternary_and_swaps(self):
        py_src = """
a, b = 10, 3
a, b = b, a
if a < b:
    label = "swapped"
else:
    label = "same"

evens = [i * 2 for i in range(1, 6) if i % 2 == 0]
s = 0
for i in range(len(evens)):
    s += evens[i]

tag = "big" if s >= 10 else "small"
in_range = 0 <= s < 20
print(label)
print(s)
print(tag)
print(in_range)
"""
        expected = _run_python(py_src).strip().splitlines()
        self.assertEqual(expected, ["swapped", "12", "big", "True"])

        if shutil.which("node"):
            js_code = convert_between_languages(py_src, "python", "js")
            self.assertEqual(_run_node(js_code).strip().splitlines(), ["swapped", "12", "big", "true"])
        if shutil.which("g++"):
            cpp_code = convert_portable(py_src, "python", "cpp")
            self.assertEqual(_run_cpp(cpp_code).strip().splitlines(), ["swapped", "12", "big", "1"])

    def test_maps_strings_and_try_catch(self):
        py_src = """
scores = {"alice": 90, "bob": 75}
scores["carol"] = 88
msg = "  hello world  ".strip().upper()
print(msg)
print(scores["carol"])
try:
    if scores["bob"] < 80:
        raise ValueError("too low")
except Exception as err:
    print("caught")
"""
        for target in PORTABLE_TARGETS:
            with self.subTest(target=target):
                out = convert_portable(py_src, "python", target)
                self.assertTrue(out.strip())

        if shutil.which("node"):
            js_code = convert_between_languages(py_src, "python", "js")
            self.assertEqual(_run_node(js_code).strip().splitlines(), ["HELLO WORLD", "88", "caught"])
        if shutil.which("g++"):
            cpp_code = convert_portable(py_src, "python", "cpp")
            self.assertEqual(_run_cpp(cpp_code).strip().splitlines(), ["HELLO WORLD", "88", "caught"])

    def test_multi_language_complex_sources_to_executable_python(self):
        sources = {
            "js": """
function gcd(a, b) {
    while (b !== 0) {
        let t = b;
        b = a % b;
        a = t;
    }
    return a;
}
console.log(gcd(48, 18));
""",
            "ts": """
function gcd(a: number, b: number): number {
    while (b !== 0) {
        let t: number = b;
        b = a % b;
        a = t;
    }
    return a;
}
console.log(gcd(48, 18));
""",
            "java": """
class Main {
    static int gcd(int a, int b) {
        while (b != 0) {
            int t = b;
            b = a % b;
            a = t;
        }
        return a;
    }
    public static void main(String[] args) {
        System.out.println(gcd(48, 18));
    }
}
""",
            "csharp": """
using System;
class Program {
    static int gcd(int a, int b) {
        while (b != 0) {
            int t = b;
            b = a % b;
            a = t;
        }
        return a;
    }
    static void Main() {
        Console.WriteLine(gcd(48, 18));
    }
}
""",
            "go": """
package main
import "fmt"
func gcd(a int, b int) int {
    for b != 0 {
        t := b
        b = a % b
        a = t
    }
    return a
}
func main() {
    fmt.Println(gcd(48, 18))
}
""",
            "cpp": """
#include <iostream>
int gcd(int a, int b) {
    while (b != 0) {
        int t = b;
        b = a % b;
        a = t;
    }
    return a;
}
int main() {
    std::cout << gcd(48, 18) << std::endl;
    return 0;
}
""",
            "rust": """
fn gcd(mut a: i64, mut b: i64) -> i64 {
    while b != 0 {
        let t = b;
        b = a % b;
        a = t;
    }
    return a;
}
fn main() {
    println!("{}", gcd(48, 18));
}
""",
            "php": """<?php
function gcd($a, $b) {
    while ($b !== 0) {
        $t = $b;
        $b = $a % $b;
        $a = $t;
    }
    return $a;
}
echo gcd(48, 18);
""",
            "kotlin": """
fun gcd(a: Int, b: Int): Int {
    var x = a
    var y = b
    while (y != 0) {
        var t = y
        y = x % y
        x = t
    }
    return x
}
fun main() {
    println(gcd(48, 18))
}
""",
        }
        for lang, src in sources.items():
            with self.subTest(source=lang):
                py_code = convert_between_languages(src, lang, "python")
                self.assertEqual(_run_python(py_code).strip(), "6")

    def test_real_world_express_websocket_js_to_valid_python_and_ts(self):
        express_js = r"""
const http = require('http');
const crypto = require('crypto');
const dns = require('dns').promises;
const express = require('express');
const { WebSocketServer } = require('ws');

const PORT = Number(process.env.PORT || 4102);
const SHARED_SECRET = process.env.SHARED_SECRET || 'vhmac_netops_demo_secret';
const HUB_UI_URL = (process.env.HUB_UI_URL || 'https://vietops.com').replace(/\/+$/, '');

const app = express();
app.disable('x-powered-by');
app.use(
  express.json({
    limit: '2mb',
    verify: (req, _res, buf) => {
      req.rawBody = buf.toString('utf8');
    },
  })
);

function verifyHmac(payload, timestamp, signatureHeader) {
  if (!timestamp || !signatureHeader) return false;
  const expected = 'sha256=' + crypto
    .createHmac('sha256', SHARED_SECRET)
    .update(`${timestamp}.${payload}`)
    .digest('hex');
  try {
    return crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(signatureHeader));
  } catch {
    return false;
  }
}

async function performDnsLookup(domain, recordType = 'A') {
  const cleanDomain = String(domain || 'vietops.com')
    .trim()
    .replace(/^https?:\/\//i, '')
    .split('/')[0];
  const type = String(recordType || 'A').toUpperCase();
  const start = Date.now();
  const records = await dns.resolve(cleanDomain, type);
  return {
    domain: cleanDomain,
    recordType: type,
    queryTimeMs: Date.now() - start,
    records,
  };
}

app.post('/v1/execute', async (req, res) => {
  const sigOk = verifyHmac(
    req.rawBody || '',
    req.headers['x-vietops-timestamp'],
    req.headers['x-vietops-signature']
  );
  if (!sigOk) {
    return res.status(401).json({ status: 'error', message: 'Invalid X-VietOps-Signature' });
  }
  const { action = 'dns_lookup', input = {} } = req.body || {};
  try {
    const output = await performDnsLookup(input.domain, input.recordType);
    return res.json({ status: 'ok', action, ...output });
  } catch (err) {
    return res.status(400).json({ status: 'error', action, message: err.message });
  }
});

const server = http.createServer(app);
const wss = new WebSocketServer({ noServer: true });
server.on('upgrade', (req, socket, head) => {
  const pathname = new URL(req.url || '/', 'http://localhost').pathname;
  if (pathname === '/v1/ws' || pathname === '/ui/ws') {
    wss.handleUpgrade(req, socket, head, (ws) => {
      ws.send(JSON.stringify({ event: 'ready', ts: new Date().toISOString() }));
    });
  } else {
    socket.destroy();
  }
});
server.listen(PORT, '0.0.0.0', () => {
  console.log(`Listening on 0.0.0.0:${PORT}`);
});
"""
        py_code = convert_between_languages(express_js, "js", "python")
        # Must be 100% syntactically valid Python
        ast.parse(py_code)
        self.assertIn("async def performDnsLookup", py_code)
        self.assertIn("os.environ.get", py_code)
        self.assertIn("re.compile", py_code)
        self.assertIn("json.dumps", py_code)

        ts_code = convert_between_languages(express_js, "js", "ts")
        self.assertIn("async function performDnsLookup", ts_code)
        self.assertIn("const { action =", ts_code)

        php_code = convert_between_languages(express_js, "js", "php")
        self.assertIn("function verifyHmac", php_code)

    def test_python_to_cpp_fallback_when_py2many_unsupported(self):
        py_src = """
items = [i * 2 for i in range(1, 5)]
print(len(items))
"""
        cpp_code = convert_between_languages(py_src, "python", "cpp")
        self.assertTrue(cpp_code.strip())
        if shutil.which("g++"):
            self.assertEqual(_run_cpp(cpp_code).strip(), "4")

    def test_integer_division_semantics_from_c_like_source(self):
        java_src = """
class Main {
    public static void main(String[] args) {
        int q = 7 / 2;
        System.out.println(q);
    }
}
"""
        py_code = convert_between_languages(java_src, "java", "python")
        self.assertEqual(_run_python(py_code).strip(), "3")

    def test_switch_match_when_and_dowhile_execution(self):
        py_match = """
def classify(x):
    match x:
        case 0:
            return "zero"
        case 1 | 2:
            return "small"
        case _:
            return "other"

print(classify(0))
print(classify(2))
print(classify(9))
"""
        if shutil.which("node"):
            js_out = convert_between_languages(py_match, "python", "js")
            self.assertEqual(_run_node(js_out).strip().splitlines(), ["zero", "small", "other"])

        js_switch = """
function describe(code, fallback) {
    let label = fallback ?? "unknown";
    switch (code) {
        case 200:
            label = "OK";
            break;
        case 404:
        case 410:
            label = "Not Found";
            break;
        default:
            label = "Other";
    }
    let i = 0;
    do {
        i++;
    } while (i < 3);
    return label + ":" + i;
}
console.log(describe(410, null));
"""
        py_out = convert_between_languages(js_switch, "js", "python")
        self.assertEqual(_run_python(py_out).strip(), "Not Found:3")

        rust_match = """
fn label(n: i64) -> String {
    match n {
        0 => "zero".to_string(),
        1 | 2 => "few".to_string(),
        _ => "many".to_string(),
    }
}
fn main() {
    println!("{}", label(2));
}
"""
        self.assertEqual(_run_python(convert_between_languages(rust_match, "rust", "python")).strip(), "few")

        kotlin_when = """
fun label(n: Int): String {
    when (n) {
        0 -> return "zero"
        1, 2 -> return "few"
        else -> return "many"
    }
}
fun main() {
    println(label(1))
}
"""
        self.assertEqual(_run_python(convert_between_languages(kotlin_when, "kotlin", "python")).strip(), "few")

    def test_inheritance_enums_ts_interfaces_and_super(self):
        ts_src = """
interface User {
    id: number;
    name: string;
}
type ID = number | string;
enum Role {
    Admin = "ADMIN",
    Guest = "GUEST"
}
class BaseService {
    name: string;
    constructor(name: string) {
        this.name = name;
    }
}
class AuthService extends BaseService {
    role: string;
    constructor(name: string, role: string) {
        super(name);
        this.role = role;
    }
    describe(): string {
        return `${this.name}:${this.role}`;
    }
}
const svc = new AuthService("auth", Role.Admin);
console.log(svc.describe());
"""
        py_out = convert_between_languages(ts_src, "ts", "python")
        self.assertEqual(_run_python(py_out).strip(), "auth:ADMIN")

        py_inh = """
class Animal:
    def __init__(self, name: str):
        self.name = name

class Dog(Animal):
    def __init__(self, name: str, breed: str):
        super().__init__(name)
        self.breed = breed
    def speak(self) -> str:
        return self.name + ":" + self.breed

d = Dog("Rex", "Husky")
print(d.speak())
"""
        if shutil.which("node"):
            js_out = convert_between_languages(py_inh, "python", "js")
            self.assertEqual(_run_node(js_out).strip(), "Rex:Husky")

    def test_comprehensions_closures_functional_and_php_maps(self):
        py_adv = """
names = ["a", "b", "c"]
scores = [10, 20, 30]
paired = {k: v for k, v in zip(names, scores)}
total = sum(x * x for x in scores if x > 10)
def make_adder(base):
    def add(x):
        return base + x
    return add
f = make_adder(5)
print(paired.get("b", 0), total, f(7))
"""
        if shutil.which("node"):
            js_out = convert_between_languages(py_adv, "python", "js")
            self.assertEqual(_run_node(js_out).strip(), "20 1300 12")

        js_func = """
function processNumbers(nums) {
    const doubled = nums.filter(x => x > 0).map(x => x * 2);
    const total = doubled.reduce((acc, x) => acc + x, 0);
    return total;
}
const arr = [-1, 2, 3, 4];
console.log(processNumbers(arr), Math.max(...arr));
"""
        py_out = convert_between_languages(js_func, "js", "python")
        self.assertEqual(_run_python(py_out).strip(), "18 4")

        php_map = """<?php
$user = ['name' => 'Alice', 'age' => 30];
echo $user['name'];
"""
        self.assertEqual(_run_python(convert_between_languages(php_map, "php", "python")).strip(), "Alice")

    def test_ten_hop_round_trip_across_all_ten_languages(self):
        chain_start = """
class Counter:
    def __init__(self, start: int):
        self.value = start

    def add(self, delta: int) -> int:
        self.value += delta
        return self.value

def fib(n: int) -> int:
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

nums = [1, 2, 3, 4, 5]
nums.append(6)
total = 0
for x in nums:
    total += fib(x)
print(total)

c = Counter(10)
c.add(5)
print(c.add(7))

scores = {"alice": 90}
scores["carol"] = 88
print(scores["carol"])
"""
        expected = _run_python(chain_start).strip().splitlines()
        self.assertEqual(expected, ["20", "22", "88"])
        chain = [
            "python", "js", "ts", "java", "csharp",
            "go", "cpp", "rust", "php", "kotlin", "python",
        ]
        code = chain_start
        for i in range(len(chain) - 1):
            src_lang, dst_lang = chain[i], chain[i + 1]
            with self.subTest(hop=f"{src_lang}->{dst_lang}"):
                code = convert_portable(code, src_lang, dst_lang)
                self.assertTrue(code.strip())
        self.assertEqual(_run_python(code).strip().splitlines(), expected)

    def test_full_10x10_complex_matrix_with_real_execution(self):
        sources = {
            "python": (
                "class Counter:\n"
                "    def __init__(self, start: int):\n"
                "        self.value = start\n"
                "    def add(self, delta: int) -> int:\n"
                "        self.value += delta\n"
                "        return self.value\n"
                "def classify(n: int) -> str:\n"
                "    match n:\n"
                "        case 0: return 'zero'\n"
                "        case 1 | 2: return 'small'\n"
                "        case _: return 'big'\n"
                "c = Counter(10)\n"
                "c.add(5)\n"
                "print(c.add(7))\n"
                "print(classify(2))\n"
            ),
            "js": (
                "class Counter { constructor(start) { this.value = start; } add(delta) { this.value += delta; return this.value; } }\n"
                "function classify(n) { switch (n) { case 0: return 'zero'; case 1: case 2: return 'small'; default: return 'big'; } }\n"
                "const c = new Counter(10); c.add(5); console.log(c.add(7)); console.log(classify(2));\n"
            ),
            "ts": (
                "class Counter { value: number; constructor(start: number) { this.value = start; } add(delta: number): number { this.value += delta; return this.value; } }\n"
                "function classify(n: number): string { switch (n) { case 0: return 'zero'; case 1: case 2: return 'small'; default: return 'big'; } }\n"
                "const c = new Counter(10); c.add(5); console.log(c.add(7)); console.log(classify(2));\n"
            ),
            "java": (
                "class Counter { public int value; public Counter(int start) { this.value = start; } public int add(int delta) { this.value += delta; return this.value; } }\n"
                "class Main {\n"
                "    static String classify(int n) { switch (n) { case 0: return \"zero\"; case 1: case 2: return \"small\"; default: return \"big\"; } }\n"
                "    public static void main(String[] args) { Counter c = new Counter(10); c.add(5); System.out.println(c.add(7)); System.out.println(classify(2)); }\n"
                "}\n"
            ),
            "csharp": (
                "using System;\n"
                "class Counter { public int value; public Counter(int start) { this.value = start; } public int add(int delta) { this.value += delta; return this.value; } }\n"
                "class Program {\n"
                "    static string classify(int n) { switch (n) { case 0: return \"zero\"; case 1: case 2: return \"small\"; default: return \"big\"; } }\n"
                "    static void Main() { var c = new Counter(10); c.add(5); Console.WriteLine(c.add(7)); Console.WriteLine(classify(2)); }\n"
                "}\n"
            ),
            "go": (
                "package main\nimport \"fmt\"\n"
                "type Counter struct { value int }\n"
                "func (self *Counter) add(delta int) int { self.value += delta; return self.value }\n"
                "func classify(n int) string { switch n { case 0: return \"zero\"; case 1, 2: return \"small\"; default: return \"big\" } }\n"
                "func main() { c := Counter{value: 10}; c.add(5); fmt.Println(c.add(7)); fmt.Println(classify(2)) }\n"
            ),
            "cpp": (
                "#include <iostream>\n#include <string>\n"
                "class Counter { public: int value; Counter(int start) { this->value = start; } int add(int delta) { this->value += delta; return this->value; } };\n"
                "std::string classify(int n) { switch (n) { case 0: return std::string(\"zero\"); case 1: case 2: return std::string(\"small\"); default: return std::string(\"big\"); } }\n"
                "int main() { Counter c = Counter(10); c.add(5); std::cout << c.add(7) << std::endl; std::cout << classify(2) << std::endl; return 0; }\n"
            ),
            "rust": (
                "struct Counter { value: i64 }\n"
                "impl Counter { fn new(start: i64) -> Self { Self { value: start } } fn add(&mut self, delta: i64) -> i64 { self.value += delta; return self.value; } }\n"
                "fn classify(n: i64) -> String { match n { 0 => \"zero\".to_string(), 1 | 2 => \"small\".to_string(), _ => \"big\".to_string() } }\n"
                "fn main() { let mut c = Counter::new(10); c.add(5); println!(\"{}\", c.add(7)); println!(\"{}\", classify(2)); }\n"
            ),
            "php": (
                "<?php\nclass Counter { public $value; public function __construct($start) { $this->value = $start; } public function add($delta) { $this->value += $delta; return $this->value; } }\n"
                "function classify($n) { switch ($n) { case 0: return 'zero'; case 1: case 2: return 'small'; default: return 'big'; } }\n"
                "$c = new Counter(10); $c->add(5); echo $c->add(7); echo classify(2);\n"
            ),
            "kotlin": (
                "class Counter(var value: Int) { fun add(delta: Int): Int { this.value += delta; return this.value } }\n"
                "fun classify(n: Int): String { when (n) { 0 -> return \"zero\"; 1, 2 -> return \"small\"; else -> return \"big\" } }\n"
                "fun main() { var c = Counter(10); c.add(5); println(c.add(7)); println(classify(2)) }\n"
            ),
        }
        expected = ["22", "small"]
        for src_lang, code in sources.items():
            for tgt in PORTABLE_TARGETS:
                with self.subTest(source=src_lang, target=tgt):
                    out = convert_portable(code, src_lang, tgt)
                    self.assertTrue(out.strip())
                    if tgt == "python":
                        self.assertEqual(_run_python(out).strip().splitlines(), expected)
                    elif tgt == "js" and shutil.which("node"):
                        self.assertEqual(_run_node(out).strip().splitlines(), expected)
                    elif tgt == "cpp" and shutil.which("g++"):
                        self.assertEqual(_run_cpp(out).strip().splitlines(), expected)

    def test_math_bitwise_negative_range_hoisting_and_string_helpers(self):
        mega_py = """
import math

a = 7 / 2
b = 7 // 2
c = 2 ** 5
d = (6 & 3) | (1 << 3)
rev_sum = 0
for i in range(5, 0, -1):
    rev_sum += i
if rev_sum > 10:
    verdict = "high"
else:
    verdict = "low"
s = "  VietOps  ".strip().lower()
print(a)
print(b)
print(int(c))
print(d)
print(rev_sum)
print(verdict)
print(min(9, 4))
print(max(9, 4))
print(int(math.floor(3.9)))
print(int(math.ceil(3.1)))
print(int(math.sqrt(25)))
print(s)
print(s.startswith("viet"))
print(s.endswith("ops"))
print("ops" in s)
print(int("42") + 8)
print(str(123) + "!")
"""
        py_expected = _run_python(mega_py).strip().splitlines()
        self.assertEqual(
            py_expected,
            ["3.5", "3", "32", "10", "15", "high", "4", "9", "3", "4", "5", "vietops", "True", "True", "True", "50", "123!"],
        )
        for tgt in PORTABLE_TARGETS:
            with self.subTest(target=tgt):
                out = convert_portable(mega_py, "python", tgt)
                self.assertTrue(out.strip())
                if tgt == "js" and shutil.which("node"):
                    got = _run_node(out).strip().splitlines()
                    self.assertEqual(got[:12], py_expected[:12])
                    self.assertEqual(got[12:15], ["true", "true", "true"])
                    self.assertEqual(got[15:], ["50", "123!"])
                elif tgt == "cpp" and shutil.which("g++"):
                    got = _run_cpp(out).strip().splitlines()
                    self.assertEqual(got[:12], py_expected[:12])
                    self.assertEqual(got[12:15], ["1", "1", "1"])
                    self.assertEqual(got[15:], ["50", "123!"])

    def test_cpp_collatz_multi_decl_chained_assign_cin_and_int_div(self):
        cpp_code = r"""#include <iostream>
using namespace std;
int main(){
    long long n,dem,max;
    dem=max=0;
    cin >> n;
    if (n==1) max=1;
    else{
    while (n>1){
        if(n%2==0){
            if (max<n) max=n;
            n/=2;
        }
        else {
            if (max<n) max=n;
            n=3*n+1;
        }
        dem++;
    }
    }
    cout << "Steps: "<< dem<<"\n"<<"Peak: "<<max;
    return 0;
}
"""
        for tgt in PORTABLE_TARGETS:
            with self.subTest(target=tgt):
                out = convert_between_languages(cpp_code, "cpp", tgt)
                self.assertTrue(out.strip())

        py_code = convert_between_languages(cpp_code, "cpp", "python")
        for inp, expected in [("6", ["Steps: 8", "Peak: 16"]), ("1", ["Steps: 0", "Peak: 1"])]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                exec(py_code, {"input": lambda _i=inp: _i})
            self.assertEqual(buf.getvalue().strip().splitlines(), expected)

        if shutil.which("node"):
            js_code = convert_between_languages(cpp_code, "cpp", "js")
            for inp, expected in [("6", ["Steps: 8", "Peak: 16"]), ("1", ["Steps: 0", "Peak: 1"])]:
                runner = f"function prompt() {{ return {inp!r}; }}\n" + js_code
                self.assertEqual(_run_node(runner).strip().splitlines(), expected)


if __name__ == "__main__":
    unittest.main()
