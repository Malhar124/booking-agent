import { expect, type Page, test } from "@playwright/test";

// The day of the server is 17 December 2026.
const TICKET = `Dear Ms Test Person,
PNR/Booking Reference: ABC123
Booked on: 16 Dec 2026, 23:59 hrs
Flight 6E 2341    Mon, 18 Jan 2027
New Delhi (DEL) 07:05  ->  Goa (GOI) 09:40
1 Adult   Grand Total ₹ 19,999.00`;

/** Opens "Add a booking". The other project can have a booking on this server. */
async function openForm(page: Page) {
  await page.goto("/");
  await page.getByRole("link", { name: "Bookings", exact: true }).click();
  const add = page.getByRole("button", { name: "Add a booking" });
  const choose = page.getByRole("button", { name: "Choose the PDF ticket" });
  await expect(add.or(choose)).toBeVisible();
  if (await add.isVisible()) await add.click();
  await expect(choose).toBeVisible();
}

const pdf = (buffer: Buffer | string) => ({
  name: "ticket.pdf",
  mimeType: "application/pdf",
  buffer: Buffer.from(buffer),
});

test("a PDF ticket fills in the form, and the file stays in the browser", async ({ page, context }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text())); // also the content rules
  const asked: string[] = [];
  const sent: string[] = [];
  context.on("request", (r) => {
    asked.push(r.url());
    if (r.method() === "POST") sent.push(r.postData() ?? "");
  });
  const paper = await context.newPage();
  await paper.setContent(`<h1>IndiGo</h1><p>Booked on: 16 Dec 2026, 14:30</p><table><tr><th>Date</th><th>From</th>
    <th>Departs</th><th>Flight</th><th>To</th><th>Arrives</th></tr><tr><td>18 Jan 2027</td><td>Delhi (T1)</td>
    <td>07:05</td><td>6E 2341</td><td>Goa</td><td>09:40</td></tr></table><p>Total Fare 6,150.00 INR</p>`);
  const ticket = pdf(await paper.pdf());
  await paper.close();

  await openForm(page);
  expect(asked.filter((url) => url.includes("pdf"))).toEqual([]); // the PDF reader is large: only when it is needed
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Choose the PDF ticket" }).click();
  await (await chooser).setFiles(ticket);
  await expect(page.getByRole("heading", { name: "Check your ticket" })).toBeFocused();
  await expect(page.getByLabel("From", { exact: true })).toHaveValue("New Delhi");
  await expect(page.getByLabel("To", { exact: true })).toHaveValue("Goa");
  await expect(page.getByLabel("Leaves at")).toHaveValue("07:05");
  await expect(page.getByLabel("Paid for all, in ₹")).toHaveValue("6150");
  expect(sent.filter((body) => body.includes("6E 2341"))).toHaveLength(1);
  expect(sent.join()).not.toContain("%PDF");
  expect(errors).toEqual([]);
});

test("a file that is no ticket says what to do", async ({ page, context }) => {
  const paper = await context.newPage();
  await paper.setContent('<svg width="300" height="300"><rect width="300" height="300" fill="gray" /></svg>');
  const scan = await paper.pdf();
  await paper.close();
  const key = "0".repeat(64);
  const locked = `%PDF-1.4
1 0 obj <</Type /Catalog /Pages 2 0 R>> endobj
2 0 obj <</Type /Pages /Kids [] /Count 0>> endobj
3 0 obj <</Filter /Standard /V 1 /R 2 /P -4 /O <${key}> /U <${key}>>> endobj
trailer <</Root 1 0 R /Encrypt 3 0 R /ID [<00> <00>]>>
%%EOF`;
  await openForm(page);
  const file = page.getByLabel("PDF ticket", { exact: true });
  for (const [content, message] of [
    ["a photo", "I cannot open this file. I read PDF tickets only."],
    [scan, "This PDF is a picture with no text. Fill in the fields yourself."],
    [locked, "This PDF has a password. Open it, copy its text and paste it below."],
    [Buffer.alloc(10_000_001), "This file is too large. A ticket has less than 10 MB."],
  ] as const) {
    await file.setInputFiles(pdf(content as Buffer));
    await expect(page.getByRole("alert")).toContainText(message);
  }
  await page.getByRole("button", { name: "Fill it in myself" }).click();
  await expect(page.getByRole("heading", { name: "Check your ticket" })).toBeVisible();
});

test("a pasted ticket gives the free time, the price now and a calendar file", async ({ page, request }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("dialog", (d) => void d.accept());

  await openForm(page);
  await page.getByText("No PDF? Paste the text").click();
  await page.getByLabel("Text of your ticket").fill(TICKET);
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

  await page.getByRole("link", { name: "Back" }).click();
  const first = page.getByRole("list", { name: "Your bookings" }).getByRole("link", { name: /^New Delhi to Goa/ });
  await expect(first.last()).toContainText("January 18th at 07:05");
  await first.last().click();
  await expect(page.getByRole("heading", { name: "Bookings", exact: true })).toBeFocused();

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
