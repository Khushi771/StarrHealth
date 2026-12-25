import { base } from "./server.mjs";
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
  const initial = page.waitForResponse((r) => r.url().includes("/api/claims?"));
  await page.goto(base);
  await rows.first().waitFor();
  const first = await rows.first().locator("button").innerText();
  await rows.first().click();
  await page.locator("dl").waitFor();
  const claim = (await (await initial).json()).items[0];
  assert.equal(
    await page
      .locator("dl dt")
      .filter({ hasText: /^Type$/ })
      .count(),
    ["inpatient", "daycare"].includes(claim.claim_type) ? 1 : 0,
  );
  const network = page.locator("dl div").filter({ hasText: /^Network/ });
  assert.equal(await network.count(), claim.network == null ? 0 : 1);
  if (claim.network != null) {
    assert.equal(
      await network.locator("dd").innerText(),
      claim.network ? "In network" : "Out of network",
    );
  }
  for (const [name, amount] of [
    ["Provisional payable", claim.payable_amount],
    ["Final payable", claim.final_payable_amount],
  ]) {
    const field = page.locator("dl div").filter({ hasText: name });
    assert.equal(await field.count(), amount == null ? 0 : 1);
    if (amount != null)
      assert.match(await field.locator("dd").innerText(), /₹/);
  }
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
  const openLink = rows.first().getByRole("link");
  const bounds = await openLink.boundingBox();
  assert(bounds && bounds.x >= 0 && bounds.x + bounds.width <= 375);
  assert(
    await page
      .locator(".claimTable")
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  );
  await button("Filters").click();
  const type = page.getByLabel("All claim types");
  await type.click();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  assert.equal(await type.inputValue(), "inpatient");
  await page.getByLabel("Unassigned only").check();
  await button("Filters").click();
  await button("Remove Inpatient").click();
  await button("Remove Unassigned only").click();
  assert.equal(await page.locator(".appliedFilters").count(), 0);
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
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
