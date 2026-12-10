import type { Metadata } from "next";
import { Barlow_Condensed, Geist, Geist_Mono } from "next/font/google";
import NavigationFocus from "./components/navigation-focus";
import FriendRequestsProvider from "./components/providers/friend-requests-provider";
import NotificationsProvider from "./components/providers/notifications-provider";
import QueueProvider from "./components/providers/queue-provider";
import SessionProvider from "./components/providers/session-provider";
import SocialProvider from "./components/providers/social-provider";
import LobbyInvites from "./components/lobby-invites";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

// The display face: headlines, Elo, ranks, timers, and stats (with tabular numbers; see `stat` in globals.css).
const barlowCondensed = Barlow_Condensed({
  variable: "--font-barlow-condensed",
  subsets: ["latin"],
  weight: ["600", "700", "800"],
});

export const metadata: Metadata = {
  title: "Chicken fAIght · The debate arena",
  description: "A debate game: write one prompt, and an AI argues your side against another player's.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${barlowCondensed.variable} dark h-full antialiased`}
    >
      {/* Browser extensions (e.g. ColorZilla's cz-shortcut-listen) add attributes to <body> before React
          loads. This only ignores <body>'s own attributes; mismatches inside it still warn. */}
      <body className="flex min-h-full flex-col bg-canvas text-ink" suppressHydrationWarning>
        <SessionProvider>
          <FriendRequestsProvider>
            <NotificationsProvider>
              <QueueProvider>
                <SocialProvider>
                  <NavigationFocus />
                  {children}
                  <LobbyInvites />
                </SocialProvider>
              </QueueProvider>
            </NotificationsProvider>
          </FriendRequestsProvider>
        </SessionProvider>
      </body>
    </html>
  );
}
