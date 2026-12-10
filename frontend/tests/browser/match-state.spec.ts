import { test, expect, type WebSocketRoute } from "@playwright/test";
import { cleanupAccounts, account, submit } from "./helpers";

test.afterEach(cleanupAccounts);

const matchId = "33333333-3333-4333-8333-333333333333";
const initial = { type: "MATCH_STATE", payload: { model_display_name: "Controlled model", topic: { category: "T", topic: "Controlled topic", pro_position: "P", con_position: "C" }, you: "pro", deadline: new Date(Date.now() + 120000).toISOString(), challenge: null } };
const result = { type: "MATCH_RESULT", payload: { winner: "pro", reason: "Saved result", status: "completed", end_reason: "judged", turns: [{ side: "pro", phase: "opening", content: "literal" }, { side: "con", phase: "opening", content: "other" }] } };

test("the side chooser is keyboard accessible on a phone and reveals the opponent before prompting", async ({ page, context }) => {
  const me = await account(context);
  await page.setViewportSize({ width: 320, height: 780 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const now = new Date("2026-11-17T12:00:00Z");
  await page.clock.setFixedTime(now);
  const topic = { ...initial.payload.topic, pro_position: "Transit should be free so everyone can get to work, school, and essential services.", con_position: "Fares help keep public transit reliable and sustainable." };
  const opponent = { id: "other", tag: "challenger", username: "Challenger", avatar_url: null };
  const participants = [{ user_id: me.id, user: null, elo: 1000 }, { user_id: opponent.id, user: opponent, elo: 1100 }];
  const selection = { type: "SIDE_SELECTION_OPEN", payload: {
    match_id: matchId, model_display_name: initial.payload.model_display_name, topic,
    deadline: new Date(now.getTime() + 15000).toISOString(),
  } };
  const received: { type: string; payload: unknown }[] = [];
  let socket: WebSocketRoute;
  await page.routeWebSocket("**/v1/game/**", ws => {
    socket = ws;
    ws.onMessage(message => received.push(JSON.parse(String(message))));
  });
  await page.goto(`/match/${matchId}`);
  const choose = page.getByRole("heading", { name: "Choose your side" });
  const editor = page.getByRole("textbox", { name: "Give your AI a strategy" });
  await expect.poll(() => received).toEqual([{ type: "JOIN", payload: { protocol_version: 1 } }]);
  await expect(choose).toHaveCount(0);
  await expect(editor).toHaveCount(0);
  socket!.send(JSON.stringify(selection));
  await expect(choose).toBeVisible();
  await expect(page.getByText("Challenger", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: topic.topic })).toBeVisible();
  await expect(page.getByText(topic.pro_position)).toBeVisible();
  await expect(page.getByText(topic.con_position)).toBeVisible();
  await expect(page.getByRole("timer", { name: "Time remaining to choose" })).toHaveText("00:15");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  const pickPro = page.getByRole("button", { name: /^Pro /i });
  await expect(pickPro).toBeInViewport({ ratio: 1 });
  await expect(pickPro).toHaveAccessibleName(new RegExp(topic.pro_position));
  await expect(page.getByRole("button", { name: /^Con /i })).toBeInViewport({ ratio: 1 });
  await pickPro.press("Enter");
  await expect(page.getByRole("status").filter({ hasText: "Locking in your side" })).toBeVisible();
  await pickPro.press("Enter");
  await expect.poll(() => received.slice(1)).toEqual([{ type: "CHOOSE_SIDE", payload: { side: "pro" } }]);
  await expect(editor).toHaveCount(0);

  // The other player chose first. Reveal both players before the server opens prompting.
  const matchup = {
    ...initial.payload, topic, you: "con",
    participants: [{ ...participants[0], side: "con" }, { ...participants[1], side: "pro" }],
  };
  socket!.send(JSON.stringify({ type: "MATCH_INTRO", payload: { ...matchup, deadline: null } }));
  const reveal = page.getByRole("heading", { name: "Your side · Con", level: 1 });
  await expect(reveal).toBeFocused();
  await expect(reveal).toHaveAccessibleDescription(topic.con_position);
  await expect(page.getByText(topic.con_position, { exact: true })).toBeVisible();
  await expect(page.getByText(topic.pro_position, { exact: true })).toHaveCount(0);
  await expect(page.getByText("Challenger", { exact: true })).toBeVisible();
  await expect(editor).toHaveCount(0);
  await expect(page.getByRole("timer")).toHaveCount(0);
  socket!.send(JSON.stringify({ type: "MATCH_STATE", payload: { ...matchup, deadline: new Date(now.getTime() + 120000).toISOString() } }));
  await expect(choose).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Your side · Con", level: 2 })).toBeFocused();
  await expect(editor).toBeVisible();
  await expect(page.getByRole("timer", { name: "Time remaining to submit" })).toHaveText("02:00");
  const timer = page.getByRole("timer", { name: "Time remaining to submit" });
  await editor.fill("Keep the argument concrete.");
  const shortenedDeadline = new Date(now.getTime() + 60000).toISOString();
  socket!.send(JSON.stringify({ type: "PLAYER_READY", payload: { side: "pro", deadline: shortenedDeadline } }));
  await expect(page.getByRole("banner").getByRole("status")).toHaveText("Your opponent has submitted their prompt.");
  await expect(timer).toHaveText("01:00");
  await expect(timer).toHaveClass(/text-gold/);
  await expect(editor).toBeFocused();
  await expect(editor).toHaveValue("Keep the argument concrete.");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
});

test("one socket in Strict Mode, rejected prompts can retry, heartbeat echoes, result survives closure", async ({ page, context }) => {
  await account(context);
  let socket: WebSocketRoute;
  let opened = 0;
  const received: { type: string; payload: unknown }[] = [];
  await page.routeWebSocket("**/v1/game/**", ws => {
    opened++;
    socket = ws;
    ws.onMessage(message => { received.push(JSON.parse(String(message))); });
    ws.send(JSON.stringify(initial));
  });
  await page.goto(`/match/${matchId}`);
  const editor = page.getByRole("textbox", { name: "Give your AI a strategy" });
  const submitButton = page.getByRole("button", { name: "Submit prompt" });
  await editor.fill("Use concrete evidence.");
  await submitButton.press("Enter");
  await expect(page.getByRole("heading", { name: "Prompt submitted", level: 2 })).toBeFocused();
  await expect.poll(() => received.filter(m => m.type === "SUBMIT_PROMPT").length).toBe(1);
  socket!.send(JSON.stringify({ type: "ERROR", payload: { code: "PROMPT_BREAKS_CHALLENGE", message: "Edit and retry" } }));
  await expect(editor).toBeFocused();
  await expect(editor).toHaveValue("Use concrete evidence.");
  await expect(editor).toHaveAccessibleDescription(/Edit and retry/);
  await submit(page, "Revised strategy");
  await expect.poll(() => received.filter(m => m.type === "SUBMIT_PROMPT").length).toBe(2);
  const heartbeat = { type: "HEARTBEAT", payload: { ts: 12345 } };
  socket!.send(JSON.stringify(heartbeat));
  await expect.poll(() => received.some(m => JSON.stringify(m) === JSON.stringify(heartbeat))).toBe(true);
  // While models write, both sides show progress and no text.
  socket!.send(JSON.stringify({ type: "TURN_PROGRESS", payload: { side: "con", phase: "opening", chars: 40, done: false } }));
  socket!.send(JSON.stringify({ type: "TURN_PROGRESS", payload: { side: "pro", phase: "opening", chars: 90, done: true } }));
  await expect(page.getByText("Done. Waiting to reveal…", { exact: true })).toBeVisible();
  await expect(page.getByText("Writing…", { exact: true })).toBeVisible();
  // Both openings appear together, as plain text.
  // The responses are written during the pause; their progress shows only once it's over.
  socket!.send(JSON.stringify({ type: "TURN_PROGRESS", payload: { side: "pro", phase: "rebuttal", chars: 10, done: false } }));
  socket!.send(JSON.stringify({ type: "ROUND_REVEAL", payload: { phase: "opening", turns: { pro: "**literal** <script>window.bad=true</script>", con: "Fares keep buses running." }, deadline: new Date(Date.now() + 4000).toISOString() } }));
  await expect(page.getByText("**literal** <script>window.bad=true</script>", { exact: true })).toBeVisible();
  await expect(page.getByText("Fares keep buses running.", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => "bad" in window)).toBe(false);
  await expect(page.getByRole("banner").getByRole("status")).toHaveText("Opening statements");
  await expect(page.getByRole("button", { name: /ready/i })).toHaveCount(0);
  // The pause ends before the responses are ready: response time shows their progress.
  await expect(page.getByRole("banner").getByRole("status")).toHaveText("Response time", { timeout: 10000 });
  await expect(page.getByText("Writing…", { exact: true })).toBeVisible();
  socket!.send(JSON.stringify({ type: "ROUND_REVEAL", payload: { phase: "rebuttal", turns: { pro: "Access beats fares.", con: "Someone has to pay." }, deadline: new Date(Date.now() + 15000).toISOString() } }));
  await expect(page.getByText("Someone has to pay.", { exact: true })).toBeVisible();
  socket!.send(JSON.stringify({ type: "JUDGING", payload: {} }));
  await expect(page.getByText("The judge is deciding…", { exact: true })).toBeVisible();
  socket!.send(JSON.stringify(result));
  await expect(page.getByText("Saved result", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "You won." })).toBeFocused();
  await socket!.close();
  await expect(page.getByText("Saved result", { exact: true })).toBeVisible();
  expect(opened).toBe(1);
});

