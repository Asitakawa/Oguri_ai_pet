import { gsap } from "gsap";
import type { Ctx, View } from "./types";
import { api, describeError } from "../api/client";
import type { ChatMessage } from "../api/types";
import { escapeHtml } from "../utils";

let deactivateChat: (() => void) | null = null;

function fmtTime(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
}

function msgHTML(m: ChatMessage): string {
  const isUser = m.role === "user";
  return `
  <div class="chat-msg ${isUser ? "user" : "pet"}">
    <div class="chat-avatar"></div>
    <div class="chat-bubble">
      <div class="chat-meta">${isUser ? "训练员" : "小栗帽"} · ${escapeHtml(m.timestamp)}</div>
      <div class="chat-text">${escapeHtml(m.content)}</div>
    </div>
  </div>`;
}

function scrollBottom(): void {
  const list = document.getElementById("chat-list");
  if (list) list.scrollTop = list.scrollHeight;
}

export const Chat: View = {
  id: "chat",
  title: "聊天",
  render() {
    return `
    <div class="view view-chat">
      <section class="glass-card chat-panel">
        <div class="chat-toolbar">
          <input id="chat-search" class="input" type="search" placeholder="搜索聊天记录…" />
          <button class="btn" data-action="export">导出</button>
          <button class="btn btn-danger" data-action="clear">清空</button>
        </div>
        <div class="chat-list" id="chat-list"><div class="chat-empty">加载中…</div></div>
        <div class="chat-input-row">
          <input id="chat-input" class="input" placeholder="和小栗帽说点什么…" autocomplete="off" />
          <button class="btn btn-primary" data-action="send">发送</button>
          <button class="btn btn-danger" data-action="cancel" hidden>停止</button>
        </div>
      </section>
    </div>`;
  },
  async mount(ctx: Ctx) {
    let active = true;
    gsap.from(".chat-panel", { opacity: 0, y: 14, duration: 0.35, ease: "power2.out" });
    const listEl = () => document.getElementById("chat-list");
    const inputEl = () => document.getElementById("chat-input") as HTMLInputElement | null;
    const searchEl = () => document.getElementById("chat-search") as HTMLInputElement | null;

    // 搜索防抖 + 竞态保护：先发的请求可能后返回，用序号丢弃过期结果
    let searchTimer: number | undefined;
    let loadSeq = 0;
    let currentQuery = "";
    let currentPage = 1;
    let currentMessages: ChatMessage[] = [];
    let currentHasMore = false;
    let sending = false;
    const sendButton = () => ctx.root.querySelector<HTMLButtonElement>("[data-action='send']");
    const cancelButton = () => ctx.root.querySelector<HTMLButtonElement>("[data-action='cancel']");
    deactivateChat = () => {
      active = false;
      loadSeq += 1;
      if (searchTimer !== undefined) window.clearTimeout(searchTimer);
    };

    const render = () => {
      const el = listEl();
      if (!el) return;
      const older = currentHasMore
        ? '<button class="btn btn-sm chat-load-more" data-action="older">加载更早记录</button>'
        : "";
      el.innerHTML = older + (currentMessages.length
        ? currentMessages.map(msgHTML).join("")
        : '<div class="chat-empty">还没有聊天记录，去和小栗帽说句话吧</div>');
      scrollBottom();
    };

    const load = async (q = "", page = 1, append = false) => {
      const seq = ++loadSeq;
      try {
        const result = await api.getHistory(q, page);
        if (!active) return;
        if (seq !== loadSeq) return; // 已有更新的请求在飞，丢弃这次结果
        currentQuery = q;
        currentPage = result.page;
        currentHasMore = result.hasMore;
        currentMessages = append ? [...result.messages, ...currentMessages] : result.messages;
        render();
        if (append) {
          const el = listEl();
          if (el) el.scrollTop = 1;
        }
      } catch (e) {
        if (!active || seq !== loadSeq) return;
        const el = listEl();
        if (el) el.innerHTML = `<div class="chat-empty">${escapeHtml(describeError(e))}</div>`;
      }
    };

    const thinking = (on: boolean) => {
      if (!active) return;
      const el = listEl();
      if (!el) return;
      const existing = el.querySelector(".chat-thinking");
      if (on && !existing) {
        el.insertAdjacentHTML("beforeend", '<div class="chat-thinking">小栗帽正在思考…</div>');
      } else if (!on && existing) {
        existing.remove();
      }
      scrollBottom();
    };

    const send = async () => {
      if (sending) return;
      const inp = inputEl();
      const text = inp?.value.trim() ?? "";
      if (!text) return;
      sending = true;
      const button = sendButton();
      const stop = cancelButton();
      if (button) button.disabled = true;
      if (stop) stop.hidden = false;
      if (inp) inp.value = "";
      thinking(true);
      try {
        await api.sendChat(text);
        if (!active) return;
        await load(searchEl()?.value.trim() ?? "");
      } catch (e) {
        if (!active) return;
        listEl()?.insertAdjacentHTML(
          "beforeend",
          `<div class="chat-empty">${escapeHtml(describeError(e))}</div>`,
        );
      } finally {
        sending = false;
        if (button) button.disabled = false;
        if (stop) stop.hidden = true;
        if (active) thinking(false);
      }
    };

    listEl()?.addEventListener("click", (e) => {
      const btn = (e.target as HTMLElement).closest<HTMLElement>("[data-action='older']");
      if (btn && currentHasMore) void load(currentQuery, currentPage + 1, true);
    });
    ctx.root.querySelector("[data-action='send']")?.addEventListener("click", () => void send());
    ctx.root.querySelector("[data-action='cancel']")?.addEventListener("click", () => {
      void api.cancelChat().catch(() => undefined);
    });
    inputEl()?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") void send();
    });
    searchEl()?.addEventListener("input", () => {
      if (searchTimer !== undefined) window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(() => {
        void load(searchEl()?.value.trim() ?? "");
      }, 200);
    });
    ctx.root.querySelector("[data-action='clear']")?.addEventListener("click", async () => {
      if (!window.confirm("确定要清空所有聊天记录吗？此操作不可恢复。")) return;
      try {
        await api.clearHistory();
        await load();
      } catch {
        /* ignore */
      }
    });
    ctx.root.querySelector("[data-action='export']")?.addEventListener("click", async () => {
      try {
        const text = await api.exportHistory();
        const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `chat_history_${fmtTime()}.txt`;
        a.click();
        URL.revokeObjectURL(a.href);
      } catch {
        /* ignore */
      }
    });

    void load();
  },
  unmount() {
    // Async API calls may outlive the view. The flag makes their continuations
    // harmless after the router replaces the DOM.
    deactivateChat?.();
    deactivateChat = null;
  },
};
