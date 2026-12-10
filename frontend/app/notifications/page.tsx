import type { Metadata } from "next";
import { redirect } from "next/navigation";
import AppShell from "../components/app-shell";
import NotificationList from "../components/notification-list";
import PageHeader from "../components/page-header";
import SiteHeader from "../components/site-header";
import { serverSession } from "../lib/server-session";

export const metadata: Metadata = {
  title: "Notifications · Chicken fAIght",
  description: "Results of the challenges you posted.",
};

export default async function NotificationsPage() {
  if (await serverSession() === "out") redirect("/login");
  return (
    <AppShell header={<SiteHeader />} scrollContent>
      <main aria-labelledby="notifications-title" className="mx-auto w-full max-w-[1000px] flex-1 px-gutter py-8 xl:py-10">
        <PageHeader id="notifications-title" eyebrow="While you were away" title="Notifications" description="Results of the challenges you posted. Only you can see these." />
        <NotificationList />
      </main>
    </AppShell>
  );
}