test("malformed socket updates show an actionable error", async ({ page, context }) => {
  await account(context);
  await page.routeWebSocket("**/v1/game/**", ws => ws.send("not JSON"));
  await page.goto(`/match/${matchId}`);
  await expect(page.locator("p[role=alert]")).toContainText(/debate update|connection was lost/);
  await expect(page.getByRole("link", { name: "Back to lobby", exact: true })).toBeVisible();
});

test("a phone can reach the timed prompt controls and see judging while reading the debate", async ({ page, context }) => {
  await account(context);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  let socket: WebSocketRoute;
  await page.routeWebSocket("**/v1/game/**", ws => {
    socket = ws;
    ws.send(JSON.stringify({ ...initial, payload: {
      ...initial.payload,
      topic: { category: "Cities", topic: "Should public transit be free for every passenger in a large city?", pro_position: "Everyone should be able to use public transit regardless of their ability to pay the fare.", con_position: "Cities need fares to maintain their transit systems." },
      challenge: { title: "Keep it short", description: "Write a strategy with 120 characters or fewer.", max_chars: 120 },
    } }));
  });
  await page.goto(`/match/${matchId}`);
  const editor = page.getByRole("textbox", { name: "Give your AI a strategy" });
  await expect(page.getByRole("heading", { name: /^Your side/, level: 1 })).toHaveCount(0);
  await expect(editor).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("timer")).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("button", { name: "Submit prompt" })).toBeInViewport({ ratio: 1 });
  await expect(editor).toHaveAccessibleDescription(/Write a strategy with 120 characters or fewer/);
  await submit(page);
  const argument = "A full-length argument about public transit that uses every one of its characters to make the case for free fares in big cities today.";
  socket!.send(JSON.stringify({ type: "ROUND_REVEAL", payload: { phase: "opening", turns: { pro: argument, con: argument.toUpperCase() }, deadline: new Date(Date.now() + 15000).toISOString() } }));
  socket!.send(JSON.stringify({ type: "ROUND_REVEAL", payload: { phase: "rebuttal", turns: { pro: argument.replace("full", "long"), con: argument.replace("full", "wide") }, deadline: new Date(Date.now() + 15000).toISOString() } }));
  await expect(page.getByText(argument, { exact: true })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(200);
  socket!.send(JSON.stringify({ type: "JUDGING", payload: {} }));
  const phase = page.getByRole("banner").getByRole("status");
  await expect(phase).toHaveText("The judge is deciding…");
  await expect(phase).toBeInViewport({ ratio: 1 });
  expect(await page.evaluate(() => scrollY)).toBeGreaterThan(200);
});

