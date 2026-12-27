// Only synthetic records. Workers run in their own normal isolated interpreter.
const assert = require("node:assert/strict");
const { join } = require("node:path");
const {
  existsSync,
  readFileSync,
  writeFileSync,
  unlinkSync,
} = require("node:fs");
const { setTimeout: wait } = require("node:timers/promises");
module.exports = async (context, url, dir, restart) => {
  const errors = [],
    p = await context.newPage();
  context.setDefaultTimeout(5000);
  context.on("request", (r) => {
    if (!r.url().startsWith(url.origin + "/")) errors.push("off-site request");
  });
  p.on("pageerror", (e) => errors.push(e.message));
  const click = (name, tab = p) =>
    tab.getByRole("button", { name, exact: true }).first().click();
  const say = async (text, tab = p) => {
    const f = tab.locator("#chatinput");
    await f.fill(text);
    const response = tab.waitForResponse((r) =>
      r.url().endsWith("/api/command"),
    );
    await click("发送", tab);
    const res = await response;
    assert.equal(res.status(), 200);
    await tab.locator("#pending").waitFor({ state: "detached" });
    return (await res.json()).value;
  };
  const material = async (text) => {
    await click("加资料");
    await p.locator("dialog textarea").fill(text);
    await click("添加");
    await p.locator("dialog").waitFor({ state: "hidden" });
    await p
      .locator(".material")
      .filter({ hasText: text.slice(0, 6) })
      .first()
      .waitFor();
  };
  const state = async (id) =>
    (await context.request.get(new URL("/api/item/" + id, url).href)).json();
  const command = async (d) =>
    context.request.post(new URL("/api/command", url).href, {
      headers: { Origin: url.origin },
      data: d,
    });
  await p.goto(url.href);
  await click("新事项");
  const id = await say("湖畔共读 · 虚构演练");
  await material(
    "湖畔《使用说明》六月版，6月1日起生效。\n南楼上限12人。\n雨天可从北廊进入。",
  );
  await say("6月20日这场有10人报名。");
  await say("6月20日我选南楼，因为离车站近。");
  await material(
    "湖畔《使用说明》七月版，7月1日起替代六月版容量条款。\n南楼上限8人。\n北楼上限16人。",
  );
  await say("下一场定在7月12日。");
  await say("7月12日这场，我确认有10人报名。");
  await restart();
  await p.reload();
  await say("当时为什么选南楼？下次还用南楼吗？");
  const answer = await p.locator(".theirs .saytext").last().innerText();
  console.log(answer);
  assert.match(answer, /离车站近.*12人.*8人.*超出2人.*16人.*档期/s);
  await p.locator('[data-act="chat-source"]').last().click();
  await p.getByText("判断依据", { exact: true }).waitFor();
  const proof = await p.locator("dialog").innerText();
  assert.match(proof, /第 2 行.*南楼上限8人/s);
  assert.doesNotMatch(proof, /北廊/);
  await click("关闭");
  for (const [width, height] of [
    [1380, 962],
    [390, 844],
    [320, 668],
  ]) {
    await p.setViewportSize({ width, height });
    await p.locator("#flow").evaluate((el) => (el.scrollTop = el.scrollHeight));
    assert.ok(
      await p.evaluate(
        () =>
          document.body.scrollWidth <= innerWidth &&
          document.body.scrollHeight <= innerHeight + 1 &&
          document.querySelector("#flow").scrollWidth <= innerWidth,
      ),
    );
    if (process.env.ZHIXING_SHOTS)
      await p.screenshot({
        path: join(process.env.ZHIXING_SHOTS, "proof-" + width + ".png"),
      });
  }
  await say("雨天从哪儿进？");
  assert.match(await p.locator(".theirs .saytext").last().innerText(), /北廊/);
  await p.setViewportSize({ width: 1240, height: 860 });
  await click("详情");
  const other = await context.newPage();
  other.on("pageerror", (e) => errors.push(e.message));
  const count = () =>
    existsSync(join(dir, "workers"))
      ? readFileSync(join(dir, "workers"), "utf8").trim().split("\n")
      : [];
  const hold = join(dir, "hold");
  for (const mode of ["revoke", "change", "deliver", "freeze"]) {
    await click("发起委托");
    await p.locator("input[name=ids]").first().check();
    await click("授权一次");
    await p.locator('[data-act="run"]').waitFor();
    await other.goto(url.href);
    await other.locator(".grantnote").waitFor();
    const before = await state(id);
    const grant = before.grant;
    const size = count().length;
    const runs = before.events.filter((r) => r.kind === "result").length;
    const old = {
      item: id,
      rev: before.rev,
      action: "run",
      target: grant.id,
      ticket: grant.ticket,
    };
    writeFileSync(hold, "");
    const finished = p.waitForResponse((r) => r.url().endsWith("/api/command"));
    await click("立即执行");
    for (let i = 0; i < 100 && count().length === size; i++) await wait(15);
    assert.equal(count().length, size + 1);
    const child = Number(count().at(-1));
    process.kill(child, 0);
    const started = Date.now();
    assert.equal((await say("做到哪了？", other)).status, "running");
    const running = await state(id);
    assert.deepEqual(running.grant, grant);
    assert.equal(running.rev, before.rev);
    assert.equal((await command(old)).status(), 409);
    if (mode === "revoke") await say("撤回这次委托。", other);
    if (mode === "change") await say("进度怎么样，改为6人。", other);
    if (mode === "freeze") await say("要不改一下？", other);
    process.kill(child, 0);
    const elapsed = Date.now() - started;
    unlinkSync(hold);
    const result = await finished;
    assert.equal(
      result.status(),
      ["deliver", "freeze"].includes(mode) ? 200 : 409,
    );
    assert.equal(count().length, size + 1);
    let now = await state(id);
    if (mode === "freeze") {
      assert.equal(now.status, "frozen");
      assert.equal(now.review, null);
      await say("原条件不变。", other);
      now = await state(id);
      assert.equal(count().length, size + 1);
    }
    const delivered = mode === "deliver" || mode === "freeze";
    assert.equal(
      now.events.filter((r) => r.kind === "result").length,
      runs + Number(delivered),
    );
    assert.equal(
      now.status,
      delivered ? "delivered" : mode === "revoke" ? "revoked" : "changed",
    );
    if (delivered) {
      assert.match(now.review.output, /虚构演练/);
      assert.match(now.review.digest, /^[0-9a-f]{64}$/);
      assert.equal((await command(old)).status(), 409);
      await other.reload();
      assert.equal((await say("现在做到哪了？", other)).status, "delivered");
      await say("改成短稿。", other);
      const changed = await state(id);
      assert.equal(changed.review, null);
      assert.equal(changed.status, "changed");
      assert.equal(changed.events[now.review.id - 1].digest, now.review.digest);
    }
    console.log(
      "PASS",
      mode,
      "worker",
      child,
      "query/retry/control",
      elapsed + "ms",
      result.status(),
    );
    await p.reload();
    await click("详情");
  }
  await restart();
  assert.equal((await state(id)).review, null);
  assert.deepEqual(errors, []);
  console.log(
    "PASS · original subprocess + SQLite, two windows, restart, sources and viewports",
  );
};
