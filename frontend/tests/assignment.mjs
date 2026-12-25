import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const base = "http://127.0.0.1:5173";
  const data = await (
    await page.request.get(base + "/api/claims?page_size=2")
  ).json();
  let calls = 0;
  for (const row of data.items) {
    row.owner = null;
    row.final_decision = null;
  }
  await page.route("**/api/claims?*", (r) => r.fulfill({ json: data }));
  await page.route("**/details", async (r) => {
    const response = await r.fetch();
    const detail = await response.json();
    const row = data.items.find((item) => item.claim_id === detail.claim_id);
    return r.fulfill({
      json: { ...detail, owner: row.owner, final_decision: null },
    });
  });
  await page.route("**/owner", (r) => {
    const request = r.request();
    assert.equal(request.method(), "PATCH");
    assert.equal(request.headers()["x-officer-id"], "pilot");
    assert.deepEqual(request.postDataJSON(), {
      owner: "pilot",
      expected_owner: null,
    });
    const row = data.items[calls++];
    assert(request.url().endsWith("/" + row.claim_id + "/owner"));
    row.owner = calls === 1 ? "pilot" : "other";
    return r.fulfill({
      status: calls === 1 ? 200 : 409,
      json: { owner: row.owner },
    });
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  await page.goto(base);
  for (const [i, owner] of ["pilot", "other"].entries()) {
    if (i) await page.setViewportSize({ width: 375, height: 812 });
    await page.locator(".openClaim").nth(i).click();
    await page.locator(".identity").getByText("Assign to me").waitFor();
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert(await button("Officer actions").isDisabled());
    await button("Assign to me").click();
    const input = page.getByLabel("My officer ID");
    if (!i) {
      await input.fill("wrong id");
      assert(await button("Confirm assignment").isDisabled());
      await input.fill("pilot");
    } else assert.equal(await input.inputValue(), "pilot");
    await button("Confirm assignment").click();
    await page.getByText("Owner · " + owner, { exact: true }).waitFor();
    assert.equal(await button("Assign to me").count(), 0);
    assert(await button("Officer actions").isEnabled());
    await button("Officer actions").click();
    assert.equal(
      await page.getByLabel("Officer ID", { exact: true }).inputValue(),
      "pilot",
    );
    await page.keyboard.press("Escape");
    if (i) await page.getByText(/Assignment changed for/).waitFor();
    await page.getByRole("link", { name: "Claims queue", exact: true }).click();
    await page.locator("tr.claim").nth(i).click();
    await page
      .locator("dd")
      .filter({ hasText: new RegExp("^" + owner + "$") })
      .waitFor();
    assert.equal(await button("Assign to me").count(), 0);
  }
  assert.equal(calls, 2);
  console.log("Assignment checks passed");
} finally {
  await browser.close();
}