test("a no-show outcome is visible before either side or topic is announced", async ({ page, context }) => {
  await account(context);
  await page.routeWebSocket("**/v1/game/**", ws => ws.send(JSON.stringify({ ...result, payload: {
    ...result.payload, winner: "con", status: "forfeited", end_reason: "no_show", reason: "The opponent did not join in time.",
  } })));
  await page.goto(`/match/${matchId}`);
  await expect(page.getByRole("heading", { name: "You won.", level: 1 })).toBeFocused();
  await expect(page.getByText("The opponent did not join in time.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to lobby", exact: true })).toBeVisible();
});

test("a server-confirmed deadline keeps the draft available to copy", async ({ page, context }) => {
  await account(context);
  await page.routeWebSocket("**/v1/game/**", ws => {
    ws.send(JSON.stringify(initial));
    ws.onMessage(message => {
      if (JSON.parse(String(message)).type === "SUBMIT_PROMPT") {
        ws.send(JSON.stringify({ type: "ERROR", payload: { code: "PROMPT_DEADLINE_PASSED", message: "The prompt window has closed." } }));
      }
    });
  });
  await page.goto(`/match/${matchId}`);
  await submit(page);
  await expect(page.getByRole("banner").getByRole("status")).toHaveText("Prompt window closed");
  const editor = page.getByRole("textbox", { name: "Give your AI a strategy" });
  await expect(editor).toBeFocused();
  await expect(editor).toHaveValue("Use concrete evidence.");
  await expect(editor).not.toBeEditable();
  await expect(page.getByRole("button", { name: "Submit prompt" })).toBeDisabled();
});

