import { useEffect, useLayoutEffect, useRef, useState } from "react";
import gsap from "gsap";
import { Check, Copy, Loader2, Plus, RotateCcw, SendHorizontal, Trash2 } from "lucide-react";
import { ApiError, fmtMs, fmtTime, fmtUsd, sendRoute } from "../api";
import type { ChatMessage, ChatThread, StoredChatMessage, Tier } from "../types";
import { SafeMarkdown } from "./SafeMarkdown";

const THREADS_STORAGE_KEY = "playbook_router_chat_threads_v1";

const STARTERS: { label: string; preview: string; expectedTier: Tier; prompt: string }[] = [
  {
    label: "Grammar fix",
    preview: "Fix the grammar and return only the corrected sentence.",
    expectedTier: "budget",
    prompt: "Fix the grammar. Reply with only the corrected sentence: She don't likes apples.",
  },
  {
    label: "HTTP caching overview",
    preview: "Short overview of how HTTP caching headers work.",
    expectedTier: "mid",
    prompt: "Write a short overview of how HTTP caching headers work.",
  },
  {
    label: "Python mutable default bug",
    preview: "Debug a Python function that shares mutable default state across calls.",
    expectedTier: "flagship",
    prompt:
      "This Python function gives wrong results across calls. Explain why and fix it:\n```python\ndef add(item, bag=[]):\n    bag.append(item)\n    return bag\n```",
  },
  {
    label: "Distributed rate limiter",
    preview: "Design rate limiting across three servers: algorithm, shared state, and failure mode.",
    expectedTier: "flagship",
    prompt:
      "Design rate limiting for an API running on three servers. Cover the algorithm, where state lives, and what happens if that store fails.",
  },
];

function makeId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

