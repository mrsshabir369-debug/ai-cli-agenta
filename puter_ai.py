#!/usr/bin/env python3
import sys
import json
import urllib.request
import urllib.error
import urllib.parse
import os
import re
import subprocess
import importlib.util
import shutil
import time

# ─────────────────────────────────────────────────────────────
# CONFIG / PATHS
# ─────────────────────────────────────────────────────────────
CACHE_FILE = os.path.expanduser("~/.ai_history.json")
CONTEXT_FILE = os.path.expanduser("~/.ai_context.json")

PUTER_AUTH_TOKEN = os.environ.get("PUTER_AUTH_TOKEN", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "")  # e.g. http://127.0.0.1:11434

# ─────────────────────────────────────────────────────────────
# TERMINAL UI — ANSI COLOR ENGINE
# ─────────────────────────────────────────────────────────────
class C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"

def hdr(text):
    bar = "─" * (len(text) + 4)
    print(f"{C.CYAN}{C.BOLD}╭{bar}╮\n│  {text}  │\n╰{bar}╯{C.RESET}")

def ok(text):
    print(f"{C.GREEN}{C.BOLD}✅ {text}{C.RESET}")

def fail(text):
    print(f"{C.RED}{C.BOLD}❌ {text}{C.RESET}")

def warn(text):
    print(f"{C.YELLOW}⚠️  {text}{C.RESET}")

def info(text):
    print(f"{C.BLUE}ℹ️  {text}{C.RESET}")

def step(text):
    print(f"{C.MAGENTA}▶ {text}{C.RESET}")

def dim(text):
    print(f"{C.DIM}{text}{C.RESET}")

# ─────────────────────────────────────────────────────────────
# CACHE / CONTEXT MEMORY
# ─────────────────────────────────────────────────────────────
def get_cached_response(prompt):
    if not os.path.exists(CACHE_FILE):
        return None
    try:
        with open(CACHE_FILE, 'r') as f:
            return json.load(f).get(prompt)
    except Exception:
        return None

def save_to_cache(prompt, response):
    cache = {}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, 'r') as f:
                cache = json.load(f)
        except Exception:
            pass
    if len(cache) > 20:
        cache.pop(next(iter(cache)))
    cache[prompt] = response
    try:
        with open(CACHE_FILE, 'w') as f:
            json.dump(cache, f, indent=4)
    except Exception:
        pass

def get_recent_context():
    if not os.path.exists(CONTEXT_FILE):
        return []
    try:
        with open(CONTEXT_FILE, 'r') as f:
            return json.load(f)
    except Exception:
        return []

def save_recent_context(user_msg, ai_msg):
    context = get_recent_context()
    context.append({"role": "user", "content": user_msg})
    context.append({"role": "assistant", "content": ai_msg})
    if len(context) > 8:
        context = context[-8:]
    try:
        with open(CONTEXT_FILE, 'w') as f:
            json.dump(context, f, indent=4)
    except Exception:
        pass

# ─────────────────────────────────────────────────────────────
# CODE COMPRESSION / TOKEN OPTIMIZER
# ─────────────────────────────────────────────────────────────
def compress_code_for_tokens(code_content):
    code_content = re.sub(r'(?<![:])#.*$', '', code_content, flags=re.MULTILINE)
    code_content = os.linesep.join([line for line in code_content.splitlines() if line.strip()])
    return code_content

# ─────────────────────────────────────────────────────────────
# RESOURCE THROTTLE MONITOR (Agent-Top)
# ─────────────────────────────────────────────────────────────
def get_cpu_usage_percentage():
    try:
        with open("/proc/stat", "r") as f:
            line = f.readline()
        parts = line.split()[1:5]
        user, nice, system, idle = map(int, parts)
        total = user + nice + system + idle
        return round((1 - (idle / total)) * 100, 2)
    except Exception:
        return 0.0

def get_system_ram_mb():
    mem_info = {"Total": 0, "Available": 0}
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                if "MemTotal" in line:
                    mem_info["Total"] = int(line.split()[1]) // 1024
                elif "MemAvailable" in line:
                    mem_info["Available"] = int(line.split()[1]) // 1024
    except Exception:
        pass
    return mem_info