test("leaving resigns once and navigates after the result", async ({ page, context }) => {
  await account(context);
  await page.setViewportSize({ width: 320, height: 780 });
  let resignations = 0;
  await page.routeWebSocket("**/v1/game/**", ws => {
    ws.send(JSON.stringify(initial));
    ws.onMessage(message => {
      if (JSON.parse(String(message)).type === "RESIGN") {
        resignations++;
        ws.send(JSON.stringify({ ...result, payload: { ...result.payload, winner: "con", status: "forfeited", end_reason: "resigned" } }));
      }
    });
  });
  await page.goto(`/match/${matchId}`);
  await expect(page.locator("textarea")).toBeVisible();
  const leave = page.getByRole("button", { name: "Leave debate…" });
  await leave.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Leave and forfeit?" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAccessibleDescription(/counts as a loss.*lose Elo.*opponent will win/);
  await expect(dialog.getByRole("button", { name: "Forfeit and leave" })).toBeInViewport({ ratio: 1 });
  await page.keyboard.press("Escape");
  // The native dialog restores focus before React handles its close event.
  await expect(page.locator("dialog form")).toHaveCount(0);
  await expect(leave).toBeFocused();
  await leave.press("Enter");
  await page.getByRole("button", { name: "Forfeit and leave", exact: true }).click();
  await expect(page).toHaveURL("/");
  expect(resignations).toBe(1);
});

