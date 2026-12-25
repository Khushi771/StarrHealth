import { base } from "./server.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const button = (name) => page.getByRole("button", { name, exact: true });
  await page.goto(base);
  const search = page.getByRole("searchbox");
  await search.fill("CLM029");
  const details = page.waitForResponse((r) => r.url().endsWith("/details"));
  await page
    .getByRole("link", { name: /Open .*CLM029/ })
    .first()
    .click();
  const claim = await (await details).json();
  async function checkPage(n) {
    await page.waitForFunction((n) => {
      const image = document.querySelector(".sheet img");
      return image?.src.endsWith("/pages/" + n) && image.naturalWidth > 0;
    }, n);
    assert.equal(
      await page.getByLabel("Document page", { exact: true }).inputValue(),
      String(n),
    );
  }
  await checkPage(1);
  await button("Next document page").click();
  await checkPage(2);
  await button("Zoom in").click();
  await page.getByText("125%").waitFor();
  await button("Rotate clockwise").click();
  assert.match(
    await page.locator(".sheet img").getAttribute("style"),
    /rotate\(90deg\)/,
  );
  await button("Reset view").click();
  await page.getByText("100%", { exact: true }).waitFor();
  const firstTab = page.locator(".panels button").first();
  assert.match(await firstTab.innerText(), /^Adjudication/);
  assert.equal(await firstTab.getAttribute("aria-pressed"), "true");
  await button("Extracted fields").click();
  const diagnosis = page
    .locator(".fact")
    .filter({ has: page.getByText("Diagnosis", { exact: true }) })
    .first();
  await diagnosis.locator(".source").first().click();
  await checkPage(claim.result.reconciliation.fields.diagnosis.page);
  await page.setViewportSize({ width: 375, height: 812 });
  await page.locator(".value.fact .source").first().click();
  await checkPage(claim.result.extraction.lines[0].page);
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.getByRole("link", { name: "Claims queue" }).click();
  assert.equal(await search.inputValue(), "CLM029");
  assert.deepEqual(errors, []);
  console.log("Detail browser checks passed");
} finally {
  await browser.close();
}
