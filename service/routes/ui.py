"""Server-rendered CodeMirror converter interface."""

import json
from typing import Any


async def handle(send: Any, language: str) -> None:
    encoded = ui_html(language).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"server", b"VIETOPS Server"),
                (b"x-powered-by", b"ASP.NET"),
                (b"content-language", language.encode("ascii")),
                (b"content-type", b"text/html; charset=utf-8"),
                (
                    b"content-security-policy",
                    b"default-src 'none'; script-src 'unsafe-inline' https://cdnjs.cloudflare.com; style-src 'unsafe-inline' https://cdnjs.cloudflare.com; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors https://vietops.com",
                ),
                (b"x-content-type-options", b"nosniff"),
                (b"content-length", str(len(encoded)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": encoded})


def ui_html(language: str) -> str:
    title = (
        "Python Code Converter" if language == "en" else "Công cụ chuyển đổi mã Python"
    )
    description = (
        "Edit Python in the code editor, then transpile it to JavaScript or a py2many target."
        if language == "en"
        else "Nhập mã trong editor rồi chuyển Python sang JavaScript hoặc các ngôn ngữ py2many hỗ trợ."
    )
    convert_label = "Convert code" if language == "en" else "Chuyển đổi mã"
    format_label = "Format Python" if language == "en" else "Định dạng Python"
    source_label = "Python source code" if language == "en" else "Mã nguồn Python"
    target_label = "Output language" if language == "en" else "Ngôn ngữ đích"
    result_label = "Converted code" if language == "en" else "Mã sau chuyển đổi"
    history_link_label = "View history" if language == "en" else "Xem lịch sử dịch mã"
    session_loading = (
        "Checking VietOps sign-in…"
        if language == "en"
        else "Đang kiểm tra đăng nhập VietOps…"
    )
    history_title = "Conversion history" if language == "en" else "Lịch sử chuyển đổi"
    history_access_message = (
        "Sign in through the VietOps portal to view your account history."
        if language == "en"
        else "Đăng nhập qua cổng VietOps để xem lịch sử của tài khoản."
    )
    history_notice = (
        "Saved in this browser only, separately for each VietOps account. Up to 20 recent conversions."
        if language == "en"
        else "Lưu trên trình duyệt này, tách theo từng tài khoản VietOps; giữ tối đa 20 lần chuyển gần nhất."
    )
    clear_history_label = "Clear history" if language == "en" else "Xóa lịch sử"
    ui_text = {
        "loginRequired": (
            "Sign in to VietOps and reopen this tool from the portal."
            if language == "en"
            else "Hãy đăng nhập VietOps rồi mở lại công cụ từ cổng VietOps."
        ),
        "historyEmpty": (
            "No conversions yet." if language == "en" else "Chưa có lần chuyển đổi nào."
        ),
        "historyLoadError": (
            "Could not read local history. Clear it to start a new history."
            if language == "en"
            else "Không đọc được lịch sử trên trình duyệt. Hãy xóa lịch sử để bắt đầu lại."
        ),
        "historySaveError": (
            "Conversion succeeded, but the history could not be saved:"
            if language == "en"
            else "Đã chuyển đổi nhưng không lưu được lịch sử:"
        ),
        "historySaved": (
            "Conversion completed and saved to history."
            if language == "en"
            else "Đã chuyển đổi và lưu vào lịch sử."
        ),
        "historyCleared": "History cleared." if language == "en" else "Đã xóa lịch sử.",
        "clearConfirm": (
            "Clear all conversion history for this account in this browser?"
            if language == "en"
            else "Xóa toàn bộ lịch sử chuyển đổi của tài khoản này trên trình duyệt?"
        ),
        "load": "Load" if language == "en" else "Mở lại",
        "delete": "Delete" if language == "en" else "Xóa",
        "loginLink": "Open VietOps" if language == "en" else "Mở VietOps",
        "sessionPrefix": "Signed in as" if language == "en" else "Đang đăng nhập với",
        "recorded": "Converted" if language == "en" else "Đã chuyển",
        "formatChanged": (
            "The editor changed while formatting. Run formatting again."
            if language == "en"
            else "Mã trong editor đã thay đổi khi đang định dạng. Hãy chạy lại."
        ),
    }
    return f"""<!doctype html>
<html lang="{language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.css">
  <style>
    :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
    body {{ max-width: 900px; margin: 0 auto; padding: 24px; }}
    h1 {{ font-size: 1.5rem; }}
    p, label {{ line-height: 1.5; }}
    textarea, select {{ box-sizing: border-box; width: 100%; margin: 8px 0 16px; padding: 12px; border: 1px solid #8886; border-radius: 8px; font: 14px/1.5 ui-monospace, monospace; }}
    .CodeMirror {{ height: 340px; margin: 8px 0 16px; border: 1px solid #8886; border-radius: 8px; font: 14px/1.25 ui-monospace, monospace; }}
    .CodeMirror-lines {{ cursor: text; }}
    .CodeMirror-cursor {{ width: 1.5px !important; border: 0; background: #2563eb; }}
    .CodeMirror-focused {{ outline: 2px solid #2563eb; outline-offset: 2px; }}
    .CodeMirror-gutters {{ border-right: 1px solid #8886; }}
    .CodeMirror pre.CodeMirror-line {{ min-height: 0; padding: 0 0 0 8px; }}
    @media (prefers-color-scheme: dark) {{
      .CodeMirror, .CodeMirror-gutters {{ background: #17191f; color: #e6e8ef; }}
      .CodeMirror-gutters {{ border-color: #3a3d46; }}
      .CodeMirror-cursor {{ background: #93c5fd; }}
      .CodeMirror-focused {{ outline-color: #93c5fd; }}
    }}
    button {{ padding: 10px 16px; border: 0; border-radius: 8px; cursor: pointer; font-weight: 600; }}
    button:disabled {{ cursor: wait; opacity: .65; }}
    #result {{ min-height: 80px; padding: 12px; border-radius: 8px; background: #8882; white-space: pre-wrap; overflow-wrap: anywhere; }}
    #message {{ min-height: 1.5em; }}
    #session-status, #history-panel {{ padding: 12px; border: 1px solid #8886; border-radius: 8px; }}
    nav {{ margin: 16px 0; }}
    nav a {{ display: inline-block; padding: 8px 12px; border: 1px solid #8886; border-radius: 8px; }}
    #history-panel {{ scroll-margin-top: 16px; }}
    #history-list {{ padding-left: 24px; }}
    .history-item {{ margin: 12px 0; }}
    .history-preview {{ white-space: pre-wrap; overflow-wrap: anywhere; }}
    .history-item button {{ margin: 4px 8px 4px 0; }}
  </style>
</head>
<body>
  <main>
    <h1>{title}</h1>
    <p>{description}</p>
    <p id="session-status" role="status" aria-live="polite">{session_loading}</p>
    <nav aria-label="{history_title}"><a href="#history-panel">{history_link_label}</a></nav>
    <form id="convert-form">
      <label for="source">{source_label}</label>
      <textarea id="source" spellcheck="false">name = "VietOps"
print(name)</textarea>
      <label for="target">{target_label}</label>
      <select id="target" disabled>
        <option value="js">JavaScript (basic)</option>
        <optgroup label="py2many">
          <option value="cpp">C++</option>
          <option value="rust">Rust</option>
          <option value="go">Go (beta)</option>
          <option value="julia">Julia (beta)</option>
          <option value="kotlin">Kotlin (beta)</option>
          <option value="nim">Nim (beta)</option>
          <option value="dart">Dart (beta)</option>
          <option value="dlang">D (beta)</option>
          <option value="vlang">V (beta)</option>
        </optgroup>
        <optgroup label="Experimental / limited py2many targets">
          <option value="lean">Lean (proof of concept)</option>
          <option value="mojo">Mojo (experimental)</option>
          <option value="zig">Zig (experimental)</option>
          <option value="smt">SMT (limited)</option>
        </optgroup>
      </select>
      <button id="format-code" type="button" disabled>{format_label}</button>
      <button id="submit" type="submit" disabled>{convert_label}</button>
    </form>
    <p id="message" role="status" aria-live="polite"></p>
    <h2>{result_label}</h2>
    <pre id="result"><code></code></pre>
    <section id="history-panel" aria-labelledby="history-title">
      <h2 id="history-title">{history_title}</h2>
      <p>{history_notice}</p>
      <p id="history-access" role="status">{history_access_message}</p>
      <div id="history-content" hidden>
      <p id="history-message" role="status" aria-live="polite"></p>
      <button id="clear-history" type="button">{clear_history_label}</button>
      <ol id="history-list"></ol>
      </div>
    </section>
  </main>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/codemirror.min.js"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/codemirror/5.65.16/mode/python/python.min.js"></script>
  <script>
    const form = document.getElementById('convert-form');
    const button = document.getElementById('submit');
    const formatButton = document.getElementById('format-code');
    const message = document.getElementById('message');
    const result = document.querySelector('#result code');
    const sourceField = document.getElementById('source');
    const targetField = document.getElementById('target');
    const supportedTargets = new Set(Array.from(targetField.options, option => option.value));
    const sessionStatus = document.getElementById('session-status');
    const historyAccess = document.getElementById('history-access');
    const historyContent = document.getElementById('history-content');
    const historyMessage = document.getElementById('history-message');
    const historyList = document.getElementById('history-list');
    const uiText = {json.dumps(ui_text, ensure_ascii=False)};
    const editor = window.CodeMirror
      ? CodeMirror.fromTextArea(sourceField, {{
          mode: 'python',
          lineNumbers: true,
          indentUnit: 4,
          tabSize: 4,
          indentWithTabs: false,
          lineWrapping: true,
          cursorHeight: 0.8,
          cursorBlinkRate: 530
        }})
      : null;
    if (editor) {{
      editor.getWrapperElement().setAttribute('role', 'textbox');
      editor.getWrapperElement().setAttribute('aria-label', {json.dumps(source_label, ensure_ascii=False)});
      editor.getWrapperElement().setAttribute('aria-multiline', 'true');
    }}
    const basePath = location.pathname.endsWith('/') ? location.pathname : location.pathname + '/';
    let historyKey = null;
    let historyItems = [];
    let historyReady = false;

    function setSessionAccess(enabled) {{
      targetField.disabled = !enabled;
      button.disabled = !enabled;
      formatButton.disabled = !enabled;
    }}

    function persistHistory(items) {{
      if (!historyKey || !historyReady) {{
        throw new Error(uiText.historyLoadError);
      }}
      const next = items.slice(0, 20);
      localStorage.setItem(historyKey, JSON.stringify(next));
      historyItems = next;
      renderHistory();
    }}

    function renderHistory() {{
      historyList.replaceChildren();
      if (!historyItems.length) {{
        const empty = document.createElement('li');
        empty.textContent = uiText.historyEmpty;
        historyList.appendChild(empty);
        return;
      }}
      historyItems.forEach((entry, index) => {{
        const item = document.createElement('li');
        item.className = 'history-item';
        const title = document.createElement('strong');
        title.textContent = `${{uiText.recorded}} ${{entry.target.toUpperCase()}} · ${{new Date(entry.createdAt).toLocaleString()}}`;
        const preview = document.createElement('pre');
        preview.className = 'history-preview';
        preview.textContent = entry.source.slice(0, 240);
        const loadButton = document.createElement('button');
        loadButton.type = 'button';
        loadButton.textContent = uiText.load;
        loadButton.addEventListener('click', () => {{
          if (editor) {{
            editor.setValue(entry.source);
          }} else {{
            sourceField.value = entry.source;
          }}
          targetField.value = entry.target;
          result.textContent = entry.output;
          message.textContent = '';
        }});
        const deleteButton = document.createElement('button');
        deleteButton.type = 'button';
        deleteButton.textContent = uiText.delete;
        deleteButton.addEventListener('click', () => {{
          try {{
            persistHistory(historyItems.filter((_, itemIndex) => itemIndex !== index));
            historyMessage.textContent = '';
          }} catch (error) {{
            historyMessage.textContent = error instanceof Error ? error.message : String(error);
          }}
        }});
        item.append(title, preview, loadButton, deleteButton);
        historyList.appendChild(item);
      }});
    }}

    async function initializeSession() {{
      setSessionAccess(false);
      try {{
        const response = await fetch(basePath + 'api/session', {{
          headers: {{ 'X-Lang': document.documentElement.lang }},
          cache: 'no-store'
        }});
        const data = await response.json();
        if (!response.ok || data.status !== 'ok' || !data.user || !data.user.id) {{
          throw new Error(data.summary || uiText.loginRequired);
        }}
        const user = data.user;
        const displayName = user.name || user.email || user.id;
        sessionStatus.textContent = `${{uiText.sessionPrefix}} ${{displayName}}${{user.role ? ` (${{user.role}})` : ''}}`;
        historyKey = 'vietops-code-converter:history:' + encodeURIComponent(user.id);
        historyAccess.hidden = true;
        historyContent.hidden = false;
        try {{
          const stored = localStorage.getItem(historyKey);
          const parsed = stored === null ? [] : JSON.parse(stored);
          if (!Array.isArray(parsed) || parsed.some((entry) =>
            !entry || typeof entry.id !== 'string' || typeof entry.source !== 'string' ||
            typeof entry.target !== 'string' || !supportedTargets.has(entry.target) ||
            typeof entry.output !== 'string' ||
            !Number.isFinite(entry.createdAt)
          )) {{
            throw new Error(uiText.historyLoadError);
          }}
          historyItems = parsed.slice(0, 20);
          historyReady = true;
          renderHistory();
        }} catch (error) {{
          historyReady = false;
          historyMessage.textContent = `${{uiText.historyLoadError}} ${{error instanceof Error ? error.message : String(error)}}`;
        }}
        setSessionAccess(true);
      }} catch (error) {{
        sessionStatus.replaceChildren();
        sessionStatus.append(document.createTextNode(uiText.loginRequired + ' '));
        const loginLink = document.createElement('a');
        loginLink.href = 'https://vietops.com';
        loginLink.target = '_blank';
        loginLink.rel = 'noopener noreferrer';
        loginLink.textContent = uiText.loginLink;
        sessionStatus.appendChild(loginLink);
        sessionStatus.setAttribute('aria-label', error instanceof Error ? error.message : String(error));
      }}
    }}

    document.getElementById('clear-history').addEventListener('click', () => {{
      if (!window.confirm(uiText.clearConfirm) || !historyKey) {{
        return;
      }}
      try {{
        localStorage.removeItem(historyKey);
        historyItems = [];
        historyReady = true;
        renderHistory();
        historyMessage.textContent = uiText.historyCleared;
      }} catch (error) {{
        historyMessage.textContent = error instanceof Error ? error.message : String(error);
      }}
    }});

    formatButton.addEventListener('click', async () => {{
      if (!historyKey) {{
        return;
      }}
      formatButton.disabled = true;
      message.textContent = '';
      try {{
        const source = editor ? editor.getValue() : sourceField.value;
        const response = await fetch(basePath + 'api/format', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'X-Lang': document.documentElement.lang }},
          body: JSON.stringify({{ action: 'format', input: {{ code: source }} }})
        }});
        const data = await response.json();
        if (!response.ok || data.status !== 'ok') {{
          throw new Error(data.summary || 'Formatting failed');
        }}
        const currentSource = editor ? editor.getValue() : sourceField.value;
        if (currentSource !== source) {{
          throw new Error(uiText.formatChanged);
        }}
        if (editor) {{
          const end = editor.posFromIndex(editor.getValue().length);
          editor.replaceRange(data.output.code, editor.posFromIndex(0), end, 'format');
          editor.focus();
          editor.setCursor(editor.posFromIndex(data.output.code.length));
        }} else {{
          sourceField.value = data.output.code;
          sourceField.focus();
          sourceField.setSelectionRange(sourceField.value.length, sourceField.value.length);
        }}
        message.textContent = data.summary;
      }} catch (error) {{
        message.textContent = error instanceof Error ? error.message : String(error);
      }} finally {{
        formatButton.disabled = !historyKey;
      }}
    }});

    form.addEventListener('submit', async (event) => {{
      event.preventDefault();
      button.disabled = true;
      message.textContent = '';
      result.textContent = '';
      try {{
        const response = await fetch(basePath + 'api/convert', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'X-Lang': document.documentElement.lang }},
          body: JSON.stringify({{
            action: 'convert',
            input: {{
              code: editor ? editor.getValue() : sourceField.value,
              target: document.getElementById('target').value
            }}
          }})
        }});
        const data = await response.json();
        if (!response.ok || data.status !== 'ok') {{
          throw new Error(data.summary || 'Conversion failed');
        }}
        result.textContent = data.output.code;
        const entry = {{
          id: `${{Date.now()}}-${{Math.random().toString(36).slice(2)}}`,
          createdAt: Date.now(),
          source: editor ? editor.getValue() : sourceField.value,
          target: targetField.value,
          output: data.output.code
        }};
        try {{
          persistHistory([entry, ...historyItems]);
          historyMessage.textContent = '';
          message.textContent = uiText.historySaved;
        }} catch (error) {{
          message.textContent = `${{uiText.historySaveError}} ${{error instanceof Error ? error.message : String(error)}}`;
        }}
      }} catch (error) {{
        message.textContent = error instanceof Error ? error.message : String(error);
      }} finally {{
        button.disabled = !historyKey;
      }}
    }});
    initializeSession();
  </script>
</body>
</html>"""
