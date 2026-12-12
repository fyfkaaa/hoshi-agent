import hljs from "highlight.js/lib/core";
import langBash from "highlight.js/lib/languages/bash";
import langC from "highlight.js/lib/languages/c";
import langCpp from "highlight.js/lib/languages/cpp";
import langCss from "highlight.js/lib/languages/css";
import langDiff from "highlight.js/lib/languages/diff";
import langGo from "highlight.js/lib/languages/go";
import langIni from "highlight.js/lib/languages/ini";
import langJavascript from "highlight.js/lib/languages/javascript";
import langJson from "highlight.js/lib/languages/json";
import langLua from "highlight.js/lib/languages/lua";
import langMarkdown from "highlight.js/lib/languages/markdown";
import langPython from "highlight.js/lib/languages/python";
import langRust from "highlight.js/lib/languages/rust";
import langShell from "highlight.js/lib/languages/shell";
import langSql from "highlight.js/lib/languages/sql";
import langTypescript from "highlight.js/lib/languages/typescript";
import langXml from "highlight.js/lib/languages/xml";
import langYaml from "highlight.js/lib/languages/yaml";

hljs.registerLanguage("bash", langBash);
hljs.registerLanguage("c", langC);
hljs.registerLanguage("cpp", langCpp);
hljs.registerLanguage("css", langCss);
hljs.registerLanguage("diff", langDiff);
hljs.registerLanguage("go", langGo);
hljs.registerLanguage("ini", langIni);
hljs.registerLanguage("javascript", langJavascript);
hljs.registerLanguage("json", langJson);
hljs.registerLanguage("lua", langLua);
hljs.registerLanguage("markdown", langMarkdown);
hljs.registerLanguage("python", langPython);
hljs.registerLanguage("rust", langRust);
hljs.registerLanguage("shell", langShell);
hljs.registerLanguage("sql", langSql);
hljs.registerLanguage("typescript", langTypescript);
hljs.registerLanguage("xml", langXml);
hljs.registerLanguage("yaml", langYaml);
hljs.registerAliases(["zsh"], { languageName: "bash" });
hljs.registerAliases(["jsonc"], { languageName: "json" });

const invoke = window.__TAURI__?.core?.invoke;
const listen = window.__TAURI__?.event?.listen;
const Channel = window.__TAURI__?.core?.Channel;
const STORAGE_KEY = "hoshi_ui_state_v2";

const LEGACY_MODEL_MAP = {
  "Gemini 4 Hydrogen": "gemini-4-hydrogen",
  "Gemini 4 Neon": "gemini-4-neon",
  "Gemini 4 Carbon": "gemini-4-carbon",
  "Gemini 3.5 Flash-Lite": "gemini-3.5-flash-lite",
  "DeepSeek V4 Flash": "gemini-4-hydrogen",
  "DeepSeek V4": "gemini-4-hydrogen",
  "Gemini Pro": "gemini-4-hydrogen",
};

const DEFAULT_PROVIDERS = [
  {
    id: "gemini",
    name: "Google Gemini",
    kind: "gemini",
    baseUrl: "",
    hasApiKey: false,
    builtin: true,
    models: ["gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon", "gemini-3.5-flash-lite"],
    modelsMeta: [
      { id: "gemini-4-hydrogen", name: "Gemini 4 Hydrogen", thinking: true, effortLevels: ["low", "medium", "high", "xhigh"], defaultEffort: "high" },
      { id: "gemini-4-neon", name: "Gemini 4 Neon", thinking: true, effortLevels: ["low", "medium", "high", "xhigh"], defaultEffort: "high" },
      { id: "gemini-4-carbon", name: "Gemini 4 Carbon", thinking: true, effortLevels: ["low", "medium", "high"], defaultEffort: "medium" },
      { id: "gemini-3.5-flash-lite", name: "Gemini 3.5 Flash-Lite", thinking: true, effortLevels: ["minimal", "low", "medium", "high"], defaultEffort: "minimal" },
    ],
  },
];

function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      delete parsed.mode;
      if (parsed.model && LEGACY_MODEL_MAP[parsed.model]) {
        parsed.model = LEGACY_MODEL_MAP[parsed.model];
      }
      if (!parsed.providerId) parsed.providerId = "gemini";
      if (!parsed.model) parsed.model = "gemini-4-hydrogen";
      parsed.favoriteModels = Array.isArray(parsed.favoriteModels)
        ? parsed.favoriteModels.filter(
            (f) => f && typeof f.providerId === "string" && typeof f.model === "string" && f.model
          )
        : [];
      if (!parsed.chatMode) parsed.chatMode = "chat";
      if (!parsed.workspacePath) parsed.workspacePath = "";
      if (parsed.effort) parsed.effort = String(parsed.effort).toLowerCase();

      parsed.chats = Array.isArray(parsed.chats)
        ? parsed.chats.map((c) => ({
            ...c,
            chatMode: c.chatMode === "code" ? "code" : "chat",
            workspacePath: c.workspacePath || "",
            messages: (c.messages || []).map((m) => m.isStreaming ? {
              ...m, isStreaming: false, isThinking: false, interrupted: true, meta: "Сеанс прерван",
              activities: m.activities?.map((a) => a.status === "running" ? { ...a, status: "interrupted" } : a),
            } : m),
          }))
        : [];
      parsed.projects = Array.isArray(parsed.projects)
        ? parsed.projects.map((p) => ({
            ...p,
            chatMode: p.chatMode === "code" ? "code" : "chat",
            path: p.path || "",
          }))
        : [];

      if (!parsed.activeChatByMode) {
        parsed.activeChatByMode = {
          chat: parsed.chatMode === "chat" ? parsed.activeChatId ?? null : null,
          code: parsed.chatMode === "code" ? parsed.activeChatId ?? null : null,
        };
      }
      if (!parsed.activeProjectByMode) {
        parsed.activeProjectByMode = {
          chat: parsed.chatMode === "chat" ? parsed.activeProjectId ?? null : null,
          code: parsed.chatMode === "code" ? parsed.activeProjectId ?? null : null,
        };
      }
      return parsed;
    }
  } catch {}
  return {
    chats: [],
    projects: [],
    activeChatId: null,
    activeProjectId: null,
    activeChatByMode: { chat: null, code: null },
    activeProjectByMode: { chat: null, code: null },
    backendCmd: "call_python",
    backendLabel: "Python",
    providerId: "gemini",
    model: "gemini-4-hydrogen",
    favoriteModels: [],
    effort: "high",
    chatMode: "chat",
    workspacePath: "",
  };
}

let state = loadState();
let searchQuery = "";
let modelSearchQuery = "";
let modelProviderFilterId = null;
let pendingFiles = [];
let isSending = false;
let currentRequestId = null;
let providers = structuredClone(DEFAULT_PROVIDERS);
let editingProviderId = null;
let selectedProvKind = "openai";
let selectedMcpTransport = "stdio";
let memories = [];
let extensions = { instructions: "", skills: [], custom_tools: [], mcp_servers: [], plugins: [] };
let connectors = { github: { enabled: false, hasToken: false, defaultOwner: "" } };
let currentSettingsTab = "general";
let fileStateReady = false;
let stateSaveTimer = null;

function saveState() {
  if (fileStateReady && invoke) {
    clearTimeout(stateSaveTimer);
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch {}
    stateSaveTimer = setTimeout(() => {
      invoke("call_python", {
        action: "state_save",
        payload: JSON.stringify({ state }),
      }).catch(() => {});
    }, 120);
    return;
  }
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {}
}

function useLoadedState(next) {
  if (!next || typeof next !== "object") return false;
  const previous = state;
  state = { ...previous, ...next };
  if (!Array.isArray(state.chats)) state.chats = [];
  if (!Array.isArray(state.projects)) state.projects = [];
  if (!state.activeChatByMode) state.activeChatByMode = { chat: null, code: null };
  if (!state.activeProjectByMode) state.activeProjectByMode = { chat: null, code: null };
  if (!state.providerId) state.providerId = "gemini";
  if (!state.model) state.model = "gemini-4-hydrogen";
  if (!Array.isArray(state.favoriteModels)) state.favoriteModels = [];
  if (!state.backendCmd) state.backendCmd = "call_python";
  if (!state.backendLabel) state.backendLabel = "Python";
  if (!state.effort) state.effort = "high";
  if (!state.chatMode) state.chatMode = "chat";
  if (!state.workspacePath) state.workspacePath = "";
  state.chats = state.chats.map((chat) => ({
    ...chat,
    chatMode: chat.chatMode === "code" ? "code" : "chat",
    workspacePath: chat.workspacePath || "",
    messages: (chat.messages || []).map((message) => message.isStreaming ? {
      ...message,
      isStreaming: false,
      isThinking: false,
      interrupted: true,
      meta: "Сеанс прерван",
      activities: message.activities?.map((activity) => activity.status === "running"
        ? { ...activity, status: "interrupted" } : activity),
    } : message),
  }));
  state.projects = state.projects.map((project) => ({
    ...project,
    chatMode: project.chatMode === "code" ? "code" : "chat",
    path: project.path || "",
  }));
  if (!state.activeChatByMode) state.activeChatByMode = { chat: null, code: null };
  if (!state.activeProjectByMode) state.activeProjectByMode = { chat: null, code: null };
  return true;
}

// DOM Refs
const sidebarEl = document.querySelector("#sidebar");
const toggleSidebarBtn = document.querySelector("#toggle-sidebar-btn");
const chatListEl = document.querySelector("#chat-list");
const projectListEl = document.querySelector("#project-list");
const projectsSectionLabel = document.querySelector("#projects-section-label");
const chatsSectionLabel = document.querySelector("#chats-section-label");
const clearProjectFilterBtn = document.querySelector("#clear-project-filter-btn");
const chatTitleEl = document.querySelector("#chat-title");
const messagesContainerEl = document.querySelector("#messages-container");
const messagesScrollEl = document.querySelector("#messages-scroll");
const emptyHeroEl = document.querySelector("#empty-hero");
const heroComposerSlotEl = document.querySelector("#hero-composer-slot");
const bottomComposerSlotEl = document.querySelector("#bottom-composer-slot");
const composerWrapEl = document.querySelector("#composer-wrap");
const promptInputEl = document.querySelector("#prompt-input");
const skillAutocompleteEl = document.querySelector("#skill-autocomplete");
const sendBtn = document.querySelector("#send-btn");
const sendIconEl = document.querySelector("#send-icon");
const stopIconEl = document.querySelector("#stop-icon");
const contextEl = document.querySelector("#context-counter");
const runNoticeEl = document.querySelector("#run-notice");
const newChatBtn = document.querySelector("#new-chat-btn");
const searchInputEl = document.querySelector("#search-input");
const addProjectBtn = document.querySelector("#add-project-btn");
const attachBtn = document.querySelector("#attach-btn");
const fileInputEl = document.querySelector("#file-input");
const attachmentsBarEl = document.querySelector("#attachments-bar");
const browserQuickBtn = document.querySelector("#browser-quick-btn");
const headerBrowserBtn = document.querySelector("#header-browser-btn");
const headerBrowserDot = document.querySelector("#header-browser-dot");
const headerModeBadge = document.querySelector("#header-mode-badge");
const heroTopBtn = document.querySelector("#hero-top-btn");
const heroTopBtnLabel = document.querySelector("#hero-top-btn-label");
const workspaceBar = document.querySelector("#workspace-bar");
const workspacePathInput = document.querySelector("#workspace-path-input");
const pickWorkspaceBtn = document.querySelector("#pick-workspace-btn");
const chatActionsBtn = document.querySelector("#chat-actions-btn");
const chatActionsMenu = document.querySelector("#chat-actions-menu");
const renameChatBtn = document.querySelector("#rename-chat-btn");
const deleteChatBtn = document.querySelector("#delete-chat-btn");

const settingsBtn = document.querySelector("#settings-btn");
const settingsModal = document.querySelector("#settings-modal");
const closeSettingsBtn = document.querySelector("#close-settings-btn");
const clearStorageBtn = document.querySelector("#clear-storage-btn");
const customInstructionsInput = document.querySelector("#custom-instructions-input");
const saveInstructionsBtn = document.querySelector("#save-instructions-btn");
const browserStatusTextEl = document.querySelector("#browser-status-text");
const browserTakeoverBtn = document.querySelector("#browser-takeover-btn");
const browserHideBtn = document.querySelector("#browser-hide-btn");
const browserCloseBtn = document.querySelector("#browser-close-btn");
const storagePathTextEl = document.querySelector("#storage-path-text");
const browserAddressForm = document.querySelector("#browser-address-form");
const browserAddressInput = document.querySelector("#browser-address");
const browserBackBtn = document.querySelector("#browser-back-btn");
const browserReloadBtn = document.querySelector("#browser-reload-btn");

const modelListContainer = document.querySelector("#model-list-container");
const modelSearchInput = document.querySelector("#model-search-input");
const modelProviderSelect = document.querySelector("#model-provider-select");
const openProvidersBtn = document.querySelector("#open-providers-btn");
const providersListEl = document.querySelector("#providers-list");
const toggleAddProviderBtn = document.querySelector("#toggle-add-provider-btn");
const addProviderForm = document.querySelector("#add-provider-form");
const cancelAddProviderBtn = document.querySelector("#cancel-add-provider-btn");
const provNameInput = document.querySelector("#prov-name-input");
const provUrlInput = document.querySelector("#prov-url-input");
const provKeyInput = document.querySelector("#prov-key-input");
const provModelsInput = document.querySelector("#prov-models-input");
const provAutoparseBtn = document.querySelector("#prov-autoparse-btn");
const provFormStatus = document.querySelector("#prov-form-status");

const effortSection = document.querySelector("#effort-section");
const effortTrack = document.querySelector("#effort-track");
const effortFill = document.querySelector("#effort-fill");
const effortDots = document.querySelector("#effort-dots");
const effortThumb = document.querySelector("#effort-thumb");
const effortValueLabel = document.querySelector("#effort-value-label");

const toggleAddSkillBtn = document.querySelector("#toggle-add-skill-btn");
const addSkillForm = document.querySelector("#add-skill-form");
const skillNameInput = document.querySelector("#skill-name-input");
const skillDescInput = document.querySelector("#skill-desc-input");
const skillPromptInput = document.querySelector("#skill-prompt-input");
const skillsListEl = document.querySelector("#skills-list");

const toggleAddToolBtn = document.querySelector("#toggle-add-tool-btn");
const addToolForm = document.querySelector("#add-tool-form");
const toolNameInput = document.querySelector("#tool-name-input");
const toolDescInput = document.querySelector("#tool-desc-input");
const toolCmdInput = document.querySelector("#tool-cmd-input");
const toolParamsInput = document.querySelector("#tool-params-input");
const toolsListEl = document.querySelector("#tools-list");

const toggleAddMcpBtn = document.querySelector("#toggle-add-mcp-btn");
const addMcpForm = document.querySelector("#add-mcp-form");
const mcpNameInput = document.querySelector("#mcp-name-input");
const mcpCmdInput = document.querySelector("#mcp-cmd-input");
const mcpArgsInput = document.querySelector("#mcp-args-input");
const mcpUrlInput = document.querySelector("#mcp-url-input");
const mcpListEl = document.querySelector("#mcp-list");

