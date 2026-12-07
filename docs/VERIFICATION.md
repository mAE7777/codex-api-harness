# Release verification

## Reproduce portable checks

Run `python3 scripts/check.py` and [the accounting evaluations](../evals/README.md). The tests use fake providers and loopback. Generate the [release manifest](../scripts/release_manifest.py) for the exact checkout's test inventory and runtime pins. The manifest does not run tests. Follow [the publication checks](../CONTRIBUTING.md) before releasing a change.

## Historical native acceptance

Release 0.5.0 was checked on 2026-10-23. The portable suite at that release had 459 tests. Portable Linux tests do not establish native Linux installation support. Native acceptance used macOS Apple Silicon; see the [supported installation](../README.md#install-on-a-supported-mac).

Native isolation checks rebuilt the pinned image and exercised file masks, live writes, absent host credentials, blocked destinations, and approved dependency sources. Shared transport checks exercised restricted SSH pairing and relay, credential rotation, cancellation, and denial of shell, SFTP, and extra forwarding.

Native helper checks covered bounded output and exit status, session inventory, the report round trip, the two English usage lines, and preservation of saved preferences.

Version 0.5 passed native Code Mode calls through the bundled MCP, including malicious project command/environment overrides and an unapproved server. The static environment-clearing launcher and exact managed identity kept the approved tool working and prevented the unreviewed process from executing. Current file masks, free-provider expiry, changed keys, conservative tool holds, host/IP/redirect rejection and interrupted approval replay are covered by synthetic tests. The owner upgrade preserved configuration, credential hashes, ledger tables and all original session files. A no-prompt resume and idle Ctrl+C check preserved accounting and the two English usage lines. No real model, count or search request was sent.

Version 0.3.0 exercised Standard, Fast, Flex, and Ultrafast with the pinned native CLI, local tools, and a fake provider that checked the selected wire tier. Version 0.4.0 repeated the native rebuild and helper checks, then removed its owned temporary sandbox. Preparation repeats isolation and offline protocol acceptance, including output-storage writability and read-only API session inventory. It requires no real model, exact-count, or search call. A fake-provider pass does not establish account access, tier permission, pricing, or complimentary eligibility.

The compatibility effort subset was checked against the official model pages for [6 Astra](https://developers.openai.com/api/docs/models/gpt-6-astra), [6.1 Sol](https://developers.openai.com/api/docs/models/gpt-6.1-sol), [6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna), [5.6 Terra](https://developers.openai.com/api/docs/models/gpt-5.6-terra), and [5.6 Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna). Runtime pins and catalog entries do not establish an account's entitlement.

The earlier 0.2 integration also verified native reviewed skills, adversarial project configuration, original-session resume and idle Ctrl+C cleanup. Those regressions remain covered by the suite; release upgrades still run local preparation before a user resumes work.

Free-only eligibility remains unconfirmed and requests stay blocked by default. The gateway cannot fence unrelated organization callers, guarantee arbitrary extension behavior, or defend against a hostile guest root. See [boundaries](BOUNDARIES.md).
