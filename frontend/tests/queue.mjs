import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const button = (name) => page.getByRole("button", { name });
  const rows = page.locator("tr.claim");
  const search = page.getByRole("searchbox");
  await page.goto("http://127.0.0.1:5173");
  await rows.first().waitFor();
  const first = await rows.first().locator("button").innerText();
  await rows.first().click();
  await page.getByText("Provisional payable").waitFor();
  await button("Next page").click();
  await page.getByText(/Page 2 of/).waitFor();
  await search.fill(first);
  await page.getByText(/Page 1 of/).waitFor();
  assert.equal(await rows.first().locator("button").innerText(), first);
  await search.fill("nonexistent-claim-123456789");
  await page.getByText("No matching claims").waitFor();
  await button("Flagged claims").click();
  await rows.first().waitFor();
  assert.equal(await rows.count(), await page.locator(".flag").count());
  await button("All claims").click();
  await rows.first().waitFor();
  await page.setViewportSize({ width: 375, height: 812 });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await button("Filters").click();
  await page.getByLabel("All stages").selectOption("ready");
  await rows.first().waitFor();
  await button("Billed amount").click();
  await rows.first().waitFor();
  const amounts = await rows.locator("td:nth-child(3)").allTextContents();
  const values = amounts
    .filter((a) => a !== "—")
    .map((a) => Number(a.replace(/[₹,]/g, "")));
  assert.deepEqual(
    values,
    [...values].sort((a, b) => b - a),
  );
  let polls = 0;
  await page.route("**/api/claims/metrics/summary", (route) => {
    polls++;
    return route.fulfill({ json: { processing: 1, queued: 0 } });
  });
  await button("Refresh").click();
  await page.waitForTimeout(3000);
  assert.ok(polls >= 2);
  assert.deepEqual(errors, []);
  console.log("Queue browser checks passed");
} finally {
  await browser.close();
}
