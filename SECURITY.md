# Security policy

## Supported versions

Only the latest release gets security fixes. Please update to it and check the problem still happens before you report it.

## Reporting a vulnerability

Please **don't open a public issue** for a security problem.

Report it privately through GitHub instead: open the [Security tab](https://github.com/slinky34/trove/security) and click **Report a vulnerability** (or go straight to <https://github.com/slinky34/trove/security/advisories/new>). Please include:

- what's affected and what an attacker could do with it
- steps to reproduce, or a proof of concept
- the version you tested, and how you run it (Docker Compose, Portainer, etc.)

Trove is a one-person hobby project, so there's no bug bounty and no guaranteed response time, but I'll look at every report and reply as soon as I can. Once a fix is released I'm happy to credit you in the changelog if you'd like.

## Running it safely

- Put it behind HTTPS (a reverse proxy) before you expose it outside your network, and leave `TROVE_OPEN_REGISTRATION` off unless you need it.
- Keep `TROVE_SECRET_KEY` and the encryption key private and backed up. See **How credentials are stored** in the README.
- Trove only needs read access to your library folders. Mount them read-only where you can.
