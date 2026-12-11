# Security Policy

## Supported Versions

| Version | Status |
| :--- | :--- |
| `main` (active development) | Supported with security fixes |

## Reporting a Vulnerability

If you discover a security issue in **VERITAS** (such as SSRF bypasses, unsafe template rendering, dependency vulnerabilities, or accidental secret exposure):

1. **Do not open a public GitHub issue** with exploit details.
2. Report the issue privately via GitHub's **Security Advisories** (*Security → Advisories → Report a vulnerability*) at `https://github.com/Code-Blooded-CS/VERITAS/security` or contact the Project Lead directly.
3. Please include:
   - A short description of the issue and affected component
   - Steps to reproduce safely
   - Any suggested remediation

We aim to acknowledge reports within **72 hours** and address confirmed issues promptly.

## Security Design Reference

VERITAS's built-in guardrails (SSRF IP blocking, untrusted PDF/abstract prompt-injection delimiters, `--no-shell-escape` LaTeX compilation, and secrets hygiene) are documented in [docs/08-SECURITY-AND-ADRS.md](docs/08-SECURITY-AND-ADRS.md).
