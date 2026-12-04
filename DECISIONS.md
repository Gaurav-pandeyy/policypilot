# PolicyPilot decisions

- The repo root is the application checkout. The spec's local FastAPI and Docker deployment layout is used directly.
- An application factory accepts isolated settings and test doubles. The default process uses environment variables and optionally reads a local ignored `.env` file.
- Expiry is fixed at creation, with UTC timestamps. The browser opens a session when the playground loads. Session cookies are Secure on HTTPS requests.
- Plain text is UTF-8 with optional form-feed page breaks. DOCX page numbers follow available explicit or rendered breaks. PDF heading detection uses numbering and relative font size. Chunk sizes use a lightweight token estimate. Tables stay together when they fit, with headers repeated when splitting by row.
- OCR is triggered for pages with fewer than 12 alphanumeric characters. DOCX containers are checked for format, encryption, and bounded expansion before parsing.
