"use strict";

// One explicit source at a time. Searches live only for the current visit.
const memoryUI = (() => {
  let source,
    mode,
    query,
    offset,
    result,
    token = 0;
  const stamp = (t) =>
    new Date(t * 1000).toLocaleString("zh-CN", {
      year: "numeric",
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  const title = (id) => {
    const t = data.items.find((i) => i.id === id);
    if (!t) return "来源不可用";
    return (
      t.title +
      (data.items.some((i) => i.title === t.title && i.id !== id)
        ? " · " + id.slice(0, 6)
        : "")
    );
  };
  function reset() {
    ++token;
    source = null;
    mode = "history";
    query = "";
    offset = 0;
    result = null;
  }
  function reminders() {
    if (!data.reminders.length) return "";
    return `<section class="reminders"><h3>本事项的提醒</h3>
      ${data.reminders
        .slice()
        .reverse()
        .map((r) => {
          const e = ev(r.id);
          return `<div class="reminder"><b>${r.outdated ? "来源有变，已暂停使用" : esc(e.text)}</b>
          <p class="muted">${esc(e.scope)} · ${r.outdated ? "需重新核对" : "本人确认，仅供参考"}</p>
          ${btn("detail", "查看依据", "", "text", e.id)}
          ${btn("mem-stop", "停用", "", "plain", e.id)}</div>`;
        })
        .join("")}</section>`;
  }
  function mount() {
    if (!source) {
      reset();
      source = data.item;
    }
    const root = $("#memory");
    root.innerHTML = `<div class="memohead"><div><h2>知行记忆</h2><p>忠实记录，启迪未来</p></div>
    ${btn("mem-add", "保存片段", "plus", "primary")}</div>
    <div class="memgrid"><section class="memleft">
    <div class="searchbar"><input id="memquery" maxlength="120" type="search" aria-label="检索记忆" placeholder="用问题、关键词或当时的处境查找" value="${esc(query)}">
    ${btn("mem-search", "查找", "", "primary")}</div>
    <div class="memfilters"><div class="modes">
    ${btn("mem-history", "查历史", "history", mode === "history" ? "selected" : "")}
    ${btn("mem-guide", "指导今天", "spark", mode === "guide" ? "selected" : "")}</div>
    <select id="memscope" aria-label="检索范围">${[item(), ...data.items.filter((t) => t.id !== data.item)].map((t) => `<option value="${t.id}" ${t.id === source ? "selected" : ""}>${t.id === data.item ? "仅本事项" : "另选"} · ${esc(title(t.id))}</option>`).join("")}</select></div>
    <div id="hits" aria-live="polite"></div></section>
    <section class="memaside">${reminders()}<div class="memguide"><h3>${icon("book", 19)} ${mode === "history" ? "回到当时" : "先核对，再沿用"}</h3>
    <p>${mode === "history" ? "打开任意节点，查看当时已有的材料。后来发生的变化单独展示。" : "只列出可供核对的材料。条件是否仍成立，由你判断。旧结论不会自动沿用。"}</p>
    <p>片段和提醒不会自动交给执行者。关闭召回可在事项历程中恢复。</p></div></section></div>`;
    $("#memquery").onkeydown = (e) => {
      if (e.key === "Enter") act("mem-search");
    };
    $("#memquery").oninput = (e) => {
      query = e.target.value;
    };
    $("#memscope").onchange = (e) => {
      source = e.target.value;
      offset = 0;
      search();
    };
    search();
  }
  function status(r) {
    if (r.superseded) return "已被更新" + (r.next ? " · #" + r.next : "");
    if (r.kind === "guess") return "未经确认";
    if (r.kind === "fragment" || r.kind === "fact") return "未作外部核实";
    if (!r.eligible) return "仅供回看";
    return "需核对条件";
  }
  function card(r, compact = false) {
    const tag = esc(data.labels[r.kind]);
    const meta = `<div class="memmeta"><b>${tag}</b><span>${esc(title(source))} · #${r.id}</span><time>${stamp(r.at)}</time></div>`;
    const context = `${r.source ? info("来源", r.source) : ""}${r.reason ? info("背景与依据", r.reason) : ""}
       ${r.scope ? info("适用条件", r.scope) : ""}${r.suggestion ? info("当时的建议", r.suggestion) : ""}`;
    return `<div class="hit ${r.superseded ? "old" : ""}">${meta}
      <p class="verbatim">${esc(r.text)}</p>
      ${
        compact
          ? context
          : `${r.reason ? `<p class="reason">${esc(r.reason)}</p>` : ""}
        <div class="why">${esc(r.why)}${r.scope ? " · " + esc(r.scope) : ""}${r.source ? " · " + esc(r.source) : ""}</div>`
      }
      <div class="memflags"><span>${status(r)}</span>
      ${r.prior ? `<span>更新自 #${r.prior}</span>` : ""}
      ${r.judgment ? `<span>${r.judgment === "unsuitable" ? "本次不适用" : "曾核对"}</span>` : ""}</div>
      ${
        compact
          ? ""
          : `<div class="hitactions">${btn("mem-past", "回到当时", "history", "text", r.id)}
      ${r.eligible ? btn("mem-review", "核对适用性", "spark", "text", r.id) : ""}
      ${source === data.item ? btn("detail", "原记录", "right", "plain", r.id) : ""}</div>`
      }</div>`;
  }
  async function read(action, extra) {
    const response = await request("/api/command", {
      item: data.item,
      rev: data.rev,
      sourceItem: source,
      action,
      ...extra,
    });
    return response.value;
  }
  async function search() {
    const ticket = ++token;
    result = null;
    $("#hits").innerHTML = '<p class="muted">正在查找…</p>';
    try {
      const response = await read("recall", { query, mode, offset });
      if (ticket !== token || !$("#hits")) return;
      result = response;
      const note =
        mode === "guide"
          ? "不含已更新的旧判断、推测或本次不适用的材料"
          : "按原文和背景查找，不继承任何授权";
      $("#hits").innerHTML = `<p class="muted">${result.total} 条 · ${note}</p>
        ${result.rows.map((r) => card(r)).join("") || `<div class="empty">没有匹配的材料。换个关键词或检查检索范围。<br>${btn("mem-clear", "查看全部历史", "", "text")}</div>`}
        ${offset ? btn("mem-prev", "上一页", "", "border") : ""}
        ${offset + result.page < result.total ? btn("mem-next", "下一页", "", "border") : ""}`;
    } catch (e) {
      if (ticket === token && $("#hits")) $("#hits").textContent = e.message;
    }
  }
  async function asOf(id, later) {
    const ticket = token;
    try {
      const view = await read(later ? "later" : "past", {
        target: id,
        sourceRev: result.sourceRev,
      });
      if (ticket !== token) return;
      openBox(
        later ? "后来变了什么" : "当时知道什么",
        `<div class="pastnav"><span>${esc(title(source))} · #${id}${later ? " 之后" : " 为止"}</span>
        ${btn(later ? "mem-past" : "mem-later", later ? "回到当时" : "后来变了什么", "history", "text", id)}</div>
        <p class="muted">仅显示可召回的材料。${later ? "不含执行或授权内容。" : "不含此节点之后的判断。"}</p>
        ${view.rows.map((r) => card(r, true)).join("") || '<div class="empty">此后没有可回看的新材料。</div>'}`,
      );
    } catch (e) {
      if (modal.open) $(".errors").textContent = e.message;
      else toast(e.message);
    }
  }
  function fragment(e) {
    openBox(
      e ? "更正片段" : "保存原始片段",
      `<p class="muted">只保存到「${esc(title(data.item))}」。无需现在就判断价值。</p>` +
        input("text", "原文", "保留当时的话、观察或资料片段", "", 5000) +
        input("source", "来源（可选）", "例如现场笔记", e?.source, 100, false) +
        input(
          "reason",
          e ? "为什么更正？" : "当时的处境（可选）",
          "当时看到了什么？",
          "",
          1200,
          !!e,
        ) +
        input(
          "scope",
          "适用条件（可选）",
          "例如雨天、东门开放时",
          e?.scope,
          100,
          false,
        ),
      "fragment",
      e ? "保留原文并更正" : "保存片段",
      e ? { target: e.id } : {},
    );
    if (e) $("[name=text]").value = e.text;
  }
  function review(id, skip) {
    const r = result.rows.find((r) => r.id === id);
    if (!r?.eligible) return;
    openBox(
      skip ? "本次不适用" : "核对适用性",
      card(r, true) +
        `<p class="muted">写入「${esc(title(data.item))}」。仅保存你的新判断及来源指针，不带入原文、权限或其他材料。</p>` +
        (skip
          ? ""
          : input("text", "今天的新理解", "哪些观察能帮助现在的选择？")) +
        input(
          "scope",
          "今天的适用条件",
          "哪些条件变化会影响这个判断？",
          "",
          100,
        ) +
        input(
          "reason",
          skip ? "为什么不适用？" : "核对依据",
          "当时和今天有什么相同或不同？",
        ) +
        '<label class="pick"><input type="checkbox" required name="checked" value="yes">我已核对来源、条件和当前情况</label>' +
        btn(
          skip ? "mem-review" : "mem-skip",
          skip ? "改为提炼提醒" : "本次不适用",
          "",
          "text",
          id,
        ),
      skip ? "unsuitable" : "remind",
      skip ? "记录不适用" : "确认提醒",
      { target: id, sourceItem: source, sourceRev: result.sourceRev },
    );
  }
  function controls(e) {
    if (e.kind === "remind" || e.kind === "unsuitable") {
      return (
        info("原记录位置", title(e.origin.item) + " · #" + e.origin.id) +
        '<p class="muted">仅查找所指记录。此提醒不授予权限。</p>' +
        btn("mem-trace", "定位原记录", "history", "text", e.id)
      );
    }
    if (
      ![
        "goal",
        "decision",
        "fact",
        "guess",
        "question",
        "fragment",
        "confirm",
        "feedback",
        "dismiss",
        "reject",
      ].includes(e.kind)
    )
      return "";
    const off = data.excluded.includes(e.id);
    return (
      (e.kind === "fragment" &&
      !off &&
      !data.events.some((x) => x.replaces === e.id)
        ? btn("mem-correct", "更正片段", "pen", "border", e.id)
        : "") +
      btn(
        off ? "mem-restore" : "mem-exclude",
        off ? "恢复召回" : "关闭召回",
        "",
        "plain",
        e.id,
      )
    );
  }
  function act(action, value) {
    const id = Number(value);
    switch (action) {
      case "mem-trace": {
        const origin = ev(id).origin;
        modal.close();
        reset();
        source = origin.item;
        query = "#" + origin.id;
        tab = "memory";
        render();
        window.scrollTo(0, 0);
        return;
      }
      case "mem-add":
        return fragment();
      case "mem-correct":
        return fragment(ev(id));
      case "mem-search":
        offset = 0;
        return search();
      case "mem-clear":
        query = "";
        mode = "history";
        offset = 0;
        return mount();
      case "mem-history":
      case "mem-guide":
        mode = action.slice(4);
        offset = 0;
        return mount();
      case "mem-past":
      case "mem-later":
        return asOf(id, action === "mem-later");
      case "mem-review":
      case "mem-skip":
        return review(id, action === "mem-skip");
      case "mem-next":
      case "mem-prev":
        offset += action === "mem-next" ? result.page : -result.page;
        mount();
        return $("#memory").scrollIntoView();
      case "mem-stop":
        return openBox(
          "停用提醒？",
          "以后不再显示这条提醒，历史判断仍可在事项历程中查看。",
          "stop",
          "确认停用",
          { target: id },
        );
      case "mem-exclude":
      case "mem-restore": {
        const restore = action === "mem-restore";
        return openBox(
          restore ? "恢复召回？" : "关闭这条记录的召回？",
          restore
            ? "允许在检索和回看中再次找到这条记录。已暂停的提醒仍需重新核对。"
            : "本条将从本地记忆检索及历史回看中隐藏，相关提醒暂停使用。原文仍在事项历程和原有记录中，手选交接规则保持不变。不会物理删除或撤回已复制内容。",
          restore ? "restore" : "exclude",
          restore ? "确认恢复" : "确认关闭",
          { target: id },
        );
      }
    }
  }
  return { mount, act, controls, reset, reminders };
})();
