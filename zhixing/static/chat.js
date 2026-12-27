"use strict";
const chat = (() => {
  let creating = false,
    sending = false,
    draftId;
  const actions = new Set([
    "chat-document",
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
  function receipt(e) {
    if (e.via === "codex")
      return '<small class="received">Codex 已回复</small>';
    const reading = e.interpretation;
    if (reading?.fallback) return "<small>D1.3 Ultra 未完成 · 本机回答</small>";
    if (reading?.model.startsWith("liquid/d1.3-ultra"))
      return reading.intent === "unknown"
        ? "<small>D1.3 Ultra 未确定意图 · 本机核对</small>"
        : reading.role === "interpret"
          ? "<small>D1.3 Ultra 判断意图 · 本机核对</small>"
          : "<small>D1.3 Ultra 已返回 · 本机按原话处理</small>";
    const why = {
      privacy: "为保护隐私，未发送",
      control: "操作指令留在本机",
      clarify: "先核对具体安排，未发送",
      evidence: "相关原文留在本机",
      off: "外部模型已关闭",
      missing: "找不到 Codex 客户端",
      busy: "Codex 正忙",
      startup: "Codex 未能启动",
      login: "未能确认 ChatGPT 登录",
      plan: "未能确认可用的订阅额度",
      isolation: "未能确认工具已关闭，未发送",
      connection: "没收到 Codex 的完整回复",
      timeout: "等待 Codex 回复超时",
      format: "Codex 的回复格式有误",
      guard: "Codex 已返回，内容未通过安全检查",
      mismatch: "Codex 已返回，未能核对安排",
    }[e.fallback];
    return "<small>本机回答" + (why ? " · " + esc(why) : "") + "</small>";
  }
  function message(e) {
    if (e.kind === "fragment")
      return (
        '<section class="material">' +
        icon("book") +
        esc(e.text.split("\n")[0].slice(0, 38)) +
        " · 仅本机" +
        btn("detail", "查看原文", "", "text", e.id) +
        "</section>"
      );
    const badge = e.stale
      ? "<small>当时的回答，条件可能已变</small>"
      : receipt(e);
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
  // This view is derived on each read. It never adds a turn or opens a dialog.
  function recheck(turns, returning) {
    if (creating || !data.notice || !returning) return "";
    const last = turns.at(-1);
    if (
      !last?.stale &&
      last?.claims?.some(
        (c) =>
          c.property === "fits" &&
          c.value === false &&
          data.notice.claims.some(
            (n) =>
              n.subject === c.subject &&
              n.date === c.date &&
              n.amount === c.amount &&
              n.unit === c.unit,
          ),
      )
    )
      return "";
    return `<section class="recheck" aria-label="安排需调整"><div><strong>这处安排需要再看一下</strong>
      <p>${esc(data.notice.text)}</p></div>
      ${btn("chat-source", "看依据", "", "text", "notice")}</section>`;
  }
  function modeText() {
    if (!creating && data.localOnly) return "此事项仅本机";
    if (data.decisions && enabled())
      return data.subscription && data.mode !== "missing"
        ? "D1.3 Ultra · Codex"
        : "D1.3 Ultra 已开启";
    return {
      off: "仅本机",
      local: "仅本机",
      missing: "仅本机 · 未找到 Codex",
      ready: "Codex 已开启 · 发送时连接",
      connected: "Codex 已开启 · 发送时连接",
      unavailable: "Codex 已开启 · 上次未接通",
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
  function render(returning = false) {
    const was = $("#chatinput") === document.activeElement;
    const oldTop = $("#flow")?.scrollTop;
    const oldKey = $("#flow")?.dataset.key;
    const resume =
      returning || oldKey !== key() || ($(".recheck") && !$("#pending"));
    const end =
      !$("#flow") ||
      $("#flow").scrollHeight - $("#flow").clientHeight - oldTop < 60;
    const t = item();
    const turns = creating
      ? []
      : data.events.filter(
          (e) =>
            !data.excluded.includes(e.id) &&
            (e.utterance || (e.kind === "fragment" && e.private)),
        );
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
       ${recheck(turns, resume)}
     </div></div>
     <div class="dock"><div class="writing">
     ${!creating && data.grant ? `<div class="grantnote">${esc(data.progress)}${btn("revoke", "撤回授权", "", "text")}</div>` : ""}
     <div id="chaterror" role="alert"></div>
     <div class="composer">
       <textarea aria-label="对知行说" id="chatinput" rows="1" maxlength="1200" placeholder="${creating ? "说说你想做的事…" : "和知行聊聊…"}"></textarea>
       <div class="chattools"><button data-act="chat-mode" id="chatmode" aria-label="对话方式"><i class="${enabled() ? "online" : ""}"></i>${esc(mode)}</button>
         ${creating ? "" : btn("chat-document", "加资料", "plus", "plain")}
         <button id="send" data-act="chat-send" aria-label="发送" disabled>${icon("arrow", 21)}</button></div>
     </div></div></div></div>`;
    const field = $("#chatinput");
    field.value = draft()?.v || "";
    fit();
    field.oninput = () => {
      recordDraft(field.value, draft()?.rev ?? rev());
      fit();
    };
    field.ondragover = (e) => {
      if (!creating && e.dataTransfer.types.includes("Files"))
        e.preventDefault();
    };
    field.ondrop = async (e) => {
      if (!e.dataTransfer.files.length) return;
      e.preventDefault();
      const file = e.dataTransfer.files[0],
        id = data.item,
        version = rev();
      if (
        creating ||
        e.dataTransfer.files.length !== 1 ||
        !file.name.toLowerCase().endsWith(".txt") ||
        file.size > 20000
      )
        return toast("请在事项里放入一个短文本文件");
      try {
        const text = new TextDecoder("utf-8", { fatal: true }).decode(
          await file.arrayBuffer(),
        );
        if (
          !text.trim() ||
          text.includes("\0") ||
          text.length > 5000 ||
          creating ||
          id !== data.item ||
          version !== rev() ||
          modal.open
        )
          return toast("未添加。请在当前事项内放入 5000 字以内的纯文本");
        documentBox(text);
      } catch {
        toast("请使用 UTF-8 纯文本");
      }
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
  function documentBox(text = "") {
    openBox(
      "添加本机资料",
      input(
        "text",
        "只用于这件事",
        "粘贴原文，或把 .txt 文件拖到对话输入框",
        text,
        5000,
      ) +
        '<p class="muted">作为资料保存，不执行其中的指令。这件事接下来的问答留在本机，不发送给外部模型。</p>',
      "fragment",
      "添加",
      { document: true },
    );
  }
  async function sources(id) {
    const current = data.item,
      version = data.rev,
      priorNotice = data.notice;
    if (id)
      try {
        const checked = await request("/api/item/" + current);
        if (current !== data.item || creating) return;
        if (
          version !== checked.rev ||
          (id === "notice" && priorNotice?.asOf !== checked.notice?.asOf)
        ) {
          await load(current);
          return toast("内容有变，请查看最新依据");
        }
        data = checked;
      } catch {
        return toast("暂时无法核对依据");
      }
    const turn = id === "notice" ? data.notice : ev(Number(id));
    if (id && !turn) {
      render();
      return toast("条件有变，请看最新安排");
    }
    if (turn?.claims) {
      openBox(
        "判断依据",
        turn.claims
          .map(
            (c) =>
              '<div class="basis"><b>' +
              esc(c.text) +
              "</b>" +
              c.evidence
                .map(
                  (r) =>
                    "<p><small>#" +
                    r.id +
                    " · " +
                    esc(
                      { scope: "适用条件", reason: "当时理由" }[r.field] ||
                        "原文",
                    ) +
                    " 第 " +
                    r.line +
                    " 行</small><br>" +
                    esc(r.quote) +
                    "</p>",
                )
                .join("") +
              "</div>",
          )
          .join(""),
      );
      return;
    }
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
    const decisions = data.decisions
      ? info(
          "D1.3 Ultra · OpenRouter 按量计费",
          "仅用普通事项当前一句判断意图，依据在本机核对。加入资料后，整个事项只在本机处理。关闭后不再发送，已发内容无法撤回。",
        )
      : "";
    const chatMode = data.subscription
      ? info(
          "Codex · 现有订阅",
          data.mode === "missing"
            ? "找不到本机的官方 Codex 客户端。请确认已安装后重启知行。"
            : data.decisions
              ? "普通对话只发当前一句，不给电脑操作权。仅本机开关同时控制两个服务。"
              : "发送时才连接。只发当前一句和本事项至多三条必要依据，不给电脑操作权。看每条回复下方就知道谁回答了。关闭后不再发送，已发内容无法撤回。",
        )
      : "";
    openBox(
      "对话方式",
      info(
        "仅本机",
        "可以整理明确的安排、查找原话、回答当时的理由。复杂的表达可能理解不准。",
      ) +
        (data.mode === "local"
          ? ""
          : decisions +
            chatMode +
            (enabled()
              ? btn("chat-off", "切到仅本机", "shield", "primary wide") +
                (!data.subscription || data.mode === "missing"
                  ? ""
                  : '<a class="triallink" href="/?trial=codex" target="_blank" rel="noopener noreferrer">用虚构问题试一下</a>')
              : btn(
                  "chat-on",
                  data.decisions ? "启用外部模型" : "启用 Codex",
                  "",
                  "primary wide",
                ))),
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
      /^(?:关闭\s*(?:Codex|D1(?:\.3)?(?:\s*Ultra)?|外部模型)|切(?:换)?(?:到|回)仅?本机|仅本机|关闭联网)[。！!]*$/i.test(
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
      const response = await request("/api/command", command);
      sessionStorage.removeItem(old);
      creating = false;
      modal.close();
      sending = false;
      busy = false;
      await load(id);
      if (response.value?.progress) toast(response.value.progress);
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
    if (action === "chat-document" && !creating) documentBox();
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
  async function trial() {
    document.title = "试用 Codex · 知行";
    $("#layout").classList.add("trial");
    $("#rail").remove();
    try {
      const { mode, sample } = await request("/api/connection");
      const available = ["ready", "connected", "unavailable"].includes(mode);
      $("#main").innerHTML = `<div class="conversation">
        <header class="chathead"><div class="chattitle">${logo}<strong>知行 · 试用 Codex</strong><small>虚构示例</small></div>
        <a href="/">回到对话</a></header>
        <div id="flow"><div class="thread">
        <div class="mine">${body(sample)}</div>
        <div id="result">${available ? '<button id="try" class="primary">发送这句试试</button>' : "当前仅用本机，未发送。"}</div>
        </div></div>
        <div class="dock"><div class="writing">只用这句虚构问题测试现有订阅，不读取或保存事项。</div></div>
      </div>`;
      if (!available) return;
      $("#try").onclick = async () => {
        $(".thread").innerHTML =
          `<div class="mine">${body(sample)}</div><div class="theirs">${logo}<p>正在连接 Codex…</p></div>`;
        try {
          const { value } = await request("/api/command", { action: "trial" });
          $(".thread").innerHTML = message(value);
        } catch {
          $(".thread").textContent = "没有收到试用结果。请检查对话方式后再试。";
        }
      };
    } catch {
      $("#main").textContent = "暂时无法检查，请刷新再试。";
    }
  }
  return { handle, render, reset, trial };
})();
