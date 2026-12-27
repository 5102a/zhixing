"use strict";
const $ = (s) => document.querySelector(s);
const modal = $("#modal");
let data,
  tab = "chat",
  busy = false,
  noticeTimer,
  loading = 0;
const icons = {
  plus: "M12 5v14M5 12h14",
  book: "M12 6C8 4 5 4 2 5v14q5-2 10 0 5-2 10 0V5q-6-1-10 1v13",
  folder: "M3 6a2 2 0 012-2h5l2 3h8a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2Z",
  right: "m9 6 6 6-6 6",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  pause: "M8 5v14M16 5v14",
  play: "m7 4 12 8-12 8Z",
  share: "M12 15V3m-5 5 5-5 5 5M5 12H4v8h16v-8h-1",
  flag: "M5 21V4q3-2 7 0t8 0v10q-4 2-8 0t-7 0",
  check: "m5 12 4 4L19 6",
  fact: "M9 5H5v16h14V5h-4M9 3h6v4H9zm0 11 2 2 4-5",
  guess: "M9 18h6m-5 3h4m-5-6c0-2-4-3-4-7a7 7 0 0114 0c0 4-4 5-4 7z",
  history: "M3 11a9 9 0 119 10 9 9 0 01-8-5M3 5v6h6m3-4v5l4 2",
  shield: "M12 2 4 5v7q0 6 8 10 8-4 8-10V5Zm-4 9 3 3 5-5",
  close: "M6 6l12 12M18 6 6 18",
  menu: "M3 6h18M3 12h18M3 18h18",
  screen: "M3 4h18v13H3zm5 17h8m-4-4v4",
  help: "M21 12a9 9 0 11-18 0 9 9 0 1118 0M9 9a3 3 0 116 0c0 3-3 2-3 5m0 3v.1",
  pen: "m4 16 12-12a2.8 2.8 0 014 4L8 20l-5 1zm10-10 4 4",
  layers: "m2 7 10-5 10 5-10 5zm0 5 10 5 10-5M2 17l10 5 10-5",
  spark: "m10 4 2.5 7L19 13l-6.5 2.5L10 22l-2.5-6.5L1 13l6.5-2zM19 2v6m-3-3h6",
  send: "M3 11 21 3l-7 18-3-7zm8 3L21 3",
  dot: "M19 12a7 7 0 11-14 0 7 7 0 1114 0",
};
const icon = (k, size = 17) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[k]}"/></svg>`;
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const btn = (act, text, i = "", cls = "", id = "") =>
  `<button type="button" class="${cls}" data-act="${act}" data-id="${id}" aria-label="${text}">${i ? icon(i) : ""}<span>${text}</span></button>`;
const time = (t) =>
  new Date(t * 1000).toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