const toggleAddPluginBtn = document.querySelector("#toggle-add-plugin-btn");
const addPluginForm = document.querySelector("#add-plugin-form");
const pluginNameInput = document.querySelector("#plugin-name-input");
const pluginDescInput = document.querySelector("#plugin-desc-input");
const pluginsListEl = document.querySelector("#plugins-list");

const ghToggleBtn = document.querySelector("#gh-toggle-btn");
const ghTokenInput = document.querySelector("#gh-token-input");
const ghOwnerInput = document.querySelector("#gh-owner-input");
const ghStatusText = document.querySelector("#gh-status-text");
const ghTestBtn = document.querySelector("#gh-test-btn");
const ghSaveBtn = document.querySelector("#gh-save-btn");

const memoryCountEl = document.querySelector("#memory-count");
const memoryListEl = document.querySelector("#memory-list");
const memoryInputEl = document.querySelector("#memory-input");
const memoryAddBtn = document.querySelector("#memory-add-btn");
const memoryClearBtn = document.querySelector("#memory-clear-btn");

function closeAllMenus() {
  chatActionsMenu.classList.add("hidden");
  skillAutocompleteEl.classList.add("hidden");
  document.querySelectorAll(".dropdown-menu").forEach((m) => m.classList.add("hidden"));
}

async function callBackend(action, payloadObj = {}) {
  if (!invoke) return null;
  try {
    const raw = await invoke("call_python", {
      action,
      payload: JSON.stringify(payloadObj),
    });
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Безопасный лёгкий Markdown-рендерер (с кнопкой копирования кода)
// ---------------------------------------------------------------------------
function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function applyInlineEmphasis(str) {
  let out = str;
  out = out.replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
  out = out.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/(^|[^a-zA-Z0-9_])__([^_\n]+)__(?=[^a-zA-Z0-9_]|$)/g, "$1<strong>$2</strong>");
  out = out.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  out = out.replace(/(^|[^a-zA-Z0-9_])_([^_\n]+)_(?=[^a-zA-Z0-9_]|$)/g, "$1<em>$2</em>");
  return out;
}

function formatInlineText(chunk) {
  const links = [];
  let s = escapeHtml(chunk);
  s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s<>)]+)\)/g, (_, label, url) => {
    const idx = links.length;
    links.push(`<a href="${url}" target="_blank" rel="noreferrer">${applyInlineEmphasis(label)}</a>`);
    return `\u0000LINK${idx}\u0000`;
  });
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<>()[\]]+)/g, (_, prefix, rawUrl) => {
    let url = rawUrl;
    let trail = "";
    while (/[.,;:!?]$/.test(url)) {
      trail = url.slice(-1) + trail;
      url = url.slice(0, -1);
    }
    if (!url) return `${prefix}${rawUrl}`;
    const idx = links.length;
    links.push(`<a href="${url}" target="_blank" rel="noreferrer">${url}</a>`);
    return `${prefix}\u0000LINK${idx}\u0000${trail}`;
  });
  s = applyInlineEmphasis(s);
  return s.replace(/\u0000LINK(\d+)\u0000/g, (_, idx) => links[Number(idx)] || "");
}

function renderInlineMarkdown(text) {
  const parts = String(text || "").split(/(`[^`\n]+`)/g);
  return parts
    .map((part, idx) =>
      idx % 2 === 1
        ? `<code class="inline-code">${escapeHtml(part.slice(1, -1))}</code>`
        : formatInlineText(part)
    )
    .join("");
}

function splitTableRow(line) {
  const cells = [];
  let cur = "";
  let escaped = false;
  let trimmed = String(line || "").trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|") && !trimmed.endsWith("\\|")) trimmed = trimmed.slice(0, -1);
  for (let i = 0; i < trimmed.length; i += 1) {
    const ch = trimmed[i];
    if (escaped) {
      cur += ch;
      escaped = false;
    } else if (ch === "\\") {
      escaped = true;
    } else if (ch === "|") {
      cells.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  cells.push(cur.trim());
  return cells;
}

function parseTableSeparator(line, headerCount, headerLine) {
  if (!line || !line.includes("-")) return null;
  if (headerCount < 2 && !String(headerLine || "").trim().startsWith("|")) return null;
  const cells = splitTableRow(line);
  if (cells.length !== headerCount || cells.length === 0) return null;
  const aligns = [];
  for (const cell of cells) {
    if (!/^:?-{2,}:?$/.test(cell)) return null;
    if (cell.startsWith(":") && cell.endsWith(":")) aligns.push("center");
    else if (cell.endsWith(":")) aligns.push("right");
    else aligns.push("left");
  }
  return aligns;
}

function isHorizontalRule(line) {
  return /^(?:-{3,}|\*{3,}|_{3,})\s*$/.test(String(line || "").trim());
}

function renderMarkdownBlock(text) {
  const lines = String(text || "").split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const level = h[1].length;
      out.push(`<h${level}>${renderInlineMarkdown(h[2])}</h${level}>`);
      i += 1;
      continue;
    }
    if (
      i + 1 < lines.length &&
      !/^\s*(#{1,4}\s|>\s?|[-*+]\s|\d+\.\s)/.test(line) &&
      !isHorizontalRule(line) &&
      !line.includes("|") &&
      /^\s*(?:={3,}|-{3,})\s*$/.test(lines[i + 1])
    ) {
      const level = lines[i + 1].trim().startsWith("=") ? 1 : 2;
      out.push(`<h${level}>${renderInlineMarkdown(line.trim())}</h${level}>`);
      i += 2;
      continue;
    }
    if (isHorizontalRule(line)) {
      out.push("<hr>");
      i += 1;
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length) {
      const headers = splitTableRow(line);
      const aligns = parseTableSeparator(lines[i + 1], headers.length, line);
      if (aligns) {
        const thead = `<tr>${headers
          .map((cell, idx) => `<th style="text-align:${aligns[idx] || "left"}">${renderInlineMarkdown(cell)}</th>`)
          .join("")}</tr>`;
        i += 2;
        const bodyRows = [];
        while (
          i < lines.length &&
          lines[i].trim() &&
          lines[i].includes("|") &&
          !/^(#{1,4}\s+|>\s?|[-*+]\s+|\d+\.\s+)/.test(lines[i]) &&
          !isHorizontalRule(lines[i])
        ) {
          const cells = splitTableRow(lines[i]);
          const rowCells = [];
          for (let c = 0; c < headers.length; c += 1) {
            rowCells.push(
              `<td style="text-align:${aligns[c] || "left"}">${renderInlineMarkdown(cells[c] || "")}</td>`
            );
          }
          bodyRows.push(`<tr>${rowCells.join("")}</tr>`);
          i += 1;
        }
        out.push(
          `<div class="hoshi-table-wrap"><table><thead>${thead}</thead>${
            bodyRows.length ? `<tbody>${bodyRows.join("")}</tbody>` : ""
          }</table></div>`
        );
        continue;
      }
    }
    if (/^\s*>/.test(line)) {
      const quoteLines = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ""));
        i += 1;
      }
      out.push(`<blockquote>${renderMarkdownBlock(quoteLines.join("\n"))}</blockquote>`);
      continue;
    }
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      let hasTasks = false;
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        const rawItem = lines[i].replace(/^\s*[-*+]\s+/, "");
        const task = rawItem.match(/^\[([ xX])\]\s+(.*)$/);
        if (task) {
          hasTasks = true;
          const checked = task[1].toLowerCase() === "x";
          items.push(
            `<li class="hoshi-task-item"><span class="hoshi-task-box" data-checked="${checked}">${
              checked ? "✓" : ""
            }</span><span>${renderInlineMarkdown(task[2])}</span></li>`
          );
        } else {
          items.push(`<li>${renderInlineMarkdown(rawItem)}</li>`);
        }
        i += 1;
      }
      out.push(`<ul${hasTasks ? ' class="hoshi-task-list"' : ""}>${items.join("")}</ul>`);
      continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${renderInlineMarkdown(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
        i += 1;
      }
      out.push(`<ol>${items.join("")}</ol>`);
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim()) {
      const cur = lines[i];
      if (/^(#{1,4}\s+|^\s*>\s?|^\s*[-*+]\s+|^\s*\d+\.\s+)/.test(cur) || isHorizontalRule(cur)) {
        break;
      }
      if (
        cur.includes("|") &&
        i + 1 < lines.length &&
        parseTableSeparator(lines[i + 1], splitTableRow(cur).length, cur)
      ) {
        break;
      }
      if (
        para.length === 0 &&
        !cur.includes("|") &&
        i + 1 < lines.length &&
        /^\s*(?:={3,}|-{3,})\s*$/.test(lines[i + 1])
      ) {
        para.push(renderInlineMarkdown(cur));
        i += 1;
        break;
      }
      if (
        para.length > 0 &&
        i + 1 < lines.length &&
        /^\s*(?:={3,}|-{3,})\s*$/.test(lines[i + 1])
      ) {
        break;
      }
      para.push(renderInlineMarkdown(cur));
      i += 1;
    }
    if (para.length) {
      out.push(`<p>${para.join("<br>")}</p>`);
    }
  }
  return out.join("");
}

function highlightCodeHtml(rawCode, rawLang) {
  const code = String(rawCode || "").replace(/\n$/, "");
  const lang = String(rawLang || "").trim().toLowerCase();
  try {
    if (
      lang &&
      lang !== "code" &&
      lang !== "text" &&
      lang !== "txt" &&
      lang !== "plaintext" &&
      hljs.getLanguage(lang)
    ) {
      return {
        html: hljs.highlight(code, { language: lang, ignoreIllegals: true }).value,
        highlighted: true,
      };
    }
    if (!lang || lang === "code") {
      const auto = hljs.highlightAuto(code);
      if (auto?.value && auto.relevance > 2) {
        return { html: auto.value, highlighted: true };
      }
    }
  } catch {}
  return { html: escapeHtml(code), highlighted: false };
}

function renderMarkdownInto(el, rawText, isStreaming = false) {
  const text = String(rawText || "");
  const segments = [];
  const fenceRe = /```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g;
  let lastIdx = 0;
  let match;

  while ((match = fenceRe.exec(text)) !== null) {
    if (match.index > lastIdx) {
      segments.push({ type: "text", value: text.slice(lastIdx, match.index) });
    }
    segments.push({ type: "code", lang: match[1] || "code", value: match[2] });
    lastIdx = fenceRe.lastIndex;
  }
  if (lastIdx < text.length) {
    const tail = text.slice(lastIdx);
    const openFence = tail.match(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*)$/);
    if (openFence && isStreaming) {
      if (openFence.index > 0) {
        segments.push({ type: "text", value: tail.slice(0, openFence.index) });
      }
      segments.push({ type: "code", lang: openFence[1] || "code", value: openFence[2] });
    } else {
      segments.push({ type: "text", value: tail });
    }
  }

  el.innerHTML = "";
  for (const seg of segments) {
    if (seg.type === "text") {
      const div = document.createElement("div");
      div.innerHTML = renderMarkdownBlock(seg.value);
      el.appendChild(div);
    } else {
      const wrap = document.createElement("div");
      wrap.className = "hoshi-code-wrap";

      const head = document.createElement("div");
      head.className = "hoshi-code-head";
      const lang = document.createElement("span");
      lang.textContent = seg.lang;

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "text-[#9a9a9a] hover:text-white cursor-pointer transition-colors";
      copyBtn.textContent = "Копировать";
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(seg.value);
          copyBtn.textContent = "Скопировано";
          setTimeout(() => {
            copyBtn.textContent = "Копировать";
          }, 1200);
        } catch {}
      });
      head.append(lang, copyBtn);

      const pre = document.createElement("pre");
      const code = document.createElement("code");
      const { html, highlighted } = highlightCodeHtml(seg.value, seg.lang);
      if (highlighted) {
        code.className = "hljs";
      }
      code.innerHTML = html;
      pre.appendChild(code);

      wrap.append(head, pre);
      el.appendChild(wrap);
    }
  }
  el.classList.toggle("stream-cursor", isStreaming);
}

// ---------------------------------------------------------------------------
// Сайдбар, Поиск, Режим Чат/Код
// ---------------------------------------------------------------------------
function folderBasename(path) {
  const trimmed = String(path || "").trim().replace(/\/+$/, "");
  if (!trimmed) return "";
  const parts = trimmed.split("/");
  return parts[parts.length - 1] || trimmed;
}

