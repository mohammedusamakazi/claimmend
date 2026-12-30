import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { type CDPSession, expect, type Locator, type Page, test } from "@playwright/test";

// The narrated demo: one morning of real work on the demo stack (demo/README.md). Chromium streams
// the page as timestamped frames (the DevTools screencast); demo/assemble.py turns them into video.
// Three fresh claims come from the simulated HIS (simulator/demo_visit.py) and are read by the
// configured local model; everything else is the seeded demo clinic. Narration paces the steps:
// each scene speaks while its actions run, and long waits are marked as cuts for demo/assemble.py.

type Sentence = { text: string; seconds: number };
type Narration = { scenes: Record<string, { title: string; sentences: Sentence[] }> };

const NARRATION: Narration = JSON.parse(readFileSync(process.env.DEMO_NARRATION ?? "../demo/voice/narration.json", "utf8"));
const TIMELINE = process.env.DEMO_TIMELINE ?? "../demo/out/timeline.json";
const DEBUG = TIMELINE.replace(/timeline\.json$/, "cases.json");
const FRAMES = TIMELINE.replace(/timeline\.json$/, "frames");
const frames: { file: string; t: number }[] = [];
const VISIT = (process.env.DEMO_VISIT ?? "python -m simulator.demo_visit").split(" ");
const PASSWORD = process.env.CLAIMMEND_OWNER_PASSWORD ?? "demo-owner-password";

const t0 = Date.now();
const sentences: { scene: string; index: number; t: number }[] = [];
const cuts: [number, number][] = [];
const since = () => Date.now() - t0;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function visit(...args: string[]): unknown {
  const [cmd, ...rest] = VISIT;
  return JSON.parse(execFileSync(cmd, [...rest, ...args], { encoding: "utf8" }).trim().split("\n").pop()!);
}

// Presenter layer drawn over the app: a caption bar and a pointer. It is not part of ClaimMend.
const OVERLAY = `
(() => {
  if (window.__demo) return;
  const css = document.createElement("style");
  css.textContent = \`
    main { padding-bottom: 150px !important; }
    #demo-cap { position: fixed; left: 50%; bottom: 22px; transform: translateX(-50%); width: min(1100px, 92vw);
      background: #121A2B; color: #F6F5F1; border-left: 5px solid #0E7C6B; border-radius: 10px;
      padding: 12px 18px 14px; box-shadow: 0 8px 30px rgba(18,26,43,.35); z-index: 2147483646;
      font: 500 19px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; transition: opacity .25s; }
    #demo-cap .t { font-size: 12.5px; letter-spacing: .08em; text-transform: uppercase; color: #7FD1C3; margin-bottom: 4px; }
    #demo-cap:empty { opacity: 0; }
    #demo-ptr { position: fixed; left: 0; top: 0; width: 22px; height: 22px; margin: -11px 0 0 -11px; border-radius: 50%;
      background: rgba(14,124,107,.25); border: 2px solid #0E7C6B; z-index: 2147483647; pointer-events: none;
      transition: left .7s cubic-bezier(.4,0,.2,1), top .7s cubic-bezier(.4,0,.2,1), transform .15s; }
    #demo-ptr.down { transform: scale(.7); background: rgba(14,124,107,.55); }
    .demo-focus { outline: 3px solid #0E7C6B !important; outline-offset: 3px; border-radius: 8px; transition: outline-color .3s; }
  \`;
  const cap = document.createElement("div"); cap.id = "demo-cap";
  const ptr = document.createElement("div"); ptr.id = "demo-ptr"; ptr.style.left = "640px"; ptr.style.top = "360px";
  const add = () => { document.head.appendChild(css); document.body.appendChild(cap); document.body.appendChild(ptr); };
  if (document.body) add(); else document.addEventListener("DOMContentLoaded", add);
  window.__demo = {
    caption(title, text) { cap.innerHTML = ""; if (!text) return; const t = document.createElement("div"); t.className = "t"; t.textContent = title; const b = document.createElement("div"); b.textContent = text; cap.append(t, b); },
    move(x, y) { ptr.style.left = x + "px"; ptr.style.top = y + "px"; },
    press(down) { ptr.classList.toggle("down", down); },
  };
})();`;

let page: Page;

