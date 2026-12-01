# Security Policy

## Supported versions

Orix is preparing for its first public beta. There is not yet a stable published release with a long-term support commitment.

| Version | Security support |
| --- | --- |
| Current `main` branch | Best-effort fixes during beta preparation |
| Older commits and untagged forks | No guaranteed security updates |

Update to the latest reviewed commit before reproducing a suspected vulnerability.

## Reporting a vulnerability

Please do not publish exploitable details in a public issue or pull request.

If private vulnerability reporting is enabled for this repository, use **Security → Report a vulnerability** on GitHub. Otherwise, contact the repository maintainer privately through their GitHub profile and include a safe reproduction, affected commit, impact, and any suggested mitigation. Do not include live credentials, tokens, or private customer data.

There is no guaranteed response-time SLA during the beta period. The maintainer will coordinate acknowledgement, investigation, and disclosure with the reporter.

## Security boundaries

Orix is a local developer tool, not a hardened sandbox. See [the security model](docs/SECURITY.md) for the actual guarantees and limitations. In particular, local agents, tests, linters, and verification subprocesses run with the current user's operating-system privileges. Do not run untrusted work on a host containing sensitive credentials; use a disposable, restricted environment.
