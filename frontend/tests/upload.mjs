import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { base } from "./server.mjs";

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage({ viewport: { width: 375, height: 812 } });
  page.setDefaultTimeout(9000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const button = (name) => page.getByRole("button", { name, exact: true });
  const uploads = [];
  let retried = false;
  let polls = 0;
  await page.route("**/api/claims/upload", async (route) => {
    const request = route.request();
    const data = await new Response(request.postDataBuffer(), {
      headers: { "content-type": request.headers()["content-type"] },
    }).formData();
    uploads.push(data);
    if (uploads.length < 3)
      return route.fulfill({
        status: 409,
        json: { detail: "Claim ID already used for different inputs" },
      });
    await route.fulfill({
      status: 202,
      json: { status_url: "/api/claims/demo" },
    });
  });
  await page.route("**/api/claims/demo/retry", (route) => {
    retried = true;
    return route.fulfill({
      status: 202,
      json: { status_url: "/api/claims/demo" },
    });
  });
  const saved = await (
    await page.request.get(base + "/api/claims/day2-CLM001/details")
  ).json();
  await page.route("**/api/claims/demo/details", (route) => {
    const status = retried
      ? "ready"
      : ["queued", "processing", "failed"][Math.min(polls++, 2)];
    return route.fulfill({
      json: {
        ...saved,
        claim_id: "demo",
        status,
        ...(retried
          ? {}
          : {
              review_status: status === "failed" ? "failed" : "pending",
              result: null,
              preview: null,
              patient_name: null,
              error: "extraction_failed",
              saved_steps: status === "queued" ? [] : ["policy"],
            }),
      },
    });
  });
  await page.goto(base);
  await button("Upload claim").click();
  const dialog = page.getByRole("dialog");
  await dialog.waitFor();
  const picker = dialog.locator("input[type=file]");
  const file = {
    name: "summary.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("mock"),
  };
  await picker.setInputFiles({ ...file, name: "bad.txt" });
  await dialog.getByRole("alert").waitFor();
  await picker.setInputFiles(file);
  await button("Remove summary.pdf").click();
  assert.ok(await button("Upload and process").isDisabled());
  await picker.setInputFiles(file);
  await page.locator(".dropFiles").evaluate((target) => {
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(
      new File(["mock"], "bill.jpg", { type: "image/jpeg" }),
    );
    target.dispatchEvent(
      new DragEvent("drop", { bubbles: true, dataTransfer }),
    );
  });
  await page.getByText("2 files selected").waitFor();
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth));
  await button("Upload and process").click();
  await page.getByText(/each need/).waitFor();
  await dialog.getByLabel("Claim ID", { exact: true }).fill("demo");
  await dialog.getByLabel("Policy number", { exact: true }).fill("TEST1");
  for (const network of ["", "true", "false"]) {
    await dialog.getByLabel("Hospital network").selectOption(network);
    const response = page.waitForResponse((r) => r.url().endsWith("/upload"));
    await button("Upload and process").click();
    await response;
    if (network !== "false") await page.getByText(/already used/).waitFor();
    const data = uploads.at(-1);
    assert.equal(data.get("network"), network || null);
    assert.equal(data.get("policy_number"), "TEST1");
    assert.equal(data.get("claim_id"), "demo");
    assert.deepEqual(
      data.getAll("files").map((f) => f.name),
      ["summary.pdf", "bill.jpg"],
    );
  }
  await page.getByText("Queued for processing").waitFor();
  await page.getByText("Processing claim", { exact: true }).waitFor();
  await page.getByText("Policy lookup", { exact: true }).waitFor();
  await button("Retry processing").click();
  await page.locator(".payable").waitFor();
  assert.equal(retried, true);
  assert.equal(uploads.length, 3);
  assert.deepEqual(errors, []);
  console.log("Upload, polling and retry checks passed");
} finally {
  await browser.close();
}
