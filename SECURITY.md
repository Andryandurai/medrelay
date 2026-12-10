# Security policy

## Reporting a vulnerability

Please report a vulnerability privately, through GitHub's private vulnerability reporting for this repository
(the **Security** tab, then **Report a vulnerability**). If that option is not shown, open an issue that asks for a
private contact and leave out the details of the vulnerability. Please include the affected endpoint or file, the
steps to reproduce and the impact you expect.

## Scope

- **Data.** MedRelay uses simulated data only. Facilities, people, stock and consumption are fictional; there is no
  patient data and no real hospital record to expose.
- **In scope:** the code in this repository (the FastAPI backend, the React frontend, the Docker image and the CI
  workflow) and the live demo deployment.
- **Not a vulnerability:** the shared demo password printed in the README. It is public on purpose so that anyone can
  try the demo; the six demo accounts are fictional and work only while `DEMO_MODE=true`.
- **Out of scope:** denial of service against the free hosting tier, and attacks that need access to the server, its
  environment or its database.

## Supported versions

Only the `main` branch is maintained. Fixes land there, and every push to `main` redeploys the live demo.

## How the application is protected

The threat model, every control (password hashing, JWT checks, role and facility scoping, login rate limit,
Content-Security-Policy and security headers, request limits, the hash-chained audit log, the LLM numeric guard) and
the scan results are described in [`docs/evaluation/security.md`](docs/evaluation/security.md). Deployment secrets
are set in the platform's secret store, never in the repository ([`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)).
