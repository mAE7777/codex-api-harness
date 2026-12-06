# Capability contract

[Install on a supported Mac](../README.md#install-on-a-supported-mac). Portable tests do not establish native Linux or Windows support. A new native runtime needs separate compatibility review. Run `python3 scripts/release_manifest.py` for the current runtime pins.

| To review | Read |
|---|---|
| Models, reasoning, fixed tiers, and daily pools | [Configuration](CONFIGURATION.md) |
| Request admission, held usage, and recovery | [Design](DESIGN.md) and [operations](OPERATIONS.md#uncertain-usage) |
| Run limits, USD budgets, output filtering, and file undo | [Request controls](REQUEST_CONTROLS.md) |
| Coordinator, members, and encrypted transport | [Shared mode](SHARED.md) |
| Bundled tools and reviewed skills | [Tools](TOOLS.md) and [extensions](EXTENSIONS.md) |
| Updates and rollback | [Updates](UPDATES.md) |

An initialized coordinator can change allocations but cannot replace its policy in this release. Native multi-agent delegation, arbitrary MCP, native plugins, apps, and plugin hooks stay disabled. Hosted search, execution, storage, and media are outside this contract. Project instructions and skills cannot grant a blocked capability. Managed skills require review, and static findings are not a security certification.

Explicit operation IDs prevent a repeat dispatch. Transparent retry deduplication by the native CLI is unconfirmed. Provider aggregate Usage and Costs data cannot authorize the next request or prove no usage. Complimentary API entitlement is account-specific. Keep secrets outside the project: there is no continuous filtering or protection against hostile guest root. Subscription credentials, host browser sessions, and host skills are never inherited. See [boundaries](BOUNDARIES.md) before enabling billing, mounting files, or sharing access.

Unknown routes, tools, tiers, and request fields fail closed. Use `codex-api explain CODE` for the next step.

## Design references

[OpenAI's spending-controller guidance](https://developers.openai.com/cookbook/articles/per_run_spending_controller_responses_api) and [Cycles](https://github.com/runcycles/cycles-protocol) informed reservation and operation identity. [OCTG](https://github.com/yohi/octg) informed recovery, and [Prodex](https://github.com/christiandoxa/prodex) informed diagnostics.

[ccusage](https://github.com/ccusage/ccusage), [LoopGuard](https://github.com/loop-eng/loopguard), [Cline](https://github.com/cline/cline), [Aider](https://github.com/Aider-AI/aider), [RTK](https://github.com/rtk-ai/rtk), [SkillSpector](https://github.com/NVIDIA/SkillSpector), and [Cisco Skill Scanner](https://github.com/cisco-ai-defense/skill-scanner) informed reporting, error pauses, file undo, and skill review. These projects are references. The harness does not bundle or run their code, give them credentials, or claim their certifications.
