// Saved OpenAI-compatible endpoints (BYOK): limits mirrored from the server, and setup presets.
export const MAX_ENDPOINTS = 10;
// Starting points for well-known providers: they fill the base URL. Any OpenAI-compatible URL works.
export const PROVIDERS = [
  { name: "OpenRouter", url: "https://openrouter.ai/api/v1", model: "meta-llama/llama-3.3-70b-instruct" },
  { name: "OpenAI", url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { name: "Groq", url: "https://api.groq.com/openai/v1", model: "llama-3.3-70b-versatile" },
  { name: "Together AI", url: "https://api.together.xyz/v1", model: "meta-llama/Llama-3.3-70B-Instruct-Turbo" },
  { name: "Mistral", url: "https://api.mistral.ai/v1", model: "mistral-small-latest" },
] as const;

