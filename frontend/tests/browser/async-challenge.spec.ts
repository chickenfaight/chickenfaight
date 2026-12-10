import { test, expect } from "@playwright/test";
import { account, chooseSide, cleanupAccounts, join, submit } from "./helpers";

test.afterEach(cleanupAccounts);

// The e2e server offers a challenge after 5 s in the queue and gives a lone player one after 1 s.
test("a player posts a challenge, another answers it, and the poster is notified", async ({ browser, page, context }) => {
  test.setTimeout(60000);
  await account(context);
  const otherContext = await browser.newContext();
  try {
    const other = await otherContext.newPage();
    await account(otherContext);

    await join(page);
    const post = page.getByRole("button", { name: "Post a challenge", exact: true });
    await expect(post).toBeVisible({ timeout: 15000 });
    await post.click();
    await expect(page).toHaveURL(/\/match\//);
    await chooseSide(page, "Con");
    await expect(page.getByText(/Your challenge waits up to 12 hours/)).toBeVisible();
    await submit(page, "PRIVATE-POSTED-PROMPT");
    await expect(page.getByRole("heading", { name: "Challenge posted", level: 1 })).toBeVisible();

    await page.goto("/");
    const card = page.getByRole("region", { name: "Your posted challenge" });
    await expect(card).toContainText("Waiting for an opponent");
    await expect(card).toContainText("Should transit be free?");

    await join(other);
    await expect(other).toHaveURL(/\/match\//, { timeout: 15000 });
    await expect(other.getByText(/answering a posted challenge/)).toBeVisible();
    await expect(other.getByRole("heading", { name: "Your side · Pro", level: 2 })).toBeVisible();
    await submit(other, "PRIVATE-ANSWER");
    await expect(other.getByRole("heading", { name: /why the judge/i })).toBeVisible();
    await expect(other.getByText("PRIVATE-POSTED-PROMPT")).toHaveCount(0);

    await page.reload();
    await expect(page.getByRole("region", { name: "Your posted challenge" })).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: /^Notifications\s*, 1 unread notification$/ })).toBeVisible();
    await page.goto("/notifications");
    await expect(page.getByText(/^You (won|lost) a posted challenge$/)).toBeVisible();
    await page.getByRole("link", { name: /View debate/ }).click();
    await expect(page).toHaveURL(/\/matches\//);
    await expect(page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: "Notifications", exact: true })).toBeVisible();
  } finally {
    await otherContext.close();
  }
});
