const assert = require("node:assert/strict");
const { join } = require("node:path");
module.exports = async function testMemory(context, url) {
  const p = await context.newPage(),
    errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(3000);
  const button = (name) => p.getByRole("button", { name, exact: true }).first();
  const click = async (name) => button(name).click();
  const fill = (name, value) => p.locator('[name="' + name + '"]').fill(value);
  const screen = async (width, height, name) => {
    await p.setViewportSize({ width, height });
    await p.evaluate(() => window.scrollTo(0, 0));
    assert.ok(
      await p.evaluate(() => document.body.scrollWidth <= innerWidth),
      "overflow " + width,
    );
    if (name && process.env.PREVIEW_DIR)
      await p.screenshot({
        path: join(process.env.PREVIEW_DIR, "zhixing-memory-" + name + ".png"),
      });
  };
  const hits = p.locator("#hits"),
    modal = p.locator("dialog");
  const query = async (q) => {
    await p.locator("#memquery").fill(q);
    await click("查找");
    await hits.locator("p.muted").first().waitFor();
  };
  const waitForText = async (root, s) =>
    root.getByText(s, { exact: false }).first().waitFor();
  const fragment = async (text, reason) => {
    await click("保存片段");
    await fill("text", text);
    await fill("source", "雨夜踏勘手记");
    await fill("reason", reason);
    await fill("scope", "北门入口");
    await modal.getByRole("button", { name: "保存片段" }).click();
    await waitForText(hits, text);
  };
  await p.goto(url.href);
  await click("详情");
  await click("知行记忆");
  await query("周六");
  await hits.locator('[data-id="2"][data-act="mem-past"]').click();
  await waitForText(modal, "暂定周六");
  assert.doesNotMatch(await modal.innerText(), /已被更新|改到周日|新朋友只有/);
  await click("后来变了什么");
  await waitForText(modal, "改到周日");
  await click("关闭");
  await click("指导今天");
  await waitForText(hits, "没有匹配");
  await click("查看全部历史");
  await click("新建事项");
  await fill("text", "让第一次夜游的朋友顺利找到集合点。");
  await fill("title", "沿河夜游");
  await click("创建事项");
  await p.locator(".empty").waitFor();
  await click("知行记忆");
  await fragment(
    "雨棚下的指示牌会反光，从桥边走过来几乎看不清字。",
    "等同伴时随手记下，当时还没确定集合路线。",
  );
  await fragment("沿河步道的路灯在八点亮起。", "第二次沿河散步时留意到。");
  await query("雨夜怎么让指示牌更容易看清？");
  await waitForText(hits, "指示牌会反光");
  await click("核对适用性");
  await fill("text", "试走时从桥边检查指示牌能否看清。");
  await fill("scope", "下雨且从北门集合时");
  await fill("reason", "本次夜游改从桥边进入，路口还没有其他标识。");
  await modal.locator("input[type=checkbox]").check();
  await click("确认提醒");
  await p.locator(".reminder").waitFor();
  await p.locator("#toast").waitFor({ state: "hidden", timeout: 5000 });
  await screen(1380, 900, "desktop");
  await screen(390, 844, "mobile");
  for (const w of [320, 360, 768, 982, 1120]) await screen(w, 880);
  await click("查看依据");
  await click("定位原记录");
  await waitForText(hits, "原记录编号匹配");
  assert.equal(await hits.locator(".hit").count(), 1);
  await query("雨夜怎么让指示牌更容易看清？");
  await click("停用");
  await click("确认停用");
  await p.locator(".reminder").waitFor({ state: "detached" });
  await click("原记录");
  await click("关闭召回");
  await click("确认关闭");
  await modal.waitFor({ state: "hidden" });
  await hits.locator(".hit").first().waitFor();
  await query("反光");

  await waitForText(hits, "没有匹配");
  await p.locator('[data-act="tab"][data-id="past"]').first().click();
  await p.locator(".event").filter({ hasText: "指示牌会反光" }).click();
  await click("恢复召回");
  await click("确认恢复");
  await modal.waitFor({ state: "hidden" });
  await click("知行记忆");
  await query("指示牌会反光");
  await click("原记录");
  await click("更正片段");
  await fill("text", "换了哑光指示牌。");
  await fill("reason", "再次踏勘");
  await modal.getByRole("button", { name: "保留原文并更正" }).click();
  await waitForText(hits, "哑光");
  await click("新建事项");
  await fill("text", "重新安排水上活动");
  await fill("title", "沿河夜游");
  await click("创建事项");
  await p.locator(".empty").waitFor();
  await click("知行记忆");
  await query("哑光");
  await waitForText(hits, "没有匹配");
  await p.locator("#memscope").selectOption({ index: 1 });
  await waitForText(hits, "哑光");
  await click("核对适用性");
  await click("本次不适用");
  await fill("reason", "本次走水路");
  await fill("scope", "码头集合");
  await modal.locator("input[type=checkbox]").check();
  await click("记录不适用");
  await waitForText(hits, "本次不适用");
  await click("指导今天");
  await waitForText(hits, "没有匹配");
  await p.reload();
  await click("详情");
  await click("知行记忆");
  await waitForText(hits, "重新安排水上活动");
  assert.doesNotMatch(await hits.innerText(), /哑光/);
  assert.deepEqual(errors, []);
  console.log(
    "PASS · history cutoff, memory search, review, stop, exclude/restore, correction, cross-item rejection, reload, widths",
  );
};
