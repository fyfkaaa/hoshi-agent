const THEME_KEY = "hoshi_web_theme_v2";

const THREADS = {
  chat: [
    { id: "c1", title: "правка worker и think-панели", folder: "общий чат" },
    { id: "c2", title: "arch wiki + tauri webview", folder: "общий чат" },
  ],
  code: [
    { id: "k1", title: "подсветка highlight.js в main.js", folder: "Hoshi-VibeCodeTest" },
    { id: "k2", title: "local_tools в режиме чата", folder: "Hoshi-VibeCodeTest" },
  ],
};

const INITIAL_DEMO_TURNS = {
  chat: {
    title: "правка worker и think-панели",
    user: "открой arch wiki по tauri webview и покажи пример вызова из python",
    thoughtLabel: "Мысли (раскрыть)",
    thought:
      "1. browser_open('https://wiki.archlinux.org/title/Tauri')\n2. Вызываю tauri WebView через IPC bridge в backend/worker.py.\n3. Подготовлю короткий сниппет без лишней воды.",
    meta: "gemini-4-hydrogen · 1.1с",
    reply:
      "Окно `hoshi-browser` уже умеет открывать страницу напрямую, а при авторизации можно забрать управление кнопкой **браузер** сверху.",
    code: [
      { cls: "text-[var(--syn-kw)]", text: "def " },
      { cls: "text-[var(--syn-fn)]", text: "_tauri_browser_call" },
      { cls: "", text: "(op: str, args: dict) -> dict:\n    " },
      { cls: "text-[var(--syn-com)]", text: "# синхронный RPC в Tauri через stdout/stdin" },
      { cls: "", text: "\n    _write_line({\"browser_cmd\": {\"op\": op, \"args\": args}})\n    " },
      { cls: "text-[var(--syn-kw)]", text: "return " },
      { cls: "", text: "wait_browser_result(timeout=" },
      { cls: "text-[var(--syn-num)]", text: "25.0" },
      { cls: "", text: ")" },
    ],
  },
  code: {
    title: "подсветка highlight.js в main.js",
    user: "вынеси local_tools для обоих режимов в backend/app.py",
    thoughtLabel: "Мысли (4 шага)",
    thought:
      "read_file('backend/app.py', 290, 310)\nread_file('backend/code_tools.py', 1, 90)\nУбираю проверку chat_mode == 'code' в _assemble_tools и обновляю _execute_tool.",
    meta: "deepseek-v4-pro · 1.4с",
    reply:
      "Обновил `_assemble_tools` в `backend/app.py`: теперь `list_files`, `read_file`, `write_file`, `edit_file`, `grep_files` и `run_command` доступны и в `чат`, и в `код`.",
    code: [
      { cls: "text-[var(--syn-kw)]", text: "def " },
      { cls: "text-[var(--syn-fn)]", text: "_assemble_tools" },
      { cls: "", text: "(chat_mode: str, workspace_path: str | None):\n    tools = list(CORE_TOOLS)\n    " },
      { cls: "text-[var(--syn-kw)]", text: "if " },
      { cls: "", text: "github_enabled():\n        tools.extend(GITHUB_TOOLS)\n    tools.extend(LOCAL_TOOLS)  " },
      { cls: "text-[var(--syn-com)]", text: "# работает везде" },
      { cls: "", text: "\n    " },
      { cls: "text-[var(--syn-kw)]", text: "return " },
      { cls: "", text: "tools, ext_dispatch" },
    ],
  },
};

