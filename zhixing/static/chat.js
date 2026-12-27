"use strict";
const chat = (() => {
  let creating = false,
    sending = false,
    draftId;
  const actions = new Set([
    "chat-new",
    "chat-back",
    "chat-more",
    "chat-points",
    "chat-send",
    "chat-source",
    "chat-mode",
    "chat-on",
    "chat-off",
  ]);
  const key = () => "zhixing-draft:" + (creating ? "new" : data.item);
  const enabled = () => !["local", "off"].includes(data.mode);
  const logo =
    '<img class="avatar" alt="知行" width="29" height="29" src="/mark.svg">';
  const draft = () => {
    try {
      return JSON.parse(sessionStorage.getItem(key()));
    } catch {
      return null;
    }
  };
  const rev = () => (creating ? 0 : data.rev);
  function recordDraft(v, version = rev()) {
    if (v) sessionStorage.setItem(key(), JSON.stringify({ v, rev: version }));
    else sessionStorage.removeItem(key());
  }
  function fit() {
    const field = $("#chatinput");
    if (!field) return;
    field.style.height = "auto";
    field.style.height = Math.min(field.scrollHeight, 148) + "px";
    $("#send").disabled = sending || !field.value.trim();
  }
  const body = (text) => `<p class="saytext">${esc(text)}</p>`;
  function message(e) {
    const badge =
      e.via === "codex"
        ? "<small>Codex</small>"
        : enabled()
          ? "<small>本机回答</small>"
          : "";
    const refs = [
      ...new Set([
        ...(e.refs || []),
        ...(["decision", "goal", "fragment"].includes(e.kind) ? [e.id] : []),
      ]),
    ];
    return `<section class="exchange"><div class="mine">${body(e.utterance)}</div>
      <div class="theirs">${logo}<div class="grow">${body(e.reply)}
      <div class="byline">${badge}${refs.length && e.kind === "turn" ? btn("chat-source", "看依据", "", "text", e.id) : ""}</div></div></div></section>`;
  }
  function intro() {
    if (creating)
      return `<div class="welcome"><div class="land"></div><h1>想一起做点什么？</h1><p>从一个想法开始，边聊边定。</p></div>`;
    const gist = data.points
      .map(ev)
      .map((e) => e.text)
      .join("\n");
    return `<div class="welcome"><div class="land"></div><h1>${esc(item().title)}</h1><p>${esc(gist || "从这里接着聊。")}</p></div>`;
  }
  function modeText() {
    return {
      off: "仅本机",
      local: "仅本机",
      ready: "Codex · 待连接",
      connected: "Codex",
      unavailable: "本机回复 · 连接未成功",
    }[data.mode];
  }
  function sidebar() {
    $("#rail").innerHTML =
      `<div class="brand"><img src="/mark.svg" width="35" alt="">知行 <small>Zhixing</small></div>
     ${btn("chat-new", "新事项", "plus", "primary wide")}
     <div class="caption">最近聊过</div>
     <nav>${data.items
       .map(
         (
           t,
         ) => `<button class="item ${t.id === data.item && !creating ? "selected" : ""}" data-act="switch" data-id="${t.id}">
       ${icon(t.demo ? "book" : "folder", 17)}<span>${esc(t.title)}</span>${t.demo ? "<small>虚构示例</small>" : data.items.filter((i) => i.title === t.title).length > 1 ? `<small>${t.id.slice(0, 5)}</small>` : ""}</button>`,
       )
       .join("")}</nav>
     <div class="foot"><div>${icon("screen", 16)}记录保存在本机</div></div>`;
  }
  function render() {
    const was = $("#chatinput") === document.activeElement;
    const oldTop = $("#flow")?.scrollTop;
    const oldKey = $("#flow")?.dataset.key;
    const end =
      !$("#flow") ||
      $("#flow").scrollHeight - $("#flow").clientHeight - oldTop < 60;
    const t = item();
    const turns = creating ? [] : data.events.filter((e) => e.utterance);
    document.title = (creating ? "新事项" : t.title) + " · 知行";
    sidebar();
    const mode = modeText();
    $("#main").innerHTML = `<div class="conversation">
     <header class="chathead">${btn("menu", "事项列表", "menu", "mobile plain")}
      <div class="chattitle"><strong>${creating ? "新事项" : esc(t.title)}</strong>
      ${!creating && t.demo ? "<small>虚构示例</small>" : ""}${!creating && data.paused ? "<small>暂停中</small>" : ""}</div>
      ${creating ? "" : btn("chat-points", "要点", "layers", "plain") + btn("chat-more", "详情", "right", "plain")}</header>
     <div id="flow" data-key="${key()}"><div class="thread">
       ${turns.length ? turns.map(message).join("") : intro()}
     </div></div>
     <div class="dock"><div class="writing">
     ${!creating && data.grant ? `<div class="grantnote">有一次委托待执行。${btn("revoke", "撤回授权", "", "text")}</div>` : ""}
     <div id="chaterror" role="alert"></div>
     <div class="composer">
       <textarea aria-label="对知行说" id="chatinput" rows="1" maxlength="1200" placeholder="${creating ? "说说你想做的事…" : "和知行聊聊…"}"></textarea>
       <div class="chattools"><button data-act="chat-mode" id="chatmode" aria-label="对话方式"><i class="${enabled() ? "online" : ""}"></i>${esc(mode)}</button>
         <button id="send" data-act="chat-send" aria-label="发送" disabled>${icon("arrow", 21)}</button></div>
     </div></div></div></div>`;
    const field = $("#chatinput");
    field.value = draft()?.v || "";
    fit();
    field.oninput = () => {
      recordDraft(field.value, draft()?.rev ?? rev());
      fit();
    };
    field.onkeydown = (e) => {
      if (
        e.key === "Enter" &&
        !e.shiftKey &&
        !e.isComposing &&
        e.keyCode !== 229 &&
        !matchMedia("(pointer: coarse)").matches
      ) {
        e.preventDefault();
        send();
      }
    };
    if (was || creating) field.focus({ preventScroll: true });
    const flow = $("#flow");
    flow.scrollTop = end || oldKey !== key() ? flow.scrollHeight : oldTop;
  }
  function sources(id) {
    const turn = ev(Number(id));
    const ids = id
      ? [
          ...new Set([
            ...(turn.refs || []),
            ...(["goal", "decision", "fragment"].includes(turn.kind)
              ? [turn.id]
              : []),
          ]),
        ]
      : data.points;
    const shown = ids.filter((i) => !data.excluded.includes(i));
    openBox(
      id ? "依据" : "现在的要点",
      shown
        .map((i) => {
          const e = ev(i);
          return `<div class="basis">${info(data.labels[e.kind], e.text)}
           ${e.reason ? `<p>${esc(e.reason)}</p>` : ""}
           ${btn("detail", "查看原文", "history", "text", i)}</div>`;
        })
        .join("") || "<p>还没有可以展示的要点。</p>",
    );
  }
  function modeDialog() {
    openBox(
      "对话方式",
      info(
        "仅本机",
        "可以整理明确的安排、查找原话、回答当时的理由。复杂的表达可能理解不准。",
      ) +
        (data.mode === "local"
          ? ""
          : info(
              "Codex · 现有订阅",
              "每次只发送当前这句话和本事项至多三条必要依据。不会给它电脑操作权限。连接失败时由本机回答。关闭后不再发送，已发送的内容无法撤回。",
            ) +
            (enabled()
              ? btn("chat-off", "切到仅本机", "shield", "primary wide")
              : btn("chat-on", "启用 Codex", "", "primary wide"))),
    );
  }
  async function toggle(enabled) {
    try {
      const res = await request("/api/command", { action: "mode", enabled });
      data.mode = res.value;
      modal.close();
      $("#chatmode").innerHTML =
        `<i class="${enabled ? "online" : ""}"></i>${esc(modeText())}`;
    } catch {
      if (modal.open) $(".errors").textContent = "没有切换成功，请稍后再试。";
      else toast("没有切换成功，请稍后再试。");
    }
  }
  async function send() {
    const field = $("#chatinput");
    if (sending || busy || !field?.value.trim()) return;
    if (
      enabled() &&
      /^(?:关闭\s*Codex|切(?:换)?(?:到|回)仅?本机|仅本机|关闭联网)[。！!]*$/i.test(
        field.value.trim(),
      )
    ) {
      await toggle(false);
      if (!enabled()) {
        field.value = "";
        recordDraft("");
        fit();
        toast("已切到仅本机");
      }
      return;
    }
    const saved = draft(),
      typed = field.value;
    if (saved && saved.rev !== rev()) {
      recordDraft(typed);
      $("#chaterror").textContent = "这件事有了新内容。看过后再按一次发送。";
      return;
    }
    const id = creating ? draftId : data.item;
    const old = key();
    const command = {
      action: "say",
      text: typed,
      rev: rev(),
      item: id,
      online: enabled(),
    };
    sending = true;
    busy = true;
    field.readOnly = true;
    fit();
    $("#chaterror").textContent = "";
    const flow = $("#flow");
    $(".thread").insertAdjacentHTML(
      "beforeend",
      `<section id="pending"><div class="mine">${body(typed)}</div><div class="theirs">${logo}<p>正在想…</p></div></section>`,
    );
    field.value = "";
    fit();
    flow.scrollTop = flow.scrollHeight;
    try {
      await request("/api/command", command);
      sessionStorage.removeItem(old);
      creating = false;
      modal.close();
      sending = false;
      busy = false;
      await load(id);
      if ($("#flow")) $("#flow").scrollTop = $("#flow").scrollHeight;
    } catch (err) {
      sending = false;
      busy = false;
      $("#pending")?.remove();
      field.readOnly = false;
      field.value = typed;
      fit();
      if (err.message.includes("其他窗口")) {
        await load(data.item);
        recordDraft(typed);
        $("#chaterror").textContent =
          "另一边有了新内容。请核对后再发，草稿还在。";
      } else
        $("#chaterror").textContent = "刚才没能送达，草稿还在。请稍后再试。";
    }
  }
  function handle(action, id) {
    if (!actions.has(action)) return false;
    if (action === "chat-mode") {
      modeDialog();
      return true;
    }
    if (action === "chat-off" || action === "chat-on") {
      toggle(action === "chat-on");
      return true;
    }
    if (busy) return true;
    if (action === "chat-send") send();
    if (action === "chat-new") {
      document.body.classList.remove("showrail");
      creating = true;
      draftId = crypto.randomUUID();
      render();
    }
    if (action === "chat-back") {
      tab = "chat";
      memoryUI.reset();
      render();
    }
    if (action === "chat-more") {
      tab = "now";
      window.scrollTo(0, 0);
      renderDetails();
    }
    if (action === "chat-points") sources();
    if (action === "chat-source") sources(id);
    return true;
  }
  function reset() {
    creating = false;
  }
  return { handle, render, reset };
})();
