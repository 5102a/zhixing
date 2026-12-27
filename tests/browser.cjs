// Optional UI regression. Runs only against its own temporary loopback server.
const { chromium } = require("playwright-core");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdtempSync, rmSync, writeFileSync } = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const assert = require("node:assert/strict");

const dir = mkdtempSync(join(tmpdir(), "zhixing-test-"));
let app, browser, url;
const receipts = process.argv.includes("--receipts");
if (receipts) {
  // Only this deliberately broken test executable can be discovered.
  writeFileSync(join(dir, "codex"), "#!/bin/sh\nexit 1\n", { mode: 0o700 });
}
async function start(port = 0) {
  app = spawn(
    "python3",
    [
      ...(receipts
        ? [
            "-c",
            "import os,runpy,sys; os.environ['PATH']=sys.argv[-1]; runpy.run_module('zhixing',run_name='__main__',alter_sys=True)",
            "--codex",
          ]
        : process.argv.includes("--grounding")
          ? [
              "-c",
              `
import pathlib,runpy,subprocess,sys,time
root=pathlib.Path(sys.argv[-1])
class Gate(subprocess.Popen):
    def communicate(self,*a,**kw):
        if self.args[-1].endswith("worker.py") and (root/"hold").exists():
            with (root/"workers").open("a") as f:print(self.pid,file=f)
            end=time.monotonic()+12
            while (root/"hold").exists() and time.monotonic()<end:time.sleep(.01)
        return super().communicate(*a,**kw)
subprocess.Popen=Gate
runpy.run_module("zhixing",run_name="__main__",alter_sys=True)
`,
            ]
          : ["-m", "zhixing"]),
      "--port",
      String(port),
      "--data",
      dir,
    ],
    { stdio: ["ignore", "pipe", "inherit"] },
  );
  const [line] = await Promise.race([
    once(app.stdout, "data"),
    once(app, "exit"),
  ]);
  url = new URL(String(line).trim().split(" ").pop());
  assert.equal(url.hostname, "127.0.0.1");
}
async function stop() {
  if (app && app.exitCode === null && !app.signalCode) {
    app.kill();
    await once(app, "exit");
  }
}
async function run() {
  await start();
  browser = await chromium.launch({ executablePath: process.env.CHROME_BIN });
  const context = await browser.newContext({
    viewport: { width: 1366, height: 900 },
  });
  if (process.argv.includes("--grounding"))
    return require("./browser-grounding.cjs")(context, url, dir, async () => {
      await stop();
      await start(url.port);
    });
  if (process.argv.includes("--revisit"))
    return require("./browser-revisit.cjs")(context, url, async () => {
      await stop();
      await start(url.port);
    });
  if (receipts || process.argv.includes("--chat"))
    return require("./browser-chat.cjs")(context, url, dir, async () => {
      await stop();
      await start(url.port);
    });
  if (process.argv.includes("--memory"))
    return require("./browser-memory.cjs")(context, url);
  const p = await context.newPage(),
    errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  p.setDefaultTimeout(3500);
  const button = (name) => p.getByRole("button", { name, exact: true }).first();
  const click = async (name) => button(name).click();
  const fill = (name, text) => p.locator('[name="' + name + '"]').fill(text);
  const visible = (selector) => p.locator(selector).first().waitFor();
  const text = (selector) => p.locator(selector).first().innerText();
  const check = (id) => p.locator('input[value="' + id + '"]').check();
  const layout = async (width, height) => {
    await p.setViewportSize({ width, height });
    assert.ok(await p.evaluate(() => document.body.scrollWidth <= innerWidth));
  };
  await p.goto(url.href);
  await click("详情");
  await visible("h1");
  assert.equal(await text("h1"), "周末读书会");
  for (const w of [320, 390, 768, 982, 1120, 1440]) await layout(w, 850);
  await click("查看原记录 #2");
  assert.match(await text("dialog"), /周六/);
  await click("关闭");
  await click("新建事项");
  await fill("title", "纸桥展台");
  await fill("text", "让小朋友看得清桥梁结构");
  await fill("reason", "未勾选的私人背景");
  await click("创建事项");
  await visible(".empty");
  await click("添加记录");
  await fill("text", "摆放在北面");
  await fill("reason", "北面比较宽");
  await click("保存记录");
  await visible(".record");
  await click("查看记录");
  await click("追加更正");
  await fill("text", "换到南边");
  await fill("reason", "北面临时关闭");
  await click("保存更正");
  await visible(".historylink");
  await click("交接");
  await check(3);
  await click("预览交接内容");
  const handoff = await text("pre");
  assert.match(handoff, /换到南边/);
  assert.doesNotMatch(handoff, /北面|背景|小朋友/);
  assert.match(handoff, /未授权/);
  await click("关闭");
  await click("发起委托");
  await check(3);
  await click("授权一次");
  await visible('[data-act="revoke"]');
  const late = await context.newPage();
  late.setDefaultTimeout(3500);
  await late.goto(url.href);
  await late.getByRole("button", { name: "详情", exact: true }).click();
  await late.locator('[data-act="run"]').waitFor();
  await click("撤回授权");
  await visible('[data-act="delegate"]');
  const denied = late.waitForResponse((r) => r.url().endsWith("/api/command"));
  await late.locator('[data-act="run"]').click();
  assert.equal((await denied).status(), 409);
  await late.close();
  await click("暂停事项");
  await click("确认暂停");
  await visible('[data-act="resume"]');
  await click("恢复事项");
  await visible('[data-act="delegate"]');
  await layout(390, 844);
  await click("发起委托");
  await check(3);
  await click("授权一次");
  await click("立即执行");
  await visible("pre");
  assert.match(await text("pre"), /换到南边/);
  await p.locator("summary").click();
  assert.match(await text("details"), /SHA-256/);
  await click("退回纠正");
  await fill("text", "只要依据");
  await click("记录并退回");
  await click("发起委托");
  await p.locator("[name=mode]").selectOption("reasons");
  await check(3);
  await click("授权一次");
  await click("立即执行");
  await visible("pre");
  assert.equal(await text("pre"), "#3 · 北面临时关闭");
  await click("采纳结果");
  await visible('[data-act="feedback"]');
  await stop();
  await start(url.port);
  await p.reload();
  await click("详情");
  await click("打开成果");
  assert.equal(await text("pre"), "#3 · 北面临时关闭");
  await click("关闭");
  await click("写反馈");
  await fill("text", "减少了重复解释");
  await fill("suggestion", "下一回只整理变动的原因");
  await click("保存反馈");
  await click("确认经验");
  await click("确认");
  await visible('[data-act="retire"]');
  await click("当前进展");
  assert.match(await text("article"), /只整理变动/);
  await click("事项列表");
  await click("新建事项");
  await fill("title", "纸桥展台");
  await fill("text", "<img src=x onerror=alert(1)>另一个展台");
  await click("创建事项");
  await visible(".empty");
  assert.doesNotMatch(await text("article"), /换到南边|只整理变动/);
  assert.equal(await p.locator(".hero img").count(), 0);
  await layout(320, 660);
  await click("事项列表");
  assert.equal(await p.locator("nav .item").count(), 3);
  assert.deepEqual(errors, []);
  console.log(
    "PASS · six widths, correction, handoff, late tab, pause, review, restart, learning, same title",
  );
}
run()
  .catch((e) => {
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    await browser?.close();
    await stop();
    rmSync(dir, { recursive: true, force: true });
  });
