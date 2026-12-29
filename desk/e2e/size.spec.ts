import { type Page, expect, test } from "@playwright/test";

const grip = (page: Page) => page.getByRole("separator", { name: "Size of this window" });
const height = (page: Page) => page.evaluate(() => innerHeight);

/** The size of the panel in the direction that the grip moves. */
async function size(page: Page, isMobile: boolean) {
  const box = (await page.locator("main").locator("..").boundingBox())!;
  return Math.round(isMobile ? box.height : box.width);
}

/** Drag the grip by this many pixels. More is a larger panel. */
async function drag(page: Page, isMobile: boolean, by: number) {
  const box = (await grip(page).boundingBox())!;
  const [x, y] = [box.x + box.width / 2, box.y + (isMobile ? 24 : box.height / 2)];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(isMobile ? x : x + by, isMobile ? y - by : y, { steps: 8 });
  await page.mouse.up();
}

test("the user gives the panel its size, and a new visit has it again", async ({ page, isMobile }) => {
  await page.goto("/");
  await expect(grip(page)).toBeVisible();
  const first = await size(page, isMobile);

  await drag(page, isMobile, 60);
  expect(Math.abs((await size(page, isMobile)) - first - 60)).toBeLessThanOrEqual(1); // it follows 1:1
  await page.reload();
  await expect(grip(page)).toBeVisible();
  expect(Math.abs((await size(page, isMobile)) - first - 60)).toBeLessThanOrEqual(1);

  // As small as it goes, what the user needs stays on the screen.
  await drag(page, isMobile, -2000);
  expect(await size(page, isMobile)).toBeLessThan(first);
  await expect(page.getByRole("button", { name: "Send" })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("link", { name: "Profile" })).toBeInViewport({ ratio: 1 });
  expect((await page.locator("main > div").boundingBox())!.height).toBeGreaterThanOrEqual(64);

  // A press with no drag: the largest size, then the size of the design.
  await grip(page).click({ position: { x: 12, y: 24 } });
  const largest = await size(page, isMobile);
  if (isMobile) expect(largest).toBe(await height(page));
  else expect(largest).toBeGreaterThan(first + 60);
  await grip(page).click({ position: { x: 12, y: 24 } });
  expect(await size(page, isMobile)).toBe(first);
});

test("the keys over the grip still work", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Profile" }).click();
  await expect(page.getByRole("link", { name: "Back" })).toBeVisible();
});

test("on a phone the conversation gets the most room", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 664 }); // a phone with the bars of its browser
  await page.goto("/");
  await page.getByRole("textbox").fill("Delhi to Goa in January for 3 nights, flight and hotel");
  await page.keyboard.press("Enter");
  await expect(page.getByText(/^This plan meets/).first()).toBeVisible();
  const chat = (await page.locator("main > div").boundingBox())!;
  expect(chat.height).toBeGreaterThan((await height(page)) * 0.4); // it was 31%
});
