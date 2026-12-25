import assert from "node:assert/strict";
import { chromium } from "playwright-core";
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const base = "http://127.0.0.1:5173";
  const button = (name) => page.getByRole("button", { name, exact: true });
  const summary = await (
    await page.request.get(base + "/api/claims/metrics/summary")
  ).json();
  await page.goto(base);
  await page.getByRole("link", { name: "Operations" }).click();
  await page
    .getByText(summary.timed_ready + " of " + summary.ready + " ready claims", {
      exact: false,
    })
    .waitFor();
  assert.equal(
    await page.locator(".kpis b").first().textContent(),
    String(summary.total),
  );
  await page.setViewportSize({ width: 375, height: 812 });
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.route("**/metrics/summary", (r) =>
    r.fulfill({
      json: {
        ...summary,
        override_rate: 0.25,
        mean_final_turnaround_seconds: 3720,
      },
    }),
  );
  await button("Refresh").click();
  await page.getByText("25.0%").waitFor();
  await page.getByText("1h 2m").waitFor();
  const event = {
    event_id: 1,
    event_type: "queued",
    actor_type: "worker",
    actor_id: "worker",
    reason: "Intake recorded",
    attempt: 1,
    occurred_at: "2026-12-23T09:00:00Z",
  };
  await page.route("**/audit?*", (r) => {
    const first = r.request().url().endsWith("after=0");
    return r.fulfill({
      json: {
        correlation_id: "test",
        events: first
          ? [
              event,
              ...[0, 1, 2].map((step) => ({
                ...event,
                event_id: step + 2,
                event_type: "core_processing",
                before_state: { state: step ? "processing" : "queued" },
                after_state: {
                  attempts: 1,
                  sends: step ? 1 : 0,
                  reference: step === 2 ? "R1" : null,
                },
              })),
            ]
          : [
              {
                ...event,
                event_id: 5,
                event_type: "correct",
                actor_type: "officer",
                actor_id: "pilot",
                reason: "Bill corrected",
                before_state: { revision: 0 },
                after_state: { revision: 1, changed_fields: ["line:1.amount"] },
              },
            ],
        next_after: first ? 4 : null,
      },
    });
  });
  await page.route("**/revisions/*", (r) =>
    r.fulfill({
      json: {
        result: {
          extraction: {
            lines: [
              { amount: r.request().url().endsWith("/0") ? "150" : "200" },
            ],
          },
        },
      },
    }),
  );
  await page.goto(base + "/#claim/day2-CLM001");
  await button("Audit trail").click();
  for (const title of [
    "Checking core status",
    "Preparing decision submission",
    "Core reference saved",
  ])
    await page.getByText(title, { exact: true }).waitFor();
  await button("Load more events").click();
  await button("Compare corrected values").click();
  await page.getByText(/150 → 200/).waitFor();
  await page.getByLabel("Filter loaded events").selectOption("officer");
  assert.equal(await page.locator(".history li").count(), 1);
  await page.getByText("Event details").click();
  await page.getByText("After · 1", { exact: true }).waitFor();
  assert.deepEqual(errors, []);
  console.log("Operations and history checks passed");
} finally {
  await browser.close();
}
