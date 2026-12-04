# PolicyPilot decisions

- The repo root is the application checkout. The spec's local FastAPI and Docker deployment layout is used directly.
- An application factory accepts isolated settings and test doubles. The default process uses environment variables and optionally reads a local ignored `.env` file.
- Expiry is fixed at creation, with UTC timestamps. The browser opens a session when the playground loads. Session cookies are Secure on HTTPS requests.