const ev = (id) => data.events[id - 1];
const active = () => data.active.map(ev);
const last = () => data.events.at(-1);
const find = (kind) => active().filter((e) => e.kind === kind);
const item = () => data.items.find((e) => e.id === data.item);
const ref = (id) => btn("detail", "#" + id, "", "ref", id);
function toast(text) {
  clearTimeout(noticeTimer);
  $("#toast").hidden = false;
  $("#toast").textContent = text;
  noticeTimer = setTimeout(() => ($("#toast").hidden = true), 3600);
}
async function request(path, payload) {
  const r = await fetch(
    path,
    payload
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        }
      : {},
  );
  const body = await r.json();
  if (!r.ok) throw Error(body.error);
  return body;
}
async function load(id, returning = false) {
  const ticket = ++loading;
  try {
    const next = await request("/api/item/" + id);
    if (ticket !== loading || modal.open) return;
    data = next;
    localStorage.setItem("current", id);
    render(returning);
  } catch (e) {
    if (!data && id !== "demo") return load("demo");
    toast(e.message);
  }
}
function render(returning = false) {
  if (tab === "chat") return chat.render(returning);
  renderDetails();
}
function renderDetails() {
  const d = data,
    current = item(),
    goal = find("goal")[0] || data.events[0];
  document.title = current.title + " · 知行";
  $("#rail").innerHTML =
    `<div class="brand"><img src="/mark.svg" width="35" alt="">知行 <small>Zhixing</small></div>
    ${btn("new", "新建事项", "plus", "primary wide")}
    <div class="caption">我的事项 <span>${d.items.length}</span></div>
    <nav>${d.items
      .map(
        (
          t,
        ) => `<button data-act="switch" data-id="${t.id}" class="item ${t.id === d.item ? "selected" : ""}">
      ${icon(t.demo ? "book" : "folder", 18)}<span>${esc(t.title)}</span>${t.demo ? "<small>示例</small>" : d.items.some((x) => x.id !== t.id && x.title === t.title) ? `<small>${t.id.slice(0, 5)}</small>` : ""}</button>`,
      )
      .join("")}</nav>
    <div class="foot">${btn("help", "使用指南", "help", "plain")}<div>${icon("screen", 16)} 数据仅存本机</div></div>`;
  $("#main").innerHTML = `<header>
    ${btn("menu", "事项列表", "menu", "mobile plain")}
    ${btn("chat-back", "回对话", "", "text")}<div class="crumb">我的事项 ${icon("right", 14)} <b>${esc(current.title)}</b></div>
    ${btn(d.paused ? "resume" : "pause", d.paused ? "恢复事项" : "暂停事项", d.paused ? "play" : "pause", "plain")}
    ${btn("handoff", "交接", "share", "border")}</header>
    <div class="content ${tab === "memory" ? "remembering" : ""}">
      <section class="hero"><div class="status ${d.paused ? "off" : ""}">${d.paused ? "已暂停" : "进行中"}</div>
        <h1>${esc(current.title)}</h1>
        <button class="goal" data-act="detail" data-id="${goal.id}">${esc(goal.text)} ${icon("pen", 14)}</button>
      </section>
      <div class="tabs">${[
        ["now", "当前进展"],
        ["past", "事项历程"],
        ["memory", "知行记忆"],
        ["learn", "反馈与学习"],
      ]
        .map(
          ([id, name]) =>
            `<button type="button" data-act="tab" data-id="${id}" class="${tab === id ? "chosen" : ""}">${name}${id === "past" ? `<small>${d.rev}</small>` : ""}</button>`,
        )
        .join("")}</div>
      ${
        tab === "memory"
          ? '<section id="memory"></section>'
          : `<div class="columns"><article>${tab === "now" ? overview() : tab === "past" ? timeline() : learning()}</article>
      <div class="side">${nextStep()}${memoryUI.reminders()}${recent()}</div></div>`
      }
    </div>`;
  if (tab === "memory") memoryUI.mount();
}
function row(e) {
  const label = data.labels[e.kind];
  const name = {
    decision: "flag",
    fact: "fact",
    guess: "guess",
    question: "help",
    confirm: "check",
  }[e.kind];
  return `<div class="record ${e.kind}"><div class="symbol">${icon(name, 18)}</div><div class="grow">
    <div class="meta"><strong>${label}</strong>${e.kind === "guess" ? "<em>未经确认</em>" : ""}
    <small>${esc(e.scope)}</small>${ref(e.id)}</div>
    <p>${esc(e.text)}</p>${e.reason ? `<div class="reason">${esc(e.reason)}</div>` : ""}
    ${e.replaces ? `<button class="text historylink" data-act="detail" data-id="${e.replaces}">${icon("history", 14)} 查看原记录 #${e.replaces}</button>` : ""}
    </div>${btn("detail", "查看记录", "right", "plain tiny", e.id)}</div>`;
}
function adopted() {
  const accepted = data.events
    .slice()
    .reverse()
    .find((e) => e.kind === "accept");
  if (!accepted) return "";
  const result = ev(accepted.target);
  return `<button class="adopted" data-act="result" data-id="${result.id}">
    ${icon("check")}<div class="grow">最近采纳 · ${esc(result.text)}<div class="truncate">${esc(result.output)}</div></div>
    ${icon("right")}</button>`;
}
function overview() {
  const rows = ["question", "decision", "fact", "guess", "confirm"].flatMap(
    find,
  );
  return `<div class="sectionhead"><h2>事项概览</h2>${btn("record", "添加记录", "plus", "text")}</div>
    ${adopted()}${rows.length ? rows.map(row).join("") : `<div class="empty">${icon("layers", 28)}<h3>从初衷出发</h3>写下眼前的处境，或先记一个还没想清楚的问题。<br>${btn("record", "添加第一条记录", "plus", "border")}</div>`}`;
}
function timeline() {
  return `<div class="sectionhead"><h2>全部历程</h2>${btn("record", "添加记录", "plus", "text")}</div>
  ${data.events
    .slice()
    .reverse()
    .map(
      (
        e,
      ) => `<button class="event" data-act="detail" data-id="${e.id}"><span class="pin"></span>
    <div class="grow"><div class="meta"><strong>${data.labels[e.kind]} · #${e.id}</strong>
    ${data.events.some((x) => x.replaces === e.id) ? "<em>已有更新</em>" : ""}<small>${time(e.at)}</small></div>
    <p>${esc(e.text)}</p>${e.reason ? `<div class="reason">${esc(e.reason)}</div>` : ""}</div>${icon("right")}</button>`,
    )
    .join("")}`;
}
function learning() {
  const rows = data.events
    .filter((e) => ["feedback", "confirm", "dismiss"].includes(e.kind))
    .reverse();
  return `<div class="sectionhead"><h2>反馈与学习</h2>${btn("feedback", "写反馈", "pen", "text")}</div>
    <p class="muted">记录哪里有用、哪里有偏差。只有你明确确认的经验才会在本事项中显示，始终不附带操作权限。</p>
    ${
      rows
        .map(
          (
            e,
          ) => `<div class="learn"><div class="meta"><strong>${data.labels[e.kind]}</strong>${ref(e.id)}${e.kind === "confirm" && !data.active.includes(e.id) ? "<em>已停止沿用</em>" : ""}<small>${esc(e.scope)}</small></div>
    <p>${esc(e.text)}</p>${e.reason ? `<p>${esc(e.reason)}</p>` : ""}${e.suggestion ? `<p class="muted">建议 · ${esc(e.suggestion)}</p>` : ""}
    ${data.pending.includes(e.id) ? btn("confirm", "确认经验", "check", "border", e.id) + btn("dismiss", "不采纳", "", "plain", e.id) : ""}
    ${e.kind === "confirm" && data.active.includes(e.id) ? btn("retire", "停止沿用", "", "text", e.id) : ""}</div>`,
        )
        .join("") ||
      '<div class="empty">还没有反馈。可以从一次具体的结果说起。</div>'
    }`;
}
function nextStep() {
  const d = data,
    g = d.grant,
    r = d.review,
    end = last();
  let title = "整理一份行动简报",
    desc = "选取有效记录，交给本地整理器生成一份可复核的简报。",
    action = btn("delegate", "发起委托", "send", "primary wide");
  if (find("question").length) {
    title = "还有问题待澄清";
    desc = esc(find("question")[0].text);
  } else if (!find("decision").length) {
    title = "想先做什么？";
    desc = "可以先补充事实、记录一个可能的方向，也可以直接委托整理。";
  }
  if (d.paused) {
    title = "事项已暂停";
    desc = "你仍可补充记录。恢复后，先前的授权不会重新生效。";
    action = btn("resume", "恢复事项", "play", "border wide");
  } else if (g) {
    title = esc(g.text) + " · " + esc(d.progress);
    desc = "仅本次选定输入，" + time(g.until) + " 到期。";
    action =
      btn("detail", "核对输入", "layers", "text", g.id) +
      (d.status === "approved"
        ? btn("run", "立即执行", "play", "primary wide")
        : "") +
      btn("revoke", "撤回授权", "", "plain wide");
  } else if (r) {
    title = "请验收" + esc(r.text);
    desc = esc(r.check);
    action = btn("result", "查看结果与证据", "fact", "primary wide", r.id);
  } else if (d.expired) {
    title = "授权已过期";
    desc = "请检查材料并重新授权。旧请求无法执行。";
  } else if (end.kind === "accept") {
    title = "已采纳" + esc(ev(end.target).text);
    desc = "成果已保存在本机。你可以复制结果或记录反馈。";
    action =
      btn("result", "打开成果", "fact", "border wide", end.target) +
      btn("feedback", "写反馈", "pen", "text") +
      btn("delegate", "再次委托", "", "plain");
  } else if (end.kind === "reject") {
    title = "需要纠正";
    desc = esc(end.text);
  }
  return `<section class="panel"><div class="paneltitle">${icon("arrow", 18)} 下一步</div>
    <h3>${title}</h3><p>${desc}</p>${action}
    <div class="safe">${icon("shield", 15)} ${g ? "已授权本地整理一次" : "当前无执行授权"} · 不外发</div></section>`;
}
function recent() {
  const rows = data.events.slice(-3).reverse();
  return `<section class="recent"><div class="sectionhead"><h3>最近动态</h3>${btn("tab", "全部", "history", "text", "past")}</div>
    ${rows
      .map(
        (
          e,
        ) => `<button class="mini" data-act="detail" data-id="${e.id}"><span class="pin"></span><div class="grow">
    <div class="meta">${data.labels[e.kind]}<small>${time(e.at)}</small></div><div class="truncate">${esc(e.text)}</div></div></button>`,
      )
      .join("")}</section>`;
}

function openBox(title, body, action = "", label = "保存", extra = {}) {
  const warn =
    action &&
    !["create", "handoff", "run", "revoke", "accept", "reject"].includes(
      action,
    ) &&
    (data.grant || data.review);
  modal.innerHTML = `<form><div class="sectionhead"><h2>${title}</h2>${btn("close", "关闭", "close", "tiny plain")}</div>
    <div class="inner">${body}${warn ? '<div class="alert">此变更会终止当前委托，旧结果仅保留在历程中。</div>' : ""}</div>
    <div class="errors" role="alert"></div>
    ${action ? `<footer>${btn("close", "取消", "", "plain")}<button class="primary" type="submit">${label}</button></footer>` : ""}</form>`;
  if (!modal.open) modal.showModal();
  $(".inner").scrollTop = 0;
  const base = { item: data.item, rev: data.rev, action, ...extra };
  $("form").onsubmit = async (e) => {
    e.preventDefault();
    if (!action || busy) return;
    const form = new FormData(e.target);
    const fields = Object.fromEntries(form);
    const cmd = { ...base, ...fields, ids: form.getAll("ids").map(Number) };
    if (action === "create" && !fields.title.trim())
      cmd.title = Array.from(fields.text.trim()).slice(0, 24).join("");
    await submit(cmd);
  };
}
const input = (
  name,
  label,
  placeholder = "",
  v = "",
  limit = 1200,
  required = true,
) =>
  `<label>${label}${
    limit <= 100
      ? `<input name="${name}" value="${esc(v)}"`
      : `<textarea name="${name}" rows="${limit === 5000 ? 7 : 3}"`
  }
    maxlength="${limit}" placeholder="${esc(placeholder)}" ${required ? "required" : ""}>${limit > 100 ? esc(v) + "</textarea>" : ""}</label>`;
const scope = (v) =>
  input("scope", "适用范围", "仅限这件事的哪个阶段？", v || "本事项", 100);
const info = (label, v) =>
  `<div class="info"><b>${label}</b><p>${esc(v)}</p></div>`;
function record(e) {
  const kinds = e
    ? ["guess", "question"].includes(e.kind)
      ? [e.kind, "fact", "decision"]
      : [e.kind]
    : ["decision", "fact", "guess", "question"];
  const labels = { ...data.labels, guess: "推测（未经确认）" };
  openBox(
    e ? "追加更正" : "添加记录",
    `<label>记录类型<select name="kind">${kinds.map((k) => `<option value="${k}">${labels[k]}</option>`).join("")}</select></label>` +
      input("text", "内容", "现在的判断、处境或要澄清的问题", e?.text) +
      input(
        "reason",
        "背景与依据",
        "为什么这样判断？信息来自哪里？",
        "",
        1200,
        !!e,
      ) +
      scope(e?.scope) +
      (e ? `<p class="muted">原记录 #${e.id} 将保留在事项历程中。</p>` : ""),
    "record",
    e ? "保存更正" : "保存记录",
    e ? { replaces: e.id } : {},
  );
  const update = () => {
    $("[name=reason]").required = !!e || $("[name=kind]").value !== "question";
  };
  $("[name=kind]").onchange = update;
  update();
}
function jobInputs(job) {
  return job.mode === "draft"
    ? info("原文", job.text)
    : job.rows
        .map((r) =>
          info(
            "#" + r.id + " · " + (r.label || "依据"),
            r.reason || r.text + "（" + r.scope + "）",
          ),
        )
        .join("");
}
function detail(e) {
  if (e.kind === "result") return showResult(e);
  const replacement = data.events.find((x) => x.replaces === e.id);
  let body =
    `<p class="muted">${time(e.at)} · ${esc(e.source || (e.kind === "guess" ? "用户记录的推测" : e.kind === "grant" ? "用户授权" : e.kind === "fact" ? "用户陈述 · 未作外部核实" : "用户记录"))}</p>` +
    info("内容", e.text) +
    (e.utterance && e.utterance !== e.text
      ? info("当时原话", e.utterance)
      : "") +
    (e.reason ? info("背景与依据", e.reason) : "") +
    (e.scope ? info("适用范围", e.scope) : "") +
    (e.suggestion ? info("学习建议", e.suggestion) : "") +
    (e.replaces ? `<p>原记录 ${ref(e.replaces)}</p>` : "") +
    (replacement ? `<p>已由 ${ref(replacement.id)} 更新</p>` : "") +
    (e.target ? `<p>关联记录 ${ref(e.target)}</p>` : "") +
    (e.job
      ? info(
          "授权范围",
          "仅在本机运行整理器一次，不得外发。" +
            (data.grant?.id === e.id
              ? "有效至 " + time(e.until)
              : "此授权已失效。"),
        ) + jobInputs(e.job)
      : "");
  if (data.active.includes(e.id) && e.kind !== "confirm")
    body += btn("correct", "追加更正", "pen", "border", e.id);
  openBox(data.labels[e.kind] + " · #" + e.id, body + memoryUI.controls(e));
}
function recheckNote() {
  return data.notice ? `<div class="alert">${esc(data.notice.text)}</div>` : "";
}
function showResult(e) {
  const grant = ev(e.target),
    review = data.events.find((x) => x.target === e.id);
  const status = review
    ? data.labels[review.kind]
    : data.review?.id === e.id
      ? "待验收"
      : "仅作历史参考";
  openBox(
    esc(e.text) + " · " + status,
    `${data.review?.id === e.id ? recheckNote() : ""}<pre>${esc(e.output)}</pre>${btn("copy", "复制结果", "layers", "text")}
    <details><summary>核对证据与输入</summary>
    ${info("执行记录", e.worker + " · " + time(e.at) + " · 单次授权 #" + e.target)}
    ${info("处理方式", e.check)}${info("结果 SHA-256", e.digest)}${jobInputs(grant.job)}</details>
    ${review ? info("验收记录", review.text) : ""}
    ${data.review?.id === e.id ? `<footer>${btn("reject", "退回纠正", "", "border", e.id)}${btn("accept", "采纳结果", "check", "primary", e.id)}</footer>` : ""}`,
  );
}
function materials(handoff = false) {
  const modes = Object.entries(data.modes);
  const picker = handoff
    ? '<p class="muted">只摘录勾选的内容、类型、编号与范围。不会导出其他记录、依据或授权。</p>'
    : `<label>交给本地整理器<select name="mode">${modes.map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>`;
  openBox(
    handoff ? "生成交接摘录" : "发起委托",
    recheckNote() +
      picker +
      '<div id="materials"></div>' +
      (handoff
        ? ""
        : '<p class="safe">授权仅限本次输入，10 分钟内有效。不会发送、预约或访问外部服务。</p>'),
    handoff ? "handoff" : "grant",
    handoff ? "预览交接内容" : "授权一次",
  );
  const update = () => {
    const mode = $("[name=mode]")?.value;
    const reasons = mode === "reasons";
    const rows = active().filter(
      (e) =>
        !e.private &&
        e.fallback !== "privacy" &&
        !data.excluded.includes(e.id) &&
        data.shareable.includes(e.kind) &&
        (!reasons || e.reason),
    );
    $("#materials").innerHTML =
      mode === "draft"
        ? input(
            "draft",
            "粘贴待排版的原文",
            "每行一段。仅整理空行和段距，不改写内容。",
            "",
            5000,
          )
        : `<b>${reasons ? "只提取勾选的依据" : "选择要交出的材料"}</b>
        ${
          rows
            .map(
              (
                e,
              ) => `<label class="pick"><input type="checkbox" name="ids" value="${e.id}">
        <span><small>#${e.id} · ${data.labels[e.kind]} · ${esc(e.scope)}</small>${esc(reasons ? e.reason : e.text)}</span></label>`,
            )
            .join("") || "<p>暂无可用材料，请先补充记录。</p>"
        }`;
  };
  if (!handoff) $("[name=mode]").onchange = update;
  update();
}
async function runInBackground(command) {
  const id = command.item;
  modal.close();
  if (data.item !== id || data.running) return;
  data.running = true;
  data.status = "running";
  data.progress = "正在本机整理，可随时撤回。";
  render();
  try {
    await request("/api/command", command);
  } catch (e) {
    if (data.item === id) toast(e.message);
  }
  if (data.item !== id || modal.open || busy) return;
  await load(id);
  if (
    data.item === id &&
    data.review?.target === command.target &&
    !modal.open &&
    tab !== "chat"
  )
    showResult(data.review);
}
async function submit(command) {
  if (busy) return;
  ++loading;
  if (command.action === "run") return runInBackground(command);
  busy = true;
  $("#layout").inert = true;
  try {
    const result = await request("/api/command", command);
    if (command.action === "handoff") {
      openBox(
        "交接预览",
        `<pre>${esc(result.value)}</pre>${btn("copy", "复制摘录", "layers", "primary")}<p class="muted">静态副本无法撤回，转交前请再次核对。</p>`,
      );
      return;
    }
    modal.close();
    if (command.action === "create") {
      memoryUI.reset();
      tab = "now";
    }
    if (command.action === "fragment") {
      memoryUI.reset();
      tab = command.document ? "chat" : "memory";
    }
    if (command.action === "feedback") tab = "learn";
    if (
      command.action === "grant" ||
      command.action === "accept" ||
      command.action === "create"
    )
      window.scrollTo(0, 0);
    await load(result.value);
    toast(
      {
        grant: "单次授权已记录，等待执行",
        revoke: "授权已撤回",
        accept: "已采纳，成果保存在本机",
        pause: "已暂停，原授权已失效",
      }[command.action] || "已保存到本机",
    );
  } catch (e) {
    if (modal.open) $(".errors").textContent = e.message;
    else {
      toast(e.message);
      await load(data.item);
    }
  } finally {
    busy = false;
    $("#layout").inert = false;
  }
}
function act(action, id) {
  if (chat.handle(action, id)) return;
  if (action === "close") return modal.close();
  if (busy) return;
  if (action.startsWith("mem-")) return memoryUI.act(action, id);
  const e = ev(Number(id));
  const command = (action, target) =>
    submit({
      action,
      target,
      ticket: target ? ev(target)?.ticket : null,
      item: data.item,
      rev: data.rev,
    });
  switch (action) {
    case "menu":
      return document.body.classList.toggle("showrail");
    case "switch":
      chat.reset();
      memoryUI.reset();
      document.body.classList.remove("showrail");
      if (tab !== "chat") tab = "now";
      window.scrollTo(0, 0);
      return load(id);
    case "tab":
      memoryUI.reset();
      tab = id;
      render();
      return;
    case "new":
      document.body.classList.remove("showrail");
      return openBox(
        "新建事项",
        input("text", "你想做成什么？", "一句初衷就可以开始") +
          input(
            "title",
            "事项名称（可选）",
            "留空时截取初衷作为名称",
            "",
            56,
            false,
          ) +
          input(
            "reason",
            "当时的处境（可选）",
            "为什么现在想做这件事？",
            "",
            1200,
            false,
          ),
        "create",
        "创建事项",
        { item: crypto.randomUUID() },
      );
    case "record":
      return record();
    case "correct":
      return record(e);
    case "detail":
      return detail(e);
    case "close":
      return modal.close();
    case "delegate":
      return materials();
    case "handoff":
      return materials(true);
    case "pause":
      return openBox(
        "暂停这件事？",
        "暂停期间无法执行委托。你可以继续添加和更正记录。",
        "pause",
        "确认暂停",
      );
    case "resume":
    case "revoke":
    case "accept":
    case "run":
      return command(action, id ? Number(id) : data.grant?.id);
    case "result":
      return showResult(e);
    case "reject":
      return openBox(
        "退回纠正",
        input("text", "哪里需要改？", "这次没解决什么问题？"),
        "reject",
        "记录并退回",
        { target: e.id, ticket: e.ticket },
      );
    case "feedback":
      return openBox(
        "写反馈",
        input("text", "实际效果", "解决了多少？还有什么不便或副作用？") +
          input(
            "suggestion",
            "建议下次怎么做（可选）",
            "保存后仍需单独确认",
            "",
            1200,
            false,
          ) +
          scope(),
        "feedback",
        "保存反馈",
      );
    case "confirm":
    case "dismiss":
    case "retire":
      return openBox(
        {
          confirm: "确认这条经验？",
          dismiss: "不采纳这条建议？",
          retire: "停止沿用？",
        }[action],
        info("仅限 " + esc(e.scope), e.suggestion || e.text) +
          input(
            "reason",
            action === "retire" ? "原因" : "理由（可选）",
            "保留你的判断",
            "",
            1200,
            action === "retire",
          ),
        action,
        "确认",
        { target: e.id },
      );
    case "copy":
      return navigator.clipboard
        .writeText($("pre").textContent)
        .then(() => {
          $(".errors").textContent = "已复制到剪贴板";
        })
        .catch(() => {
          $(".errors").textContent = "请选中上方内容手动复制";
        });
    case "help":
      return openBox(
        "使用指南",
        info(
          "1 · 说清初衷",
          "从新建事项开始。选择初衷或记录的编号，可以查看依据并追加更正。",
        ) +
          info(
            "2 · 委托一小步",
            "本地整理器只会摘编记录、提取依据或整理段距。逐条勾选材料，授权后再执行，核对证据并验收。",
          ) +
          info(
            "3 · 随时改向",
            "新记录会使旧授权失效。打开事项历程查看原判断和历次成果。反馈中的建议要单独确认。",
          ) +
          info(
            "数据边界",
            "数据保存在本机，未加密。启用 Codex 时会发送当前输入和必要依据。请勿录入敏感信息。交接摘录不授予任何权限。",
          ),
      );
  }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-act]");
  if (
    document.body.classList.contains("showrail") &&
    !e.target.closest("aside")
  ) {
    document.body.classList.remove("showrail");
    return;
  }
  if (b) act(b.dataset.act, b.dataset.id);
  else if (e.target.closest(".record"))
    detail(
      ev(Number(e.target.closest(".record").querySelector(".ref").dataset.id)),
    );
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("showrail");
});
setInterval(() => {
  if (
    data?.grant &&
    data.grant.until <= Date.now() / 1000 &&
    !modal.open &&
    !busy
  )
    load(data.item);
}, 3000);
window.addEventListener("focus", () => {
  if (data && !modal.open && !busy && !$("#chatinput")?.value)
    load(data.item, true);
});
if (new URLSearchParams(location.search).get("trial") === "codex") chat.trial();
else load(localStorage.getItem("current") || "demo");
