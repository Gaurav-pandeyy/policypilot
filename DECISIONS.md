# PolicyPilot decisions

- The repo root is the application checkout. The spec's local FastAPI and Docker deployment layout is used directly.
- An application factory accepts isolated settings and test doubles. The default process uses environment variables and optionally reads a local ignored `.env` file.
- Expiry is fixed at creation, with UTC timestamps. The browser opens a session when the playground loads. Session cookies are Secure on HTTPS requests.
- Plain text is UTF-8 with optional form-feed page breaks. DOCX page numbers follow available explicit or rendered breaks. PDF heading detection uses numbering and relative font size. Chunk sizes use a lightweight token estimate. Tables stay together when they fit, with headers repeated when splitting by row.
- OCR is triggered for pages with fewer than 12 alphanumeric characters. DOCX containers are checked for format, encryption, and bounded expansion before parsing.
- Upload batches reserve slots together. Failed files still occupy slots until removed. Samples load in filename order up to the available slots. PDF processing is serialized because PyMuPDF does not support concurrent threads.
- Index and metadata updates use a staged transaction, with startup recovery for partial publication. Pending jobs lost in a process restart are marked failed and can be removed and reuploaded.
- Keyword search uses BM25+ with exact normalized term matching. The vector stage ignores nonpositive cosine scores, and ranking ties use index order. The optional cross-encoder reranks up to 20 candidates or enough to cover TOP_K, whichever is greater. The refusal threshold uses the best pre-reranking fusion score.
- The six latest completed exchanges are kept for follow-up rewriting. Traces and chat context are held in process memory, scoped to the session, and cleared on expiry or deletion.
- Citation numbers are checked during streaming, including markers split across provider fragments. The terminal event contains the rendered answer and authoritative citation coordinates. Provider failures after streaming starts terminate with an SSE error, and retries only occur before the first token to avoid duplicating output.
- Claim checking asks for verbatim unsupported sentences and keeps only returned strings that appear in the answer. Follow-up rewriting falls back to the original question on provider failure.
- The shared budget resets at midnight UTC. API IP and session rates use rolling windows, with the IP supplied by ASGI after any trusted proxy handling. The upload envelope includes multipart overhead, so files totaling exactly the envelope limit need separate requests.
- Turnstile covers file and sample uploads. The browser uses the public site key while the server verifies each token using the secret. Removing a document clears stored conversation context and traces, which can contain facts from that document.
- The frontend renders common Markdown and citation chips with DOM text nodes. No document or model text is interpreted as HTML. Its key field is kept only in page memory and cleared with the session. Polling runs only while there are pending ingestion jobs.