/** Save every frame Chromium paints, with the time it was painted (epoch ms). */
async function record(): Promise<CDPSession> {
  mkdirSync(FRAMES, { recursive: true });
  const cdp = await page.context().newCDPSession(page);
  cdp.on("Page.screencastFrame", (f) => {
    const file = `${String(frames.length).padStart(6, "0")}.jpg`;
    writeFileSync(`${FRAMES}/${file}`, Buffer.from(f.data, "base64"));
    frames.push({ file, t: Math.round((f.metadata.timestamp ?? Date.now() / 1000) * 1000) });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 90, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 });
  return cdp;
}

async function caption(title: string, text: string): Promise<void> {
  await page.evaluate(([a, b]) => (window as any).__demo?.caption(a, b), [title, text]);
}

/** Speak a scene, sentence by sentence; resolves when the last sentence ends. */
async function narrate(id: string): Promise<void> {
  const scene = NARRATION.scenes[id];
  if (!scene) throw new Error(`no narration for ${id}`);
  for (const [index, s] of scene.sentences.entries()) {
    sentences.push({ scene: id, index, t: since() });
    await caption(scene.title, s.text);
    await sleep(s.seconds * 1000 + 280);
  }
}

/** Run a scene: its narration and its actions together, then a short breath. */
async function scene(id: string, actions: () => Promise<void> = async () => {}): Promise<void> {
  await Promise.all([narrate(id), actions()]);
  await sleep(350);
}

/** Wait for slow work off camera: the assembled video skips this stretch. */
async function cut(work: () => Promise<unknown>): Promise<void> {
  await caption("", "");
  const start = since();
  await work();
  await page.waitForLoadState("networkidle");
  await sleep(600);
  cuts.push([start, since()]);
}

async function point(target: Locator, hold = 600): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  const box = await target.boundingBox();
  if (!box) return;
  await page.evaluate(([x, y]) => (window as any).__demo?.move(x, y), [box.x + box.width / 2, box.y + Math.min(box.height / 2, 24)]);
  await sleep(hold);
}

async function focus(target: Locator, ms = 2500): Promise<void> {
  await target.scrollIntoViewIfNeeded();
  await target.evaluate((el) => el.classList.add("demo-focus"));
  await point(target, ms);
  await target.evaluate((el) => el.classList.remove("demo-focus")).catch(() => {});
}

async function click(target: Locator): Promise<void> {
  await point(target, 800);
  await page.evaluate(() => (window as any).__demo?.press(true));
  await target.click();
  await sleep(150);
  await page.evaluate(() => (window as any).__demo?.press(false));
  await sleep(400);
}

async function signIn(username: string): Promise<void> {
  const user = page.getByLabel("Username");
  await point(user, 500);
  await user.pressSequentially(username, { delay: 90 });
  await page.getByLabel("Password").pressSequentially(PASSWORD, { delay: 35 });
  await click(page.getByRole("button", { name: "Sign in" }));
  // The app returns to the page you were on, so wait for the signed-in menu, not a heading.
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page.locator(".who")).toContainText(`${username} (`);
}

async function openClaim(claim: string, tab = "All work"): Promise<void> {
  await click(page.getByRole("link", { name: "Claims", exact: true }));
  await click(page.getByRole("tablist").getByRole("button", { name: new RegExp(`^${tab}`) }));
  await click(page.getByRole("link", { name: claim, exact: true }));
  await expect(page.getByRole("heading", { name: claim })).toBeVisible();
}

async function readFromHis(): Promise<void> {
  const done = page.waitForResponse((r) => r.url().endsWith("/api/his/poll"), { timeout: 15 * 60_000 });
  await click(page.getByRole("button", { name: "Read from HIS" }));
  await cut(async () => expect((await done).ok()).toBe(true));
}

async function approve(card: Locator): Promise<void> {
  const decided = page.waitForResponse((r) => /\/api\/proposals\/\d+\/decide$/.test(r.url()));
  await click(card.getByRole("button", { name: "Approve" }));
  expect((await decided).ok()).toBe(true);
  await page.waitForLoadState("networkidle");
}

const proposal = (text: string | RegExp) => page.locator(".card").filter({ hasText: text }).filter({ has: page.getByRole("button", { name: "Approve" }) }).first();

