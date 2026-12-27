const { join } = require("node:path");
const { execFileSync } = require("node:child_process");
const assert = require("node:assert/strict");
module.exports = async (context, url, dir, restart) => {
  const p = await context.newPage(),
    errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(5000);
  const click = (name) =>
    p.getByRole("button", { name, exact: true }).first().click();
  const field = p.locator("#chatinput");
  const say = async (text, enter = false) => {
    await field.fill(text);
    const count = await p.locator(".exchange").count();
    if (enter) await field.press("Enter");
    else await click("发送");
    await p.locator(".exchange").nth(count).waitFor();
    const answer = await p
      .locator(".exchange .theirs .saytext")
      .last()
      .innerText();
    assert.doesNotMatch(answer, /入库|召回|消歧|状态机|冲突决策/);
    return answer;
  };
  const shot = async (width, height, name) => {
    await p.setViewportSize({ width, height });
    await p.locator("#flow").evaluate((e) => (e.scrollTop = e.scrollHeight));
    assert.ok(
      await p.evaluate(
        () =>
          document.body.scrollWidth <= innerWidth &&
          document.body.scrollHeight <= innerHeight + 1,
      ),
      String(width),
    );
    const box = await field.boundingBox();
    assert.ok(box.y >= 0 && box.y + box.height <= height);
    if (name && process.env.PREVIEW_DIR)
      await p.screenshot({
        path: join(process.env.PREVIEW_DIR, "zhixing-chat-" + name + ".png"),
      });
  };
  await p.goto(url.href);
  await field.waitFor();
  assert.equal(await p.locator(".tabs").count(), 0);
  assert.match(await p.locator(".chattitle").innerText(), /虚构示例/);
  assert.match(await say("当初为什么那样定？"), /周六.*空房/);
  await click("新事项");
  await say("我想带朋友去海边看流星雨", true);
  await say("观星定在周六晚上八点，限六人，因为周末大家都有空。");
  assert.match(await say("改到周日，因为周六有雨。"), /周日晚上八点.*六人/);
  assert.match(await say("那当初为什么选周六？"), /周六.*大家都有空/);
  // Mark the newly created synthetic item as a demo for the screenshot only.
  execFileSync("python3", [
    "-c",
    "import sqlite3,sys;db=sqlite3.connect(sys.argv[1]);db.execute('UPDATE items SET demo=1');db.commit()",
    join(dir, "items.sqlite3"),
  ]);
  await restart();
  await p.reload();
  await field.waitFor();
  assert.match(await say("接着上次，现在怎么安排？"), /周日晚上八点.*六人/);
  await field.blur();
  await shot(1400, 940, "desktop");
  await shot(390, 844, "mobile");
  for (const width of [320, 360, 768, 980, 1250]) await shot(width, 750);
  await click("要点");
  assert.match(await p.locator("dialog").innerText(), /周日.*\n.*周六有雨/s);
  await click("查看原文");
  assert.match(await p.locator("dialog").innerText(), /改到周日/);
  await click("关闭");
  await field.fill("这是一份没有发送的草稿");
  await click("新事项");
  await say("我想选一套适合录音室的灯具");
  await say("我决定用暖光，预算不超过八百元，因为拍照更自然。");
  assert.match(await say("预算改为六百元"), /暖光.*不超过六百元/);
  await say("小林说改成蓝光");
  await say("如果换成蓝光呢？");
  await say("别改到九百元");
  assert.match(await say("最初为什么这样选？"), /八百元.*拍照/);
  await restart();
  await p.reload();
  await field.waitFor();
  assert.match(await say("接着上次"), /暖光.*六百/);
  assert.doesNotMatch(await p.locator("#flow").innerText(), /流星雨/);
  await p.locator("nav .item").filter({ hasText: "流星雨" }).click();
  await p.locator(".chattitle").filter({ hasText: "流星雨" }).waitFor();
  assert.equal(await field.inputValue(), "这是一份没有发送的草稿");
  await field.fill("");
  await shot(390, 800);
  await click("详情");
  await click("知行记忆");
  await p.locator("#hits .hit").first().waitFor();
  await click("回对话");
  await say("暂停");
  assert.match(await p.locator(".chattitle").innerText(), /暂停中/);
  assert.deepEqual(errors, []);
  console.log(
    "PASS · two conversations, past and present, restart, drafts, pause, details, mobile and desktop",
  );
};
