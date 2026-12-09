import type { Metadata } from "next";
import { redirect } from "next/navigation";
import AppShell from "../components/app-shell";
import CustomLobby from "../components/custom-lobby";
import SiteHeader from "../components/site-header";
import { serverSession } from "../lib/server-session";

export const metadata: Metadata = {
  title: "Custom lobby · Chicken fAIght",
  description: "Play unranked debates with your friends.",
};

export default async function LobbyPage() {
  if (await serverSession() === "out") redirect("/login");

  return (
    <AppShell header={<SiteHeader />}>
      <CustomLobby />
    </AppShell>
  );
}
