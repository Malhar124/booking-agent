import { expect, test, type Page } from "@playwright/test";

test.use({ baseURL: "http://127.0.0.1:5176" });

/** A page at the address of Google. A press there is a link from another site, as in real life: this
 * shows that the browser keeps and sends the cookies. */
async function standIn(page: Page, people: Record<string, string>) {
  await page.route(/^https?:\/\/(?!127\.0\.0\.1[:/])/, (route) => route.abort()); // no real network
  // Playwright does not see where a redirect goes. So the redirect becomes a page that goes there.
  await page.route("**/v1/agent/login/google", async (route) => {
    const response = await route.fetch({ maxRedirects: 0 });
    const { location, "set-cookie": cookie } = response.headers();
    const go = `<script>location.replace(${JSON.stringify(location)})</script>`;
    await route.fulfill({ headers: { "set-cookie": cookie! }, contentType: "text/html", body: go });
  });
  await page.route("https://accounts.google.com/**", (route) => {
    const asked = new URL(route.request().url()).searchParams;
    const back = (more: Record<string, string>) =>
      `${asked.get("redirect_uri")}?${new URLSearchParams({ state: asked.get("state")!, ...more })}`.replace(
        /&/g,
        "&amp;",
      );
    const keys = Object.entries(people).map(([sub, email]) => {
      const code = JSON.stringify({ nonce: asked.get("nonce"), sub, email });
      return `<p><a href="${back({ code })}">${email}</a></p>`;
    });
    return route.fulfill({
      contentType: "text/html",
      body: `<h1>Google</h1>${keys.join("")}<a href="${back({ error: "access_denied" })}">Cancel</a>`,
    });
  });
}

test("each Google account has its own trips", async ({ page, context }, { project }) => {
  const [ann, bob] = [`ann.${project.name}@example.com`, `bob.${project.name}@example.com`];
  await standIn(page, { [`${project.name}1`]: ann, [`${project.name}2`]: bob });
  const google = page.getByRole("link", { name: "Continue with Google" });

  await page.goto("/");
  await google.click();
  await page.getByRole("link", { name: "Cancel" }).click();
  await expect(page.getByRole("alert")).toHaveText("You are not logged in. Try again.");

  await google.click();
  await page.getByRole("link", { name: ann }).click();
  await expect(page.getByRole("heading", { name: "Where to?" })).toBeVisible();
  expect(new URL(page.url()).pathname + new URL(page.url()).search).toBe("/");
  const cookies = await context.cookies();
  expect(cookies.map((c) => [c.name, c.httpOnly, c.sameSite])).toEqual([["desk", true, "Strict"]]);

  await page.getByRole("textbox", { name: "Message" }).fill("Delhi to Goa in January for 3 nights");
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "New trip" }).waitFor();
  await page.reload(); // the browser is still logged in
  await page.getByRole("link", { name: "Profile" }).click();
  await expect(page.getByText(`Logged in as ${ann}`)).toBeVisible();
  await expect(page.getByRole("list", { name: "Today" }).getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Log out", exact: true }).click();

  await google.click();
  await page.getByRole("link", { name: bob }).click();
  await page.getByRole("link", { name: "Profile" }).click();
  await expect(page.getByText(`Logged in as ${bob}`)).toBeVisible();
  await expect(page.getByText(/^No chats yet/)).toBeVisible();
});
