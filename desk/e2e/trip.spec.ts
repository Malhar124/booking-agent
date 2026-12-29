import { expect, test } from "@playwright/test";

const ASK = "Delhi to Goa, 2 people, 3 nights in January, under ₹45,000 total, hotel near the beach";

test("a sentence gives a plan, and a new visit finds the trip again", async ({ page, isMobile }) => {
  const errors: string[] = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(e.message));
  const plan = page.getByText(/^This plan meets/).first();

  await page.goto("/");
  await page.getByRole("textbox").fill(ASK);
  await page.keyboard.press("Enter");
  // The profile lies over the chat: the search goes on, and its plan is there on the way back.
  await page.getByRole("link", { name: "Profile" }).click();
  await expect(page.getByRole("list", { name: "Today" }).getByText(ASK).first()).toBeVisible();
  await page.getByRole("link", { name: "Back" }).click();
  await expect(plan).toBeVisible();
  const total = await page
    .locator("p", { hasText: /^Total/ })
    .first()
    .textContent();
  expect(Number(total?.match(/₹([\d,]+)$/)?.[1]?.replaceAll(",", ""))).toBeLessThanOrEqual(45_000);

  // The design (ADR-024), as the browser draws it: the tests of the classes cannot see it.
  const drawn = await page.evaluate(() => {
    const box = (e: Element) => e.getBoundingClientRect();
    const left = (css: string) => [...document.querySelectorAll(css)].map((e) => Math.round(box(e).left));
    return {
      edges: new Set(left("h1, h2, label[for=message], form > div, main summary, main ol > li")).size,
      dots: [...document.querySelectorAll("ul .rounded-full")].map(
        (e) => Math.round(box(e).width - box(e).height) || 0,
      ),
    };
  });
  expect(drawn.edges).toBe(1); // one left edge
  expect(new Set(drawn.dots)).toEqual(new Set([0])); // and round dots

  // A new tab knows nothing of the trip: the list on the first screen leads back to it.
  await page.evaluate(() => sessionStorage.clear());
  await page.goto("/");
  if (!isMobile) {
    const map = page.getByRole("img", { name: /^Map/ });
    await page.getByRole("list", { name: "Examples" }).getByRole("button").first().hover();
    await expect(map).toHaveAccessibleName("Map: Delhi to Goa");
    await page.getByRole("heading", { name: "Where to?" }).hover();
    await expect(map).toHaveAccessibleName("Map of the world");
  }
  await page.getByRole("list", { name: "Your trips" }).getByRole("button").first().click();
  await expect(plan).toBeVisible();

  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(0); // no sideways scroll
  expect(errors).toEqual([]);
});