const CAPABILITIES = [
  {
    idx: "01",
    cat: "workspace",
    title: "файлы и shell-команды в обоих режимах",
    path: "backend/code_tools.py",
    desc: "LOCAL_TOOLS (list_files, read_file, write_file, edit_file, grep_files, run_command) с привязкой к папке проекта или $HOME.",
  },
  {
    idx: "02",
    cat: "workspace",
    title: "разделение чатов и привязка папок",
    path: "src/main.js",
    desc: "независимые ленты для режимов «чат» и «код», проекты по каталогам (workspacePath) и моментальное переключение.",
  },
  {
    idx: "03",
    cat: "browser",
    title: "личный tauri webview-браузер",
    path: "src-tauri/src/browser.rs",
    desc: "отдельное окно браузера hoshi с профилем сессии в ~/.local/share/hoshi/tauri_browser, уводом в фон и перехватом управления рукой.",
  },
  {
    idx: "04",
    cat: "browser",
    title: "навигация и чтение dom для модели",
    path: "backend/browser_tool.py",
    desc: "browser_search, browser_open, browser_read, browser_click, browser_type, browser_scroll, browser_back, browser_takeover + httpx фолбэк.",
  },
  {
    idx: "05",
    cat: "providers",
    title: "gemini и кастомные openai-compatible api",
    path: "backend/providers.py",
    desc: "родной google-genai и любые сторонние endpoint-ы с автопарсингом /models, живым SSE-стримингом и парсингом reasoning effort.",
  },
  {
    idx: "06",
    cat: "providers",
    title: "живой блок think и gfm markdown",
    path: "src/main.js",
    desc: "панель мыслей открывается прямо во время генерации без прыжков скролла; таблицы, списки задач и подсветка highlight.js.",
  },
  {
    idx: "07",
    cat: "extensions",
    title: "@скилы, custom tools, mcp и плагины",
    path: "backend/extensions.py · mcp_client.py",
    desc: "локальные SKILL.md из проекта и ~/.local/share/hoshi/skills, shell-инструменты с шаблонами и подключение MCP по stdio или http.",
  },
  {
    idx: "08",
    cat: "extensions",
    title: "github-коннектор и память до 200 фактов",
    path: "backend/connectors.py · memory.py",
    desc: "чтение репозиториев, кода и issues на github, плюс автоматическое запоминание пользовательских фактов в memory.json.",
  },
];

const SCHEMAS = {
  providers: {
    path: "~/.local/share/hoshi/providers.json",
    code: `{
  "providers": [
    {
      "id": "gemini",
      "kind": "gemini",
      "models": ["gemini-4-hydrogen", "gemini-4-neon"]
    },
    {
      "id": "local-vllm",
      "kind": "openai",
      "baseUrl": "http://127.0.0.1:8080/v1",
      "modelsMeta": [
        { "id": "deepseek-v4", "effortLevels": ["low", "medium", "high"] }
      ]
    }
  ]
}`,
  },
  tools: {
    path: "backend/code_tools.py",
    code: `LOCAL_TOOLS = [
  "list_files",   # дерево каталога относительно workspace или ~
  "read_file",    # постраничное чтение строк
  "write_file",   # запись файла
  "edit_file",    # точечная замена фрагмента
  "grep_files",   # rg с фолбэком на grep
  "run_command"   # bash -lc с таймаутом и возвратом exit code
]`,
  },
  extensions: {
    path: "~/.local/share/hoshi/extensions.json",
    code: `{
  "instructions": "отвечай кратко, по делу, на arch",
  "skills": [{ "name": "audit", "description": "поиск узких мест" }],
  "custom_tools": [{ "name": "disk", "command": "df -h {{path}}" }],
  "mcp_servers": [
    { "name": "fs", "transport": "stdio", "command": "npx", "args": "-y @modelcontextprotocol/server-filesystem ." }
  ]
}`,
  },
  connectors: {
    path: "~/.local/share/hoshi/connectors.json + memory.json",
    code: `// connectors.json (chmod 0600)
{ "github": { "enabled": true, "token": "<GITHUB_TOKEN>", "defaultOwner": "whyfifka" } }

// memory.json (до 200 фактов с дедупликацией)
[{ "id": "mem-...", "text": "шрифт интерфейса: Maple Mono NF" }]`,
  },
};

const COMMANDS = [
  { desc: "dev-сервер фронтенда (vite, порт 1420)", cmd: "npm install && npm run dev" },
  { desc: "запуск десктопного окна tauri v2", cmd: "npm run tauri dev" },
  { desc: "сборка статики в dist/", cmd: "npm run build" },
  { desc: "быстрая проверка rust без полной линковки", cmd: "cargo check --manifest-path src-tauri/Cargo.toml" },
];

async function copyText(text, btn, baseLabel) {
  let ok = false;
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      ok = true;
    } catch {
      ok = false;
    }
  }
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    ta.remove();
  }
  btn.textContent = ok ? "скопировано" : "выдели вручную";
  window.setTimeout(() => {
    btn.textContent = baseLabel;
  }, 1400);
}