test("a leave dialog changes when judging starts and the lobby waits for the result", async ({ page, context }) => {
  await account(context);
  let ended = false;
  let socket: WebSocketRoute;
  const received: string[] = [];
  await page.route("**/v1/match/status", route => route.fulfill({ json: ended
    ? { status: "none" }
    : { status: "matched", match_id: matchId } }));
  await page.routeWebSocket("**/v1/game/**", ws => {
    socket = ws;
    ws.onMessage(message => received.push(JSON.parse(String(message)).type));
    ws.send(JSON.stringify(initial));
  });
  await page.goto(`/match/${matchId}`);
  await submit(page);
  socket!.send(JSON.stringify({ type: "TURN_PROGRESS", payload: { side: "pro", phase: "opening", chars: 50, done: true } }));
  await expect(page.getByRole("banner").getByRole("status")).toHaveText("The models are writing…");
  await page.getByRole("button", { name: "Leave debate…" }).click();
  await expect(page.getByRole("dialog", { name: "Leave and forfeit?" })).toBeVisible();
  socket!.send(JSON.stringify({ type: "JUDGING", payload: {} }));
  const dialog = page.getByRole("dialog", { name: "Leave before the verdict?" });
  await expect(dialog).toHaveAccessibleDescription(/verdict and any rewards will appear in debate history/);
  await expect(dialog.getByRole("button", { name: "Stay" })).toBeFocused();
  await dialog.getByRole("button", { name: "Leave debate", exact: true }).click();
  await expect(page).toHaveURL("/");
  await expect(page.getByText("Waiting for your previous debate to end…", { exact: true })).toBeVisible();
  expect(received).not.toContain("RESIGN");
  ended = true;
  await expect(page.getByRole("button", { name: "Find match", exact: true })).toBeEnabled();
});

test("judging that starts during a resignation request still lets the player leave", async ({ page, context }) => {
  await account(context);
  await page.routeWebSocket("**/v1/game/**", ws => {
    ws.onMessage(message => {
      if (JSON.parse(String(message)).type === "RESIGN") ws.send(JSON.stringify({ type: "JUDGING", payload: {} }));
    });
    ws.send(JSON.stringify(initial));
  });
  await page.goto(`/match/${matchId}`);
  await page.getByRole("button", { name: "Leave debate…" }).click();
  await page.getByRole("button", { name: "Forfeit and leave" }).click();
  await expect(page).toHaveURL("/");
});

test("a missed surrender confirmation offers retry or a way back after disconnect", async ({ page, context }) => {
  await account(context);
  await page.clock.install();
  let resignations = 0;
  await page.routeWebSocket("**/v1/game/**", ws => {
    ws.onMessage(message => {
      if (JSON.parse(String(message)).type === "RESIGN" && ++resignations === 2) void ws.close();
    });
    ws.send(JSON.stringify(initial));
  });
  await page.goto(`/match/${matchId}`);
  await page.getByRole("button", { name: "Leave debate…" }).click();
  const forfeit = page.getByRole("button", { name: "Forfeit and leave" });
  await forfeit.click();
  await expect.poll(() => resignations).toBe(1);
  await page.clock.fastForward(3001);
  await expect(page.getByRole("dialog").getByRole("alert")).toHaveText(/couldn’t confirm your forfeit.*try again/i);
  await expect(page).toHaveURL(`/match/${matchId}`);
  await forfeit.click();
  const disconnected = page.getByRole("dialog", { name: "Connection lost" });
  await expect(disconnected.getByRole("alert")).toHaveText(/couldn’t confirm your forfeit/i);
  await expect(page).toHaveURL(`/match/${matchId}`);
  await disconnected.getByRole("button", { name: "Back to lobby" }).click();
  await expect(page).toHaveURL("/");
});

test("unmount closes the socket and heartbeat silence becomes an error", async ({ page, context }) => {
  await account(context);
  await page.clock.install();
  let opened = 0;
  const closed = new Set<WebSocketRoute>();
  await page.routeWebSocket("**/v1/game/**", ws => {
    opened++;
    ws.onClose(() => { closed.add(ws); void ws.close(); });
    ws.send(JSON.stringify(initial));
  });
  await page.goto(`/match/${matchId}`);
  await expect(page.locator("textarea")).toBeVisible();
  await page.clock.fastForward(45001);
  await expect(page.locator("p[role=alert]")).toContainText("connection was lost");
  expect(closed.size).toBe(opened);
  await page.goto("/matches");
  expect(closed.size).toBe(opened);
});
