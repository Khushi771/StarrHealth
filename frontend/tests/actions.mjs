import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (dialog) => {
    errors.push("Unexpected browser prompt");
    void dialog.dismiss();
  });
  const base = "http://127.0.0.1:5173";
  const original = await (
    await page.request.get(base + "/api/claims/day2-CLM001/details")
  ).json();
  const claim = {
    ...original,
    claim_id: "test-action",
    owner: "pilot",
    revision: 0,
  };
  let receipt = null,
    conflict = true;
  const writes = [];
  await page.route("**/api/**", (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname.split("/").at(-1);
    if (request.method() === "GET") {
      if (path === "details") return route.fulfill({ json: claim });
      if (path === "submission")
        return route.fulfill({
          status: receipt ? 200 : 404,
          json: receipt ?? {},
        });
      return route.continue();
    }
    const body = request.postDataJSON();
    writes.push({ path, body, officer: request.headers()["x-officer-id"] });
    if (conflict) {
      conflict = false;
      return route.fulfill({ status: 409, json: { detail: "Stale revision" } });
    }
    if (path === "review" || path === "network") {
      claim.revision++;
      if (path === "network") claim.result.adjudication.network = body.network;
      else {
        if (claim.preview) {
          Object.assign(claim.result, claim.preview);
          delete claim.preview;
        }
        claim.result.review = { ...body, officer: "pilot" };
        if (body.action === "approve" || body.action === "override") {
          claim.final_decision =
            body.decision ?? claim.result.adjudication.decision;
          claim.final_payable_amount =
            body.payable_amount ?? claim.result.adjudication.payable_amount;
        }
      }
      return route.fulfill({ json: {} });
    }
    receipt = {
      state: path === "submission" ? "conflict" : "reconciled",
      reference: "R1",
      request_id: "test",
      attempts: 1,
    };
    return route.fulfill({ json: receipt });
  });
  const button = (name) => page.getByRole("button", { name, exact: true });
  const action = page.locator(".actions select").first();
  const save = async (kind, reason = "Reviewed bill") => {
    const revision = claim.revision;
    if ((await action.inputValue()) !== kind) await action.selectOption(kind);
    await page.locator("[name=reason]").fill(reason);
    await page.locator(".actions button[type=submit]").click();
    if (kind === "override") {
      await page.getByText("₹50,000", { exact: true }).waitFor();
      await button("Cancel").click();
      assert.equal(claim.revision, revision);
      assert.equal(
        await page.getByLabel("Payable amount").inputValue(),
        "50000",
      );
      await button("Override decision").click();
      await button("Lock override").click();
    }
    if (kind === "approve") await button("Lock decision").click();
    await page
      .getByText("Revision " + (revision + 1) + " ·", { exact: false })
      .waitFor();
    assert.equal(writes.at(-1).body.revision, revision);
    assert.equal(writes.at(-1).officer, "pilot");
  };
  await page.goto(base + "/#claim/test-action");
  assert(await button("Officer actions").isEnabled());
  await page
    .locator(".identity")
    .getByRole("button", { name: "Officer actions" })
    .click();
  assert.equal(await page.locator(".panels button").count(), 3);
  await page.getByLabel("Officer ID").fill("pilot");
  await page.keyboard.press("Escape");
  await button("Officer actions").click();
  assert.equal(await page.getByLabel("Officer ID").inputValue(), "pilot");
  await action.selectOption("recalculate");
  await page.locator("[name=reason]").fill("Check");
  await button("Recalculate and save").click();
  await page.getByText("Stale revision").waitFor();
  await button("Reload claim").click();
  await save("recalculate");
  await save("request_evidence", "Missing ID");
  await save("resolve_evidence");
  await action.selectOption("correct");
  await page.locator("[name=target]").selectOption("line");
  await page.locator("[name=field]").selectOption("amount");
  await page.locator("[name=value]").fill("456.70");
  await save("correct");
  assert.deepEqual(writes.at(-1).body.changes, [
    { target: "line", index: 1, field: "amount", value: "456.70" },
  ]);
  await page.setViewportSize({ width: 375, height: 812 });
  await action.selectOption("override");
  await page.getByLabel("Final decision").selectOption("partial");
  await page.getByLabel("Payable amount").fill("50000");
  await button("Override decision").click();
  assert.equal(claim.revision, 4);
  await save("override");
  assert.equal(writes.at(-1).body.payable_amount, "50000");
  await button("Submit to core").waitFor();
  assert.equal(writes.filter((w) => w.path === "submission").length, 0);
  await button("Submit to core").click();
  await button("Confirm submission").waitFor();
  await page.keyboard.press("Escape");
  assert.equal(writes.filter((w) => w.path === "submission").length, 0);
  await button("Submit to core").click();
  await button("Confirm submission").click();
  await button("Recheck status only").click();
  await page.getByText("Core · Reconciled").waitFor();
  assert.deepEqual(
    writes.slice(-2).map((w) => w.body),
    [{ revision: 5 }, { revision: 5 }],
  );
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  claim.final_decision = null;
  claim.final_payable_amount = null;
  claim.result.review = null;
  receipt = null;
  claim.result.adjudication.version = "starr-2027-01";
  claim.result.adjudication.network = null;
  await page.reload();
  await button("Officer actions").click();
  await page.getByLabel("Officer ID").fill("pilot");
  await action.selectOption("network");
  await page.locator("[name=network]").selectOption("false");
  await button("Confirm hospital network").click();
  await button("Save network").click();
  await page.getByText("Revision 6 ·", { exact: false }).waitFor();
  assert.deepEqual(writes.at(-1).body, { revision: 5, network: false });
  await save("approve");
  assert.equal(writes.at(-1).body.action, "approve");
  assert.deepEqual(errors, []);
  console.log("Officer action checks passed");
} finally {
  await browser.close();
}
