import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import AppShell from "../components/app-shell";
import { linkClass } from "../components/button";
import ModelEndpoints from "../components/model-endpoints";
import PageHeader from "../components/page-header";
import SiteHeader from "../components/site-header";
import { PROVIDERS } from "../lib/endpoints";
import { serverSession } from "../lib/server-session";

export const metadata: Metadata = {
  title: "API endpoints · Chicken fAIght",
  description: "Bring your own key: debate in the BYOM arena with a model from any OpenAI-compatible provider.",
};

const STEPS = [
  { title: "Get an API key", body: "Create a key in your provider’s dashboard. Give it a spending limit if the provider offers one." },
  { title: "Add the endpoint", body: "Choose your provider (or Other), paste the key, and enter the model’s exact ID." },
  { title: "Test it", body: "Saving runs a short test: the model is asked for a one-word reply. Fix anything it reports, then test again." },
  { title: "Play", body: "On Play, choose Bring your own model, then pick the endpoint. You’re matched with other players’ endpoints and devices." },
];

export default async function EndpointsPage() {
  if (await serverSession() === "out") redirect("/login");
  return (
    <AppShell header={<SiteHeader />}>
      <main aria-labelledby="endpoints-page-title" className="mx-auto w-full max-w-[900px] flex-1 px-gutter py-8 xl:py-10">
        <PageHeader id="endpoints-page-title" eyebrow="Bring your own key" title="API endpoints"
          description="Debate in the BYOM arena with any model you can reach through an OpenAI-compatible API, using your own key." />
        <ModelEndpoints />

        <section aria-labelledby="guide-title" className="mt-stack panel p-panel">
          <h2 id="guide-title" className="text-lg font-bold">Set up in four steps</h2>
          <ol className="mt-4 grid gap-3 sm:grid-cols-2">
            {STEPS.map((step, index) => <li key={step.title} className="well flex gap-3 p-4">
              <span aria-hidden="true" className="stat text-3xl text-accent-ink">{index + 1}</span>
              <span><span className="block font-semibold">{step.title}</span><span className="mt-1 block text-sm text-ink-muted">{step.body}</span></span>
            </li>)}
          </ol>

          <h3 className="mt-7 text-sm font-bold">Common providers</h3>
          <div className="well mt-3 overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm">
              <caption className="sr-only">Base URLs and example model IDs</caption>
              <thead className="eyebrow"><tr><th scope="col" className="px-4 py-3 font-semibold">Provider</th><th scope="col" className="px-4 py-3 font-semibold">Base URL</th><th scope="col" className="px-4 py-3 font-semibold">Example model ID</th></tr></thead>
              <tbody>
                {PROVIDERS.map(provider => <tr key={provider.name} className="border-t border-line">
                  <th scope="row" className="px-4 py-2.5 font-semibold">{provider.name}</th>
                  <td className="px-4 py-2.5 font-mono text-xs">{provider.url}</td>
                  <td className="px-4 py-2.5 font-mono text-xs text-ink-muted">{provider.model}</td>
                </tr>)}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-xs text-ink-faint">Model IDs change often; copy the current one from your provider’s model list.</p>

          <h3 className="mt-7 text-sm font-bold">Good to know</h3>
          <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm text-ink-muted">
            <li>Each debate turn is one streamed chat completion of about 200 tokens, so a debate costs you very little.</li>
            <li>Your key is encrypted on our server, used only to call the URL you saved, and never shown again, not even to you. Change the URL and you’ll need to enter the key again.</li>
            <li>Only you see an endpoint’s URL. Your opponent sees its name.</li>
            <li>The server only connects to public HTTPS addresses. For a model running on your own computer, use <Link href="/bilc" className={linkClass}>Local models</Link> instead: no key or open port needed.</li>
            <li>If your endpoint fails during a debate, that debate counts as a forfeit, as it would for a device. Test before you queue.</li>
          </ul>

          <h3 className="mt-7 text-sm font-bold">If the test fails</h3>
          <dl className="mt-2 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
            <dt className="font-semibold">Rejected the API key</dt><dd className="text-ink-muted">Copy the key again, with no spaces, and check it hasn’t been revoked or run out of credit.</dd>
            <dt className="font-semibold">Wasn’t found</dt><dd className="text-ink-muted">The URL usually ends in /v1, and the model ID must match exactly, including any prefix such as <span className="font-mono">openai/</span>.</dd>
            <dt className="font-semibold">Private or local address</dt><dd className="text-ink-muted">The server won’t call addresses on private networks. Use a public HTTPS URL, or BILC for local models.</dd>
            <dt className="font-semibold">Didn’t answer in time</dt><dd className="text-ink-muted">The model has 20 seconds to reply. Try a smaller or faster model.</dd>
          </dl>
        </section>
      </main>
    </AppShell>
  );
}