function loadThreads(): ChatThread[] {
  try {
    const raw = localStorage.getItem(THREADS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveThreads(threads: ChatThread[]) {
  try {
    localStorage.setItem(THREADS_STORAGE_KEY, JSON.stringify(threads.slice(0, 30)));
  } catch {
    // ignore storage quota errors
  }
}

function tierBadgeClass(tier: string): string {
  if (tier === "budget") return "badge badge-budget";
  if (tier === "mid") return "badge badge-mid";
  if (tier === "flagship") return "badge badge-flagship";
  return "badge badge-neutral";
}

function summarizeTitle(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return clean.length > 36 ? `${clean.slice(0, 36)}…` : clean || "New chat";
}

export function PlaygroundTab({
  gatewayKey,
  onUnauthorized,
  onSuccess,
  demo = false,
}: {
  gatewayKey: string;
  onUnauthorized: () => void;
  onSuccess: () => void;
  demo?: boolean;
}) {
  const [threads, setThreads] = useState<ChatThread[]>(() => demo ? [] : loadThreads());
  const [activeId, setActiveId] = useState<string | null>(() => threads[0]?.id ?? null);
  const pending = useRef<AbortController | null>(null);
  useLayoutEffect(() => () => pending.current?.abort(), []);
  const [draft, setDraft] = useState("");
  const [forceTier, setForceTier] = useState<"" | Tier>("");
  const [bypassCache, setBypassCache] = useState(false);
  const [loading, setLoading] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const messagesContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const lastMsgRef = useRef<HTMLDivElement>(null);

  const activeThread = threads.find((t) => t.id === activeId) ?? null;
  const messages = activeThread?.messages ?? [];

  useEffect(() => {
    if (!demo) saveThreads(threads);
  }, [threads, demo]);

  useEffect(() => {
    const box = messagesContainerRef.current;
    if (box) {
      box.scrollTo({ top: box.scrollHeight, behavior: "smooth" });
    }
    if (lastMsgRef.current && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      gsap.fromTo(
        lastMsgRef.current,
        { autoAlpha: 0, y: 10 },
        { autoAlpha: 1, y: 0, duration: 0.25, ease: "power2.out", clearProps: "visibility,transform" },
      );
    }
  }, [messages.length, loading, activeId]);

  function autoResize(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(180, el.scrollHeight)}px`;
  }

  function startNewChat() {
    setActiveId(null);
    setDraft("");
    if (textareaRef.current) textareaRef.current.style.height = "auto";
    textareaRef.current?.focus();
  }

  function deleteThread(id: string) {
    setThreads((prev) => {
      const next = prev.filter((t) => t.id !== id);
      if (activeId === id) {
        setActiveId(next[0]?.id ?? null);
      }
      return next;
    });
  }

  function clearAllThreads() {
    setThreads([]);
    setActiveId(null);
    try {
      localStorage.removeItem(THREADS_STORAGE_KEY);
    } catch {
      // ignore
    }
  }

  async function copyText(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1400);
    } catch {
      // clipboard unavailable
    }
  }

  async function sendMessage(textOverride?: string, historyOverride?: ChatMessage[]) {
    if (demo) return;
    const content = (textOverride ?? draft).trim();
    if (!content || loading || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;

    const nowIso = new Date().toISOString();
    const userMsg: StoredChatMessage = {
      id: makeId(),
      role: "user",
      content,
      timestamp: nowIso,
    };

    const threadId = activeThread?.id ?? makeId();
    const priorHistory: ChatMessage[] =
      historyOverride ??
      (activeThread?.messages ?? [])
        .filter((m) => !m.error)
        .map((m) => ({ role: m.role, content: m.content }));
    const apiMessages: ChatMessage[] = [...priorHistory, { role: "user", content }];

    setThreads((prev) => {
      const exists = prev.some((t) => t.id === threadId);
      if (!exists) {
        return [
          {
            id: threadId,
            title: summarizeTitle(content),
            updatedAt: nowIso,
            messages: [userMsg],
          },
          ...prev,
        ];
      }
      return prev
        .map((t) =>
          t.id === threadId
            ? { ...t, updatedAt: nowIso, messages: [...t.messages, userMsg] }
            : t,
        )
        .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    });
    setActiveId(threadId);
    if (!textOverride) {
      setDraft("");
      if (textareaRef.current) textareaRef.current.style.height = "auto";
    }
    setLoading(true);

    try {
      const resp = await sendRoute(gatewayKey, {
        messages: apiMessages,
        force_tier: forceTier || null,
        bypass_cache: bypassCache,
      }, controller.signal);
      if (controller.signal.aborted) return;
      const replyMsg: StoredChatMessage = {
        id: makeId(),
        role: "assistant",
        content: resp.answer,
        timestamp: new Date().toISOString(),
        meta: {
          tier: resp.tier,
          model: resp.model,
          rule_id: resp.rule_id,
          input_tokens: resp.input_tokens,
          output_tokens: resp.output_tokens,
          cost_usd: resp.cost_usd,
          saved_by_routing_usd: resp.saved_by_routing_usd,
          saved_by_cache_usd: resp.saved_by_cache_usd,
          latency_ms: resp.latency_ms,
          cache_hit: resp.cache_hit,
        },
      };
      setThreads((prev) =>
        prev.map((t) =>
          t.id === threadId
            ? { ...t, updatedAt: replyMsg.timestamp, messages: [...t.messages, replyMsg] }
            : t,
        ),
      );
      onSuccess();
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        onUnauthorized();
        return;
      }
      const errMsg: StoredChatMessage = {
        id: makeId(),
        role: "assistant",
        content: err instanceof Error ? err.message : "Request failed",
        timestamp: new Date().toISOString(),
        error: err instanceof Error ? err.message : "Request failed",
      };
      setThreads((prev) =>
        prev.map((t) =>
          t.id === threadId
            ? { ...t, updatedAt: errMsg.timestamp, messages: [...t.messages, errMsg] }
            : t,
        ),
      );
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void sendMessage();
    }
  }

  return (
    <div className="chat-layout" data-reveal>
      {/* Left Sidebar — Local Conversation History */}
      <aside className="chat-sidebar">
        <div className="chat-sidebar-head">
          <button type="button" className="btn btn-primary" style={{ flex: 1 }} onClick={startNewChat} disabled={demo}>
            <Plus size={13} />
            New chat
          </button>
          {!demo && threads.length > 0 && (
            <button
              type="button"
              className="btn btn-icon"
              onClick={clearAllThreads}
              title="Clear all saved browser chats"
              aria-label="Clear all chats"
            >
              <Trash2 size={13} />
            </button>
          )}
        </div>

        <div className="chat-thread-list" data-lenis-prevent>
          {threads.length === 0 ? (
            <div style={{ padding: "18px 10px", fontSize: 12, color: "var(--ink-muted)" }}>
              No saved chats yet. Your conversations stay in this browser&apos;s{" "}
              <span className="mono">localStorage</span>.
            </div>
          ) : (
            threads.map((t) => (
              <div
                key={t.id}
                role="button"
                tabIndex={0}
                className={`chat-thread-item ${t.id === activeId ? "active" : ""}`}
                onClick={() => setActiveId(t.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") setActiveId(t.id);
                }}
              >
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div className="chat-thread-title">{t.title}</div>
                  <div className="chat-thread-meta">
                    {t.messages.length} msg · {fmtTime(t.updatedAt)}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost"
                  style={{ padding: 2 }}
                  disabled={demo}
                  aria-label="Delete chat"
                  onClick={(e) => {
                    e.stopPropagation();
                    deleteThread(t.id);
                  }}
                >
                  <Trash2 size={11} />
                </button>
              </div>
            ))
          )}
        </div>

        <div className="chat-sidebar-foot">
          Metrics log to Supabase (<span className="mono">source=&apos;live&apos;</span>) without storing
          prompts. Chat text is saved only in this browser.
        </div>
      </aside>

      {/* Main Chat Area */}
      <section className="chat-main">
        <div className="chat-topbar">
          <div className="chat-topbar-left">
            <span className="chat-topbar-title">
              {activeThread ? activeThread.title : "New routing session"}
            </span>
          </div>
          <span className="panel-sub mono">
            {messages.length} message{messages.length === 1 ? "" : "s"} · POST /v1/route
          </span>
        </div>

        <div className="chat-messages" ref={messagesContainerRef} data-lenis-prevent>
          {messages.length === 0 ? (
            <div className="chat-empty">
              <div className="chat-empty-eyebrow">Playbook Router · Chat Playground</div>
              <h2>Test live routing across tiers</h2>
              <p>
                Every message passes through <span className="mono">routing.yaml</span> and logs cost,
                latency, and cache hits. Send an identical prompt twice to verify{" "}
                <span className="mono">$0.000000</span> cache hits.
              </p>
              <div className="starter-grid">
                {STARTERS.map((s) => (
                  <button
                    key={s.label}
                    type="button"
                    className="starter-card"
                    title={s.prompt}
                    disabled={demo}
                    onClick={() => void sendMessage(s.prompt)}
                  >
                    <div className="starter-head">
                      <span className="starter-label">{s.label}</span>
                      <span className={tierBadgeClass(s.expectedTier)}>{s.expectedTier}</span>
                    </div>
                    <div className="starter-prompt">{s.preview}</div>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, idx) => {
              const isLast = idx === messages.length - 1;
              return (
                <div
                  key={m.id}
                  ref={isLast ? lastMsgRef : undefined}
                  className={`msg-row ${m.role}`}
                >
                  <div className="msg-role">
                    <span>{m.role === "user" ? "You" : "Playbook Router"}</span>
                    <span>{fmtTime(m.timestamp)}</span>
                  </div>

                  <div className={`msg-bubble ${m.role} ${m.error ? "error" : ""}`}>
                    {m.role === "assistant" && !m.error ? (
                      <SafeMarkdown content={m.content} />
                    ) : (
                      m.content
                    )}
                  </div>

                  {m.role === "user" && (
                    <div className="msg-actions">
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ fontSize: 11 }}
                        disabled={loading}
                        onClick={() => {
                          const exactPrior = messages
                            .slice(0, idx)
                            .filter((x) => !x.error)
                            .map((x) => ({ role: x.role, content: x.content }));
                          void sendMessage(m.content, exactPrior);
                        }}
                        title="Send the same prompt again to test exact-match caching"
                      >
                        <RotateCcw size={11} />
                        Re-send
                      </button>
                    </div>
                  )}

                  {m.role === "assistant" && m.meta && (
                    <div className="msg-receipt">
                      <span className={tierBadgeClass(m.meta.tier)}>{m.meta.tier}</span>
                      {m.meta.cache_hit && <span className="badge badge-cache">cache hit</span>}
                      <span>{m.meta.rule_id}</span>
                      <span>{m.meta.model}</span>
                      <span>
                        {m.meta.input_tokens ?? "—"}→{m.meta.output_tokens ?? "—"} tok
                      </span>
                      <span>{fmtUsd(m.meta.cost_usd, 6)}</span>
                      <span className="accent-budget">
                        +{fmtUsd(m.meta.saved_by_routing_usd, 6)} route
                      </span>
                      <span className="accent-cache">
                        +{fmtUsd(m.meta.saved_by_cache_usd, 6)} cache
                      </span>
                      <span>{fmtMs(m.meta.latency_ms)}</span>
                      <button
                        type="button"
                        className="btn btn-ghost"
                        style={{ marginLeft: "auto", padding: "2px 6px", fontSize: 11 }}
                        onClick={() => void copyText(m.id, m.content)}
                      >
                        {copiedId === m.id ? <Check size={11} /> : <Copy size={11} />}
                        {copiedId === m.id ? "Copied" : "Copy"}
                      </button>
                    </div>
                  )}
                </div>
              );
            })
          )}

          {loading && (
            <div className="msg-row assistant">
              <div className="msg-role">
                <span>Playbook Router</span>
              </div>
              <div className="msg-bubble assistant">
                <span className="typing-row">
                  <Loader2 size={13} className="spin" />
                  Evaluating rules and calling model…
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Bottom Composer */}
        <div className="chat-composer-wrap">
          <div className="chat-composer-inner">
            <div className="chat-composer-box">
              <textarea
                id="chat-draft-input"
                name="prompt"
                ref={textareaRef}
                className="chat-input"
                rows={1}
                disabled={demo}
                value={draft}
                onChange={(e) => {
                  setDraft(e.target.value);
                  autoResize(e.target);
                }}
                onKeyDown={handleKeyDown}
                placeholder={
                  demo
                    ? "Unlock with GATEWAY_KEY to send live requests"
                    : "Ask anything non-confidential… (Enter to send, Shift+Enter for newline)"
                }
              />
              <button
                type="button"
                className="btn btn-primary btn-icon"
                disabled={demo || loading || !draft.trim()}
                onClick={() => void sendMessage()}
                aria-label="Send message"
              >
                {loading ? <Loader2 size={14} className="spin" /> : <SendHorizontal size={14} />}
              </button>
            </div>
            <div className="chat-composer-meta">
              <div className="chat-controls">
                <select
                  id="chat-force-tier"
                  name="force_tier"
                  aria-label="Force tier"
                  className="select select-compact"
                  disabled={demo}
                  value={forceTier}
                  onChange={(e) => setForceTier(e.target.value as "" | Tier)}
                >
                  <option value="">Tier: Auto (rules)</option>
                  <option value="budget">Force: budget</option>
                  <option value="mid">Force: mid</option>
                  <option value="flagship">Force: flagship</option>
                </select>
                <label className="toggle-compact">
                  <input
                    id="chat-bypass-cache"
                    name="bypass_cache"
                    type="checkbox"
                    disabled={demo}
                    checked={bypassCache}
                    onChange={(e) => setBypassCache(e.target.checked)}
                  />
                  bypass_cache
                </label>
              </div>
              <span className="composer-hint">Multi-turn · saved locally · no private data</span>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
