import { gsap } from "gsap";
import type { Ctx, View } from "./types";
import type { AgentEvent, AgentRequest } from "../api/types";
import { api, describeError, openAgentEventStream, openLogStream } from "../api/client";
import { ringHTML, ringUpdate } from "../components/StatusRing";
import { cardHTML } from "../components/GlassCard";
import { escapeHtml } from "../utils";

function fmtUptime(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return `${h} 小时 ${m} 分`;
}

function fmtAgentEvent(event: AgentEvent): string {
  const labels: Record<string, string> = {
    "request.started": "开始请求",
    "request.completed": "请求完成",
    "request.cancelled": "请求取消",
    "request.failed": "请求失败",
    "tool.started": "开始调用技能",
    "tool.completed": "技能调用完成",
    "tool.failed": "技能调用失败",
    "tool.denied": "技能等待确认",
  };
  const label = labels[event.kind] ?? event.kind;
  const name = typeof event.payload.name === "string" ? event.payload.name : "";
  const duration = typeof event.payload.duration_ms === "number" ? ` · ${Math.round(event.payload.duration_ms)}ms` : "";
  return name ? `${label} · ${name}${duration}` : `${label}${duration}`;
}

function fmtEventTime(timestamp: number): string {
  const date = new Date(timestamp * 1000);
  if (Number.isNaN(date.getTime())) return "--:--:--";
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function requestStatusLabel(status: string): string {
  return ({ running: "进行中", completed: "已完成", failed: "失败", cancelled: "已取消" } as Record<string, string>)[status] ?? status;
}

let unsub: (() => void) | null = null;
let closeLog: (() => void) | null = null;
let closeActivity: (() => void) | null = null;
let closeAgentActivity: (() => void) | null = null;
let terminalCollapsed = false;

/** 终端滚动缓冲区上限（DOM 行数） */
const TERM_MAX_LINES = 1200;
/** 暂停期间最多缓存的待补行数，超出则丢最旧的并提示 */
const TERM_PAUSE_BUFFER = 4000;

export const Dashboard: View = {
  id: "dashboard",
  title: "仪表盘",
  render(ctx) {
    const s = ctx.store.getState();
    const cpu = s.sysCpu == null ? "—" : `${Math.round(s.sysCpu)}%`;
    const mem = s.sysMemMB == null ? "—" : `${Math.round(s.sysMemMB)}MB`;
    return `
    <div class="view view-dashboard">
      <section class="dash-hero glass-card">
        <div class="dash-hero-left">
          <div class="dash-readout">
            <div class="readout-row">
              <span class="readout-label">饱腹</span>
              <b class="readout-value" id="read-hunger">${Math.round(s.hunger)}</b>
            </div>
            <div class="readout-row">
              <span class="readout-label">活力</span>
              <b class="readout-value" id="read-energy">${Math.round(s.energy)}</b>
            </div>
            <div class="readout-row">
              <span class="readout-label">技能</span>
              <b class="readout-value" id="read-skills">${s.enabledSkills}/${s.totalSkills}</b>
            </div>
          </div>
        </div>
        <div class="dash-hero-mid">
          <h2>你好，训练员</h2>
          <p class="dash-sub" id="dash-sub">${s.connected ? "小栗帽在线，状态实时同步中" : "未连接桌宠（可能已退出或重启）"}</p>
          <div class="quick-actions">
            <button class="btn btn-primary" data-action="feed">喂饭团</button>
            <button class="btn" data-action="chat">打开聊天</button>
            <button class="btn" data-action="game">快速开一局</button>
          </div>
        </div>
        <div class="dash-hero-right">
          ${ringHTML({ id: "ring-hunger", label: "饱腹", pct: s.hunger, color: "--ring-hunger" })}
          ${ringHTML({ id: "ring-energy", label: "活力", pct: s.energy, color: "--ring-energy" })}
        </div>
      </section>
      <section class="dash-stats">
        ${cardHTML("陪伴统计", `
          <div class="stat-grid">
            <div class="stat"><b data-count="${s.chatRounds}">${s.chatRounds}</b><span>累计聊天轮</span></div>
            <div class="stat"><b id="dash-uptime">${fmtUptime(s.uptimeSec)}</b><span>本次运行</span></div>
            <div class="stat"><b id="dash-skills">${s.enabledSkills}/${s.totalSkills}</b><span>已启用技能</span></div>
            <div class="stat"><b id="dash-cpu">${cpu}</b><span>CPU</span></div>
          </div>`)}
        ${s.companion ? cardHTML("一起走过", `
          <div class="stat-grid">
            <div class="stat"><b id="dash-days">${s.companion.daysTogether}</b><span>相处天数</span></div>
            <div class="stat"><b id="dash-total">${s.companion.totalHours}h</b><span>累计陪伴</span></div>
            <div class="stat"><b id="dash-feed">${s.companion.feedCount}</b><span>喂食次数</span></div>
            <div class="stat"><b id="dash-games">${s.companion.gamesPlayed}</b><span>开局次数</span></div>
            <div class="stat"><b id="dash-fly">${s.companion.maxFlyMeters}m</b><span>飞行纪录</span></div>
            <div class="stat"><b id="dash-drag">${s.companion.dragCount}</b><span>被拖走</span></div>
          </div>`) : ""}
        ${cardHTML("进程", `
          <div class="stat-grid">
            <div class="stat"><b id="dash-mem">${mem}</b><span>内存占用</span></div>
            <div class="stat"><b id="dash-online">${s.connected ? "在线" : "离线"}</b><span>桌宠连接</span></div>
          </div>`)}
      </section>
      <section class="glass-card dash-activity">
        <header class="card-head"><h3>Agent 活动</h3><span class="activity-hint">最近请求</span><button class="btn btn-sm" id="clear-agent-activity">清除记录</button></header>
        <div class="activity-list" id="agent-activity-list"><div class="activity-empty">等待下一次请求…</div></div>
      </section>
      <section class="glass-card dash-requests">
        <header class="card-head"><h3>请求时间线</h3><span class="activity-hint">按请求聚合</span></header>
        <div class="request-list" id="agent-request-list"><div class="activity-empty">等待下一次请求…</div></div>
      </section>
      <section class="glass-card dash-terminal" id="dash-terminal">
        <header class="term-head">
          <div class="term-title">
            <span class="term-dot" id="term-dot"></span>
            <span>实时终端</span>
            <span class="term-conn" id="term-conn">连接中…</span>
          </div>
          <div class="term-tools">
            <button class="btn btn-sm" id="term-pause" data-term="pause"><span id="term-pause-label">暂停</span></button>
            <button class="btn btn-sm" id="term-clear" data-term="clear">清空</button>
            <button class="btn btn-sm" id="term-toggle" data-term="toggle"><span id="term-toggle-label">折叠</span></button>
          </div>
        </header>
        <div class="term-body" id="term-body">
          <div class="term-output" id="term-output"></div>
        </div>
      </section>
    </div>`;
  },
  mount(ctx: Ctx) {
    gsap.from(".dash-hero", { opacity: 0, y: 32, scale: 0.97, duration: 0.6, ease: "back.out(1.4)" });
    gsap.from(".dash-hero-left", { opacity: 0, scale: 0.8, duration: 0.6, delay: 0.12, ease: "back.out(1.6)" });
    gsap.from(".dash-stats .glass-card", { opacity: 0, y: 22, duration: 0.5, delay: 0.25, stagger: 0.12, ease: "back.out(1.2)" });

    // 本视图被重复挂载时，先清掉上一轮遗留的订阅与流（模块级变量会被覆盖，
    // 不主动断开会永久泄漏）
    unsub?.();
    unsub = null;
    closeLog?.();
    closeLog = null;
    closeActivity?.();
    closeActivity = null;
    closeAgentActivity?.();
    closeAgentActivity = null;

    let activityTimer: number | undefined;
    const activityList = document.getElementById("agent-activity-list");
    const requestList = document.getElementById("agent-request-list");
    const renderActivity = (events: AgentEvent[]) => {
      if (!activityList) return;
      activityList.innerHTML = events.length
        ? events.slice(0, 8).map((event) => `
          <div class="activity-row ${event.kind.endsWith("failed") ? "failed" : event.kind.endsWith("denied") ? "denied" : ""}">
            <span class="activity-kind">${event.kind.endsWith("failed") ? "!" : event.kind.endsWith("denied") ? "⚠" : "•"}</span>
            <span class="activity-label">${escapeHtml(fmtAgentEvent(event))}</span>
            <span class="activity-id">${escapeHtml(event.requestId.slice(0, 8))}</span>
            <time>${fmtEventTime(event.timestamp)}</time>
          </div>`).join("")
        : '<div class="activity-empty">等待下一次请求…</div>';
    };
    const renderRequests = (requests: AgentRequest[]) => {
      if (!requestList) return;
      requestList.innerHTML = requests.length
        ? requests.slice(0, 6).map((request) => `
          <div class="request-card">
            <button class="request-row request-${escapeHtml(request.status)}" data-request-id="${escapeHtml(request.requestId)}">
              <span class="request-status">${escapeHtml(requestStatusLabel(request.status))}</span>
              <span class="request-id">${escapeHtml(request.requestId.slice(0, 8))}</span>
              <span class="request-count">${request.events.length} 个事件</span>
              <time>${fmtEventTime(request.updatedAt)}</time>
            </button>
            <div class="request-detail" data-request-detail="${escapeHtml(request.requestId)}" hidden>
              ${request.events.map((event) => `<div class="request-event"><span>${escapeHtml(fmtAgentEvent(event))}</span><time>${fmtEventTime(event.timestamp)}</time></div>`).join("")}
            </div>
          </div>`).join("")
        : '<div class="activity-empty">等待下一次请求…</div>';
    };
    const refreshActivity = () => {
      void api.getAgentEvents(30).then(({ events }) => renderActivity(events)).catch(() => undefined);
      void api.getAgentRequests(20).then(({ requests }) => renderRequests(requests)).catch(() => undefined);
    };
    refreshActivity();
    activityTimer = window.setInterval(refreshActivity, 2500);
    closeAgentActivity = openAgentEventStream(() => {
      void api.getAgentEvents(30).then(({ events }) => renderActivity(events)).catch(() => undefined);
    });
    requestList?.addEventListener("click", (event) => {
      const target = (event.target as HTMLElement).closest<HTMLElement>("[data-request-id]");
      if (!target) return;
      const requestId = target.dataset.requestId ?? "";
      const detail = Array.from(requestList.querySelectorAll<HTMLElement>("[data-request-detail]"))
        .find((item) => item.dataset.requestDetail === requestId);
      if (detail) detail.hidden = !detail.hidden;
    });
    document.getElementById("clear-agent-activity")?.addEventListener("click", async () => {
      if (!window.confirm("确定清除本地 Agent 调用记录吗？")) return;
      try {
        await api.clearAgentEvents();
        renderActivity([]);
      } catch {
        /* keep the existing trace visible when the request fails */
      }
    });
    closeActivity = () => {
      if (activityTimer !== undefined) window.clearInterval(activityTimer);
      activityTimer = undefined;
    };

    // ---- 实时终端 ----
    gsap.from(".dash-terminal", { opacity: 0, y: 16, duration: 0.4, delay: 0.2, ease: "power2.out" });
    const termEl = document.getElementById("dash-terminal");
    const termBody = document.getElementById("term-body");
    const termOut = document.getElementById("term-output");
    const termDot = document.getElementById("term-dot");
    const termConn = document.getElementById("term-conn");
    const termPause = document.getElementById("term-pause");
    const termToggle = document.getElementById("term-toggle");
    if (terminalCollapsed) termEl?.classList.add("collapsed");
    const initToggleLabel = document.getElementById("term-toggle-label");
    if (initToggleLabel) initToggleLabel.textContent = terminalCollapsed ? "展开" : "折叠";

    let offset = 0;
    let paused = false;
    let autoScroll = true;
    // 暂停期间把行攒起来，继续时补上。后端日志游标是服务端自己推进的，
    // 前端丢弃就等于永久丢日志。
    let pending: string[] = [];

    const levelClass = (line: string): string =>
      /\[ERROR\]/.test(line) ? " err"
        : /\[WARNING\]/.test(line) ? " warn"
          : /\[INFO\]/.test(line) ? " info"
            : /\[DEBUG\]/.test(line) ? " debug"
              : "";

    const appendLines = (lines: string[]) => {
      if (!termOut || !lines.length) return;
      const frag = document.createDocumentFragment();
      for (const line of lines) {
        const div = document.createElement("div");
        div.className = `term-line${levelClass(line)}`;
        div.textContent = line;
        frag.appendChild(div);
      }
      termOut.appendChild(frag);
      while (termOut.childElementCount > TERM_MAX_LINES) {
        termOut.removeChild(termOut.firstElementChild!);
      }
      if (autoScroll && termBody) termBody.scrollTop = termBody.scrollHeight;
    };

    const startStream = () => {
      closeLog = openLogStream(
        (lines) => {
          if (paused) {
            pending.push(...lines);
            if (pending.length > TERM_PAUSE_BUFFER) {
              const dropped = pending.length - TERM_PAUSE_BUFFER;
              pending = pending.slice(dropped);
              pending.unshift(`… 已丢弃 ${dropped} 行（暂停期间缓存溢出）`);
            }
            return;
          }
          appendLines(lines);
        },
        () => {
          if (termConn) termConn.textContent = "已断开";
          if (termDot) termDot.classList.add("off");
        },
        offset,
      );
    };

    api.getLogs(200)
      .then(({ lines, offset: o }) => {
        offset = o;
        appendLines(lines);
        if (termConn) termConn.textContent = "实时";
        startStream();
      })
      .catch(() => {
        // 首拉失败时不要用 offset=0 起流：后端会从文件头重放整个日志。
        // 改从当前末尾开始追加，宁可少一次历史，也不要整文件回灌。
        if (termConn) termConn.textContent = "未连接";
        if (termDot) termDot.classList.add("off");
        api.getLogs(1)
          .then(({ offset: o }) => {
            offset = o;
            startStream();
          })
          .catch((e: unknown) => {
            if (termConn) termConn.textContent = describeError(e);
            offset = Number.MAX_SAFE_INTEGER; // 触发后端「offset 大于文件」分支，只回最近内容
            startStream();
          });
      });

    termBody?.addEventListener("scroll", () => {
      if (!termBody) return;
      autoScroll = termBody.scrollHeight - termBody.scrollTop - termBody.clientHeight < 30;
    });
    termToggle?.addEventListener("click", () => {
      terminalCollapsed = !terminalCollapsed;
      termEl?.classList.toggle("collapsed", terminalCollapsed);
      const tLabel = document.getElementById("term-toggle-label");
      if (tLabel) tLabel.textContent = terminalCollapsed ? "展开" : "折叠";
      if (!terminalCollapsed && termBody) termBody.scrollTop = termBody.scrollHeight;
    });
    termPause?.addEventListener("click", () => {
      paused = !paused;
      if (termPause) {
        const pLabel = document.getElementById("term-pause-label");
        if (pLabel) pLabel.textContent = paused ? "继续" : "暂停";
        termPause.classList.toggle("active", paused);
      }
      if (!paused && pending.length) {
        const flush = pending;
        pending = [];
        appendLines(flush);
      }
    });
    document.getElementById("term-clear")?.addEventListener("click", () => {
      pending = [];
      if (termOut) termOut.innerHTML = "";
    });

    // ---- 数字滚动动画 ----
    const animateCount = (el: HTMLElement, to: number, dur = 0.8) => {
      const obj = { v: 0 };
      gsap.to(obj, {
        v: to,
        duration: dur,
        ease: "power2.out",
        onUpdate: () => {
          el.textContent = String(Math.round(obj.v));
        },
      });
    };
    document.querySelectorAll<HTMLElement>("[data-count]").forEach((el) => {
      animateCount(el, Number(el.dataset.count ?? 0));
    });

    // ---- 状态同步 ----
    // 之前只在 render() 时读一次 store，导致 uptime/CPU/内存/技能数/在线状态
    // 在停留本页期间永远不刷新；这里把每个会变的量都接上
    const setText = (id: string, text: string) => {
      const el = document.getElementById(id);
      if (el && el.textContent !== text) el.textContent = text;
    };

    let prev = ctx.store.getState();

    unsub = ctx.store.subscribe(() => {
      const s = ctx.store.getState();

      ringUpdate("ring-hunger", s.hunger);
      ringUpdate("ring-energy", s.energy);
      document.getElementById("ring-hunger-wrap")?.classList.toggle("low", s.hunger < 30);
      document.getElementById("ring-energy-wrap")?.classList.toggle("low", s.energy < 25);

      if (s.chatRounds !== prev.chatRounds) {
        const cntEl = document.querySelector<HTMLElement>("[data-count]");
        if (cntEl) {
          cntEl.dataset.count = String(s.chatRounds);
          animateCount(cntEl, s.chatRounds, 0.6);
        }
      }
      if (s.uptimeSec !== prev.uptimeSec) setText("dash-uptime", fmtUptime(s.uptimeSec));
      if (s.sysCpu !== prev.sysCpu) setText("dash-cpu", s.sysCpu == null ? "—" : `${Math.round(s.sysCpu)}%`);
      if (s.sysMemMB !== prev.sysMemMB) setText("dash-mem", s.sysMemMB == null ? "—" : `${Math.round(s.sysMemMB)}MB`);
      if (s.enabledSkills !== prev.enabledSkills || s.totalSkills !== prev.totalSkills) {
        setText("dash-skills", `${s.enabledSkills}/${s.totalSkills}`);
        setText("read-skills", `${s.enabledSkills}/${s.totalSkills}`);
      }
      if (s.hunger !== prev.hunger) setText("read-hunger", String(Math.round(s.hunger)));
      if (s.energy !== prev.energy) setText("read-energy", String(Math.round(s.energy)));
      if (s.connected !== prev.connected) {
        setText("dash-online", s.connected ? "在线" : "离线");
        setText("dash-sub", s.connected ? "小栗帽在线，状态实时同步中" : "未连接桌宠（可能已退出或重启）");
      }
      if (s.companion) {
        const c = s.companion;
        const pc = prev.companion;
        if (!pc || c.daysTogether !== pc.daysTogether) setText("dash-days", String(c.daysTogether));
        if (!pc || c.totalHours !== pc.totalHours) setText("dash-total", `${c.totalHours}h`);
        if (!pc || c.feedCount !== pc.feedCount) setText("dash-feed", String(c.feedCount));
        if (!pc || c.gamesPlayed !== pc.gamesPlayed) setText("dash-games", String(c.gamesPlayed));
        if (!pc || c.maxFlyMeters !== pc.maxFlyMeters) setText("dash-fly", `${c.maxFlyMeters}m`);
        if (!pc || c.dragCount !== pc.dragCount) setText("dash-drag", String(c.dragCount));
      }

      prev = s;
    });

    ctx.root.querySelector("[data-action='feed']")?.addEventListener("click", async () => {
      try {
        const st = await api.feed();
        ctx.store.setState({ ...st, connected: true });
      } catch {
        ctx.store.setState({ connected: false });
      }
    });
    ctx.root.querySelector("[data-action='chat']")?.addEventListener("click", () => ctx.navigate("chat"));
    ctx.root.querySelector("[data-action='game']")?.addEventListener("click", () => ctx.navigate("games"));
  },
  unmount() {
    closeLog?.();
    closeLog = null;
    closeActivity?.();
    closeActivity = null;
    closeAgentActivity?.();
    closeAgentActivity = null;
    unsub?.();
    unsub = null;
  },
};
