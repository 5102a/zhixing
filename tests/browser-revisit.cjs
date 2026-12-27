// Real browser, two windows, isolated store and a real local organiser.
const assert = require("node:assert/strict");
const { join } = require("node:path");

module.exports = async (context, url, restart) => {
  const errors = [];
  context.setDefaultTimeout(5000);
  context.on("request", (r) => {
    if (!r.url().startsWith(url.origin + "/")) errors.push("off-site request");
  });
  context.on("page", (p) => p.on("pageerror", (e) => errors.push(e.message)));
  const p = await context.newPage();
  const click = (name, tab = p) =>
    tab.getByRole("button", { name, exact: true }).first().click();
  const command = async (text) => {
    await p.locator("#chatinput").fill(text);
    const result = p.waitForResponse((r) => r.url().endsWith("/api/command"));
    await click("发送");
    const response = await result;
    assert.equal(response.status(), 200);
    await p.locator("#pending").waitFor({ state: "detached" });
    return (await response.json()).value;
  };
  const answer = () => p.locator(".theirs .saytext").last().innerText();
  const doc = async (text) => {
    const count = await p.locator(".material").count();
    await click("加资料");
    await p.locator("dialog textarea").fill(text);
    await click("添加");
    await p.locator("dialog").waitFor({ state: "hidden" });
    await p.locator(".material").nth(count).waitFor();
  };
  const shot = async (name, width, height) => {
    await p.locator("#toast").waitFor({ state: "hidden" });
    await p.setViewportSize({ width, height });
    await p.locator("#flow").evaluate((el) => {
      el.scrollTop = el.scrollHeight;
    });
    assert.ok(
      await p.evaluate(
        () =>
          document.body.scrollWidth <= innerWidth &&
          document.body.scrollHeight <= innerHeight + 1 &&
          document.querySelector("#flow").scrollWidth <= innerWidth &&
          document.querySelector("#send").getBoundingClientRect().bottom <=
            innerHeight,
      ),
    );
    if (process.env.ZHIXING_SHOTS)
      await p.screenshot({
        path: join(process.env.ZHIXING_SHOTS, name + "-" + width + ".png"),
      });
  };
  const year = new Date().getFullYear() + 1;
  await p.goto(url.href);
  await click("新事项");
  const id = await command("春季排练，希望每位新成员都能开口。");
  const state = async () =>
    (await context.request.get(new URL("/api/item/" + id, url).href)).json();
  await doc("《排练须知》旧版，" + year + "年3月1日起生效。\n向阳厅上限12人。");
  await command(year + "年4月8日我决定用向阳厅，因为靠近车站。");
  await command(year + "年4月8日这场确认有10人报名。");
  const hint = p.locator(".recheck");
  assert.equal(await hint.count(), 0);
  await doc(
    "《排练须知》新版，" +
      year +
      "年4月1日起替代旧版容量条款。\n向阳厅上限8人。\n听雨厅上限16人。",
  );
  const before = await state();
  assert.ok(before.notice);
  assert.equal(await hint.count(), 0); // no interruption during material entry
  await restart();
  await p.reload();
  await hint.waitFor();
  assert.match(await hint.innerText(), /向阳厅.*8人.*10人.*超出2人/);
  assert.deepEqual(before, await state());
  for (const [w, h] of [
    [1376, 908],
    [390, 844],
    [320, 690],
  ])
    await shot("revisit", w, h);
  await hint.locator("button").click();
  const proof = await p.locator("dialog[open]").innerText();
  assert.match(proof, /靠近车站/);
  assert.match(proof, /向阳厅上限8人/);
  assert.match(proof, /10人报名/);
  assert.match(proof, /上限12人/);
  assert.doesNotMatch(proof, /听雨厅/);
  await click("关闭");
  await p.setViewportSize({ width: 1376, height: 908 });
  await command("继续上次");
  assert.match(await answer(), /超出2人/);
  assert.equal(await hint.count(), 0);
  await command("要不改成7人，先别当真。");
  assert.match(await answer(), /不改/);
  assert.equal(await hint.count(), 0);
  await p.reload();
  await hint.waitFor();
  assert.deepEqual((await state()).notice, before.notice);
  const other = await context.newPage();
  await other.goto(url.href);
  const oldHint = other.locator(".recheck");
  await oldHint.waitFor();
  await command("把10人改成7人。");
  assert.match(await answer(), /改为7人/);
  assert.equal(await hint.count(), 0);
  await oldHint.locator("button").click();
  await oldHint.waitFor({ state: "detached" });
  assert.equal(await other.locator("dialog:visible").count(), 0);
  await other.close();
  await command("还可以按原计划办吗？");
  assert.match(await answer(), /7人符合/);
  await command("不是7人，是9人。");
  await p.reload();
  await hint.waitFor();
  assert.match(await hint.innerText(), /超出1人/);
  await click("详情");
  await click("发起委托");
  assert.match(await p.locator("dialog .alert").innerText(), /超出1人/);
  await p.locator("input[name=ids]").first().check();
  await click("授权一次");
  await click("立即执行");
  await p.locator("dialog[open] pre").waitFor();
  assert.match(await p.locator("dialog .alert").innerText(), /超出1人/);
  assert.doesNotMatch(
    await p.locator("dialog pre").innerText(),
    /向阳厅|8人|超出/,
  );
  await click("采纳结果");
  await p.locator("dialog").waitFor({ state: "hidden" });
  await click("回对话");
  await command("这次达到目标了吗？");
  assert.match(await answer(), /还没有实际反馈/);
  await command("把9人改成8人。");
  assert.equal(await hint.count(), 0);
  await command("实际结果是两位新人主动发言。");
  await command("帮我复盘一下。");
  assert.match(await answer(), /每位新成员.*靠近车站.*两位.*不能确认.*原因/s);
  for (const [w, h] of [
    [1376, 908],
    [390, 844],
    [320, 690],
  ])
    await shot("review", w, h);
  await p.locator(".exchange").last().locator("button").click();
  assert.match(await p.locator("dialog[open]").innerText(), /两位新人/);
  await click("关闭");
  await command("更正，实际结果是三位新人主动发言。");
  await restart();
  await p.reload();
  await command("复盘一下");
  assert.match(await answer(), /三位新人/);
  assert.doesNotMatch(await answer(), /两位新人/);
  assert.equal((await state()).grant, null);
  assert.deepEqual(errors, []);
  console.log(
    "Rechecks and review passed: two tabs, restarts, local grant, corrections, three widths, no off-site requests",
  );
};