function ensureCodeProjectForPath(rawPath) {
  const path = String(rawPath || "").trim().replace(/\/+$/, "");
  if (!path) return null;

  let project = state.projects.find((p) => p.chatMode === "code" && p.path.replace(/\/+$/, "") === path);
  if (!project) {
    project = {
      id: `proj-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
      name: folderBasename(path) || path,
      path,
      chatMode: "code",
    };
    state.projects.unshift(project);
  }
  state.activeProjectId = project.id;
  state.activeProjectByMode.code = project.id;
  state.workspacePath = project.path;
  saveState();
  renderSidebar();
  renderChatModeUI();
  return project;
}

function switchChatMode(nextMode) {
  const mode = nextMode === "code" ? "code" : "chat";
  if (state.chatMode === mode) return;

  const prevMode = state.chatMode || "chat";
  state.activeChatByMode[prevMode] = state.activeChatId;
  state.activeProjectByMode[prevMode] = state.activeProjectId;
  state.chatMode = mode;

  const candidateProj = state.projects.find(
    (p) => p.id === state.activeProjectByMode[mode] && p.chatMode === mode
  );
  state.activeProjectId = candidateProj ? candidateProj.id : null;

  const candidateChat = state.chats.find(
    (c) => c.id === state.activeChatByMode[mode] && (c.chatMode || "chat") === mode
  );
  state.activeChatId = candidateChat ? candidateChat.id : null;

  if (mode === "code") {
    state.workspacePath =
      candidateChat?.workspacePath || candidateProj?.path || state.workspacePath || "";
  }

  saveState();
  renderSidebar();
  renderChat();
  renderChatModeUI();
  loadExtensions();
}

function renderSidebar() {
  const q = searchQuery.trim().toLowerCase();
  const mode = state.chatMode === "code" ? "code" : "chat";
  const isCode = mode === "code";

  projectsSectionLabel.textContent = isCode ? "Проекты (папки)" : "Проекты";
  chatsSectionLabel.textContent = isCode ? "Код-чаты" : "Чаты";
  addProjectBtn.title = isCode ? "Добавить папку проекта" : "Создать проект";

  const modeProjects = state.projects.filter((p) => (p.chatMode || "chat") === mode);
  const projectById = new Map(modeProjects.map((p) => [p.id, p]));
  if (state.activeProjectId && !projectById.has(state.activeProjectId)) {
    state.activeProjectId = null;
  }

  clearProjectFilterBtn.classList.toggle("hidden", !state.activeProjectId);

  projectListEl.innerHTML = "";
  const filteredProjects = modeProjects.filter(
    (p) =>
      !q ||
      p.name.toLowerCase().includes(q) ||
      (p.path && p.path.toLowerCase().includes(q))
  );

  if (isCode && !filteredProjects.length) {
    const hint = document.createElement("li");
    hint.className = "px-3.5 py-1.5 text-[11.5px] text-[#666]";
    hint.textContent = "Нажми +, чтобы привязать папку";
    projectListEl.appendChild(hint);
  }

  for (const project of filteredProjects) {
    const li = document.createElement("li");
    li.className = "group relative flex items-center";

    const btn = document.createElement("button");
    btn.type = "button";
    const isActive = project.id === state.activeProjectId;

    btn.className = [
      "w-full flex items-center gap-2.5 pl-3.5 pr-8 py-2 rounded-2xl text-[12.5px] transition-colors cursor-pointer text-left",
      isActive
        ? "bg-white text-[#0e0e0e] font-medium"
        : "text-[#b3b3b3] hover:bg-[#242424] hover:text-white",
    ].join(" ");

    btn.innerHTML = `
      <svg class="w-4 h-4 shrink-0 opacity-80" viewBox="0 0 24 24" fill="currentColor">
        <path d="M3 6a2 2 0 0 1 2-2h4.2a2 2 0 0 1 1.4.58l1.42 1.42H19a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6Z" />
      </svg>
      <div class="min-w-0 flex-1">
        <div class="truncate" data-role="pname"></div>
        ${project.path ? `<div class="truncate text-[10px] ${isActive ? "text-[#0e0e0e]/65" : "text-[#6d6d6d]"}" data-role="ppath"></div>` : ""}
      </div>
    `;
    btn.querySelector('[data-role="pname"]').textContent = project.name;
    const pathEl = btn.querySelector('[data-role="ppath"]');
    if (pathEl) {
      pathEl.textContent = project.path;
      btn.title = project.path;
    }

    btn.addEventListener("click", () => {
      if (isActive) {
        state.activeProjectId = null;
        state.activeProjectByMode[mode] = null;
      } else {
        state.activeProjectId = project.id;
        state.activeProjectByMode[mode] = project.id;
        if (isCode && project.path) {
          state.workspacePath = project.path;
        }
        const curChat = state.chats.find((c) => c.id === state.activeChatId);
        if (!curChat || (curChat.chatMode || "chat") !== mode || curChat.projectId !== project.id) {
          const firstInProj = state.chats.find(
            (c) => (c.chatMode || "chat") === mode && c.projectId === project.id
          );
          state.activeChatId = firstInProj ? firstInProj.id : null;
          state.activeChatByMode[mode] = state.activeChatId;
        }
      }
      saveState();
      renderSidebar();
      renderChat();
      renderChatModeUI();
      if (isCode) loadExtensions();
    });

    const del = document.createElement("button");
    del.type = "button";
    del.title = "Удалить проект";
    del.className = [
      "opacity-0 group-hover:opacity-100 absolute right-2 w-5 h-5 rounded-full flex items-center justify-center text-xs transition-opacity cursor-pointer",
      isActive ? "text-[#0e0e0e]/70 hover:text-[#0e0e0e]" : "text-[#9a9a9a] hover:text-white",
    ].join(" ");
    del.textContent = "✕";
    del.addEventListener("click", (e) => {
      e.stopPropagation();
      state.projects = state.projects.filter((p) => p.id !== project.id);
      if (state.activeProjectId === project.id) {
        state.activeProjectId = null;
        state.activeProjectByMode[mode] = null;
      }
      saveState();
      renderSidebar();
      renderChatModeUI();
    });

    li.append(btn, del);
    projectListEl.appendChild(li);
  }

  chatListEl.innerHTML = "";
  const filteredChats = state.chats.filter((c) => {
    if ((c.chatMode || "chat") !== mode) return false;
    const matchesProject = !state.activeProjectId || c.projectId === state.activeProjectId;
    if (!matchesProject) return false;
    if (!q) return true;
    if (c.title.toLowerCase().includes(q)) return true;
    return (c.messages || []).some((m) => String(m.text || "").toLowerCase().includes(q));
  });

  for (const chat of filteredChats) {
    const li = document.createElement("li");
    li.className = "group relative flex items-center";

    const btn = document.createElement("button");
    btn.type = "button";
    const isActive = chat.id === state.activeChatId;
    const boundProj = chat.projectId ? projectById.get(chat.projectId) : null;
    const folderLabel =
      isCode && !state.activeProjectId
        ? boundProj?.name || folderBasename(chat.workspacePath)
        : "";

    btn.className = [
      "w-full text-left pl-3.5 pr-8 py-2 rounded-2xl text-[13px] transition-colors cursor-pointer",
      isActive
        ? "bg-white text-[#0e0e0e] font-medium"
        : "text-[#b3b3b3] hover:bg-[#242424] hover:text-white",
    ].join(" ");

    const titleDiv = document.createElement("div");
    titleDiv.className = "truncate";
    titleDiv.textContent = chat.title;
    btn.appendChild(titleDiv);

    if (folderLabel) {
      const sub = document.createElement("div");
      sub.className = `truncate text-[10px] ${isActive ? "text-[#0e0e0e]/65" : "text-[#6d6d6d]"}`;
      sub.textContent = `📁 ${folderLabel}`;
      btn.appendChild(sub);
    }

    btn.addEventListener("click", () => {
      state.activeChatId = chat.id;
      state.activeChatByMode[mode] = chat.id;
      if (isCode) {
        if (chat.projectId && projectById.has(chat.projectId)) {
          state.activeProjectId = chat.projectId;
          state.activeProjectByMode.code = chat.projectId;
        }
        const boundPath = chat.workspacePath || projectById.get(chat.projectId)?.path || "";
        if (boundPath) state.workspacePath = boundPath;
      }
      saveState();
      renderSidebar();
      renderChat();
      renderChatModeUI();
      if (isCode) loadExtensions();
    });

    const del = document.createElement("button");
    del.type = "button";
    del.title = "Удалить чат";
    del.className = [
      "opacity-0 group-hover:opacity-100 absolute right-2 w-5 h-5 rounded-full flex items-center justify-center text-xs transition-opacity cursor-pointer",
      isActive ? "text-[#0e0e0e]/70 hover:text-[#0e0e0e]" : "text-[#9a9a9a] hover:text-white",
    ].join(" ");
    del.textContent = "✕";
    del.addEventListener("click", (e) => {
      e.stopPropagation();
      state.chats = state.chats.filter((c) => c.id !== chat.id);
      if (state.activeChatId === chat.id) {
        const fallback = state.chats.find(
          (c) =>
            (c.chatMode || "chat") === mode &&
            (!state.activeProjectId || c.projectId === state.activeProjectId)
        );
        state.activeChatId = fallback?.id ?? null;
        state.activeChatByMode[mode] = state.activeChatId;
      }
      saveState();
      renderSidebar();
      renderChat();
    });

    li.append(btn, del);
    chatListEl.appendChild(li);
  }
}

function renderChatModeUI() {
  const isCode = state.chatMode === "code";
  document.querySelectorAll(".chat-mode-btn").forEach((btn) => {
    const active = btn.dataset.chatMode === state.chatMode;
    btn.className = active
      ? "chat-mode-btn px-5 py-1.5 rounded-full text-[12.5px] font-medium transition-all cursor-pointer bg-white text-[#0e0e0e] shadow-sm"
      : "chat-mode-btn px-5 py-1.5 rounded-full text-[12.5px] font-medium transition-all cursor-pointer text-[#8e8e8e] hover:text-white";
  });

  document.querySelectorAll(".sidebar-mode-btn").forEach((btn) => {
    const active = btn.dataset.chatMode === state.chatMode;
    btn.className = active
      ? "sidebar-mode-btn px-2.5 py-0.5 rounded-full transition-all cursor-pointer bg-white text-[#0e0e0e] font-medium"
      : "sidebar-mode-btn px-2.5 py-0.5 rounded-full transition-all cursor-pointer text-[#8e8e8e] hover:text-white";
  });

  const activeChat = state.chats.find((c) => c.id === state.activeChatId);
  const activeProj = state.projects.find((p) => p.id === state.activeProjectId && p.chatMode === "code");
  const effectivePath = activeChat?.workspacePath || activeProj?.path || state.workspacePath || "";

  workspaceBar.classList.toggle("hidden", !isCode);
  workspacePathInput.value = effectivePath;
  headerModeBadge.textContent = isCode
    ? `код${effectivePath ? ` · ${folderBasename(effectivePath)}` : " · без папки"}`
    : "чат";
  promptInputEl.placeholder = isCode
    ? "Опишите задачу по коду или введите @ для скиллов"
    : "Спросите что угодно или введите @ для скиллов";
}

function setComposerPlacement(isEmpty) {
  if (isEmpty) {
    emptyHeroEl.classList.remove("hidden");
    messagesScrollEl.classList.add("hidden");
    bottomComposerSlotEl.classList.add("hidden");
    if (composerWrapEl.parentElement !== heroComposerSlotEl) {
      heroComposerSlotEl.appendChild(composerWrapEl);
    }
  } else {
    emptyHeroEl.classList.add("hidden");
    messagesScrollEl.classList.remove("hidden");
    bottomComposerSlotEl.classList.remove("hidden");
    if (composerWrapEl.parentElement !== bottomComposerSlotEl) {
      bottomComposerSlotEl.appendChild(composerWrapEl);
    }
  }
}

function createThoughtBlock(msg) {
  const shouldShowThought = Boolean(msg.thought || msg.isThinking || msg.isStreaming);
  const thoughtWrap = document.createElement("div");
  thoughtWrap.dataset.role = "thought-wrap";
  thoughtWrap.className = [
    "rounded-2xl bg-[#151515] border border-white/[0.08] overflow-hidden",
    shouldShowThought ? "" : "hidden",
  ].join(" ");

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className =
    "w-full flex items-center justify-between px-3.5 py-2 text-[11.5px] text-[#9a9a9a] hover:text-white transition-colors cursor-pointer";

  const label = document.createElement("span");
  label.dataset.role = "thought-label";
  label.textContent = msg.isThinking || msg.isStreaming ? "Думает..." : "Мысли";

  const chevron = document.createElement("svg");
  chevron.setAttribute("viewBox", "0 0 24 24");
  chevron.setAttribute("fill", "none");
  chevron.setAttribute("stroke", "currentColor");
  chevron.setAttribute("stroke-width", "2");
  chevron.setAttribute(
    "class",
    `w-3.5 h-3.5 transition-transform duration-150 ${msg.thoughtOpen ? "rotate-90" : ""}`
  );
  chevron.innerHTML = `<path d="m9 18 6-6-6-6" />`;

  toggle.append(label, chevron);

  const body = document.createElement("div");
  body.dataset.role = "thought-body";
  body.className = [
    "px-3.5 pb-3 pt-1.5 border-t border-white/[0.06] text-[12px] leading-relaxed text-[#929292] whitespace-pre-wrap max-h-72 overflow-y-auto",
    msg.thoughtOpen ? "" : "hidden",
  ].join(" ");
  body.textContent =
    msg.thought || (msg.isThinking || msg.isStreaming ? "Ожидание мыслей модели..." : "");

  toggle.addEventListener("click", (e) => {
    e.stopPropagation();
    msg.thoughtOpen = !msg.thoughtOpen;
    body.classList.toggle("hidden", !msg.thoughtOpen);
    chevron.classList.toggle("rotate-90", msg.thoughtOpen);
    if (msg.thoughtOpen) {
      body.scrollTop = body.scrollHeight;
    }
    if (!msg.isStreaming && !isSending) {
      saveState();
    }
  });

  thoughtWrap.append(toggle, body);
  return thoughtWrap;
}

function renderBrowserBadges(container, urls) {
  container.innerHTML = "";
  if (!urls?.length) {
    container.classList.add("hidden");
    container.classList.remove("flex");
    return;
  }
  container.classList.remove("hidden");
  container.classList.add("flex");
  for (const url of urls) {
    const badge = document.createElement("span");
    badge.className =
      "inline-flex items-center gap-1 rounded-full bg-[#191919] border border-white/10 px-2.5 py-0.5 text-[11px] text-[#9a9a9a] max-w-[260px] truncate";
    try {
      const parsed = new URL(url);
      badge.textContent = `🌐 ${parsed.hostname}${parsed.pathname === "/" ? "" : parsed.pathname}`;
    } catch {
      badge.textContent = `🌐 ${url}`;
    }
    badge.title = url;
    container.appendChild(badge);
  }
}

const activityLabels = { running: "В работе", done: "Готово", error: "Ошибка", interrupted: "Прервано" };

function renderActivity(container, activities = []) {
  container.hidden = !activities.length;
  for (const entry of activities) {
    let row = Array.from(container.children).find((el) => el.dataset.activityId === entry.id);
    if (!row) {
      row = document.createElement("details");
      row.dataset.activityId = entry.id;
      row.className = "agent-action";
      row.innerHTML = `<summary><span class="agent-action-label"></span><span class="agent-action-target"></span><span class="agent-action-status"></span></summary><pre></pre>`;
      container.appendChild(row);
    }
    row.dataset.status = entry.status;
    row.querySelector(".agent-action-label").textContent = entry.label;
    row.querySelector(".agent-action-target").textContent = entry.target || "";
    row.querySelector(".agent-action-target").title = entry.target || "";
    row.querySelector(".agent-action-status").textContent = activityLabels[entry.status];
    row.querySelector("pre").textContent = [entry.name, entry.target, entry.preview].filter(Boolean).join("\n");
    row.querySelector("pre").classList.toggle("agent-diff", entry.name === "edit_file" && Boolean(entry.preview));
  }
}

const formatCount = new Intl.NumberFormat("ru").format;

function renderContext() {
  const chat = state.chats.find((c) => c.id === state.activeChatId);
  const usage = chat?.context;
  const match = usage && usage.model === state.model && usage.providerId === state.providerId;
  const limit = (match && usage.limit) || getActiveModelMeta()?.inputTokenLimit;
  contextEl.textContent = match && Number.isFinite(usage.input)
    ? `${usage.estimated ? "≈" : ""}${formatCount(usage.input)}${limit ? ` / ${formatCount(limit)}` : ""}`
    : "контекст";
  contextEl.title = match
    ? `${usage.estimated ? "Приблизительная оценка" : "По данным провайдера"} · Входные токены последнего шага${usage.omitted ? ` · Пропущено сообщений: ${usage.omitted}` : ""}`
    : "Входные токены появятся после запроса к выбранной модели";
}

function retryFromError(chat, errorMsg) {
  if (isSending) return;
  const idx = chat.messages.indexOf(errorMsg);
  if (idx <= 0) return;
  let userMsg = null;
  for (let i = idx - 1; i >= 0; i -= 1) {
    if (chat.messages[i].role === "user") {
      userMsg = chat.messages[i];
      break;
    }
  }
  if (!userMsg || idx !== chat.messages.length - 1) return;
  const files = userMsg.id && recentAttachments.get(userMsg.id);
  if (userMsg.files?.length && !files) {
    promptInputEl.value = userMsg.text || "";
    promptInputEl.focus();
    runNoticeEl.textContent = "Прикрепите файлы заново и отправьте запрос.";
    return;
  }
  chat.messages.splice(idx, 1);
  saveState();
  renderChat();
  sendUserMessage(chat, userMsg.text, files || [], true);
}

function renderChat() {
  const previousTop = messagesScrollEl.scrollTop;
  const keepScroll = messagesScrollEl.dataset.chatId === state.activeChatId &&
    messagesScrollEl.scrollHeight - previousTop - messagesScrollEl.clientHeight > 140;
  const mode = state.chatMode === "code" ? "code" : "chat";
  const chat = state.chats.find(
    (c) => c.id === state.activeChatId && (c.chatMode || "chat") === mode
  );
  messagesContainerEl.innerHTML = "";
  messagesScrollEl.dataset.chatId = chat?.id || "";
  renderContext();

  if (!chat || chat.messages.length === 0) {
    chatTitleEl.textContent = chat ? chat.title : "Новый чат";
    setComposerPlacement(true);
    return;
  }

  chatTitleEl.textContent = chat.title;
  setComposerPlacement(false);

  for (const msg of chat.messages) {
    if (msg.role === "user") {
      const row = document.createElement("div");
      row.className = "flex justify-end anim-msg";

      const bubble = document.createElement("div");
      bubble.className =
        "max-w-[78%] rounded-[22px] bg-[#242424] border border-white/[0.06] px-4 py-3 text-[13.5px] leading-relaxed text-[#f2f2f2] space-y-2 selectable";

      if (msg.text) {
        const p = document.createElement("p");
        p.className = "whitespace-pre-wrap wrap-anywhere";
        p.textContent = msg.text;
        bubble.appendChild(p);
      }

      if (msg.files?.length) {
        const filesWrap = document.createElement("div");
        filesWrap.className = "flex flex-wrap gap-1.5";
        for (const fname of msg.files) {
          const chip = document.createElement("span");
          chip.className = "min-w-0 wrap-anywhere rounded-full bg-white/10 px-2.5 py-0.5 text-[11px] text-[#f2f2f2]";
          chip.textContent = fname;
          filesWrap.appendChild(chip);
        }
        bubble.appendChild(filesWrap);
      }

      row.appendChild(bubble);
      messagesContainerEl.appendChild(row);
      continue;
    }

    const wrap = document.createElement("div");
    wrap.className = "space-y-2.5 text-[13.5px] leading-relaxed text-[#e0e0e0] selectable anim-msg";
    if (msg.id) wrap.dataset.msgId = msg.id;

    if (msg.meta) {
      const meta = document.createElement("div");
      meta.className = `text-[11.5px] ${msg.isError ? "text-red-300/80" : "text-[#7a7a7a]"}`;
      meta.dataset.role = "meta";
      meta.textContent = msg.meta;
      wrap.appendChild(meta);
    }

    const browserBar = document.createElement("div");
    browserBar.dataset.role = "browser-bar";
    browserBar.className = "hidden flex-wrap gap-1.5";
    renderBrowserBadges(browserBar, msg.browserUrls);
    wrap.appendChild(browserBar);

    wrap.appendChild(createThoughtBlock(msg));

    const activity = document.createElement("div");
    activity.dataset.role = "activity";
    activity.className = "agent-activity";
    renderActivity(activity, msg.activities);
    wrap.appendChild(activity);

    if (msg.isError && msg.partialText) {
      const partial = document.createElement("div");
      partial.className = "hoshi-md";
      renderMarkdownInto(partial, msg.partialText);
      wrap.appendChild(partial);
    }

    if (msg.isError) {
      const errBox = document.createElement("div");
      errBox.className =
        "rounded-2xl bg-red-500/10 border border-red-400/25 px-4 py-3 text-[13px] text-red-200 space-y-2";

      const p = document.createElement("p");
      p.className = "whitespace-pre-wrap";
      p.dataset.role = "text";
      p.textContent = msg.text;
      errBox.appendChild(p);

      if (msg.errorDetails && msg.errorDetails !== msg.text) {
        const details = document.createElement("details");
        details.className = "text-[11px] text-red-200/70";
        const summary = document.createElement("summary");
        summary.className = "cursor-pointer select-none hover:text-red-100";
        summary.textContent = "Технические детали";
        const pre = document.createElement("pre");
        pre.className = "mt-1.5 whitespace-pre-wrap break-all text-[11px] opacity-85";
        pre.textContent = msg.errorDetails;
        details.append(summary, pre);
        errBox.appendChild(details);
      }

      const actions = document.createElement("div");
      actions.className = "flex items-center gap-2 pt-0.5";
      const retryBtn = document.createElement("button");
      retryBtn.type = "button";
      retryBtn.className =
        "rounded-full bg-white/10 hover:bg-white/20 text-red-100 px-3 py-1 text-xs cursor-pointer transition-colors";
      retryBtn.textContent = "Повторить";
      retryBtn.addEventListener("click", () => retryFromError(chat, msg));
      if (msg === chat.messages.at(-1)) actions.appendChild(retryBtn);
      errBox.appendChild(actions);

      wrap.appendChild(errBox);
    } else {
      const md = document.createElement("div");
      md.className = "hoshi-md";
      md.dataset.role = "text";
      renderMarkdownInto(md, msg.text, Boolean(msg.isStreaming));
      wrap.appendChild(md);
    }

    messagesContainerEl.appendChild(wrap);
  }

  messagesScrollEl.scrollTop = keepScroll ? previousTop : messagesScrollEl.scrollHeight;
}

function renderPendingFiles() {
  attachmentsBarEl.innerHTML = "";
  if (!pendingFiles.length) {
    attachmentsBarEl.classList.add("hidden");
    attachmentsBarEl.classList.remove("flex");
    return;
  }
  attachmentsBarEl.classList.remove("hidden");
  attachmentsBarEl.classList.add("flex");

  pendingFiles.forEach((file, idx) => {
    const chip = document.createElement("span");
    chip.className =
      "inline-flex items-center gap-1.5 rounded-full bg-[#242424] border border-white/10 px-3 py-1 text-[11.5px] text-[#f2f2f2]";
    chip.textContent = file.name;

    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "text-[#9a9a9a] hover:text-white cursor-pointer";
    rm.textContent = "✕";
    rm.addEventListener("click", () => {
      pendingFiles.splice(idx, 1);
      renderPendingFiles();
    });

    chip.appendChild(rm);
    attachmentsBarEl.appendChild(chip);
  });
}

// ---------------------------------------------------------------------------
// Реальный парсинг эффортов и автопарс моделей провайдеров
// ---------------------------------------------------------------------------
function getActiveProvider() {
  return providers.find((p) => p.id === state.providerId) || providers[0];
}

function inferFallbackEfforts(modelId) {
  const low = String(modelId || "").toLowerCase();
  if (/gpt-5|gpt-6|codex/.test(low)) return ["minimal", "low", "medium", "high", "xhigh"];
  if (/gemini-4-hydrogen|gemini-4-neon|hy4(?!-flash)|claude-opus-(4-[678]|5)|claude-(sonnet|fable)-5/.test(low)) {
    return ["low", "medium", "high", "xhigh"];
  }
  if (/flash-lite|3\.6-flash|3-flash/.test(low)) return ["minimal", "low", "medium", "high"];
  return ["low", "medium", "high"];
}

function getActiveModelMeta() {
  const prov = getActiveProvider();
  if (!prov) return null;
  const found = (prov.modelsMeta || []).find((m) => m.id === state.model);
  if (found) return found;
  const levels = inferFallbackEfforts(state.model);
  return { id: state.model, name: state.model, thinking: true, effortLevels: levels, defaultEffort: "medium" };
}

function getEffortLevels() {
  const meta = getActiveModelMeta();
  const levels = meta?.effortLevels || [];
  return Array.isArray(levels) ? levels : [];
}

function renderEffortBar() {
  const levels = getEffortLevels();
  effortSection.classList.remove("hidden");

  if (!levels.length) {
    effortSection.classList.add("opacity-55");
    effortTrack.classList.add("hidden");
    effortValueLabel.textContent = "не поддерживается";
    return;
  }

  effortSection.classList.remove("opacity-55");
  effortTrack.classList.remove("hidden");

  let idx = levels.indexOf(String(state.effort || "").toLowerCase());
  if (idx === -1) {
    const def = String(getActiveModelMeta()?.defaultEffort || "").toLowerCase();
    idx = levels.indexOf(def);
    if (idx === -1) idx = Math.min(1, levels.length - 1);
    state.effort = levels[idx];
  }

  effortDots.innerHTML = "";
  for (let i = 0; i < levels.length; i += 1) {
    const dot = document.createElement("span");
    dot.className = "w-1 h-1 rounded-full bg-white/40";
    effortDots.appendChild(dot);
  }

  const pct = levels.length > 1 ? (idx / (levels.length - 1)) * 100 : 100;
  effortValueLabel.textContent = levels[idx];
  effortThumb.style.left = `calc(${pct}% - ${(pct / 100) * 32 - 2}px)`;
  effortFill.style.width = `calc(${pct}% + ${30 - (pct / 100) * 30}px)`;
}

function isFavoriteModel(providerId, model) {
  return (state.favoriteModels || []).some(
    (f) => f.providerId === providerId && f.model === model
  );
}

function toggleFavoriteModel(providerId, model) {
  if (!Array.isArray(state.favoriteModels)) state.favoriteModels = [];
  if (isFavoriteModel(providerId, model)) {
    state.favoriteModels = state.favoriteModels.filter(
      (f) => !(f.providerId === providerId && f.model === model)
    );
  } else {
    state.favoriteModels.push({ providerId, model });
  }
  saveState();
  renderModelDropdown();
}

function getProviderById(providerId) {
  return providers.find((p) => p.id === providerId) || null;
}

function modelMatchesSearch(prov, modelName, meta, query) {
  if (!query) return true;
  const q = query.toLowerCase();
  return (
    modelName.toLowerCase().includes(q) ||
    (meta?.name || "").toLowerCase().includes(q) ||
    (prov?.name || "").toLowerCase().includes(q)
  );
}

function renderModelProviderFilter() {
  if (!modelProviderSelect) return;
  const current = modelProviderFilterId || state.providerId;
  const prevValue = modelProviderSelect.value;
  modelProviderSelect.innerHTML = "";

  for (const prov of providers) {
    if (!prov.models?.length) continue;
    const opt = document.createElement("option");
    opt.value = prov.id;
    opt.textContent = prov.name;
    modelProviderSelect.appendChild(opt);
  }

  if (!modelProviderSelect.options.length) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "Провайдеры не настроены";
    modelProviderSelect.appendChild(opt);
    modelProviderSelect.value = "";
    modelProviderFilterId = null;
    return;
  }

  const desired = [...modelProviderSelect.options].some((o) => o.value === current)
    ? current
    : [...modelProviderSelect.options].some((o) => o.value === prevValue)
      ? prevValue
      : modelProviderSelect.options[0].value;
  modelProviderSelect.value = desired;
  modelProviderFilterId = desired;
}

function createModelMenuItem(prov, modelName, { showProvider = false } = {}) {
  const metaMap = new Map((prov.modelsMeta || []).map((m) => [m.id, m]));
  const meta = metaMap.get(modelName);
  const effs = meta?.effortLevels || [];
  const isSelected = state.providerId === prov.id && state.model === modelName;
  const isFav = isFavoriteModel(prov.id, modelName);

  const row = document.createElement("div");
  row.className = [
    "w-full flex items-center gap-1 px-1.5 py-1 rounded-xl transition-colors",
    isSelected ? "bg-white text-[#0e0e0e]" : "text-[#f2f2f2] hover:bg-[#2a2a2a]",
  ].join(" ");

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "flex-1 min-w-0 flex items-center gap-2 px-1.5 py-1 text-left cursor-pointer";
  btn.title = meta?.name && meta.name !== modelName ? `${meta.name} · ${prov.name}` : modelName;

  const main = document.createElement("span");
  main.className = "min-w-0 flex-1";
  const nameSpan = document.createElement("span");
  nameSpan.className = "block truncate";
  nameSpan.textContent = modelName;
  main.appendChild(nameSpan);

  if (showProvider) {
    const sub = document.createElement("span");
    sub.className = `block truncate text-[10px] leading-tight ${isSelected ? "text-[#0e0e0e]/65" : "text-[#7a7a7a]"}`;
    sub.textContent = prov.name;
    main.appendChild(sub);
  }

  btn.appendChild(main);

  if (effs.length) {
    const tag = document.createElement("span");
    tag.className = `text-[9.5px] shrink-0 ${isSelected ? "text-[#0e0e0e]/65" : "text-[#7a7a7a]"}`;
    tag.textContent = `${effs[0]}..${effs[effs.length - 1]}`;
    btn.appendChild(tag);
  }

  btn.addEventListener("click", () => {
    state.providerId = prov.id;
    state.model = modelName;
    modelProviderFilterId = prov.id;
    if (effs.length && !effs.includes(state.effort)) {
      state.effort = meta?.defaultEffort || effs[Math.min(1, effs.length - 1)];
    }
    saveState();
    renderControls();
    closeAllMenus();
  });

  const star = document.createElement("button");
  star.type = "button";
  star.className = [
    "shrink-0 w-7 h-7 rounded-full flex items-center justify-center cursor-pointer transition-colors",
    isSelected ? "hover:bg-black/10" : "hover:bg-white/10",
    isFav ? (isSelected ? "text-[#0e0e0e]" : "text-amber-300") : isSelected ? "text-[#0e0e0e]/55" : "text-[#8a8a8a]",
  ].join(" ");
  star.title = isFav ? "Убрать из избранного" : "В избранное";
  star.setAttribute("aria-label", star.title);
  star.textContent = isFav ? "★" : "☆";
  star.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleFavoriteModel(prov.id, modelName);
  });

  row.appendChild(btn);
  row.appendChild(star);
  return row;
}

function renderModelDropdown() {
  if (!modelListContainer) return;
  renderModelProviderFilter();
  modelListContainer.innerHTML = "";

  const query = (modelSearchQuery || "").trim();
  const selectedProviderId = modelProviderSelect?.value || modelProviderFilterId || state.providerId;

  // --- Избранное: всегда выше всех, с любого провайдера, с подписью провайдера ---
  const favoriteEntries = [];
  for (const fav of state.favoriteModels || []) {
    const prov = getProviderById(fav.providerId);
    if (!prov?.models?.includes(fav.model)) continue;
    const meta = new Map((prov.modelsMeta || []).map((m) => [m.id, m])).get(fav.model);
    if (!modelMatchesSearch(prov, fav.model, meta, query)) continue;
    favoriteEntries.push({ prov, model: fav.model });
  }

  if (favoriteEntries.length) {
    const favGroup = document.createElement("div");
    favGroup.className = "space-y-0.5";
    const favHeader = document.createElement("div");
    favHeader.className = "px-2.5 pt-1 pb-0.5 text-[10px] uppercase tracking-wider text-amber-300/80";
    favHeader.textContent = "★ Избранные";
    favGroup.appendChild(favHeader);
    for (const { prov, model } of favoriteEntries) {
      favGroup.appendChild(createModelMenuItem(prov, model, { showProvider: true }));
    }
    modelListContainer.appendChild(favGroup);
  }

  // --- Модели выбранного провайдера ---
  const activeFilterProv = getProviderById(selectedProviderId);
  if (activeFilterProv) {
    const group = document.createElement("div");
    group.className = "space-y-0.5";

    const metaMap = new Map((activeFilterProv.modelsMeta || []).map((m) => [m.id, m]));
    const visibleModels = (activeFilterProv.models || []).filter((modelName) =>
      modelMatchesSearch(activeFilterProv, modelName, metaMap.get(modelName), query)
    );

    if (visibleModels.length) {
      const header = document.createElement("div");
      header.className = "px-2.5 pt-1 pb-0.5 text-[10px] uppercase tracking-wider text-[#707070]";
      header.textContent = activeFilterProv.name;
      group.appendChild(header);
      for (const modelName of visibleModels) {
        group.appendChild(createModelMenuItem(activeFilterProv, modelName));
      }
      modelListContainer.appendChild(group);
    }
  }

  if (!modelListContainer.children.length) {
    const empty = document.createElement("div");
    empty.className = "px-3 py-3 text-center text-[11.5px] text-[#7a7a7a]";
    empty.textContent = query
      ? "Ничего не найдено"
      : selectedProviderId
        ? "У этого провайдера нет моделей"
        : "Нет доступных моделей";
    modelListContainer.appendChild(empty);
  }
}

function renderControls() {
  const activeProv = getActiveProvider();
  if (activeProv) {
    state.providerId = activeProv.id;
    if (activeProv.models?.length && !activeProv.models.includes(state.model)) {
      state.model = activeProv.models[0];
    }
  }
  document.querySelector("#model-label").textContent = state.model;
  renderModelDropdown();
  renderEffortBar();
  renderContext();

  document.querySelectorAll(".backend-option").forEach((opt) => {
    const isActive = opt.dataset.backend === state.backendCmd;
    opt.className = isActive
      ? "backend-option px-3 py-1 rounded-full text-xs cursor-pointer transition-colors bg-white text-[#0e0e0e] font-medium"
      : "backend-option px-3 py-1 rounded-full text-xs cursor-pointer transition-colors text-[#9a9a9a] hover:text-white";
  });
}

function setProvKindToggle(kind) {
  selectedProvKind = kind === "gemini" ? "gemini" : "openai";
  document.querySelectorAll(".prov-kind-btn").forEach((btn) => {
    const active = btn.dataset.provKind === selectedProvKind;
    btn.className = active
      ? "prov-kind-btn px-2.5 py-1 rounded-lg text-[11.5px] cursor-pointer transition-colors bg-white text-[#0e0e0e] font-medium"
      : "prov-kind-btn px-2.5 py-1 rounded-lg text-[11.5px] cursor-pointer transition-colors text-[#9a9a9a] hover:text-white";
  });
  provUrlInput.placeholder =
    selectedProvKind === "gemini"
      ? "Base URL (пусто для стандартного Google Gemini)"
      : "Base URL (напр. https://openrouter.ai/api/v1)";
}

function setMcpTransportToggle(transport) {
  selectedMcpTransport = transport === "http" ? "http" : "stdio";
  document.querySelectorAll(".mcp-transport-btn").forEach((btn) => {
    const active = btn.dataset.mcpTransport === selectedMcpTransport;
    btn.className = active
      ? "mcp-transport-btn px-2.5 py-0.5 rounded-lg cursor-pointer bg-white text-[#0e0e0e] font-medium"
      : "mcp-transport-btn px-2.5 py-0.5 rounded-lg cursor-pointer text-[#9a9a9a] hover:text-white";
  });
  mcpCmdInput.classList.toggle("hidden", selectedMcpTransport === "http");
  mcpArgsInput.classList.toggle("hidden", selectedMcpTransport === "http");
  mcpUrlInput.classList.toggle("hidden", selectedMcpTransport !== "http");
}

function renderProvidersSettings() {
  providersListEl.innerHTML = "";

  for (const prov of providers) {
    const card = document.createElement("div");
    card.className = "rounded-2xl bg-[#121212] border border-white/10 p-3.5 space-y-2.5";

    const top = document.createElement("div");
    top.className = "flex items-center justify-between gap-2";

    const info = document.createElement("div");
    info.className = "min-w-0";
    const titleRow = document.createElement("div");
    titleRow.className = "flex items-center gap-2 flex-wrap";
    const nameEl = document.createElement("span");
    nameEl.className = "font-medium text-[#f2f2f2] truncate";
    nameEl.textContent = prov.name;
    const badge = document.createElement("span");
    badge.className = "rounded-full bg-[#242424] px-2 py-0.5 text-[10px] text-[#9a9a9a]";
    badge.textContent = prov.kind;
    const keyBadge = document.createElement("span");
    keyBadge.className = "text-[10px] text-[#7a7a7a]";
    keyBadge.textContent = prov.hasApiKey
      ? "• ключ задан"
      : prov.builtin
        ? "• из .env / ключ"
        : "• без ключа";
    titleRow.append(nameEl, badge, keyBadge);
    info.appendChild(titleRow);

    if (prov.baseUrl) {
      const urlEl = document.createElement("div");
      urlEl.className = "text-[11px] text-[#7a7a7a] truncate";
      urlEl.textContent = prov.baseUrl;
      info.appendChild(urlEl);
    }

    const actions = document.createElement("div");
    actions.className = "flex items-center gap-1 shrink-0";

    const fetchBtn = document.createElement("button");
    fetchBtn.type = "button";
    fetchBtn.className =
      "rounded-full bg-[#242424] hover:bg-[#323232] text-[#d8d8d8] px-2.5 py-1 text-[11px] cursor-pointer";
    fetchBtn.textContent = "Автопарс";
    fetchBtn.addEventListener("click", async () => {
      fetchBtn.textContent = "...";
      const res = await callBackend("providers_fetch_models", { providerId: prov.id });
      if (res?.ok && res.providers) {
        providers = res.providers;
        renderControls();
        renderProvidersSettings();
      } else {
        fetchBtn.textContent = res?.error ? "Ошибка" : "Автопарс";
        setTimeout(() => {
          fetchBtn.textContent = "Автопарс";
        }, 1800);
      }
    });
    actions.appendChild(fetchBtn);

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className =
      "rounded-full bg-[#242424] hover:bg-[#323232] text-[#d8d8d8] px-2.5 py-1 text-[11px] cursor-pointer";
    editBtn.textContent = "Изм.";
    editBtn.addEventListener("click", () => {
      editingProviderId = prov.id;
      provNameInput.value = prov.name;
      setProvKindToggle(prov.kind);
      provUrlInput.value = prov.baseUrl || "";
      provKeyInput.value = "";
      provKeyInput.placeholder = prov.hasApiKey
        ? "Оставь пустым, чтобы сохранить текущий ключ"
        : "API Key (необязательно)";
      provModelsInput.value = (prov.models || []).join(", ");
      provFormStatus.classList.add("hidden");
      addProviderForm.classList.remove("hidden");
    });
    actions.appendChild(editBtn);

    if (!prov.builtin) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className =
        "rounded-full bg-[#242424] hover:bg-red-500/25 text-[#9a9a9a] hover:text-red-200 px-2.5 py-1 text-[11px] cursor-pointer";
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", async () => {
        const next = providers
          .filter((p) => p.id !== prov.id)
          .map((p) => ({ ...p, keepApiKey: true }));
        await persistProviders(next);
      });
      actions.appendChild(delBtn);
    }

    top.append(info, actions);
    card.appendChild(top);

    const metaMap = new Map((prov.modelsMeta || []).map((m) => [m.id, m]));
    const modelsWrap = document.createElement("div");
    modelsWrap.className = "flex flex-wrap gap-1";
    for (const modelName of prov.models || []) {
      const meta = metaMap.get(modelName);
      const effs = meta?.effortLevels || [];
      const chip = document.createElement("span");
      chip.className =
        "inline-flex items-center gap-1.5 rounded-full bg-[#202020] px-2.5 py-0.5 text-[11px] text-[#d8d8d8]";
      chip.textContent = effs.length ? `${modelName} (${effs.join("/")})` : modelName;

      if ((prov.models || []).length > 1) {
        const rm = document.createElement("button");
        rm.type = "button";
        rm.className = "text-[#7a7a7a] hover:text-white cursor-pointer";
        rm.textContent = "✕";
        rm.addEventListener("click", async () => {
          const next = providers.map((p) =>
            p.id === prov.id
              ? { ...p, keepApiKey: true, models: p.models.filter((m) => m !== modelName) }
              : { ...p, keepApiKey: true }
          );
          await persistProviders(next);
        });
        chip.appendChild(rm);
      }
      modelsWrap.appendChild(chip);
    }
    card.appendChild(modelsWrap);

    const addModelRow = document.createElement("div");
    addModelRow.className = "flex gap-1.5 pt-0.5";
    const modelInput = document.createElement("input");
    modelInput.type = "text";
    modelInput.placeholder = "Добавить модель (ID)...";
    modelInput.className =
      "flex-1 bg-[#1a1a1a] rounded-full px-3 py-1 text-[11.5px] text-[#f2f2f2] placeholder:text-[#707070] outline-none border border-white/10 focus:border-white/30";
    const addModelBtn = document.createElement("button");
    addModelBtn.type = "button";
    addModelBtn.className =
      "rounded-full bg-[#2a2a2a] hover:bg-[#383838] text-[#f2f2f2] px-2.5 py-1 text-[11px] cursor-pointer";
    addModelBtn.textContent = "+ Модель";

    const submitCustomModel = async () => {
      const val = modelInput.value.trim();
      if (!val) return;
      modelInput.value = "";
      const next = providers.map((p) =>
        p.id === prov.id
          ? {
              ...p,
              keepApiKey: true,
              models: p.models.includes(val) ? p.models : [...p.models, val],
            }
          : { ...p, keepApiKey: true }
      );
      await persistProviders(next);
      state.providerId = prov.id;
      state.model = val;
      saveState();
      renderControls();
    };

    addModelBtn.addEventListener("click", submitCustomModel);
    modelInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        submitCustomModel();
      }
    });

    addModelRow.append(modelInput, addModelBtn);
    card.appendChild(addModelRow);
    providersListEl.appendChild(card);
  }
}

async function loadProviders() {
  const res = await callBackend("providers_list");
  if (res?.ok && Array.isArray(res.items) && res.items.length) {
    providers = res.items;
  }
  renderControls();
  renderProvidersSettings();
}

async function persistProviders(nextList) {
  const res = await callBackend("providers_save", { items: nextList });
  if (res?.ok && Array.isArray(res.items)) {
    providers = res.items;
  } else if (!invoke) {
    providers = nextList;
  }
  renderControls();
  renderProvidersSettings();
}

// ---------------------------------------------------------------------------
// Расширения: Скилы, Кастомные тулзы, MCP, Плагины, Инструкции
// ---------------------------------------------------------------------------
function renderExtensionsSettings() {
  customInstructionsInput.value = extensions.instructions || "";

  // Скилы
  skillsListEl.innerHTML = "";
  if (!extensions.skills?.length) {
    skillsListEl.innerHTML = `<div class="text-[#707070] py-1">Нет скилов</div>`;
  } else {
    for (const sk of extensions.skills) {
      const row = document.createElement("div");
      row.className = "flex items-center justify-between gap-2 rounded-xl bg-[#121212] border border-white/[0.06] px-3 py-2";
      const left = document.createElement("div");
      left.className = "min-w-0";
      left.innerHTML = `<div class="text-[#f2f2f2] truncate">@${escapeHtml(sk.name)}</div><div class="text-[11px] text-[#7a7a7a] truncate">${escapeHtml(sk.description || "")}</div>`;
      const right = document.createElement("div");
      right.className = "flex items-center gap-1.5 shrink-0";
      if (!sk.readonly) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = `px-2 py-0.5 rounded-full cursor-pointer ${sk.enabled !== false ? "bg-white text-[#0e0e0e]" : "bg-[#262626] text-[#9a9a9a]"}`;
        toggle.textContent = sk.enabled !== false ? "Вкл" : "Выкл";
        toggle.addEventListener("click", async () => {
          sk.enabled = sk.enabled === false;
          await saveExtensionsState();
        });
        const del = document.createElement("button");
        del.type = "button";
        del.className = "text-[#7a7a7a] hover:text-white cursor-pointer px-1";
        del.textContent = "✕";
        del.addEventListener("click", async () => {
          extensions.skills = extensions.skills.filter((x) => x.id !== sk.id);
          await saveExtensionsState();
        });
        right.append(toggle, del);
      } else {
        const badge = document.createElement("span");
        badge.className = "text-[10px] text-[#707070]";
        badge.textContent = "SKILL.md";
        right.appendChild(badge);
      }
      row.append(left, right);
      skillsListEl.appendChild(row);
    }
  }

  // Кастомные тулзы
  toolsListEl.innerHTML = "";
  if (!extensions.custom_tools?.length) {
    toolsListEl.innerHTML = `<div class="text-[#707070] py-1">Нет кастомных тулзов</div>`;
  } else {
    for (const tl of extensions.custom_tools) {
      const row = document.createElement("div");
      row.className = "flex items-center justify-between gap-2 rounded-xl bg-[#121212] border border-white/[0.06] px-3 py-2";
      const left = document.createElement("div");
      left.className = "min-w-0";
      left.innerHTML = `<div class="text-[#f2f2f2] truncate">${escapeHtml(tl.name)}</div><div class="text-[11px] text-[#7a7a7a] truncate">${escapeHtml(tl.command || "")}</div>`;
      const right = document.createElement("div");
      right.className = "flex items-center gap-1.5 shrink-0";
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = `px-2 py-0.5 rounded-full cursor-pointer ${tl.enabled !== false ? "bg-white text-[#0e0e0e]" : "bg-[#262626] text-[#9a9a9a]"}`;
      toggle.textContent = tl.enabled !== false ? "Вкл" : "Выкл";
      toggle.addEventListener("click", async () => {
        tl.enabled = tl.enabled === false;
        await saveExtensionsState();
      });
      const del = document.createElement("button");
      del.type = "button";
      del.className = "text-[#7a7a7a] hover:text-white cursor-pointer px-1";
      del.textContent = "✕";
      del.addEventListener("click", async () => {
        extensions.custom_tools = extensions.custom_tools.filter((x) => x.id !== tl.id);
        await saveExtensionsState();
      });
      right.append(toggle, del);
      row.append(left, right);
      toolsListEl.appendChild(row);
    }
  }

  // MCP серверы
  mcpListEl.innerHTML = "";
  if (!extensions.mcp_servers?.length) {
    mcpListEl.innerHTML = `<div class="text-[#707070] py-1">Нет MCP-серверов</div>`;
  } else {
    for (const srv of extensions.mcp_servers) {
      const row = document.createElement("div");
      row.className = "flex items-center justify-between gap-2 rounded-xl bg-[#121212] border border-white/[0.06] px-3 py-2";
      const left = document.createElement("div");
      left.className = "min-w-0";
      const target = srv.transport === "http" ? srv.url : `${srv.command || ""} ${srv.args || ""}`;
      const toolCount = Array.isArray(srv.cachedTools) ? srv.cachedTools.length : 0;
      left.innerHTML = `<div class="text-[#f2f2f2] truncate">${escapeHtml(srv.name)} <span class="text-[10px] text-[#7a7a7a]">(${srv.transport || "stdio"}${toolCount ? ` · ${toolCount} tools` : ""})</span></div><div class="text-[11px] text-[#7a7a7a] truncate">${escapeHtml(target)}</div>`;
      const right = document.createElement("div");
      right.className = "flex items-center gap-1.5 shrink-0";

      const testBtn = document.createElement("button");
      testBtn.type = "button";
      testBtn.className = "rounded-full bg-[#242424] hover:bg-[#323232] text-[#d8d8d8] px-2.5 py-0.5 cursor-pointer";
      testBtn.textContent = "Проверить";
      testBtn.addEventListener("click", async () => {
        testBtn.textContent = "...";
        const res = await callBackend("mcp_test", { id: srv.id });
        if (res?.ok) {
          if (res.extensions) extensions = res.extensions;
          renderExtensionsSettings();
        } else {
          testBtn.textContent = "Ошибка";
          testBtn.title = res?.error || "Ошибка";
          setTimeout(() => {
            testBtn.textContent = "Проверить";
          }, 2000);
        }
      });

      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = `px-2 py-0.5 rounded-full cursor-pointer ${srv.enabled !== false ? "bg-white text-[#0e0e0e]" : "bg-[#262626] text-[#9a9a9a]"}`;
      toggle.textContent = srv.enabled !== false ? "Вкл" : "Выкл";
      toggle.addEventListener("click", async () => {
        srv.enabled = srv.enabled === false;
        await saveExtensionsState();
      });

      const del = document.createElement("button");
      del.type = "button";
      del.className = "text-[#7a7a7a] hover:text-white cursor-pointer px-1";
      del.textContent = "✕";
      del.addEventListener("click", async () => {
        extensions.mcp_servers = extensions.mcp_servers.filter((x) => x.id !== srv.id);
        await saveExtensionsState();
      });
      right.append(testBtn, toggle, del);
      row.append(left, right);
      mcpListEl.appendChild(row);
    }
  }

  // Плагины
  pluginsListEl.innerHTML = "";
  if (!extensions.plugins?.length) {
    pluginsListEl.innerHTML = `<div class="text-[#707070] py-1">Нет плагинов</div>`;
  } else {
    for (const pl of extensions.plugins) {
      const row = document.createElement("div");
      row.className = "flex items-center justify-between gap-2 rounded-xl bg-[#121212] border border-white/[0.06] px-3 py-2";
      const left = document.createElement("div");
      left.className = "min-w-0";
      left.innerHTML = `<div class="text-[#f2f2f2] truncate">${escapeHtml(pl.name)}</div><div class="text-[11px] text-[#7a7a7a] truncate">${escapeHtml(pl.description || "")}</div>`;
      const right = document.createElement("div");
      right.className = "flex items-center gap-1.5 shrink-0";
      if (!pl.readonly) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = `px-2 py-0.5 rounded-full cursor-pointer ${pl.enabled !== false ? "bg-white text-[#0e0e0e]" : "bg-[#262626] text-[#9a9a9a]"}`;
        toggle.textContent = pl.enabled !== false ? "Вкл" : "Выкл";
        toggle.addEventListener("click", async () => {
          pl.enabled = pl.enabled === false;
          await saveExtensionsState();
        });
        const del = document.createElement("button");
        del.type = "button";
        del.className = "text-[#7a7a7a] hover:text-white cursor-pointer px-1";
        del.textContent = "✕";
        del.addEventListener("click", async () => {
          extensions.plugins = extensions.plugins.filter((x) => x.id !== pl.id);
          await saveExtensionsState();
        });
        right.append(toggle, del);
      }
      row.append(left, right);
      pluginsListEl.appendChild(row);
    }
  }
}

async function loadExtensions() {
  const res = await callBackend("extensions_get", { workspacePath: state.workspacePath || "" });
  if (res?.ok && res.extensions) {
    extensions = res.extensions;
  }
  renderExtensionsSettings();
  updateHeroSummaryBadge();
}

async function saveExtensionsState() {
  const res = await callBackend("extensions_save", extensions);
  if (res?.ok && res.extensions) {
    extensions = res.extensions;
  }
  renderExtensionsSettings();
  updateHeroSummaryBadge();
}

function updateHeroSummaryBadge() {
  const skillsCount = (extensions.skills || []).filter((s) => s.enabled !== false).length;
  const mcpCount = (extensions.mcp_servers || []).filter((m) => m.enabled !== false).length;
  const ghActive = connectors.github?.enabled ? "github" : null;
  const parts = [`${state.model}`];
  if (skillsCount) parts.push(`${skillsCount} скил.`);
  if (mcpCount) parts.push(`${mcpCount} mcp`);
  if (ghActive) parts.push("github");
  parts.push("браузер");
  heroTopBtnLabel.textContent = parts.join(" · ");
}

// ---------------------------------------------------------------------------
// Коннекторы (GitHub)
// ---------------------------------------------------------------------------
function renderConnectorsSettings() {
  const gh = connectors.github || {};
  ghToggleBtn.textContent = gh.enabled ? "Вкл" : "Выкл";
  ghToggleBtn.className = gh.enabled
    ? "px-3.5 py-1 rounded-full text-[11.5px] font-medium cursor-pointer transition-colors bg-white text-[#0e0e0e]"
    : "px-3.5 py-1 rounded-full text-[11.5px] font-medium cursor-pointer transition-colors bg-[#262626] text-[#9a9a9a]";
  ghOwnerInput.value = gh.defaultOwner || "";
  ghTokenInput.placeholder = gh.hasToken
    ? "Токен сохранён (оставь пустым чтобы не менять)"
    : "GitHub Personal Access Token (ghp_... / github_pat_...)";
}

async function loadConnectors() {
  const res = await callBackend("connectors_get");
  if (res?.ok && res.connectors) {
    connectors = res.connectors;
  }
  renderConnectorsSettings();
  updateHeroSummaryBadge();
}

// ---------------------------------------------------------------------------
// Браузер Hoshi (встроенный Tauri WebView: фоновый / видимый takeover)
// ---------------------------------------------------------------------------
let browserWindowVisible = false;

function applyBrowserStatus(data) {
  if (!data) return;
  browserWindowVisible = Boolean(data.running && data.visible);
  if (data.running) {
    const modeStr = data.visible ? "окно открыто" : "в фоне";
    browserStatusTextEl.textContent = `${modeStr} • ${data.url || "about:blank"}`;
    if (data.url && document.activeElement !== browserAddressInput) browserAddressInput.value = data.url;
    headerBrowserDot.className = data.visible
      ? "w-1.5 h-1.5 rounded-full bg-white shadow-[0_0_6px_rgba(255,255,255,0.9)]"
      : "w-1.5 h-1.5 rounded-full bg-emerald-400";
  } else {
    browserStatusTextEl.textContent = "Остановлен (запустится по запросу)";
    headerBrowserDot.className = "w-1.5 h-1.5 rounded-full bg-[#666]";
  }
}

if (listen) {
  listen("hoshi://browser", (event) => {
    if (event?.payload) applyBrowserStatus(event.payload);
  });
}

async function refreshBrowserStatus() {
  if (!invoke) {
    browserStatusTextEl.textContent = "Доступно только в Tauri";
    return;
  }
  const data = await callBackend("browser_status");
  applyBrowserStatus(data);
}

async function openBrowserTakeover(visible = true) {
  const data = await callBackend("browser_takeover", { visible });
  applyBrowserStatus(data);
  return data;
}

async function loadStoragePaths() {
  const result = await callBackend("storage_paths");
  if (result?.ok) {
    storagePathTextEl.textContent = `Настройки и чаты: ${result.configDir}\nПользовательские данные: ${result.dataDir}`;
  } else if (!invoke) {
    storagePathTextEl.textContent = "В браузерном режиме данные хранятся в localStorage.";
  } else {
    storagePathTextEl.textContent = "Папки данных недоступны.";
  }
}

// ---------------------------------------------------------------------------
// Автодополнение @скиллов в поле ввода
// ---------------------------------------------------------------------------
function updateSkillAutocomplete() {
  const cursor = promptInputEl.selectionStart || 0;
  const before = promptInputEl.value.slice(0, cursor);
  const match = before.match(/(^|\s)@([A-Za-z0-9._-]*)$/);
  if (!match) {
    skillAutocompleteEl.classList.add("hidden");
    return;
  }

  const query = match[2].toLowerCase();
  const activeSkills = (extensions.skills || []).filter(
    (s) => s.enabled !== false && s.name.toLowerCase().includes(query)
  );
  if (!activeSkills.length) {
    skillAutocompleteEl.classList.add("hidden");
    return;
  }

  skillAutocompleteEl.innerHTML = "";
  for (const sk of activeSkills.slice(0, 8)) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className =
      "w-full text-left px-3 py-2 rounded-xl hover:bg-[#2a2a2a] cursor-pointer transition-colors";
    btn.innerHTML = `<div class="text-[#f2f2f2] font-medium">@${escapeHtml(sk.name)}</div><div class="text-[11px] text-[#7a7a7a] truncate">${escapeHtml(sk.description || "")}</div>`;
    btn.addEventListener("click", () => {
      const start = cursor - match[2].length - 1;
      const val = promptInputEl.value;
      promptInputEl.value = val.slice(0, start) + `@${sk.name} ` + val.slice(cursor);
      const nextPos = start + sk.name.length + 2;
      promptInputEl.setSelectionRange(nextPos, nextPos);
      skillAutocompleteEl.classList.add("hidden");
      promptInputEl.focus();
    });
    skillAutocompleteEl.appendChild(btn);
  }
  skillAutocompleteEl.classList.remove("hidden");
}

// ---------------------------------------------------------------------------
// Память
// ---------------------------------------------------------------------------
function renderMemories() {
  memoryCountEl.textContent = `(${memories.length})`;
  memoryListEl.innerHTML = "";
  if (!memories.length) {
    const empty = document.createElement("li");
    empty.className = "text-[#7a7a7a] px-2 py-1";
    empty.textContent = "Пока ничего не запомнено";
    memoryListEl.appendChild(empty);
    return;
  }

  for (const item of memories) {
    const li = document.createElement("li");
    li.className =
      "flex items-center justify-between gap-2 rounded-xl bg-[#121212] border border-white/[0.06] px-3 py-2 text-[#d8d8d8]";

    const span = document.createElement("span");
    span.className = "break-words min-w-0 flex-1";
    span.textContent = item.text;

    const del = document.createElement("button");
    del.type = "button";
    del.title = "Удалить факт";
    del.className = "text-[#7a7a7a] hover:text-white cursor-pointer shrink-0";
    del.textContent = "✕";
    del.addEventListener("click", () => deleteMemoryItem(item.id));

    li.append(span, del);
    memoryListEl.appendChild(li);
  }
}

async function callMemoryAction(action, payloadObj = {}) {
  const data = await callBackend(action, payloadObj);
  if (data?.ok && Array.isArray(data.items)) {
    memories = data.items;
    renderMemories();
  }
  return data;
}

async function loadMemories() {
  await callMemoryAction("memory_list");
}

async function addMemoryItem() {
  const text = memoryInputEl.value.trim();
  if (!text) return;
  memoryInputEl.value = "";
  await callMemoryAction("memory_add", { text });
}

async function deleteMemoryItem(id) {
  await callMemoryAction("memory_delete", { id });
}

async function clearMemoryItems() {
  await callMemoryAction("memory_clear");
}

// ---------------------------------------------------------------------------
// Оптимизированный rAF-стриминг и управление генерацией
// ---------------------------------------------------------------------------
const activeStreams = new Map();
const recentAttachments = new Map();
const dirtyStreamIds = new Set();
let rafScheduled = false;

function getStreamNodes(msgId) {
  const wrap = messagesContainerEl.querySelector(`[data-msg-id="${msgId}"]`);
  if (!wrap) return null;
  return {
    metaEl: wrap.querySelector('[data-role="meta"]'),
    browserBar: wrap.querySelector('[data-role="browser-bar"]'),
    activity: wrap.querySelector('[data-role="activity"]'),
    thoughtWrap: wrap.querySelector('[data-role="thought-wrap"]'),
    thoughtLabel: wrap.querySelector('[data-role="thought-label"]'),
    thoughtBody: wrap.querySelector('[data-role="thought-body"]'),
    textEl: wrap.querySelector('[data-role="text"]'),
  };
}

function flushDirtyStreams() {
  rafScheduled = false;
  const nearBottom =
    messagesScrollEl.scrollHeight - messagesScrollEl.scrollTop - messagesScrollEl.clientHeight < 140;

  for (const reqId of dirtyStreamIds) {
    const stream = activeStreams.get(reqId);
    if (!stream) continue;
    const nodes = getStreamNodes(stream.msg.id);
    if (!nodes) continue;

    if (stream.dirtyThought && nodes.thoughtWrap) {
      stream.dirtyThought = false;
      const isDone = Boolean(stream.finished || stream.cancelled || stream.error);
      const showThought = Boolean(
        stream.msg.thought || stream.msg.isThinking || (!isDone && !stream.hasDelta)
      );
      nodes.thoughtWrap.classList.toggle("hidden", !showThought);
      if (nodes.thoughtLabel) {
        const stillThinking = Boolean(stream.msg.isThinking || (!isDone && !stream.hasDelta));
        nodes.thoughtLabel.textContent = stillThinking ? "Думает..." : "Мысли";
      }
      if (nodes.thoughtBody) {
        const nextText = stream.msg.thought || (!isDone ? "Ожидание мыслей модели..." : "");
        const prevText = nodes.thoughtBody.textContent || "";
        const thoughtNearBottom =
          nodes.thoughtBody.scrollHeight -
            nodes.thoughtBody.scrollTop -
            nodes.thoughtBody.clientHeight <
          48;
        if (
          stream.msg.thought &&
          prevText &&
          prevText !== "Ожидание мыслей модели..." &&
          nextText.startsWith(prevText) &&
          nextText.length > prevText.length
        ) {
          nodes.thoughtBody.append(document.createTextNode(nextText.slice(prevText.length)));
        } else if (prevText !== nextText) {
          nodes.thoughtBody.textContent = nextText;
        }
        if (stream.msg.thoughtOpen && thoughtNearBottom) {
          nodes.thoughtBody.scrollTop = nodes.thoughtBody.scrollHeight;
        }
      }
    }

    if (stream.dirtyText && nodes.textEl) {
      stream.dirtyText = false;
      renderMarkdownInto(nodes.textEl, stream.msg.text, !stream.finished && !stream.cancelled && !stream.error);
    }

    if (stream.dirtyMeta && nodes.metaEl) {
      stream.dirtyMeta = false;
      nodes.metaEl.textContent = stream.msg.meta;
    }
    if (stream.dirtyActivity && nodes.activity) {
      stream.dirtyActivity = false;
      renderActivity(nodes.activity, stream.msg.activities);
      renderBrowserBadges(nodes.browserBar, stream.msg.browserUrls);
    }
  }

  dirtyStreamIds.clear();
  if (nearBottom) {
    messagesScrollEl.scrollTop = messagesScrollEl.scrollHeight;
  }
}

function scheduleStreamFlush(reqId) {
  dirtyStreamIds.add(reqId);
  if (!rafScheduled) {
    rafScheduled = true;
    requestAnimationFrame(flushDirtyStreams);
  }
}

function receiveStreamEvent(stream, ev) {
    if (!ev || !activeStreams.has(stream.requestId)) return;
    if (ev.type === "started") {
      stream.started = true;
      if (stream.stopRequested) requestStop(stream);
    } else if (ev.type === "context") {
      stream.chat.context = {
        model: stream.model, providerId: stream.providerId, input: ev.input,
        estimated: ev.estimated, limit: ev.limit,
        omitted: ev.omitted ?? stream.chat.context?.omitted ?? 0,
      };
      renderContext();
    } else if (ev.type === "tool_start" || ev.type === "tool_end") {
      if (ev.type === "tool_start") {
        stream.msg.activities.push({ ...ev, status: "running" });
        stream.msg.meta = `${stream.model} · ${ev.label}`;
      } else {
        const entry = stream.msg.activities.find((a) => a.id === ev.id);
        if (entry) Object.assign(entry, { status: ev.ok ? "done" : "error", preview: ev.preview });
        stream.msg.meta = `${stream.model} · Продолжает работу`;
      }
      stream.msg.isThinking = false;
      stream.dirtyThought = stream.dirtyMeta = stream.dirtyActivity = true;
      scheduleStreamFlush(stream.requestId);
    } else if (ev.type === "memory_updated") {
      loadMemories();
    } else if (ev.type === "browser_used" && ev.url) {
      stream.msg.browserUrls = stream.msg.browserUrls || [];
      if (!stream.msg.browserUrls.includes(ev.url)) {
        stream.msg.browserUrls.push(ev.url);
        stream.dirtyActivity = true;
        scheduleStreamFlush(stream.requestId);
      }
      refreshBrowserStatus();
    } else if (ev.type === "thought_delta" && ev.text) {
      stream.msg.isThinking = true;
      stream.msg.thought = (stream.msg.thought || "") + ev.text;
      stream.dirtyThought = true;
      scheduleStreamFlush(stream.requestId);
    } else if (ev.type === "delta" && ev.text) {
      if (stream.msg.isThinking) {
        stream.msg.isThinking = false;
        stream.dirtyThought = true;
      }
      if (!stream.hasDelta) {
        stream.hasDelta = true;
        stream.msg.text = ev.text;
      } else {
        stream.msg.text += ev.text;
      }
      stream.dirtyText = true;
      if (!stream.msg.thought) {
        stream.dirtyThought = true;
      }
      scheduleStreamFlush(stream.requestId);
    } else if (ev.type === "done") {
      stream.msg.isThinking = false;
      stream.finished = true;
      stream.complete(ev);
      if (!stream.hasDelta && !stream.msg.activities.length) stream.msg.text = "(пустой ответ)";
      stream.dirtyThought = true;
      stream.dirtyText = true;
      scheduleStreamFlush(stream.requestId);
    } else if (ev.type === "cancelled") {
      stream.msg.isThinking = false;
      stream.cancelled = true;
      stream.complete(ev);
      stream.dirtyThought = true;
      stream.dirtyText = true;
      scheduleStreamFlush(stream.requestId);
    } else if (ev.type === "error") {
      stream.msg.isThinking = false;
      stream.error = ev.error || "неизвестная ошибка";
      stream.errorDetails = ev.details || "";
      stream.complete(ev);
      stream.dirtyThought = true;
      stream.dirtyText = true;
      scheduleStreamFlush(stream.requestId);
    }
}

function setSendingState(sending) {
  isSending = sending;
  const stoppable = sending && Boolean(currentRequestId);
  sendBtn.title = stoppable ? "Остановить агента" : "Отправить";
  sendBtn.setAttribute("aria-label", sendBtn.title);
  sendBtn.disabled = sending && !stoppable;
  sendIconEl.classList.toggle("hidden", stoppable);
  stopIconEl.classList.toggle("hidden", !stoppable);
}

async function requestStop(stream) {
  try {
    await invoke("stop_python_stream", { requestId: stream.requestId });
  } catch {
    if (currentRequestId !== stream.requestId) return;
    stream.stopRequested = false;
    runNoticeEl.textContent = "Не удалось отправить остановку. Повторите попытку.";
    sendBtn.disabled = false;
  }
}

function stopCurrentGeneration() {
  const stream = activeStreams.get(currentRequestId);
  if (!stream || stream.stopRequested || stream.finished) return;
  stream.stopRequested = true;
  runNoticeEl.textContent = "Останавливаю агента…";
  sendBtn.disabled = true;
  if (stream.started) requestStop(stream);
}

async function sendUserMessage(chat, text, attachedFiles, skipUserAppend = false) {
  runNoticeEl.textContent = "";
  const messagesBefore = skipUserAppend ? chat.messages.slice(0, -1) : chat.messages;
  const history = messagesBefore.filter((m) => !m.isError && !m.isStreaming && (!m.interrupted || m.partialText))
    .map((m) => ({ role: m.role, text: [m.partialText || m.text, m.files?.length ? `Файлы: ${m.files.join(", ")}` : ""].filter(Boolean).join("\n") }));

  if (!skipUserAppend) {
    const id = `user-${crypto.randomUUID()}`;
    chat.messages.push({
      id,
      role: "user",
      text,
      files: attachedFiles.map((f) => f.name),
    });
    if (attachedFiles.length) {
      recentAttachments.set(id, attachedFiles);
      if (recentAttachments.size > 4) recentAttachments.delete(recentAttachments.keys().next().value);
    }
  }

  const pendingReply = {
    id: `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
    role: "assistant",
    meta: `${state.model} • ...`,
    text: "",
    thought: "",
    thoughtOpen: false,
    isThinking: false,
    isStreaming: true,
    browserUrls: [],
    activities: [],
  };
  chat.messages.push(pendingReply);

  saveState();
  renderChat();

  setSendingState(true);
  const startedAt = performance.now();
  const effectiveMode = chat.chatMode || state.chatMode || "chat";
  const boundProj = state.projects.find((p) => p.id === chat.projectId && p.chatMode === "code");
  const effectiveWorkspace =
    effectiveMode === "code" ? chat.workspacePath || boundProj?.path || state.workspacePath || "" : "";

  const selection = { model: state.model, providerId: state.providerId };
  const interactionScope = JSON.stringify([selection.providerId, selection.model, effectiveWorkspace]);
  const previousInteractionId = !skipUserAppend && chat.interactionScope === interactionScope &&
    !messagesBefore.at(-1)?.interrupted && !messagesBefore.at(-1)?.isError ? chat.interactionId : null;
  chat.interactionId = null;
  const payloadStr = JSON.stringify({
    text,
    files: attachedFiles,
    history,
    providerId: state.providerId,
    model: state.model,
    effort: state.effort,
    chatMode: effectiveMode,
    workspacePath: effectiveWorkspace,
    previousInteractionId,
  });

  let statusLabel = "Выполнено";

  try {
    if (invoke && state.backendCmd === "call_python" && Channel) {
      const requestId = `req-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      currentRequestId = requestId;
      setSendingState(true);
      let complete;
      const terminal = new Promise((resolve) => { complete = resolve; });
      const streamState = {
        requestId,
        chat,
        msg: pendingReply,
        ...selection,
        complete,
        hasDelta: false,
        finished: false,
        cancelled: false,
        error: null,
        errorDetails: "",
        dirtyText: false,
        dirtyThought: false,
        dirtyMeta: false,
      };
      activeStreams.set(requestId, streamState);
      const onEvent = new Channel((ev) => receiveStreamEvent(streamState, ev));

      let timer;
      try {
        const worker = invoke("call_python_stream", {
          requestId,
          action: "chat_stream",
          payload: payloadStr,
          onEvent,
        }).then(() => {
          return new Promise((_, reject) => {
            timer = setTimeout(() => reject(new Error("Поток завершился без итогового события.")), 5000);
          });
        });
        const result = await Promise.race([terminal, worker]);
        if (result.type === "cancelled") {
          statusLabel = "Остановлено";
          pendingReply.interrupted = true;
          pendingReply.partialText = streamState.hasDelta ? pendingReply.text : "";
          if (!streamState.hasDelta) {
            pendingReply.text = "Генерация остановлена.";
          }
        } else if (result.type === "error") {
          throw new Error(result.error);
        } else {
          if (result.limited) statusLabel = "Лимит шагов";
          chat.interactionId = result.interaction_id || null;
          chat.interactionScope = interactionScope;
        }
      } catch (err) {
        statusLabel = "Ошибка";
        pendingReply.isError = true;
        pendingReply.partialText = streamState.hasDelta ? pendingReply.text : "";
        pendingReply.text = streamState.error || err.message || String(err);
        pendingReply.errorDetails = streamState.errorDetails;
      } finally {
        clearTimeout(timer);
        activeStreams.delete(requestId);
        dirtyStreamIds.delete(requestId);
        currentRequestId = null;
      }
    } else if (invoke) {
      try {
        const raw = await invoke(state.backendCmd, {
          action: "chat",
          payload: payloadStr,
        });
        try {
          const data = JSON.parse(raw);
          if (data && typeof data === "object") {
            if (data.ok) {
              pendingReply.text = data.text || "(пустой ответ)";
              if (data.thought) pendingReply.thought = data.thought;
              if (data.interaction_id) {
                chat.interactionId = data.interaction_id;
                chat.interactionScope = interactionScope;
              }
            } else {
              statusLabel = "Ошибка";
              pendingReply.isError = true;
              pendingReply.text = data.error || "неизвестная ошибка";
              pendingReply.errorDetails = data.details || "";
            }
          } else {
            pendingReply.text = String(raw);
          }
        } catch {
          pendingReply.text = String(raw);
        }
      } catch (err) {
        statusLabel = "Ошибка";
        pendingReply.isError = true;
        pendingReply.text = String(err);
      }
    } else {
      pendingReply.text = `[${state.backendLabel} / ${state.model}]: ${text || "файлы получены"}`;
    }
  } finally {
    const elapsed = ((performance.now() - startedAt) / 1000).toFixed(1).replace(".", ",");
    pendingReply.isThinking = false;
    pendingReply.isStreaming = false;
    for (const action of pendingReply.activities) {
      if (action.status === "running") action.status = "interrupted";
    }
    pendingReply.meta = `${selection.model} · ${statusLabel} · ${elapsed} с`;
    runNoticeEl.textContent = "";
    setSendingState(false);
    currentRequestId = null;
    saveState();
    renderChat();
  }
}

async function handleSend() {
  if (isSending) {
    await stopCurrentGeneration();
    return;
  }

  const text = promptInputEl.value.trim();
  if (!text && !pendingFiles.length) return;

  const attachedFiles = [...pendingFiles];
  const mode = state.chatMode === "code" ? "code" : "chat";
  if (mode === "code") {
    const rawPath = workspacePathInput.value.trim() || state.workspacePath || "";
    const curProj = state.projects.find((p) => p.id === state.activeProjectId && p.chatMode === "code");
    if (rawPath && (!curProj || curProj.path.replace(/\/+$/, "") !== rawPath.replace(/\/+$/, ""))) {
      ensureCodeProjectForPath(rawPath);
    }
  }

  let chat = state.chats.find((c) => c.id === state.activeChatId && (c.chatMode || "chat") === mode);
  if (!chat) {
    const id = `chat-${Date.now()}`;
    const boundProj = state.projects.find((p) => p.id === state.activeProjectId && (p.chatMode || "chat") === mode);
    const boundPath = mode === "code" ? boundProj?.path || state.workspacePath || "" : "";
    chat = {
      id,
      title: (text || attachedFiles[0].name).slice(0, 32),
      chatMode: mode,
      projectId: boundProj ? boundProj.id : null,
      workspacePath: boundPath,
      interactionId: null,
      messages: [],
    };
    state.chats.unshift(chat);
    state.activeChatId = id;
    state.activeChatByMode[mode] = id;
    renderSidebar();
  }

  promptInputEl.value = "";
  promptInputEl.style.height = "auto";
  pendingFiles = [];
  skillAutocompleteEl.classList.add("hidden");
  renderPendingFiles();

  await sendUserMessage(chat, text, attachedFiles, false);
}

// ---------------------------------------------------------------------------
// Настройки (табы и события)
// ---------------------------------------------------------------------------
function openSettingsModal(tab = "general") {
  currentSettingsTab = tab;
  document.querySelectorAll(".settings-tab-btn").forEach((btn) => {
    const active = btn.dataset.settingsTab === currentSettingsTab;
    btn.className = active
      ? "settings-tab-btn px-3 py-1.5 rounded-full text-[12px] cursor-pointer transition-colors bg-white text-[#0e0e0e] font-medium"
      : "settings-tab-btn px-3 py-1.5 rounded-full text-[12px] cursor-pointer transition-colors text-[#9a9a9a] hover:text-white hover:bg-[#242424]";
  });
  document.querySelectorAll(".settings-panel").forEach((panel) => {
    panel.classList.toggle("hidden", panel.dataset.tabPanel !== currentSettingsTab);
  });

  settingsModal.classList.remove("hidden");
  loadProviders();
  loadExtensions();
  loadConnectors();
  loadMemories();
  refreshBrowserStatus();
  loadStoragePaths();
}

document.querySelectorAll(".settings-tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => openSettingsModal(btn.dataset.settingsTab));
});

const TEXT_FILE_EXTS = /\.(txt|md|json|py|js|ts|jsx|tsx|lua|rs|toml|yaml|yml|html|css|csv|log|sh|sql|xml)$/i;

async function readAttachedFile(file) {
  const base = { name: file.name, mime_type: file.type || "application/octet-stream" };
  if (file.type.startsWith("image/") && file.size <= 5 * 1024 * 1024) {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    const commaIdx = dataUrl.indexOf(",");
    if (commaIdx !== -1) {
      return { ...base, data: dataUrl.slice(commaIdx + 1) };
    }
  } else if ((file.type.startsWith("text/") || TEXT_FILE_EXTS.test(file.name)) && file.size <= 80 * 1024) {
    return { ...base, text_content: await file.text() };
  }
  return base;
}

async function createProject() {
  if (state.chatMode === "code") {
    let picked = "";
    const res = await callBackend("pick_folder");
    if (res?.ok && res.path) {
      picked = res.path;
    } else if (!res?.cancelled) {
      const manual = window.prompt("Путь к папке проекта:", state.workspacePath || "");
      if (manual && manual.trim()) picked = manual.trim();
    }
    if (!picked) return;

    const proj = ensureCodeProjectForPath(picked);
    if (proj) {
      const firstChat = state.chats.find((c) => c.chatMode === "code" && c.projectId === proj.id);
      state.activeChatId = firstChat ? firstChat.id : null;
      state.activeChatByMode.code = state.activeChatId;
      saveState();
      renderSidebar();
      renderChat();
      renderChatModeUI();
      loadExtensions();
    }
    return;
  }

  const name = window.prompt("Название проекта:");
  if (!name || !name.trim()) return;
  const project = { id: `proj-${Date.now()}`, name: name.trim(), path: "", chatMode: "chat" };
  state.projects.unshift(project);
  state.activeProjectId = project.id;
  state.activeProjectByMode.chat = project.id;
  saveState();
  renderSidebar();
}

// Слушатели событий
promptInputEl.addEventListener("input", () => {
  promptInputEl.style.height = "auto";
  promptInputEl.style.height = `${Math.min(promptInputEl.scrollHeight, 176)}px`;
  updateSkillAutocomplete();
});

toggleSidebarBtn.addEventListener("click", () => {
  if (window.matchMedia("(max-width: 640px)").matches) {
    sidebarEl.classList.toggle("sidebar-open");
    return;
  }
  sidebarEl.classList.toggle("w-[272px]");
  sidebarEl.classList.toggle("w-0");
  sidebarEl.classList.toggle("border-r");
});

searchInputEl.addEventListener("input", (e) => {
  searchQuery = e.target.value;
  renderSidebar();
});

newChatBtn.addEventListener("click", () => {
  const mode = state.chatMode === "code" ? "code" : "chat";
  state.activeChatId = null;
  state.activeChatByMode[mode] = null;
  saveState();
  renderSidebar();
  renderChat();
  renderChatModeUI();
  promptInputEl.focus();
});

clearProjectFilterBtn.addEventListener("click", () => {
  const mode = state.chatMode === "code" ? "code" : "chat";
  state.activeProjectId = null;
  state.activeProjectByMode[mode] = null;
  saveState();
  renderSidebar();
  renderChatModeUI();
});

addProjectBtn.addEventListener("click", createProject);

document.querySelectorAll(".chat-mode-btn, .sidebar-mode-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    switchChatMode(btn.dataset.chatMode || "chat");
  });
});

workspacePathInput.addEventListener("change", () => {
  const path = workspacePathInput.value.trim();
  if (path) {
    ensureCodeProjectForPath(path);
    const activeChat = state.chats.find((c) => c.id === state.activeChatId && c.chatMode === "code");
    if (activeChat && activeChat.messages.length === 0) {
      activeChat.workspacePath = path;
      activeChat.projectId = state.activeProjectId;
      saveState();
    }
    loadExtensions();
  } else {
    state.workspacePath = "";
    saveState();
    renderChatModeUI();
  }
});

pickWorkspaceBtn.addEventListener("click", async () => {
  const res = await callBackend("pick_folder");
  if (res?.ok && res.path) {
    ensureCodeProjectForPath(res.path);
    loadExtensions();
  }
});

attachBtn.addEventListener("click", () => fileInputEl.click());
fileInputEl.addEventListener("change", async () => {
  const files = Array.from(fileInputEl.files || []);
  fileInputEl.value = "";
  for (const f of files) {
    pendingFiles.push(await readAttachedFile(f));
  }
  renderPendingFiles();
});

headerBrowserBtn.addEventListener("click", () => openBrowserTakeover(!browserWindowVisible));
browserQuickBtn.addEventListener("click", () => openBrowserTakeover(!browserWindowVisible));
browserTakeoverBtn.addEventListener("click", () => openBrowserTakeover(true));
browserHideBtn.addEventListener("click", () => openBrowserTakeover(false));
browserCloseBtn.addEventListener("click", async () => {
  await callBackend("browser_close");
  refreshBrowserStatus();
});
browserAddressForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const address = browserAddressInput.value.trim();
  if (!address) return;
  browserStatusTextEl.textContent = "Открываю страницу…";
  const result = await callBackend("browser_go", { url: address });
  if (result?.ok === false) browserStatusTextEl.textContent = result.error;
  else applyBrowserStatus(result);
});
browserBackBtn.addEventListener("click", async () => {
  const result = await callBackend("browser_history_back");
  if (result?.ok === false) browserStatusTextEl.textContent = result.error;
  else applyBrowserStatus(result);
});
browserReloadBtn.addEventListener("click", async () => {
  const result = await callBackend("browser_reload");
  if (result?.ok === false) browserStatusTextEl.textContent = result.error;
  else applyBrowserStatus(result);
});

heroTopBtn.addEventListener("click", () => openSettingsModal("extensions"));

chatActionsBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  const isHidden = chatActionsMenu.classList.contains("hidden");
  closeAllMenus();
  if (isHidden) chatActionsMenu.classList.remove("hidden");
});

renameChatBtn.addEventListener("click", () => {
  closeAllMenus();
  const chat = state.chats.find((c) => c.id === state.activeChatId);
  if (!chat) return;
  const next = window.prompt("Новое название чата:", chat.title);
  if (next && next.trim()) {
    chat.title = next.trim();
    saveState();
    renderSidebar();
    renderChat();
  }
});

deleteChatBtn.addEventListener("click", () => {
  closeAllMenus();
  if (!state.activeChatId) return;
  const mode = state.chatMode === "code" ? "code" : "chat";
  state.chats = state.chats.filter((c) => c.id !== state.activeChatId);
  const fallback = state.chats.find(
    (c) =>
      (c.chatMode || "chat") === mode &&
      (!state.activeProjectId || c.projectId === state.activeProjectId)
  );
  state.activeChatId = fallback?.id ?? null;
  state.activeChatByMode[mode] = state.activeChatId;
  saveState();
  renderSidebar();
  renderChat();
});

document.querySelectorAll(".backend-option").forEach((opt) => {
  opt.addEventListener("click", () => {
    state.backendCmd = opt.dataset.backend;
    state.backendLabel = opt.dataset.label;
    saveState();
    renderControls();
  });
});

document.querySelectorAll(".dropdown-trigger").forEach((trigger) => {
  trigger.addEventListener("click", (e) => {
    e.stopPropagation();
    const key = trigger.dataset.dropdown;
    const menu = document.querySelector(`[data-menu="${key}"]`);
    const isHidden = menu.classList.contains("hidden");
    closeAllMenus();
    if (isHidden) {
      if (key === "model") {
        modelProviderFilterId = state.providerId;
        modelSearchQuery = "";
        if (modelSearchInput) modelSearchInput.value = "";
        renderModelDropdown();
        requestAnimationFrame(() => modelSearchInput?.focus({ preventScroll: true }));
      }
      menu.classList.remove("hidden");
    }
  });
});

modelSearchInput?.addEventListener("input", (e) => {
  modelSearchQuery = e.target.value;
  renderModelDropdown();
});

modelSearchInput?.addEventListener("click", (e) => e.stopPropagation());

modelProviderSelect?.addEventListener("change", (e) => {
  modelProviderFilterId = e.target.value || null;
  renderModelDropdown();
});

modelProviderSelect?.addEventListener("click", (e) => e.stopPropagation());

openProvidersBtn.addEventListener("click", () => {
  closeAllMenus();
  openSettingsModal("providers");
});

document.querySelectorAll(".prov-kind-btn").forEach((btn) => {
  btn.addEventListener("click", () => setProvKindToggle(btn.dataset.provKind));
});

document.querySelectorAll(".mcp-transport-btn").forEach((btn) => {
  btn.addEventListener("click", () => setMcpTransportToggle(btn.dataset.mcpTransport));
});

toggleAddProviderBtn.addEventListener("click", () => {
  editingProviderId = null;
  provNameInput.value = "";
  setProvKindToggle("openai");
  provUrlInput.value = "";
  provKeyInput.value = "";
  provKeyInput.placeholder = "API Key (необязательно для локальных)";
  provModelsInput.value = "";
  provFormStatus.classList.add("hidden");
  addProviderForm.classList.toggle("hidden");
});

cancelAddProviderBtn.addEventListener("click", () => {
  editingProviderId = null;
  addProviderForm.classList.add("hidden");
});

provAutoparseBtn.addEventListener("click", async () => {
  provFormStatus.classList.remove("hidden");
  provFormStatus.textContent = "Парсинг моделей...";
  const res = await callBackend("providers_fetch_models", {
    providerId: editingProviderId || undefined,
    kind: selectedProvKind,
    baseUrl: provUrlInput.value.trim(),
    apiKey: provKeyInput.value.trim(),
  });
  if (res?.ok && Array.isArray(res.models)) {
    provModelsInput.value = res.models.join(", ");
    provFormStatus.textContent = `Найдено моделей: ${res.models.length}`;
    if (res.providers) {
      providers = res.providers;
      renderControls();
      renderProvidersSettings();
    }
  } else {
    provFormStatus.textContent = res?.error || "Не удалось получить модели";
  }
});

addProviderForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = provNameInput.value.trim();
  const kind = selectedProvKind;
  const baseUrl = provUrlInput.value.trim();
  const apiKey = provKeyInput.value.trim();
  const models = provModelsInput.value
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);

  if (!name) return;

  let next;
  if (editingProviderId) {
    next = providers.map((p) => {
      if (p.id !== editingProviderId) return { ...p, keepApiKey: true };
      return {
        ...p,
        name,
        kind,
        baseUrl,
        apiKey,
        keepApiKey: !apiKey,
        models: models.length ? models : p.models,
      };
    });
  } else {
    const id = `prov-${Date.now()}`;
    next = [
      ...providers.map((p) => ({ ...p, keepApiKey: true })),
      {
        id,
        name,
        kind,
        baseUrl,
        apiKey,
        models,
        builtin: false,
      },
    ];
    if (models.length) {
      state.providerId = id;
      state.model = models[0];
      saveState();
    }
  }

  editingProviderId = null;
  addProviderForm.classList.add("hidden");
  await persistProviders(next);
});

saveInstructionsBtn.addEventListener("click", async () => {
  extensions.instructions = customInstructionsInput.value;
  await saveExtensionsState();
  saveInstructionsBtn.textContent = "Сохранено";
  setTimeout(() => {
    saveInstructionsBtn.textContent = "Сохранить";
  }, 1200);
});

toggleAddSkillBtn.addEventListener("click", () => addSkillForm.classList.toggle("hidden"));
addSkillForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = skillNameInput.value.trim().replace(/^@/, "");
  const description = skillDescInput.value.trim();
  const prompt = skillPromptInput.value.trim();
  if (!name || !prompt) return;
  extensions.skills = [...(extensions.skills || []), { name, description, prompt, enabled: true }];
  skillNameInput.value = "";
  skillDescInput.value = "";
  skillPromptInput.value = "";
  addSkillForm.classList.add("hidden");
  await saveExtensionsState();
});

toggleAddToolBtn.addEventListener("click", () => addToolForm.classList.toggle("hidden"));
addToolForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = toolNameInput.value.trim();
  const description = toolDescInput.value.trim();
  const command = toolCmdInput.value.trim();
  const parameters = toolParamsInput.value.trim() || '{"type":"object","properties":{}}';
  if (!name || !command) return;
  extensions.custom_tools = [
    ...(extensions.custom_tools || []),
    { name, description, command, parameters, enabled: true },
  ];
  toolNameInput.value = "";
  toolDescInput.value = "";
  toolCmdInput.value = "";
  toolParamsInput.value = "";
  addToolForm.classList.add("hidden");
  await saveExtensionsState();
});

toggleAddMcpBtn.addEventListener("click", () => addMcpForm.classList.toggle("hidden"));
addMcpForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = mcpNameInput.value.trim();
  if (!name) return;
  extensions.mcp_servers = [
    ...(extensions.mcp_servers || []),
    {
      name,
      transport: selectedMcpTransport,
      command: mcpCmdInput.value.trim(),
      args: mcpArgsInput.value.trim(),
      url: mcpUrlInput.value.trim(),
      enabled: true,
    },
  ];
  mcpNameInput.value = "";
  mcpCmdInput.value = "";
  mcpArgsInput.value = "";
  mcpUrlInput.value = "";
  addMcpForm.classList.add("hidden");
  await saveExtensionsState();
});

toggleAddPluginBtn.addEventListener("click", () => addPluginForm.classList.toggle("hidden"));
addPluginForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = pluginNameInput.value.trim();
  const description = pluginDescInput.value.trim();
  if (!name) return;
  extensions.plugins = [...(extensions.plugins || []), { name, description, enabled: true }];
  pluginNameInput.value = "";
  pluginDescInput.value = "";
  addPluginForm.classList.add("hidden");
  await saveExtensionsState();
});

ghToggleBtn.addEventListener("click", async () => {
  connectors.github = { ...(connectors.github || {}), enabled: !connectors.github?.enabled, keepToken: true };
  const res = await callBackend("connectors_save", connectors);
  if (res?.ok && res.connectors) connectors = res.connectors;
  renderConnectorsSettings();
  updateHeroSummaryBadge();
});

ghSaveBtn.addEventListener("click", async () => {
  const token = ghTokenInput.value.trim();
  connectors.github = {
    ...(connectors.github || {}),
    token,
    keepToken: !token,
    defaultOwner: ghOwnerInput.value.trim(),
  };
  const res = await callBackend("connectors_save", connectors);
  if (res?.ok && res.connectors) connectors = res.connectors;
  ghTokenInput.value = "";
  renderConnectorsSettings();
  updateHeroSummaryBadge();
  ghStatusText.textContent = "Сохранено";
});

ghTestBtn.addEventListener("click", async () => {
  ghStatusText.textContent = "Проверка...";
  const res = await callBackend("connector_test", { id: "github" });
  ghStatusText.textContent = res?.ok ? `Подключен: @${res.login}` : res?.error || "Ошибка";
});

// Слайдер Reasoning effort внутри меню моделей
effortSection.addEventListener("click", (e) => e.stopPropagation());

function updateEffortFromPointer(clientX) {
  const levels = getEffortLevels();
  if (!levels.length) return;
  const rect = effortTrack.getBoundingClientRect();
  const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  const idx = Math.round(ratio * (levels.length - 1));
  if (state.effort !== levels[idx]) {
    state.effort = levels[idx];
    saveState();
    renderEffortBar();
  }
}

let draggingEffort = false;
effortTrack.addEventListener("pointerdown", (e) => {
  e.stopPropagation();
  draggingEffort = true;
  effortTrack.setPointerCapture(e.pointerId);
  updateEffortFromPointer(e.clientX);
});

effortTrack.addEventListener("pointermove", (e) => {
  if (!draggingEffort) return;
  updateEffortFromPointer(e.clientX);
});

effortTrack.addEventListener("pointerup", () => {
  draggingEffort = false;
});

effortTrack.addEventListener("pointercancel", () => {
  draggingEffort = false;
});

settingsBtn.addEventListener("click", () => openSettingsModal("general"));
closeSettingsBtn.addEventListener("click", () => settingsModal.classList.add("hidden"));
settingsModal.addEventListener("click", (e) => {
  if (e.target === settingsModal) settingsModal.classList.add("hidden");
});
memoryAddBtn.addEventListener("click", addMemoryItem);
memoryInputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    addMemoryItem();
  }
});
memoryClearBtn.addEventListener("click", clearMemoryItems);
clearStorageBtn.addEventListener("click", () => {
  localStorage.removeItem(STORAGE_KEY);
  state = loadState();
  renderSidebar();
  renderChat();
  renderChatModeUI();
  renderControls();
  saveState();
  settingsModal.classList.add("hidden");
});

document.addEventListener("click", closeAllMenus);

sendBtn.addEventListener("click", handleSend);
promptInputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    if (!isSending) handleSend();
  }
});

// Инициализация
setProvKindToggle("openai");
setMcpTransportToggle("stdio");
renderSidebar();
renderChat();
renderChatModeUI();
renderMemories();
renderControls();
loadProviders();
loadExtensions();
loadConnectors();
refreshBrowserStatus();

async function bootstrapFileState() {
  if (!invoke) return;
  try {
    const raw = await invoke("call_python", { action: "state_load", payload: "{}" });
    const result = JSON.parse(raw);
    if (result?.ok) {
      fileStateReady = true;
      if (result.exists) useLoadedState(result.state);
      saveState();
      renderSidebar();
      renderChat();
      renderChatModeUI();
      renderControls();
    }
  } catch {
    // Браузерный режим остаётся на localStorage, если Tauri ещё не доступен.
  }
}

bootstrapFileState();

window.addEventListener("pagehide", () => {
  if (!fileStateReady || !invoke) return;
  clearTimeout(stateSaveTimer);
  invoke("call_python", {
    action: "state_save",
    payload: JSON.stringify({ state }),
  }).catch(() => {});
});
