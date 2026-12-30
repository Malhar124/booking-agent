import { expect, test } from "@playwright/test";

// The day of the server is 17 December 2026.
const TICKET = `Dear Ms Test Person,
PNR/Booking Reference: ABC123
Booked on: 16 Dec 2026, 23:59 hrs
Flight 6E 2341    Mon, 18 Jan 2027
New Delhi (DEL) 07:05  ->  Goa (GOI) 09:40
1 Adult   Grand Total ₹ 19,999.00`;

test("a pasted ticket gives the free time, the price now and a calendar file", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => void d.accept());

  await page.goto("/");
  await page.getByRole("link", { name: "Bookings" }).click();
  const add = page.getByRole("button", { name: "Add a booking" });
  await expect(add.or(page.getByLabel(/^Text of your ticket/))).toBeVisible();
  if (await add.isVisible()) await add.click(); // the other project has a booking on this server
  await page.getByLabel(/^Text of your ticket/).fill(TICKET);
  await page.getByRole("button", { name: "Read the text" }).click();
  await expect(page.getByLabel("Leaves at")).toHaveValue("07:05");
  await expect(page.getByLabel("Paid for all, in ₹")).toHaveValue("19999");
  await page.getByRole("button", { name: "Save booking" }).click(); // the browser asks where it is from
  await expect(page.getByRole("heading", { name: "Check your ticket" })).toBeVisible();
  await page.getByLabel("Bought from").selectOption("airline");
  await page.getByRole("button", { name: "Save booking" }).click();

  const mine = page.getByRole("listitem", { name: "New Delhi to Goa" }).last();
  await expect(mine).toContainText("for free until December 18th at 23:59");
  await mine.getByRole("button", { name: "Compare with the price now" }).click();
  await mine.getByRole("button", { name: "Check live price" }).click();
  await expect(mine.getByText(/^Your flight costs ₹[\d,]+ now\. You paid ₹19,999: ₹[\d,]+ less\./)).toBeVisible();
  await expect(mine.getByRole("heading", { name: "Before you change" })).toBeVisible();

  const file = await request.get((await mine.getByRole("link", { name: "Add to calendar" }).getAttribute("href"))!);
  expect(file.headers()["content-type"]).toContain("text/calendar");
  expect((await file.text()).match(/BEGIN:VEVENT/g)).toHaveLength(3);

  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(0);
  const before = await page.getByRole("button", { name: /^Delete/ }).count();
  await mine.getByRole("button", { name: /^Delete/ }).click();
  await expect(page.getByRole("button", { name: /^Delete/ })).toHaveCount(before - 1);
  expect(errors).toEqual([]);
});
