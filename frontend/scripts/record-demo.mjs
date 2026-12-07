// Records the README walkthrough: drives the running app in a test browser, saves a screenshot
// of each step to docs/demo/, and saves GIF frames for backend/tools/make_gif.py.
//
// Start the app first (start.bat or start.sh), then from frontend/:
//   node scripts/record-demo.mjs          replays the latest saved EV run (free)
//   node scripts/record-demo.mjs --live   asks the question for real (about $0.30 of API credit)
import { chromium } from "playwright";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const APP = process.env.APP_URL ?? "http://localhost:3000";
const API = process.env.API_URL ?? "http://localhost:8000";
const QUESTION = "Should I lease or buy an EV in Georgia?";
const LIVE = process.argv.includes("--live");
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const OUT = path.join(ROOT, "docs", "demo");
const FRAMES = path.join(OUT, ".frames");

rmSync(FRAMES, { recursive: true, force: true });
mkdirSync(FRAMES, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1280, height: 860 },
  deviceScaleFactor: 2,
  colorScheme: "light",
  acceptDownloads: true,
});
const page = await context.newPage();
const frames = [];

const decision = page.locator("section").filter({ has: page.getByText("Decision model · computed by tested code") });
const mapBox = page.locator("main > div.grid > section").first();
const workArea = page.locator("main > div.grid").first();

// The map and the side column next to it, cut to the map's height.
async function workClip() {
  await mapBox.scrollIntoViewIfNeeded();
  const map = await mapBox.boundingBox();
  const area = await workArea.boundingBox();
  return { x: area.x, y: map.y, width: area.width, height: map.height };
}

async function workShot(name) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`), clip: await workClip(), animations: "disabled" });
  console.log(`  saved docs/demo/${name}.png`);
}

async function workFrame(holdMs) {
  const file = path.join(FRAMES, `${String(frames.length).padStart(4, "0")}.png`);
  await mapBox.screenshot({ path: file, animations: "disabled" });
  frames.push({ file: path.basename(file), ms: holdMs });
}

// The top of the decision model: the result, both options, tipping points and the first sliders.
async function decisionClip() {
  const box = await decision.boundingBox();
  return { x: box.x, y: box.y, width: box.width, height: Math.min(box.height, 660) };
}

async function decisionShot(name) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`), clip: await decisionClip(), animations: "disabled" });
  console.log(`  saved docs/demo/${name}.png`);
}

// GIF frame of the decision: the result and tipping points, with the slider row being moved
// saved separately so make_gif.py can stack it underneath.
let movingRow = null;
async function decisionFrame(holdMs) {
  const name = String(frames.length).padStart(4, "0");
  const box = await decision.boundingBox();
  const grid = await decision.locator("h3:has-text('Tipping points')").locator("xpath=../..").boundingBox();
  const clip = { x: box.x, y: box.y, width: box.width, height: grid.y + grid.height - box.y + 20 };
  await page.screenshot({ path: path.join(FRAMES, `${name}.png`), clip, animations: "disabled" });
  const entry = { file: `${name}.png`, ms: holdMs };
  if (movingRow) {
    await movingRow.screenshot({ path: path.join(FRAMES, `${name}-row.png`), animations: "disabled" });
    entry.row = `${name}-row.png`;
  }
  frames.push(entry);
}

// Snapshot of profile memory, to prove the demo leaves it as it was.
const profile = async () => JSON.stringify(await (await fetch(`${API}/profile`)).json());

// The robot's answers are for this run only: ask the backend not to remember them.
await page.route("**/runs/*/answers", (route) => {
  const body = JSON.parse(route.request().postData() ?? "{}");
  return route.continue({ postData: JSON.stringify({ ...body, remember: false }) });
});

async function shot(name, locator) {
  const file = path.join(OUT, `${name}.png`);
  await (locator ?? page).screenshot({ path: file, animations: "disabled" });
  console.log(`  saved docs/demo/${name}.png`);
}


// Keep the profile memory panel (last item in the side column) out of every picture.
async function hideProfile() {
  await page.addStyleTag({ content: "aside > :last-child { display: none !important; }" });
}

console.log(`Recording from ${APP} (${LIVE ? "live run" : "replay of the latest saved run"})`);
await page.goto(APP);
await page.getByRole("heading", { name: "Tipping Point", level: 1 }).waitFor();
await hideProfile();

// 1. Ask
const input = page.getByLabel("Your question");
await input.fill(QUESTION);
await page.screenshot({ path: path.join(OUT, "01-ask.png"), clip: { x: 0, y: 0, width: 1280, height: 330 } });
console.log("  saved docs/demo/01-ask.png");

