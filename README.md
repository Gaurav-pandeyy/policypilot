---
title: PolicyPilot
sdk: docker
app_port: 7860
---

# PolicyPilot

*Ask your policies. Get answers with receipts.*

PolicyPilot is a playground for asking questions about public documents. Upload PDFs, Word documents, or text, and open the page and passage behind each citation. PolicyPilot combines keyword and vector retrieval, streams grounded answers, and refuses questions when the documents lack evidence. The standalone evaluator measures retrieval and answer quality using the same application pipeline.

- **Try it** — `<public playground URL>`
- **3-minute demo** — `<demo video URL>`
- **Screenshot** — `<playground screenshot>`

## Run locally

Use Python 3.11 in a virtual environment and install the project. Set the three `LLM_*` variables in your environment or copy `.env.example` to `.env` and fill them in. Choose an OpenAI-compatible endpoint and model available on your provider's free tier. A visitor can provide their own key for that same endpoint and model.

```sh
python -m pip install -e ".[dev]"
python -m uvicorn app.main:app --port 7860 --no-access-log
```

Open [the local playground](http://localhost:7860). The first upload downloads the CPU embedding model to the FastEmbed cache. To pre-download it before running the app, run `python -c "from app.ingest.indexer import FastEmbedder; FastEmbedder().model"`.

## Run with Docker

```sh
docker build -t policypilot .
docker run --rm -p 7860:7860 --env-file .env policypilot
```

Alternatively, run `docker compose up --build`. Compose mounts local sample files read-only and uses a named volume for sessions. The image pre-downloads the embedding model during the build. To enable OCR, set `ENABLE_OCR=true` in `.env` for Compose, or build with `--build-arg INSTALL_OCR=true` and set the runtime flag. For a native install, put English Tesseract on PATH.

### Cold start to first answer

1. Open the playground. It shows a waking state and retries `/api/health` until the backend responds.
2. Upload a small public document and wait for **Indexed**. In Docker the model is already on disk, and the first indexing job initializes the CPU encoder. A native run with an empty cache also downloads the model.
3. Ask a question that can be answered from the document. Hybrid retrieval runs before the first token appears. The final event attaches the verified citations.
4. For a timing comparison, measure from initial page load to the first streamed token. Record backend wake time, time to **Indexed**, and question-to-first-token time separately. Free-host wake time and model-provider latency vary independently. The fixture evaluation below times retrieval and generation with doubles and excludes cold starts.

A local Docker smoke run reached health in 4.41 seconds, indexed five small text files in 2.11 seconds, and streamed the first token 0.85 seconds after asking. The run reached its first token 7.40 seconds after starting the container. It used the real CPU embedding model and a mock chat endpoint, so the timings exclude a hosted provider and free-tier wake time.

## Architecture

```mermaid
flowchart LR
    Upload["Upload or load samples"] --> Parse["Parse pages and tables"]
    Parse --> Chunk["Chunk by heading and page"]
    Chunk --> Embed["Embed and save vectors"]
    Chunk --> Keyword["Cache BM25 index"]
    Ask["Question or rewritten follow-up"] --> Vector["Cosine search"]
    Ask --> BM25["Keyword search"]
    Embed --> Vector
    Keyword --> BM25
    Vector --> Fuse["Reciprocal rank fusion"]
    BM25 --> Fuse
    Fuse --> Evidence{"Enough evidence?"}
    Evidence -- Yes --> Generate["Stream grounded answer"]
    Evidence -- No --> Refuse["Return refusal"]
    Generate --> Cite["Validate citation numbers and open source passages"]
```

Each visitor has a UUID cookie and a directory containing uploads, metadata, chunks, and embeddings. The process holds the keyword cache, rate counters, recent chat context, and traces in memory. Use one worker.

## Configuration

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `LLM_BASE_URL` | unset | OpenAI-compatible chat API base URL, typically ending in `/v1` |
| `LLM_API_KEY` | unset | Provider secret, overridden for a single request by `X-User-LLM-Key` |
| `LLM_MODEL` | unset | Provider model identifier |
| `DATA_DIR` | `.data` locally, `/app/data` in Docker | Session directories |
| `SAMPLES_DIR` | repository `samples/` | Owner-provided document catalog |
| `MAX_FILES` | 5 | Files per session |
| `MAX_FILE_MB` | 10 | MiB per file, with a total request cap of this value times `MAX_FILES` |
| `MAX_PAGES` | 40 | Pages per document |
| `SESSION_TTL_HOURS` | 24 | Time from session creation to expiry |
| `RATE_SESSION_PER_HOUR` | 30 | Questions per session in a rolling hour |
| `RATE_IP_PER_MIN` | 20 | API requests per IP in a rolling minute |
| `GLOBAL_DAILY_CAP` | 500 | Shared questions per UTC day, excluding requests with a visitor key |
| `TOP_K` | 6 | Passages given to the generator |
| `MIN_RETRIEVAL_SCORE` | 0.025 | Minimum best reciprocal rank fusion score |
| `ENABLE_OCR` | false | Try English OCR on sparse PDF pages |
| `ENABLE_RERANKER` | false | Try a local CPU cross-encoder after fusion |
| `ENABLE_CLAIM_CHECK` | false | Flag cited sentences the provider finds unsupported |
| `TURNSTILE_SECRET` | unset | Enable Cloudflare upload verification |
| `TURNSTILE_SITE_KEY` | unset | Public Turnstile widget key for the browser |
| `FASTEMBED_CACHE_PATH` | FastEmbed default locally, `/app/model-cache` in Docker | Embedding and reranker cache location |
| `FASTEMBED_LOCAL_FILES_ONLY` | false locally, true in Docker | Load the embedding model from the cache only |
| `PORT` | 7860 in Docker | Container HTTP port |
| `POLICYPILOT_BACKEND_URL` | unset | HTTPS API base URL used by the Vercel staging script |

Export FastEmbed's cache settings as process environment variables for native runs. When deploying behind a proxy, configure Uvicorn's `FORWARDED_ALLOW_IPS` for the trusted proxy addresses so the IP limiter gets the visitor's address.

## Evaluation

Install dependencies once, then run the tests and fixture gate without network access or provider keys.

```sh
pytest
ruff check .
python -m evals.run --testset tests/fixtures/testset.jsonl --docs tests/fixtures --out evals/results/fixture.json --fake
python -m evals.gate --results evals/results/fixture.json --min-recall 0.8 --min-faithfulness 0.85
```

The six-case synthetic fixture run scored **1.00 recall@6**, **1.00 MRR**, **1.00 faithfulness**, **1.00 correct-refusal rate**, and **0.00 false-refusal rate**. Its estimated cost was **$0**. These are harness checks using deterministic fixture clients.

For corpus results, populate [the source manifest](samples/SOURCES.md), provide sample files, and fill `evals/testset.jsonl` with matching document names and page numbers. Run the four modes on the same corpus and test set. Each run uses the configured generator and judge. Optionally supply `--judge-model`, `--chunk-size`, and per-million-token input and output prices.

```sh
python -m evals.run --testset evals/testset.jsonl --docs samples --mode hybrid --out evals/results/hybrid.json
python -m evals.compare evals/results/vector.json evals/results/hybrid.json
```

| Mode | Recall@k | MRR | Faithfulness | Correct refusal | False refusal | p95 ms | USD/query |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Vector only | — | — | — | — | — | — | — |
| BM25 only | — | — | — | — | — | — | — |
| Hybrid | — | — | — | — | — | — | — |
| Hybrid + rerank | — | — | — | — | — | — | — |

The report also records hit rate, correctness, citation validity before filtering, token estimates, and p50 latency. Query latency and cost cover retrieval and generation. Judge tokens are listed separately.

## Data policy

Use only publicly published documents. Never upload internal, employer, or sensitive documents. Downloaded sample files are excluded from Git and the default container image. The owner can record approved sources and terms in [the source manifest](samples/SOURCES.md).

The default expiry is 24 hours after session creation. The API stops serving expired data immediately and removes expired folders on startup and every ten minutes while running. **Delete my data** removes the session immediately. The configured provider receives the question and selected passages to generate an answer. Any provider-side retention is governed by that provider.

## Deployment

### Render

Create a Free web service from the repository, select the Docker runtime, and set `/api/health` as the health check. Configure the three `LLM_*` values in the service's environment. Render supplies `PORT`. Free services can take about a minute to wake and can lose local files during spin-down or restart, so a session can end earlier than its TTL. [Render Docker deployment](https://render.com/docs/docker).

### Hugging Face Spaces

For an account with Docker Spaces access, use a Docker Space with CPU Basic hardware. The README metadata already selects Docker and port 7860. Configure the provider key as a Space secret and its API base URL and model as variables. Space restarts clear the default ephemeral filesystem. Check current plan eligibility for creating a Docker Space. [Hugging Face Docker Spaces](https://huggingface.co/docs/hub/spaces-sdks-docker).

### Zoho Catalyst Development function

The Python 3.11 Advanced I/O adapter is in `deploy/catalyst/`. The development settings use BM25 keyword search to keep indexing within the function's resource limits. Set `KEYWORD_ONLY=false` to enable the same CPU embedding model as Docker for new sessions. Initialize or link a Catalyst Development project in an ignored staging directory. Configure its `catalyst.json` with functions source `stratus` and target `policypilot_api`. Create a private Stratus Development bucket and a local staging directory at `.data/catalyst/functions/policypilot_api` before running the following from the repository root.

```sh
docker build -t policypilot:local .
docker run --rm --user root -v "$PWD:/source:ro" -v "$PWD/.data/catalyst/functions/policypilot_api:/bundle" policypilot:local sh /source/deploy/catalyst/bundle.sh
python deploy/catalyst/pack.py .data/catalyst/functions/policypilot_api .data/catalyst/stratus/policypilot_api --archive .data/catalyst/runtime.zip --bucket YOUR_PRIVATE_DEV_BUCKET
```

Upload `.data/catalyst/runtime.zip` to the private bucket, then run `catalyst deploy --only functions` from the linked staging directory. The function verifies the artifact's SHA-256 before extracting it to the worker's temporary disk. Stratus stores only the model and deployment dependencies. Use the HTTPS function URL, including its `/server/policypilot_api/` path, as the Vercel backend base URL. The development settings show a fictional example when the sample catalog is empty and return a matching source passage with a citation when no LLM key is available. The optional key field enables generated answers through OpenRouter's free model router.

Catalyst buffers the response, so the browser receives answers once the function finishes. Upload indexing finishes within the invocation. Sessions and rate counters are stored on the function worker's temporary disk. A worker replacement can end a session early, and expired sessions are cleaned on invocation. The Development function package leaves out the optional OCR dependencies. Catalyst Advanced I/O calls have a 30-second limit. [Catalyst Advanced I/O documentation](https://docs.catalyst.zoho.com/en/serverless/help/functions/advanced-io/).

### Vercel frontend

The [live playground](https://policypilot-playground.vercel.app/) is deployed under Gaurav's projects and uses the Catalyst Development API.

Publish the API container separately and pass its HTTPS origin to the staging script. Vercel forwards same-origin `/api/*` requests to that backend. The browser bundle contains no provider credentials.

```sh
python scripts/prepare_vercel.py --backend YOUR_HTTPS_BACKEND_ORIGIN
vercel deploy .data/vercel-frontend --prod
```

Omit `--backend` to stage a visual preview with upload and chat disabled. Use the API host's built-in playground to check multipart uploads and SSE directly if troubleshooting a proxy. [Vercel external rewrites](https://vercel.com/docs/routing/rewrites).

## Known limitations

OCR is off by default, and retrieval is optimized for English. Free tiers can sleep and enforce request or provider limits. Complex layouts, scanned or mixed-text pages, and oversized tables can reduce retrieval quality. DOCX page numbers depend on available page breaks, and the chunker estimates token length.

