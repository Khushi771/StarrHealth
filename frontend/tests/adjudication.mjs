import { base } from "./server.mjs";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(7000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const open = () => page.getByRole("button", { name: /Adjudication/ }).click();
  const url = base + "/#claim/";
  const response = page.waitForResponse((r) => r.url().endsWith("/details"));
  await page.goto(url + "day2-CLM001");
  const data = await (await response).json();
  await open();
  await page.locator(".notice").waitFor();
  assert.match(await page.locator(".payable").innerText(), /51,300/);
  const report = data.preview;
  const index = report.adjudication.lines.findIndex(
    (row) => Number(row.deduction) > 0,
  );
  assert.ok(index >= 0);
  const line = page.locator(".charge").nth(index);
  await line.locator("summary").click();
  await line.locator("blockquote").first().waitFor();
  const key = report.policy_evidence.line_clauses["line:" + (index + 1)][0];
  assert.ok(
    (await line.innerText()).includes(report.policy_evidence.clauses[key]),
  );
  assert.equal(
    await page.getByLabel("Document page", { exact: true }).inputValue(),
    String(report.adjudication.lines[index].page),
  );
  await page.setViewportSize({ width: 375, height: 812 });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  const flagged = await (
    await page.request.get(base + "/api/claims?flagged=true")
  ).json();
  await page.goto(url + flagged.items[0].claim_id);
  await open();
  await page.locator(".signal").first().waitFor();
  await page.route("**/api/claims/fixture/details", (route) =>
    route.fulfill({
      json: {
        ...data,
        preview: null,
        final_decision: "reject",
        final_payable_amount: 0,
        result: {
          ...data.result,
          ...report,
          adjudication: {
            ...report.adjudication,
            deduction_order: [
              "excluded",
              "prorated",
              "sub_limit",
              "annual_limit",
              "copay",
            ],
            lines: [
              {
                ...report.adjudication.lines[0],
                annual_limit: "20000",
                copay: "9000",
              },
            ],
          },
          policy_evidence: {
            ...report.policy_evidence,
            wording_sha256: "wrong",
          },
        },
      },
    }),
  );
  await page.goto(url + "fixture");
  await open();
  await page.getByText(/Verified policy wording unavailable/).waitFor();
  await page.getByText(/Officer decision/).waitFor();
  assert.equal(await page.locator("blockquote").count(), 0);
  const summary = page.locator(".payable").locator("..");
  assert.match(await summary.innerText(), /Annual limit.*Co-pay/s);
  const charge = page.locator(".charge").first();
  await charge.locator("summary").click();
  assert.match(await charge.innerText(), /Annual limit.*Co-pay/s);
  assert.deepEqual(errors, []);
  console.log("Adjudication checks passed");
} finally {
  await browser.close();
}
