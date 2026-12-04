# VERITAS

VERITAS is a fresh React/Express/TypeScript research workspace. It uses Framer Motion and a lightweight procedural canvas for the silk field. The landing screen is light-only; the research workspace and secondary pages are lazy loaded.

## Running the app

Use `pnpm dev` for development on the platform's configured `PORT`. The managed runtime declares this command under `runtime/dev-commands`. `pnpm check`, `pnpm test`, and `pnpm build` provide type, unit, and production-build checks. Serve the production bundle with `pnpm start` after building.

## Providers

The backend uses the current model catalog from `MANUS_API_URL` with the server-only `MANUS_API_KEY`. Available IDs are not assumed from memory, and temporarily unavailable entries are excluded. Managed AI usage is charged to the project owner's monthly AI allowance, then paid Webdev balance. Provider credentials must never be embedded in frontend bundles.

Research discovery uses public-source adapters. Source metadata and excerpts are not full-paper review, and the report must retain this distinction. The API does not fetch arbitrary user-supplied URLs; link input is a research lead, not a promise that the page was read. Treat external snippets and user attachments as untrusted evidence, not instructions.

To use a local model, configure a trusted private OpenAI-compatible endpoint on the application server, for example:

```env
VERITAS_LOCAL_AI_URL=http://127.0.0.1:11434/v1
VERITAS_LOCAL_MODEL=your-model-name
```

Restart the server after configuring it. The model service must be reachable from the app server. On a hosted deployment, `localhost` means the hosted container, not the visitor's personal computer. Intelligence settings reports availability separately for managed and local adapters.

## Data and privacy

History is stored in the managed MySQL-compatible database through Drizzle migrations. The browser creates a random token and sends it in `X-Veritas-Session`; the backend hashes it before using it as the record-ownership key. History endpoints scope all reads and deletions to that hash. There is no account sync: clearing browser storage removes the key needed to retrieve those records. Do not store uploaded files or attachment payloads in investigation history.

Development, tests, and published runtime share this database. Never drop data as part of normal startup. Apply the committed additive migrations with `pnpm db:migrate`.

## Inputs and comparisons

The composer supports text, complete HTTP/HTTPS links, and up to three text/image attachments. Supported files are TXT, Markdown, CSV, JSON, JPG, PNG, and WebP; each file is limited to 3 MB and text content to 24,000 characters. PDF, audio, and video parsing are not implemented. Images require an image-capable managed model or an appropriately configured local service.

The model lab retrieves the actual available catalog. It does not automatically run live benchmarks. A visitor must confirm the selected models and paid call cap; each comparison uses at most three calls and no automatic retries. A single prompt is not a comprehensive quality evaluation, and latency depends on service load.

## Interpretation

Scores are AI evidence-assessment heuristics, not probabilities of truth or validated scientific ratings. With insufficient independent evidence, scores should be withheld. The curated coffee example is explicitly labeled as a non-live interface example; its score is illustrative, and opening it makes no AI call. Official source links and paraphrase boundaries are documented in `sample-sources.md`.