const profileBefore = await profile();
if (LIVE) {
  await page.getByRole("button", { name: "Research", exact: true }).click();
  // 2. Clarifying questions (skipped by the app when memory already answers them)
  const questions = page.getByRole("heading", { name: "A few questions first" });
  // Wait until intake has either asked its questions or moved on to the planner.
  const planner = page.locator(".react-flow__node").filter({ hasText: "Planner" });
  for (let waited = 0; !(await questions.isVisible()) && !(await planner.count()); waited += 500) {
    if (waited > 120_000) throw new Error("Intake did not finish within 2 minutes.");
    await page.waitForTimeout(500);
  }
  if (await questions.isVisible()) {
    const form = page.locator("form").filter({ has: questions });
    for (const fieldset of await form.locator("fieldset").all()) {
      const option = fieldset.getByRole("button").first();
      if (await option.count()) await option.click();
      else await fieldset.locator("input").fill("Not sure");
    }
    await workShot("02-questions");
    await form.getByRole("button", { name: "Continue" }).click();
  } else {
    await workShot("02-questions");
  }
} else {
  const recent = page.locator("section").filter({ has: page.getByRole("heading", { name: "Recent runs" }) });
  await recent.getByRole("button", { name: new RegExp(QUESTION.replace(/[?]/g, "\\?")) }).first().click();
}

// 3. The thinking map filling in. GIF frames every 1.5 s until the decision model appears.
let midShot = false;
const started = Date.now();
while (!(await decision.isVisible())) {
  if (Date.now() - started > 8 * 60_000) throw new Error("The run did not finish within 8 minutes.");
  await workFrame(350);
  if (!midShot && Date.now() - started > (LIVE ? 25_000 : 4_000)) {
    await workShot("03-map");
    midShot = true;
  }
  await page.waitForTimeout(LIVE ? 1500 : 500);
}
await page.waitForTimeout(1500);
await workFrame(1500);
if (!midShot) await workShot("03-map");

// Open one researcher's details, to show every step can be inspected.
const researcher = page.locator(".react-flow__node").filter({ hasText: /Researcher/i }).first();
if (await researcher.count()) {
  await researcher.click();
  await page.waitForTimeout(800);
  await workShot("03b-agent-details");
}

// 4. The decision model
await decision.scrollIntoViewIfNeeded();
await page.waitForTimeout(500);
await decision.evaluate((el) => el.scrollIntoView({ block: "start" }));
await decisionShot("04-decision");
await decisionFrame(2500);

// 5. Drag the slider behind the top tipping point until the winner flips.
const tip = decision.locator("h3:has-text('Tipping points') + ul li").first();
if (await tip.count()) {
  const tipText = await tip.innerText();
  const labels = await decision.locator("label[for^='v-']").all();
  let slider = null;
  for (const label of labels) {
    const text = (await label.innerText()).toLowerCase();
    if (text && tipText.toLowerCase().includes(text)) {
      slider = decision.locator(`#${await label.getAttribute("for")}`);
      break;
    }
  }
  if (slider) {
    const direction = tipText.includes("drops below") ? "ArrowLeft" : "ArrowRight";
    const winnerBefore = await decision.locator("p.text-lg").innerText();
    movingRow = slider.locator("xpath=..");
    await slider.focus();
    let after = -1; // steps taken since the winner flipped
    for (let i = 0; i < 400 && after < 4; i++) {
      await slider.press(direction);
      await page.waitForTimeout(300); // let tested code recompute
      await decisionFrame(after >= 0 ? 450 : 300);
      const now = await decision.locator("p.text-lg").innerText();
      if (after >= 0 || now.split(" ")[0] !== winnerBefore.split(" ")[0]) after++;
    }
    await decisionFrame(3000);
    await decisionShot("05-flipped");
    movingRow = null;
    await decision.getByRole("button", { name: "Reset to researched values" }).click();
    await page.waitForTimeout(600);
  }
}

// 6. Devil's advocate (it finishes after the decision model, so wait for the whole run)
await page.getByRole("link", { name: "Share as a web page" }).waitFor({ timeout: 5 * 60_000 });
const advocate = page.locator("section.border-orange-300").first();
await advocate.waitFor({ timeout: 30_000 }).catch(() => {});
if (await advocate.count()) {
  await advocate.scrollIntoViewIfNeeded();
  await shot("06-advocate", advocate);
}

// 7. Keep track: the saved decisions and their alerts (an earlier decision whose answer flipped).
const track = page.locator("section").filter({ has: page.getByRole("heading", { name: "Keep track", exact: true }) }).last();
await track.scrollIntoViewIfNeeded();
await page.waitForTimeout(500);
await shot("07-keep-track", track);

// 8. Share as a web page: download the file and open it with no app running behind it.
const [download] = await Promise.all([
  page.waitForEvent("download"),
  page.getByRole("link", { name: "Share as a web page" }).click(),
]);
const shareFile = path.join(FRAMES, "shared.html");
await download.saveAs(shareFile);
const sharePage = await context.newPage();
await sharePage.goto(`file:///${shareFile.replace(/\\/g, "/")}`);
await sharePage.waitForTimeout(800);
await sharePage.screenshot({ path: path.join(OUT, "08-share.png"), clip: { x: 0, y: 0, width: 1280, height: 860 } });
console.log("  saved docs/demo/08-share.png");

if ((await profile()) !== profileBefore) {
  console.warn("  WARNING: profile memory changed during the demo. Restart the backend and check it.");
}

writeFileSync(path.join(FRAMES, "frames.json"), JSON.stringify(frames, null, 2));
console.log(`  saved ${frames.length} GIF frames to docs/demo/.frames`);
await browser.close();