function wireRovingTabs(container, selector, onPick) {
  container.addEventListener("keydown", (event) => {
    const items = [...container.querySelectorAll(selector)];
    const cur = items.indexOf(document.activeElement);
    if (cur === -1) return;
    let next = cur;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (cur + 1) % items.length;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (cur - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    else return;
    event.preventDefault();
    items[next].focus();
    onPick(items[next]);
  });
}

function initTheme() {
  const root = document.documentElement;
  const btn = document.getElementById("theme-toggle");
  const mark = document.getElementById("theme-mark");
  const label = document.getElementById("theme-label");

  let saved = "dark";
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === "light" || v === "dark") saved = v;
  } catch {}

  function apply(theme, instant) {
    if (instant) root.classList.add("theme-switching");
    if (theme === "light") {
      root.setAttribute("data-theme", "light");
      btn.setAttribute("aria-pressed", "true");
      mark.textContent = "◑";
      label.textContent = "тёмная";
    } else {
      root.removeAttribute("data-theme");
      btn.setAttribute("aria-pressed", "false");
      mark.textContent = "◐";
      label.textContent = "светлая";
    }
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {}
    if (instant) {
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(() => root.classList.remove("theme-switching"));
      });
    }
  }

  apply(saved, false);
  btn.addEventListener("click", () => {
    apply(root.getAttribute("data-theme") === "light" ? "dark" : "light", true);
  });
}

function initMobileMenu() {
  const btn = document.getElementById("mobile-menu-btn");
  const drawer = document.getElementById("mobile-drawer");
  const closeBtn = document.getElementById("mobile-menu-close");
  const links = [...drawer.querySelectorAll(".mobile-nav-link")];
  let open = false;

  function setOpen(next, restoreFocus) {
    open = next;
    drawer.classList.toggle("hidden", !open);
    btn.setAttribute("aria-expanded", String(open));
    if (open) links[0]?.focus();
    else if (restoreFocus) btn.focus();
  }

  btn.addEventListener("click", () => setOpen(!open, !open));
  closeBtn.addEventListener("click", () => setOpen(false, true));
  for (const link of links) link.addEventListener("click", () => setOpen(false, false));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && open) setOpen(false, true);
  });
}

