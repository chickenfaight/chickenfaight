import Link from "next/link";
import type { ReactNode } from "react";
import { Wordmark } from "./site-header";

// Shared shell for /login and /signup: header, the game's pitch, and a card holding the form.
export default function AuthLayout({ eyebrow, heading, intro, children }: { eyebrow: string; heading: string; intro: ReactNode; children: ReactNode }) {
  return (
    <div className="flex min-h-svh flex-col bg-canvas font-sans text-ink">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line px-gutter xl:h-[76px]">
        <Link href="/" aria-label="chickenfAIght. home" className="rounded-control focus-ring"><Wordmark /></Link>
        <Link href="/" className="rounded-control text-right text-xs font-medium text-ink-muted transition-colors duration-(--duration-fast) hover:text-ink focus-ring">Back to the lobby</Link>
      </header>
      <main className="mx-auto flex w-full max-w-[1120px] flex-1 items-center px-gutter py-10">
        <div className="grid w-full min-w-0 items-center gap-12 md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:gap-20">
          <section aria-labelledby="arena-heading" className="min-w-0 animate-rise">
            <p className="eyebrow mb-5 text-accent-ink">The debate arena</p>
            <h1 id="arena-heading" className="headline text-6xl leading-[0.95]">Steer an AI through a <span className="text-accent">debate</span></h1>
            <p className="mt-6 max-w-sm text-sm leading-7 text-ink-muted">You write one prompt for your model. Two models argue opposite sides, and an AI judge picks the winner.</p>
            <ol className="mt-9 space-y-5">
              {[
                ["Write your prompt", "Give your AI its debating strategy."],
                ["Watch the feathers fly", "Two models argue opposite sides of the topic."],
                ["Let the judge decide", "An AI judge picks the winning argument."],
              ].map(([title, description], index) => (
                <li key={title} className="flex items-center gap-4"><span className="stat flex h-10 w-10 shrink-0 items-center justify-center rounded-control border border-line bg-surface text-lg text-accent-ink">0{index + 1}</span><div><p className="text-sm font-semibold">{title}</p><p className="mt-0.5 text-xs text-ink-faint">{description}</p></div></li>
              ))}
            </ol>
          </section>
          <section aria-labelledby="auth-heading" className="panel min-w-0 p-panel animate-rise [animation-delay:80ms] lg:p-10">
            <p className="eyebrow text-accent-ink">{eyebrow}</p>
            <h2 id="auth-heading" className="mt-3 text-3xl font-bold tracking-tight text-balance">{heading}</h2>
            <p className="mt-3 text-sm leading-6 text-ink-muted">{intro}</p>
            {children}
          </section>
        </div>
      </main>
      <footer className="flex shrink-0 flex-wrap items-center justify-between gap-x-6 gap-y-2 px-gutter py-5 text-xs text-ink-faint"><span>Chicken fAIght</span></footer>
    </div>
  );
}