def check_resources_safeguard():
    ram = get_system_ram_mb()
    cpu = get_cpu_usage_percentage()
    print(f"{C.DIM}📊 [Agent-Top] CPU: {cpu}%  |  RAM avail: {ram['Available']} MB / {ram['Total']} MB{C.RESET}")

    if ram['Total'] > 0:
        ram_percent = (ram['Available'] / ram['Total']) * 100
        if ram_percent < 10.0:
            warn("Memory critically low! Clearing response cache...")
            if os.path.exists(CACHE_FILE):
                os.remove(CACHE_FILE)

    if cpu > 92.0:
        warn("CPU throttling detected. Delaying to prevent device freeze...")
        time.sleep(2)

# ─────────────────────────────────────────────────────────────
# WORKSPACE INDEXING
# ─────────────────────────────────────────────────────────────
def scan_and_index_workspace():
    ignore_dirs = {
        '.git', 'node_modules', '__pycache__', '.pytest_cache', 'venv',
        '.cargo', '.rustup', '.oh-my-zsh', '.cache', '.local', 'go', 'lib', 'target'
    }
    workspace_map = []
    for root, dirs, files in os.walk(".", topdown=True):
        dirs[:] = [d for d in dirs if d not in ignore_dirs and not d.startswith('.') and not d.startswith('go')]
        depth = root.count(os.sep)
        if depth > 1:
            continue
        for file in files:
            if file.endswith(('.py', '.js', '.ts', '.html', '.css', '.json', '.sh', '.c', '.cpp', '.h', '.go', '.rs')):
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, ".")
                try:
                    size_kb = round(os.path.getsize(full_path) / 1024, 2)
                    if size_kb < 30:
                        workspace_map.append({"path": rel_path, "size_kb": size_kb})
                except Exception:
                    pass
    return workspace_map

def auto_detect_context_files(prompt, workspace_map):
    context_data = ""
    loaded_files = []
    prompt_words = set(re.findall(r'[a-zA-Z0-9_-]+', prompt.lower()))

    for item in workspace_map:
        file_name = os.path.basename(item["path"]).lower()
        file_base, _ = os.path.splitext(file_name)
        if file_base in prompt_words or file_name in prompt_words:
            if item["path"] not in loaded_files:
                try:
                    with open(item["path"], 'r') as f:
                        content = f.read()
                    compressed = compress_code_for_tokens(content)
                    context_data += f"\n--- AUTO-LOADED FILE: {item['path']} ---\n{compressed}\n---\n"
                    loaded_files.append(item["path"])
                except Exception:
                    pass
    if loaded_files:
        info(f"[Smart Indexer] Auto-loaded relevant files: {loaded_files}")
    return context_data

def get_deep_system_telemetry():
    ram = get_system_ram_mb()
    cpu = get_cpu_usage_percentage()
    telemetry = {
        "os": sys.platform,
        "cpu_cores": os.cpu_count() or 1,
        "cpu_usage_percent": cpu,
        "ram_total_mb": ram["Total"],
        "ram_available_mb": ram["Available"]
    }
    return f"\n[SYSTEM TELEMETRY: {json.dumps(telemetry)}]"

# ─────────────────────────────────────────────────────────────
# LIVE SEARCH FALLBACK
# ─────────────────────────────────────────────────────────────
LIVE_SEARCH_TRIGGERS = (
    "latest version", "latest release", "current version", "newest",
    "up to date", "up-to-date", "changelog", "release notes",
    "as of today", "recent update"
)

def prompt_needs_live_search(prompt):
    p = prompt.lower()
    return any(trig in p for trig in LIVE_SEARCH_TRIGGERS)