/** What ClaimMend decided for the fresh claims, saved next to the timeline for review. */
async function saveCases(claims: string[], label: string): Promise<void> {
  const out: Record<string, unknown> = {};
  try {
    for (const state of ["", "waiting_staff", "waiting_doctor", "checked", "ready", "sent"]) {
      const queue = await (await page.request.get(`/api/queue${state ? `?state=${state}` : ""}`)).json();
      for (const c of queue.cases ?? []) {
        if (claims.includes(c.claim) && !out[c.claim]) out[c.claim] = await (await page.request.get(`/api/cases/${c.id}`)).json();
      }
    }
  } catch (e) {
    out.error = String(e);
  }
  const all = (() => { try { return JSON.parse(readFileSync(DEBUG, "utf8")); } catch { return {}; } })();
  all[label] = out;
  writeFileSync(DEBUG, JSON.stringify(all, null, 1));
}

test.afterEach(async () => {
  writeFileSync(TIMELINE, JSON.stringify({ t0_epoch_ms: t0, sentences, cuts, end: since(), frames }, null, 1));
});

test("a morning at a family clinic", async ({ page: p }) => {
  page = p;
  await page.addInitScript(OVERLAY);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  const screencast = await record();
  await sleep(800);
  const fresh = visit("new") as { kind: string; claim: string; encounter: string }[];
  const [query, quote, raise] = ["query", "quote", "raise"].map((k) => fresh.find((c) => c.kind === k)!);

  await scene("intro");
  await scene("signin", () => signIn("billing"));
  await scene("queue", async () => {
    await focus(page.getByRole("tablist"), 3000);
    await click(page.getByRole("tablist").getByRole("button", { name: /^Needs staff/ }));
    await focus(page.locator("table").first(), 2500);
    await click(page.getByRole("tablist").getByRole("button", { name: /^All work/ }));
  });

  // Round 1: three claims from the HIS, read by the rules and the local model.
  await scene("read-his", async () => {
    await sleep(5500);
    await point(page.getByRole("button", { name: "Read from HIS" }), 1200);
  });
  await readFromHis();
  await saveCases(fresh.map((c) => c.claim), "after first read");
  await scene("read-done", async () => {
    await focus(page.getByText(/^Read \d+ item/), 3000);
    await click(page.getByRole("tablist").getByRole("button", { name: /^Needs staff/ }));
    for (const c of [query, quote, raise]) await point(page.getByRole("link", { name: c.claim, exact: true }), 900);
  });

  // Claim 1: no plan anywhere, so ask the doctor.
  await click(page.getByRole("link", { name: query.claim, exact: true }));
  await expect(page.getByRole("heading", { name: query.claim })).toBeVisible();
  await scene("query-open", async () => {
    await focus(page.locator(".card").filter({ hasText: "SE-1-8" }).first(), 3500);
    await focus(page.locator(".note").first(), 4000);
    await point(page.locator(".reason").filter({ hasText: "SE-1-8" }).first(), 1500);
  });
  await scene("query-ask", async () => {
    const ask = proposal("Ask the doctor");
    await focus(ask, 3500);
    await sleep(2500);
    await approve(ask);
    await expect(page.locator(".state.waiting_doctor").first()).toBeVisible();
    await focus(page.locator(".thread"), 2500);
  });
  visit("answer", query.encounter);
  await scene("query-answered", async () => {
    await sleep(2500);
    await click(page.getByRole("link", { name: "Claims", exact: true }));
  });
  await readFromHis();
  await saveCases([query.claim], "after the doctor answered");
  await openClaim(query.claim);
  await scene("query-fix", async () => {
    const fix = proposal("Set treatment-plan");
    await focus(fix, 3500);
    await focus(page.locator(".note").first(), 3000);
    await approve(fix);
    const ready = proposal("Mark ready to send");
    await point(ready, 1500);
    await approve(ready);
    await expect(page.locator(".state.ready").first()).toBeVisible();
  });
  await scene("query-sent", async () => {
    await click(page.getByRole("button", { name: "I sent it from the HIS" }));
    await expect(page.locator(".state.sent").first()).toBeVisible();
    await focus(page.locator(".state.sent").first(), 2000);
  });

  // Claim 2: the plan is in the free-text note; the model quotes it.
  await openClaim(quote.claim, "Needs staff");
  await scene("quote-open", async () => {
    await focus(proposal("Set treatment-plan"), 4000);
    await focus(page.locator(".note").first(), 5000);
    await point(proposal("Set treatment-plan"), 1000);
  });
  await scene("quote-approve", async () => {
    await approve(proposal("Set treatment-plan"));
    await point(proposal("Mark ready to send"), 1200);
  });

  // Claim 3: under-billed by SAR 50; raising a claim takes two people.
  await openClaim(raise.claim, "Needs staff");
  await scene("raise-open", async () => {
    const fix = proposal("Recalculate line and total amounts");
    await focus(fix, 3000);
    await focus(page.locator("table").last(), 3000);
    await point(fix.getByText(/Raises the claim by SAR 50\.00/), 1500);
  });
  await scene("raise-first", async () => {
    const fix = proposal("Recalculate line and total amounts");
    await point(fix.getByText(/Needs two people/), 2500);
    await approve(fix);
    await focus(page.locator(".card").filter({ hasText: "1 of 2 so far" }).first(), 2000);
  });

  // Round 2: the owner.
  await scene("owner", async () => {
    await click(page.getByRole("button", { name: "Sign out" }));
    await signIn("owner");
  });
  await scene("owner-approve", async () => {
    await click(page.getByRole("link", { name: "Approvals" }));
    const second = page.locator(".card").filter({ hasText: "1 of 2 so far" }).filter({ hasText: "SAR 50.00" }).first();
    await focus(second, 3500);
    await approve(second);
    await expect(page.locator(".card").filter({ hasText: "1 of 2 so far" }).filter({ hasText: "SAR 50.00" })).toHaveCount(0);
  });

  // Round 3: a rejection from the seeded weeks, with a drafted reply or appeal.
  const withDraft = await (async () => {
    for (const state of ["fix_drafted", "triaged", "rejected"]) {
      const queue = await (await page.request.get(`/api/queue?state=${state}`)).json();
      for (const c of queue.cases) {
        const detail = await (await page.request.get(`/api/cases/${c.id}`)).json();
        if ((detail.drafts ?? []).length > 0) return { claim: c.claim as string, tab: state };
      }
    }
    throw new Error("no rejected case with a draft in the demo data");
  })();
  const tabs: Record<string, string> = { fix_drafted: "Fix drafted", triaged: "Triaged", rejected: "Rejected" };
  await openClaim(withDraft.claim, tabs[withDraft.tab]);
  await scene("rejection", async () => {
    const problem = page.locator(".card").filter({ has: page.locator(".sev") }).first();
    if (await problem.count()) await focus(problem, 3500);
    else await focus(page.locator(".reason").first(), 3500);
    await focus(page.getByRole("heading", { name: "Drafts to send yourself" }), 2000);
    await focus(page.locator(".note").first(), 5000);
  });

  await scene("learned", async () => {
    await click(page.getByRole("link", { name: "Learned rules" }));
    const card = page.locator(".card").first();
    if (await card.count()) await focus(card, 4000);
    const pending = page.locator(".card").filter({ has: page.getByRole("button", { name: "Approve" }) }).first();
    if (await pending.count()) await click(pending.getByRole("button", { name: "Approve" }));
  });
  await scene("reports", async () => {
    await click(page.getByRole("link", { name: "Reports" }));
    await focus(page.locator(".tile").filter({ hasText: "Accepted first time" }), 3000);
    await focus(page.getByRole("heading", { name: "Why claims were rejected" }), 2500);
    await page.mouse.wheel(0, 500);
    await sleep(1500);
  });
  await scene("settings", async () => {
    await click(page.getByRole("link", { name: "Settings" }));
    await focus(page.getByRole("heading", { name: "Autonomy" }).locator(".."), 6000);
    await focus(page.locator(".card.kill"), 2500);
  });
  await scene("audit", async () => {
    const verify = page.getByRole("button", { name: "Verify the hash chain" });
    await point(verify, 1500);
    await click(verify);
    await expect(page.getByText(/^Intact: \d+ entries verified/)).toBeVisible();
    await focus(page.getByText(/^Intact: \d+ entries verified/), 2000);
  });
  await scene("closing", async () => {
    await click(page.getByRole("link", { name: "Reports" }));
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
  });
  await caption("", "");
  await sleep(1500);
  await screencast.send("Page.stopScreencast");
});
