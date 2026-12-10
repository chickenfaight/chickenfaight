import { expect, test } from "@playwright/test";
import { account, cleanupAccounts } from "./helpers";

test.afterEach(cleanupAccounts);

test("custom lobby membership blocks matchmaking until the player leaves", async ({ page, context }) => {
  await account(context);
  await page.goto("/");
  const findMatch = page.getByRole("button", { name: "Find match", exact: true });
  const restriction = "Leave your custom lobby before joining a queue.";
  const notice = page.getByRole("status").filter({ hasText: restriction });
  await expect(findMatch).toBeEnabled();

  const lobbyPage = await context.newPage();
  await lobbyPage.goto("/lobby");
  await lobbyPage.getByRole("button", { name: "Create a lobby", exact: true }).click();
  const leaveLobby = lobbyPage.getByRole("button", { name: "Leave lobby", exact: true });
  await expect(leaveLobby).toBeVisible();

  await expect(notice).toBeVisible();
  await expect(findMatch).toBeDisabled();
  await expect(findMatch).toHaveAccessibleDescription(restriction);
  await expect(notice.getByRole("link", { name: "custom lobby" })).toHaveAttribute("href", "/lobby");
  await findMatch.press("Enter");
  await expect(findMatch).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "You’re in a custom lobby" })).toHaveCount(0);

  await page.goto("/challenge");
  await expect(notice).toBeVisible();
  await expect(findMatch).toBeDisabled();

  await leaveLobby.click();
  await expect(notice).toHaveCount(0);
  await expect(findMatch).toBeEnabled();
});