def fetch_live_search_snippet(prompt):
    try:
        q = urllib.parse.quote(prompt)
        url = f"https://api.duckduckgo.com/?q={q}&format=json&no_redirect=1&no_html=1"
        req = urllib.request.Request(url, headers={"User-Agent": "ai-cli/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        snippet = data.get("AbstractText") or ""
        if not snippet and data.get("RelatedTopics"):
            first = data["RelatedTopics"][0]
            snippet = first.get("Text", "") if isinstance(first, dict) else ""
        return snippet.strip() or None
    except Exception:
        return None

def augment_prompt_with_live_search(prompt):
    if not prompt_needs_live_search(prompt):
        return prompt
    step("[Live Search] Query looks time-sensitive — fetching live snippet...")
    snippet = fetch_live_search_snippet(prompt)
    if snippet:
        ok("[Live Search] Snippet retrieved.")
        return f"{prompt}\n\n[LIVE SEARCH RESULT — may override stale training data]:\n{snippet}"
    warn("[Live Search] No snippet found, continuing without it.")
    return prompt

# ─────────────────────────────────────────────────────────────
# MULTI-ENGINE AI ROUTING
# ─────────────────────────────────────────────────────────────
def call_puter(conversation_history):
    if not PUTER_AUTH_TOKEN:
        raise RuntimeError("PUTER_AUTH_TOKEN not set")
    url = "https://api.puter.com/puterai/openai/v1/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {PUTER_AUTH_TOKEN}"}
    data = {"model": "gpt-4o-mini", "messages": conversation_history, "temperature": 0.1}
    req = urllib.request.Request(url, data=json.dumps(data).encode('utf-8'), headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=12) as response:
        res = json.loads(response.read().decode('utf-8'))
        choices = res.get("choices", [])
        return choices[0].get("message", {}).get("content", "") if choices else ""

def call_openrouter(conversation_history):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {OPENROUTER_API_KEY}"}
    data = {"model": "openai/gpt-4o-mini", "messages": conversation_history, "temperature": 0.1}
    req = urllib.request.Request(url, data=json.dumps(data).encode('utf-8'), headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=15) as response:
        res = json.loads(response.read().decode('utf-8'))
        choices = res.get("choices", [])
        return choices[0].get("message", {}).get("content", "") if choices else ""

def call_groq(conversation_history):
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {GROQ_API_KEY}"}
    data = {"model": "llama-3.1-8b-instant", "messages": conversation_history, "temperature": 0.1}
    req = urllib.request.Request(url, data=json.dumps(data).encode('utf-8'), headers=headers, method='POST')
    with urllib.request.urlopen(req, timeout=15) as response:
        res = json.loads(response.read().decode('utf-8'))
        choices = res.get("choices", [])
        return choices[0].get("message", {}).get("content", "") if choices else ""

def call_ollama(conversation_history):
    if not OLLAMA_HOST:
        raise RuntimeError("OLLAMA_HOST not set")
    url = f"{OLLAMA_HOST.rstrip('/')}/api/chat"
    data = {"model": os.environ.get("OLLAMA_MODEL", "llama3"), "messages": conversation_history, "stream": False}
    req = urllib.request.Request(url, data=json.dumps(data).encode('utf-8'),
                                  headers={"Content-Type": "application/json"}, method='POST')
    with urllib.request.urlopen(req, timeout=20) as response:
        res = json.loads(response.read().decode('utf-8'))
        return res.get("message", {}).get("content", "")

ENGINES = [
    ("Puter", call_puter),
    ("OpenRouter", call_openrouter),
    ("Groq", call_groq),
    ("Ollama (local)", call_ollama),
]

def route_to_ai_engines(conversation_history):
    last_error = None
    for name, fn in ENGINES:
        try:
            step(f"[Engine Router] Trying {name}...")
            content = fn(conversation_history)
            if content:
                ok(f"[Engine Router] {name} responded.")
                return content, name
        except Exception as e:
            last_error = e
            warn(f"[Engine Router] {name} failed ({e}). Falling back...")
            continue
    raise RuntimeError(f"All AI engines failed. Last error: {last_error}")

# ─────────────────────────────────────────────────────────────
# MULTI-LANGUAGE SUPPORT: RUNNERS + DEPENDENCY INSTALLERS
# ─────────────────────────────────────────────────────────────
NATIVE_BINARY_HINTS = {
    "gcc": "pkg install -y clang",
    "cc": "pkg install -y clang",
    "clang": "pkg install -y clang",
    "g++": "pkg install -y clang",
    "go": "pkg install -y golang",
    "node": "pkg install -y nodejs",
    "npm": "pkg install -y nodejs",
    "rustc": "pkg install -y rust",
    "cargo": "pkg install -y rust",
    "make": "pkg install -y make",
    "cmake": "pkg install -y cmake",
    "git": "pkg install -y git",
}

# extension -> function(file_path) -> shell command string to compile+run
def _py_runner(path):
    return f"python3 {path}"

def _js_runner(path):
    return f"node {path}"

def _go_runner(path):
    return f"go run {path}"

def _rust_runner(path):
    binary = os.path.splitext(path)[0]
    return f"rustc {path} -o {binary} && ./{binary}"

def _c_runner(path):
    binary = os.path.splitext(path)[0]
    return f"gcc {path} -o {binary} && ./{binary}"

def _cpp_runner(path):
    binary = os.path.splitext(path)[0]
    return f"g++ {path} -o {binary} && ./{binary}"

def _sh_runner(path):
    return f"bash {path}"

LANGUAGE_RUNNERS = {
    ".py": _py_runner,
    ".js": _js_runner,
    ".go": _go_runner,
    ".rs": _rust_runner,
    ".c": _c_runner,
    ".cpp": _cpp_runner,
    ".cc": _cpp_runner,
    ".sh": _sh_runner,
}

LANGUAGE_REQUIRED_BINARY = {
    ".py": "python3",
    ".js": "node",
    ".go": "go",
    ".rs": "rustc",
    ".c": "gcc",
    ".cpp": "g++",
    ".cc": "g++",
    ".sh": "bash",
}

def build_run_command(file_target):
    """Given a file path, return the shell command to compile/execute it."""
    ext = os.path.splitext(file_target)[1].lower()
    runner = LANGUAGE_RUNNERS.get(ext)
    if runner:
        return runner(file_target)
    return None

def auto_install_python_deps(code_content):
    py_imports = re.findall(r"^\s*(?:import|from)\s+([a-zA-Z0-9_]+)", code_content, re.MULTILINE)
    std_libs = {'sys', 'os', 'json', 'urllib', 're', 'subprocess', 'time', 'math',
                'random', 'datetime', 'sqlite3', 'shutil', 'importlib'}
    for imp in set(py_imports):
        if imp in std_libs:
            continue
        spec = importlib.util.find_spec(imp)
        if spec is None:
            step(f"[Dependency Doctor] Installing python package '{imp}'...")
            subprocess.run([sys.executable, "-m", "pip", "install", imp],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def auto_install_js_deps(code_content):
    reqs = re.findall(r"require\(['\"]([a-zA-Z0-9_\-@/]+)['\"]\)", code_content)
    imports = re.findall(r"import\s+.*?from\s+['\"]([a-zA-Z0-9_\-@/]+)['\"]", code_content)
    modules = set(reqs + imports)
    node_builtins = {'fs', 'path', 'http', 'https', 'os', 'crypto', 'util', 'events',
                      'stream', 'child_process', 'url', 'querystring'}
    for mod in modules:
        base_mod = mod.split('/')[0]
        if base_mod in node_builtins or mod.startswith('.'):
            continue
        step(f"[Dependency Doctor] Installing npm package '{mod}'...")
        subprocess.run(["npm", "install", mod], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def auto_install_go_deps():
    if not os.path.exists("go.mod"):
        step("[Dependency Doctor] Initializing go.mod...")
        subprocess.run(["go", "mod", "init", "ai_agent_module"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    step("[Dependency Doctor] Running 'go mod tidy' to resolve imports...")
    subprocess.run(["go", "mod", "tidy"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def auto_install_dependencies(code_content, file_target=""):
    ext = os.path.splitext(file_target)[1].lower()
    if ext == ".js":
        auto_install_js_deps(code_content)
    elif ext == ".go":
        auto_install_go_deps()
    elif ext in (".py", ""):
        auto_install_python_deps(code_content)
    # Rust/C/C++: no package-level auto-install (single-file compile); handled via binary checks

def ensure_native_binary(binary_name):
    if shutil.which(binary_name):
        return True
    install_cmd = NATIVE_BINARY_HINTS.get(binary_name)
    if not install_cmd:
        return False
    step(f"[Dependency Doctor] '{binary_name}' missing — running: {install_cmd}")
    result = subprocess.run(install_cmd, shell=True, capture_output=True, text=True, timeout=120)
    return result.returncode == 0 and shutil.which(binary_name)

def ensure_toolchain_for_file(file_target):
    ext = os.path.splitext(file_target)[1].lower()
    required = LANGUAGE_REQUIRED_BINARY.get(ext)
    if required:
        ensure_native_binary(required)

# ─────────────────────────────────────────────────────────────
# ERROR CLASSIFIER — precision self-healing (multi-language)
# ─────────────────────────────────────────────────────────────
def classify_error(stderr_text):
    if not stderr_text:
        return "unknown"
    s = stderr_text.lower()
    if "no such file or directory" in s and any(b in s for b in ("gcc", "clang", "cc1", "g++")):
        return "missing_compiler_toolchain"
    if "modulenotfounderror" in s or "importerror" in s:
        return "missing_python_module"
    if "cannot find module" in s or "err_module_not_found" in s:
        return "missing_node_module"
    if "cannot find package" in s or "no required module provides package" in s:
        return "missing_go_package"
    if "error[e" in s and "rustc" in s:
        return "rust_compile_error"
    if "syntaxerror" in s:
        return "syntax_error"
    if "permission denied" in s:
        return "permission_error"
    if "command not found" in s:
        return "missing_binary"
    if "undefined reference" in s or "ld:" in s:
        return "linker_error"
    if "segmentation fault" in s:
        return "segfault"
    return "runtime_error"

# ─────────────────────────────────────────────────────────────
# SANDBOXED EXECUTION + SELF-HEALING
# ─────────────────────────────────────────────────────────────
def run_command_with_feedback(cmd, prompt, auto_accept=False, attempt_count=1):
    if attempt_count > 3:
        fail("[Crash Guard] Self-healing failed after 3 attempts. Manual review needed.")
        return False

    file_target = "Command"
    file_match = re.search(r"cat\s+<<\s*['\"]?EOF['\"]?\s*>\s*(.*?)\n", cmd)
    if file_match:
        file_target = file_match.group(1).strip()

    if not auto_accept:
        confirm = input(f"\n{C.BOLD}👉 Create/Run '{file_target}'? (y/n): {C.RESET}").strip().lower()
        if confirm != 'y':
            dim("⏭️  Skipped.")
            return True

    code_match = re.search(r"cat\s+<<\s*['\"]?EOF['\"]?\s*>\s*.*?\n(.*?)\nEOF", cmd, re.DOTALL)
    code_body = code_match.group(1) if code_match else ""

    ensure_toolchain_for_file(file_target)
    auto_install_dependencies(code_body, file_target)

    dir_name = os.path.dirname(file_target)
    if dir_name and not os.path.exists(dir_name):
        os.makedirs(dir_name, exist_ok=True)

    check_resources_safeguard()

    # Write the file first (heredoc portion of cmd)
    step(f"Writing {file_target}...")
    write_result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15)
    if write_result.returncode != 0:
        error_type = classify_error(write_result.stderr)
        fail(f"Could not write {file_target} [{error_type}]")
        dim(write_result.stderr.strip()[:800])
        return False

    # Determine run/compile command based on file extension
    run_cmd = build_run_command(file_target)
    if not run_cmd:
        ok(f"{file_target} created (no runner defined for this file type).")
        return True

    step(f"Executing {file_target} → `{run_cmd}`")
    try:
        result = subprocess.run(run_cmd, shell=True, capture_output=True, text=True, timeout=20)
        if result.returncode == 0:
            ok(f"{file_target} executed successfully.")
            if result.stdout:
                print(f"{C.WHITE}{result.stdout}{C.RESET}")
            return True
        else:
            error_type = classify_error(result.stderr)
            fail(f"{file_target} failed [{error_type}]")
            dim(result.stderr.strip()[:800])
            step(f"[Self-Healing] Attempt {attempt_count}/3 — correcting ({error_type})...")
            feedback_prompt = (
                f"Your generated code for '{file_target}' failed.\n"
                f"ERROR CATEGORY: {error_type}\n"
                f"ERROR TRACE:\n{result.stderr}\n"
                f"Please fix the code and output ONLY the corrected 'cat << \\'EOF\\' > filename' block "
                f"(same language/extension: {os.path.splitext(file_target)[1]})."
            )
            ask_ai_direct(feedback_prompt, auto_accept=auto_accept, attempt_count=attempt_count + 1)
            return False
    except subprocess.TimeoutExpired:
        fail("[Timeout Detector] Process hung (possible infinite loop).")
        feedback_prompt = f"The code in '{file_target}' timed out. Rewrite it cleanly to avoid infinite loops."
        ask_ai_direct(feedback_prompt, auto_accept=auto_accept, attempt_count=attempt_count + 1)
        return False
    except Exception as e:
        fail(f"Execution exception: {e}")
        return False

def get_offline_solution(prompt):
    if "hardware" in prompt.lower() or "storage" in prompt.lower():
        return (
            "cat << 'EOF' > hardware_check.py\n"
            "import os, sys, shutil\n"
            "print('--- OFFLINE HARDWARE METRICS ---')\n"
            "total, used, free = shutil.disk_usage('/')\n"
            "print(f'Storage: {free / 2**30:.2f} GB available of {total / 2**30:.2f} GB')\n"
            "print(f'Platform: {sys.platform}')\n"
            "EOF"
        )
    return None

# ─────────────────────────────────────────────────────────────
# AI DISPATCH
# ─────────────────────────────────────────────────────────────
def ask_ai_direct(prompt, auto_accept=False, attempt_count=1):
    system_instruction = (
        "Role: Expert Autonomous Multi-Language System Debugger. Env: Termux.\n"
        "Supported languages: Python (.py), JavaScript (.js), Go (.go), Rust (.rs), C (.c), C++ (.cpp), Bash (.sh).\n"
        "1. Strictly no conversational text. Output raw code execution block directly.\n"
        "2. If given an ERROR TRACE / ERROR CATEGORY, fix the issue immediately, keeping the same file extension/language.\n"
        "3. Output ONLY 'cat << \\'EOF\\' > filename.ext' blocks — choose filename.ext matching the requested language.\n"
        "4. Do not include a separate run command inside the block; the agent runs the file automatically based on its extension."
    )
    conversation_history = [{"role": "system", "content": system_instruction}]
    conversation_history.extend(get_recent_context())
    conversation_history.append({"role": "user", "content": prompt})

    try:
        ai_message, engine_used = route_to_ai_engines(conversation_history)
        save_recent_context(prompt, ai_message)
        save_to_cache(prompt, ai_message)

        hdr(f"AI Engine Response  [{engine_used}]")
        print(ai_message)
        dim("-" * 44)

        execute_generated_commands(ai_message, prompt, auto_accept, attempt_count)
    except Exception as e:
        fail(f"All engines unavailable: {e}")
        offline_cmd = get_offline_solution(prompt)
        if offline_cmd:
            info("[Offline Fallback] Using local static template.")
            execute_generated_commands(offline_cmd, prompt, auto_accept, attempt_count)
        else:
            warn("No offline template matches this request. Nothing executed.")

def execute_generated_commands(response_text, prompt, auto_accept=False, attempt_count=1):
    pattern = r"(cat\s+<<\s*['\"]?EOF['\"]?.*?EOF)"
    matches = re.findall(pattern, response_text, re.DOTALL)
    if not matches:
        return
    for cmd in matches:
        success = run_command_with_feedback(cmd, prompt, auto_accept, attempt_count)
        if not success:
            break

def check_and_read_local_files(prompt):
    words = prompt.split()
    for word in words:
        if os.path.isfile(word):
            try:
                with open(word, 'r') as f:
                    file_content = f.read()
                compressed_content = compress_code_for_tokens(file_content)
                info(f"[Optimizer] Loaded local file: '{word}'")
                return f"\n--- FILE: {word} ---\n{compressed_content}\n---\nUser Query: {prompt}"
            except Exception:
                pass
    return prompt

# ─────────────────────────────────────────────────────────────
# ENTRYPOINT
# ─────────────────────────────────────────────────────────────
def ask_ai(prompt):
    if not prompt:
        print("Usage: ai <task>  |  ai --run <task>  |  ai -y <task>")
        return

    auto_accept = False
    if prompt.startswith("--run "):
        auto_accept = True
        prompt = prompt[6:]
    elif prompt.startswith("-y "):
        auto_accept = True
        prompt = prompt[3:]

    if prompt.strip().lower() in ["clear memory", "reset context", "new session"]:
        if os.path.exists(CONTEXT_FILE):
            os.remove(CONTEXT_FILE)
        ok("Session memory wiped clean!")
        return

    processed_prompt = check_and_read_local_files(prompt)
    workspace_map = scan_and_index_workspace()
    auto_context = auto_detect_context_files(prompt, workspace_map)
    if auto_context:
        processed_prompt += auto_context

    processed_prompt = augment_prompt_with_live_search(processed_prompt)
    processed_prompt += get_deep_system_telemetry()

    if not auto_accept:
        cached_reply = get_cached_response(processed_prompt)
        if cached_reply:
            info("[Cache] Token-saving cached response found.")
            hdr("AI Engine Response  [cache]")
            print(cached_reply)
            dim("-" * 44)
            execute_generated_commands(cached_reply, processed_prompt, auto_accept)
            return

    hdr("Mapping workspace & routing request...")
    ask_ai_direct(processed_prompt, auto_accept)

if __name__ == "__main__":
    prompt_text = " ".join(sys.argv[1:])
    ask_ai(prompt_text)
