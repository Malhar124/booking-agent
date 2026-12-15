import { expect, test } from "@playwright/test";

test("with the cloud down, the local model answers with valid JSON, then the cache answers", async ({ page }) => {
  await page.goto("/chaos");
  await page.getByRole("button", { name: "Simulate an outage" }).click();
  await expect(page.getByText("Applied.")).toBeVisible();

  await page.getByRole("link", { name: "Playground" }).click();
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByText("LOCAL", { exact: true })).toBeVisible();
  await expect(page.getByText("Valid against the schema")).toBeVisible();
  await expect(page.getByText("Fell back because the cloud returned 503.")).toBeVisible();
  const output = JSON.parse((await page.locator("pre").textContent()) ?? "");
  expect(Object.keys(output)).toEqual(["item", "quantity", "size", "city"]);
  await expect(page.getByRole("button", { name: /^Token 1 of \d+/ })).toBeVisible();

  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByText("CACHE", { exact: true })).toBeVisible();
  await expect(page.getByText("Valid against the schema")).toBeVisible();
});
