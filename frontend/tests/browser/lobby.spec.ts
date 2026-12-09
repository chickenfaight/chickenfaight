import { test, expect, type BrowserContext } from "@playwright/test";
import { account, backend, chooseSide, cleanupAccounts, modelId, submit } from "./helpers";

test.afterEach(cleanupAccounts);

async function befriend(first: BrowserContext, second: BrowserContext, secondId: string, firstId: string) {
  expect((await first.request.put(`${backend}/v1/friends/requests/${secondId}`)).ok()).toBe(true);
  expect((await second.request.put(`${backend}/v1/friends/requests/${firstId}`)).ok()).toBe(true);
}

test("friends join a custom lobby, chat, debate unranked and a spectator watches", async ({ browser, page, context }) => {
  test.setTimeout(60000); // three browsers and a whole match
  const host = await account(context);
  const guestContext = await browser.newContext();
  const watcherContext = await browser.newContext();
  try {
    const guest = await account(guestContext);
    const watcher = await account(watcherContext);
    await befriend(context, guestContext, guest.id, host.id);
    await befriend(context, watcherContext, watcher.id, host.id);
    const guestPage = await guestContext.newPage();
    const watcherPage = await watcherContext.newPage();
    // Friends must be online for the host to invite them.
    await guestPage.goto("/");
    await watcherPage.goto("/");

    await page.goto("/lobby");
    await page.getByRole("button", { name: "Create a lobby", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Custom lobby", level: 1 })).toBeVisible();
    const invites = page.getByRole("region", { name: "Invite friends" });
    for (const friend of [guest, watcher]) {
      const row = invites.getByRole("listitem").filter({ hasText: friend.username });
      await row.getByRole("button", { name: "Invite", exact: true }).click();
      await expect(row.getByText("Invited", { exact: true })).toBeVisible();
    }
    for (const friend of [guestPage, watcherPage]) {
      await friend.getByRole("region", { name: "Lobby invites" }).getByRole("button", { name: "Join lobby", exact: true }).click();
      await expect(friend).toHaveURL(/\/lobby$/);
    }
    await expect(page.getByRole("region", { name: /In the lobby/ })).toContainText("3 of 8");

    await guestPage.getByLabel("Message", { exact: true }).fill("Ready when you are");
    await guestPage.getByRole("button", { name: "Send", exact: true }).click();
    for (const member of [page, guestPage, watcherPage]) {
      await expect(member.getByRole("log", { name: "Lobby messages" })).toContainText("Ready when you are");
    }

    const seats = page.getByRole("combobox", { name: "Seat", exact: true });
    await seats.nth(0).press("Home");
    await expect(page.getByRole("option", { name: "Nobody", exact: true })).toHaveAttribute("aria-selected", "true");
    await page.getByRole("option", { name: host.username, exact: true }).click();
    await seats.nth(1).click();
    await page.getByRole("option", { name: guest.username, exact: true }).click();
    for (const player of [page, guestPage]) {
      const choice = player.getByRole("combobox", { name: "Your model", exact: true });
      await choice.click();
      const provided = player.getByRole("group", { name: "Provided models" });
      await provided.getByRole("option").and(provided.locator(`[data-value="cloud:${modelId}"]`)).click();
      await expect(choice).toHaveAttribute("data-value", `cloud:${modelId}`);
    }
    await expect(page.getByText("Not picked yet")).toHaveCount(0);
    await page.getByRole("button", { name: "Start debate", exact: true }).click();

    await Promise.all([page, guestPage, watcherPage].map(member => expect(member).toHaveURL(/\/match\//)));
    await expect(watcherPage.getByRole("heading", { name: "The players are picking sides", level: 1 })).toBeVisible();
    await chooseSide(page, "Pro");
    await expect(guestPage.getByRole("heading", { name: "Your side · Con", level: 1 })).toBeVisible();
    await Promise.all([submit(page, "Host prompt"), submit(guestPage, "Guest prompt")]);
    for (const member of [page, guestPage]) await expect(member.getByRole("heading", { name: /why the judge/i })).toBeVisible();
    await expect(watcherPage.getByText("Pro won.", { exact: true })).toBeVisible();
    await expect(watcherPage.locator("textarea")).toHaveCount(0);
    await expect(page.getByText("Custom debates don’t change Elo.", { exact: true })).toBeVisible();

    const history = await (await context.request.get(`${backend}/v1/users/${host.id}/matches`)).json();
    expect(history.items).toHaveLength(1);
    expect(history.items[0].custom).toBe(true);
    const stats = await (await context.request.get(`${backend}/v1/users/me/arena-stats`)).json();
    expect(stats.debates_played).toBe(0);

    await page.getByRole("link", { name: "Back to lobby" }).click();
    await expect(page.getByRole("heading", { name: "Custom lobby", level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: "Start debate", exact: true })).toHaveAttribute("aria-disabled", "false");
  } finally {
    await guestContext.close();
    await watcherContext.close();
  }
});