function initDemoWindow() {
  let mode = "chat";
  let effort = "high";
  let viewState = "populated"; // populated | empty | loading | error
  let thinkOpen = false;
  let browserOpen = false;
  let takeoverActive = false;
  let lastPrompt = "";
  let currentTurn = { ...INITIAL_DEMO_TURNS.chat };

  const modeBtns = [...document.querySelectorAll(".demo-mode-btn")];
  const effortBtns = [...document.querySelectorAll(".effort-chip")];
  const threadsEl = document.getElementById("demo-threads");
  const groupLabelEl = document.getElementById("demo-group-label");
  const chatTitleEl = document.getElementById("demo-chat-title");
  const modeTagEl = document.getElementById("demo-mode-tag");
  const wsPillEl = document.getElementById("demo-workspace-pill");
  const newChatBtn = document.getElementById("demo-new-chat");

  const browserBtn = document.getElementById("demo-browser-toggle");
  const browserPane = document.getElementById("demo-browser-pane");
  const browserTakeoverBtn = document.getElementById("demo-browser-takeover");
  const browserCloseBtn = document.getElementById("demo-browser-close");
  const browserStatusEl = document.getElementById("demo-browser-status");

  const messagesEl = document.getElementById("demo-messages");
  const composerForm = document.getElementById("demo-composer");
  const promptInput = document.getElementById("demo-prompt-input");
  const promptChips = [...document.querySelectorAll(".prompt-chip")];

  function renderHeaderControls() {
    for (const btn of modeBtns) {
      const active = btn.dataset.demoMode === mode;
      btn.setAttribute("aria-pressed", String(active));
      btn.className = [
        "demo-mode-btn min-h-11 md:min-h-[30px] rounded-full px-3 transition-colors",
        active ? "bg-[var(--cta-bg)] text-[var(--cta-ink)] font-bold" : "text-[var(--muted)] hover:text-[var(--ink)]",
      ].join(" ");
    }

    for (const btn of effortBtns) {
      const active = btn.dataset.effort === effort;
      btn.setAttribute("aria-pressed", String(active));
      btn.className = [
        "effort-chip min-h-11 sm:min-h-[30px] rounded-full px-2 transition-colors",
        active ? "hoshi-hanko-solid font-bold" : "text-[var(--muted)] hover:text-[var(--ink)]",
      ].join(" ");
    }

    groupLabelEl.textContent = mode === "code" ? "проект · Hoshi-VibeCodeTest" : "чаты";
    modeTagEl.textContent = mode === "code" ? "код" : "чат";
    wsPillEl.textContent = mode === "code" ? "~/Hoshi-VibeCodeTest" : "без папки";

    threadsEl.innerHTML = "";
    for (const th of THREADS[mode]) {
      const item = document.createElement("button");
      item.type = "button";
      item.className =
        "min-h-11 md:min-h-[36px] w-full rounded-lg px-2.5 py-1.5 text-left text-xs text-[var(--muted)] hover:bg-[var(--surface-2)] hover:text-[var(--ink)] transition-colors truncate";
      item.textContent = th.title;
      item.addEventListener("click", () => {
        currentTurn = { ...INITIAL_DEMO_TURNS[mode], title: th.title };
        viewState = "populated";
        thinkOpen = false;
        renderMessages();
      });
      threadsEl.appendChild(item);
    }
  }

  function renderBrowser() {
    browserPane.classList.toggle("hidden", !browserOpen);
    browserBtn.setAttribute("aria-expanded", String(browserOpen));
    browserTakeoverBtn.setAttribute("aria-pressed", String(takeoverActive));
    browserTakeoverBtn.textContent = takeoverActive ? "отдать модели" : "взять управление";
    browserStatusEl.textContent = takeoverActive
      ? "управление у тебя: можно вручную войти в аккаунт или прокликать страницу в окне tauri webview."
      : "сессия браузера сохраняется в ~/.local/share/hoshi/tauri_browser. сейчас окно управляется инструментом browser_open.";
  }

  function renderMessages() {
    chatTitleEl.textContent = viewState === "empty" ? "новый чат" : currentTurn.title;
    messagesEl.innerHTML = "";

    if (viewState === "empty") {
      const emptyBox = document.createElement("div");
      emptyBox.className = "flex h-full min-h-[260px] flex-col items-center justify-center text-center space-y-4";
      emptyBox.innerHTML = `
        <div class="text-4xl font-bold tracking-[-0.04em] hoshi-wordmark">hoshi</div>
        <p class="max-w-sm text-xs leading-relaxed text-[var(--muted)]">
          пустой чат готов. выбери пресет ниже или отправь своё сообщение. напиши <code class="text-[var(--ink)]">/error</code> чтобы посмотреть обработку ошибки.
        </p>
      `;
      messagesEl.appendChild(emptyBox);
      return;
    }

    // Пользовательское сообщение
    const userWrap = document.createElement("div");
    userWrap.className = "flex justify-end";
    const userBubble = document.createElement("div");
    userBubble.className =
      "max-w-[85%] rounded-2xl border hoshi-hairline bg-[var(--surface-2)] px-4 py-2.5 text-xs leading-relaxed text-[var(--ink)]";
    userBubble.textContent = currentTurn.user;
    userWrap.appendChild(userBubble);
    messagesEl.appendChild(userWrap);

    if (viewState === "loading") {
      const loadBox = document.createElement("div");
      loadBox.className = "space-y-2.5";

      const thinkBtn = document.createElement("button");
      thinkBtn.type = "button";
      thinkBtn.setAttribute("aria-expanded", String(thinkOpen));
      thinkBtn.className =
        "flex min-h-11 w-full items-center justify-between rounded-xl border hoshi-hairline bg-[var(--surface)] px-3.5 text-xs text-[var(--muted)] hover:text-[var(--ink)]";
      thinkBtn.innerHTML = `<span>Думает... (раскрыть во время генерации)</span><span aria-hidden="true">${thinkOpen ? "▾" : "▸"}</span>`;
      thinkBtn.addEventListener("click", () => {
        thinkOpen = !thinkOpen;
        renderMessages();
      });
      loadBox.appendChild(thinkBtn);

      if (thinkOpen) {
        const body = document.createElement("div");
        body.className = "rounded-xl border hoshi-hairline bg-[var(--surface)] px-3.5 py-2.5 text-xs leading-relaxed text-[var(--muted)]";
        body.textContent = `Читаю контекст (${mode === "code" ? "workspace ~/Hoshi-VibeCodeTest" : "общая память"}) и проверяю reasoning effort=${effort}...`;
        loadBox.appendChild(body);
      }

      const pendingText = document.createElement("div");
      pendingText.className = "px-1 text-xs text-[var(--subtle)]";
      pendingText.textContent = "Стрим ответа...";
      loadBox.appendChild(pendingText);

      messagesEl.appendChild(loadBox);
      return;
    }

    if (viewState === "error") {
      const errBox = document.createElement("div");
      errBox.setAttribute("role", "alert");
      errBox.className = "hoshi-error rounded-xl p-4 space-y-2.5 text-xs";

      const title = document.createElement("div");
      title.className = "font-bold";
      title.textContent = "Ошибка запроса (пример обработчика hoshi)";

      const msg = document.createElement("p");
      msg.className = "leading-relaxed";
      msg.textContent = "HTTP 503 от кастомного провайдера. Соединение с worker.py не потеряно, можно повторить запрос без перезапуска.";

      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "hoshi-cta min-h-11 rounded-full px-4 text-xs font-semibold";
      retry.textContent = "повторить";
      retry.addEventListener("click", () => runSimulatedReply(lastPrompt || "повтор запроса", true));

      errBox.append(title, msg, retry);
      messagesEl.appendChild(errBox);
      return;
    }

    // Готовый ответ с раскрываемым блоком think и подсветкой кода
    const assistantWrap = document.createElement("div");
    assistantWrap.className = "space-y-2.5";

    const thinkWrap = document.createElement("div");
    thinkWrap.className = "rounded-xl border hoshi-hairline bg-[var(--surface)] overflow-hidden";

    const thinkBtn = document.createElement("button");
    thinkBtn.type = "button";
    thinkBtn.setAttribute("aria-expanded", String(thinkOpen));
    thinkBtn.className =
      "flex min-h-11 w-full items-center justify-between px-3.5 text-xs text-[var(--muted)] hover:text-[var(--ink)] transition-colors";
    thinkBtn.innerHTML = `<span>${currentTurn.thoughtLabel}</span><span aria-hidden="true">${thinkOpen ? "▾" : "▸"}</span>`;
    thinkBtn.addEventListener("click", () => {
      thinkOpen = !thinkOpen;
      renderMessages();
    });
    thinkWrap.appendChild(thinkBtn);

    if (thinkOpen) {
      const tb = document.createElement("div");
      tb.className = "border-t hoshi-hairline px-3.5 py-2.5 text-xs leading-relaxed text-[var(--muted)] whitespace-pre-wrap";
      tb.textContent = currentTurn.thought;
      thinkWrap.appendChild(tb);
    }

    const meta = document.createElement("div");
    meta.className = "px-1 text-[11px] text-[var(--subtle)]";
    meta.textContent = `${currentTurn.meta} · effort: ${effort}`;

    const text = document.createElement("p");
    text.className = "px-1 text-xs leading-[1.7] text-[var(--ink)]";
    for (const part of currentTurn.reply.split(/(`[^`]+`|\*\*[^*]+\*\*)/g)) {
      if (!part) continue;
      if (part.startsWith("`") && part.endsWith("`")) {
        const code = document.createElement("code");
        code.className = "rounded border hoshi-hairline bg-[var(--surface)] px-1.5 py-0.5 text-[11px]";
        code.textContent = part.slice(1, -1);
        text.appendChild(code);
      } else if (part.startsWith("**") && part.endsWith("**")) {
        const strong = document.createElement("strong");
        strong.className = "font-bold";
        strong.textContent = part.slice(2, -2);
        text.appendChild(strong);
      } else {
        text.appendChild(document.createTextNode(part));
      }
    }

    assistantWrap.append(thinkWrap, meta, text);

    if (currentTurn.code?.length) {
      const codeBox = document.createElement("div");
      codeBox.className = "overflow-hidden rounded-xl border hoshi-surface";

      const head = document.createElement("div");
      head.className = "flex items-center justify-between border-b hoshi-hairline px-3.5 py-1.5 text-[11px] text-[var(--subtle)]";
      head.innerHTML = `<span>python</span>`;
      const cp = document.createElement("button");
      cp.type = "button";
      cp.className = "hoshi-ghost-btn min-h-11 md:min-h-[30px] rounded px-2 text-[11px]";
      cp.textContent = "копировать";
      const plainCode = currentTurn.code.map((t) => t.text).join("");
      cp.addEventListener("click", () => copyText(plainCode, cp, "копировать"));
      head.appendChild(cp);

      const pre = document.createElement("pre");
      pre.className = "overflow-x-auto p-3.5 text-xs leading-[1.6]";
      const codeEl = document.createElement("code");
      for (const tok of currentTurn.code) {
        if (tok.cls) {
          const sp = document.createElement("span");
          sp.className = tok.cls;
          sp.textContent = tok.text;
          codeEl.appendChild(sp);
        } else {
          codeEl.appendChild(document.createTextNode(tok.text));
        }
      }
      pre.appendChild(codeEl);
      codeBox.append(head, pre);
      assistantWrap.appendChild(codeBox);
    }

    messagesEl.appendChild(assistantWrap);
  }

  function runSimulatedReply(text, isRetry = false) {
    lastPrompt = text;
    if (!isRetry && text.trim().startsWith("/error")) {
      currentTurn = { title: "тест ошибки", user: text, thoughtLabel: "", thought: "", meta: "", reply: "", code: [] };
      viewState = "error";
      renderMessages();
      return;
    }
    currentTurn = {
      title: text.slice(0, 32),
      user: text,
      thoughtLabel: "Мысли (раскрыть)",
      thought: `1. Выбрана модель с effort=${effort}.\n2. Подготовлен ответ для режима ${mode}.`,
      meta: `${mode === "code" ? "deepseek-v4-pro" : "gemini-4-hydrogen"} · 0.6с`,
      reply:
        mode === "code"
          ? `Выполнено в папке ~/Hoshi-VibeCodeTest с effort=${effort}: проверены файлы, блок «Мысли» был доступен с первых токенов.`
          : `Готово (${effort}): блок «Мысли» открывался во время думанья, а история сохранена отдельно от ветки «код».`,
      code: INITIAL_DEMO_TURNS[mode].code,
    };
    viewState = "loading";
    renderMessages();
    window.setTimeout(() => {
      if (viewState === "loading") {
        viewState = "populated";
        renderMessages();
      }
    }, 320);
  }

  for (const btn of modeBtns) {
    btn.addEventListener("click", () => {
      mode = btn.dataset.demoMode;
      currentTurn = { ...INITIAL_DEMO_TURNS[mode] };
      viewState = "populated";
      thinkOpen = false;
      renderHeaderControls();
      renderMessages();
    });
  }

  for (const btn of effortBtns) {
    btn.addEventListener("click", () => {
      effort = btn.dataset.effort;
      renderHeaderControls();
      renderMessages();
    });
  }

  newChatBtn.addEventListener("click", () => {
    viewState = "empty";
    thinkOpen = false;
    renderMessages();
  });

  browserBtn.addEventListener("click", () => {
    browserOpen = !browserOpen;
    renderBrowser();
  });

  browserCloseBtn.addEventListener("click", () => {
    browserOpen = false;
    renderBrowser();
    browserBtn.focus();
  });

  browserTakeoverBtn.addEventListener("click", () => {
    takeoverActive = !takeoverActive;
    renderBrowser();
  });

  for (const chip of promptChips) {
    chip.addEventListener("click", () => {
      const val = chip.dataset.promptChip;
      promptInput.value = val;
      runSimulatedReply(val);
    });
  }

  composerForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const val = promptInput.value.trim();
    if (!val) {
      promptInput.focus();
      return;
    }
    promptInput.value = "";
    runSimulatedReply(val);
  });

  renderHeaderControls();
  renderBrowser();
  renderMessages();
}

function initCapabilities() {
  let activeCat = "all";
  let query = "";

  const tabContainer = document.querySelector('#capabilities [role="tablist"]');
  const tabs = [...document.querySelectorAll(".cap-tab")];
  const searchEl = document.getElementById("cap-search");
  const emptyEl = document.getElementById("cap-empty");
  const emptyMsgEl = document.getElementById("cap-empty-msg");
  const resetBtn = document.getElementById("cap-reset");
  const rowsEl = document.getElementById("cap-rows");

  function render() {
    for (const tab of tabs) {
      const active = tab.dataset.capCat === activeCat;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      tab.className = [
        "cap-tab min-h-11 text-xs font-medium transition-colors border-b-2 -mb-[9px]",
        active ? "border-[var(--hanko)] text-[var(--ink)] font-bold" : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]",
      ].join(" ");
    }

    const q = query.trim().toLowerCase();
    const items = CAPABILITIES.filter((item) => {
      if (activeCat !== "all" && item.cat !== activeCat) return false;
      if (!q) return true;
      return `${item.title} ${item.path} ${item.desc}`.toLowerCase().includes(q);
    });

    if (!items.length) {
      emptyMsgEl.textContent = q ? `по запросу «${query.trim()}» совпадений нет.` : "в этой категории пусто.";
      emptyEl.classList.remove("hidden");
      rowsEl.classList.add("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    rowsEl.classList.remove("hidden");
    rowsEl.innerHTML = "";

    for (const item of items) {
      const row = document.createElement("article");
      row.className = "py-6 grid grid-cols-1 gap-2 sm:grid-cols-12 sm:gap-6";

      const meta = document.createElement("div");
      meta.className = "sm:col-span-5 space-y-1";
      const idx = document.createElement("div");
      idx.className = "text-[11px] text-[var(--hanko)]";
      idx.textContent = `${item.idx} · ${item.path}`;
      const title = document.createElement("h3");
      title.className = "text-sm font-bold text-[var(--ink)] leading-snug";
      title.textContent = item.title;
      meta.append(idx, title);

      const desc = document.createElement("p");
      desc.className = "sm:col-span-7 text-xs leading-[1.7] text-[var(--muted)]";
      desc.textContent = item.desc;

      row.append(meta, desc);
      rowsEl.appendChild(row);
    }
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activeCat = tab.dataset.capCat;
      render();
    });
  }
  wireRovingTabs(tabContainer, ".cap-tab", (tab) => {
    activeCat = tab.dataset.capCat;
    render();
  });

  searchEl.addEventListener("input", () => {
    query = searchEl.value;
    render();
  });

  resetBtn.addEventListener("click", () => {
    activeCat = "all";
    query = "";
    searchEl.value = "";
    render();
    searchEl.focus();
  });

  render();
}

function initSchemasAndCommands() {
  let activeKey = "providers";
  const tabContainer = document.querySelector('#architecture [role="tablist"]');
  const tabs = [...document.querySelectorAll(".schema-tab")];
  const pathEl = document.getElementById("schema-path");
  const codeEl = document.getElementById("schema-code");
  const copyBtn = document.getElementById("copy-schema-btn");

  function renderSchema() {
    for (const tab of tabs) {
      const active = tab.dataset.schema === activeKey;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      tab.className = [
        "schema-tab min-h-11 border-l-2 px-3.5 text-left text-xs transition-colors",
        active ? "border-[var(--hanko)] text-[var(--ink)] font-bold" : "border-[var(--hairline)] text-[var(--muted)] hover:text-[var(--ink)]",
      ].join(" ");
    }
    const cur = SCHEMAS[activeKey];
    pathEl.textContent = cur.path;
    codeEl.textContent = cur.code;
  }

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activeKey = tab.dataset.schema;
      renderSchema();
    });
  }
  wireRovingTabs(tabContainer, ".schema-tab", (tab) => {
    activeKey = tab.dataset.schema;
    renderSchema();
  });
  copyBtn.addEventListener("click", () => copyText(SCHEMAS[activeKey].code, copyBtn, "копировать"));
  renderSchema();

  const strip = document.getElementById("commands-strip");
  for (const item of COMMANDS) {
    const row = document.createElement("div");
    row.className = "flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-4 py-3.5";

    const left = document.createElement("div");
    left.className = "min-w-0 space-y-0.5";
    const desc = document.createElement("div");
    desc.className = "text-[11px] text-[var(--subtle)]";
    desc.textContent = item.desc;
    const cmd = document.createElement("code");
    cmd.className = "block text-xs text-[var(--ink)] break-words";
    cmd.textContent = item.cmd;
    left.append(desc, cmd);

    const cp = document.createElement("button");
    cp.type = "button";
    cp.className = "hoshi-ghost-btn min-h-11 rounded-md px-3 text-xs self-start sm:self-center shrink-0";
    cp.textContent = "копировать";
    cp.addEventListener("click", () => copyText(item.cmd, cp, "копировать"));

    row.append(left, cp);
    strip.appendChild(row);
  }
}

function initReveal() {
  const blocks = [...document.querySelectorAll(".reveal-block")];
  if (!("IntersectionObserver" in window)) {
    for (const b of blocks) b.classList.add("is-visible");
    return;
  }
  const io = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          io.unobserve(entry.target);
        }
      }
    },
    { threshold: 0.12 }
  );
  for (const b of blocks) io.observe(b);
}

initTheme();
initMobileMenu();
initDemoWindow();
initCapabilities();
initSchemasAndCommands();
initReveal();
