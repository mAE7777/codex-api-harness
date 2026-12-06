"""Credential-free explanations for local policy and API failures."""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

OPERATIONS = 'docs/OPERATIONS.md#common-messages'


@dataclass(frozen=True)
class ErrorCodeEntry:
    code: str
    meaning: str
    next_step: str
    docs_anchor: str
    source: str

    def to_dict(self) -> dict[str, str]:
        return {'code':self.code, 'meaning':self.meaning, 'summary':self.meaning,
                'next_step':self.next_step, 'docs_anchor':self.docs_anchor, 'source':self.source}


def _build_registry(entries: Iterable[ErrorCodeEntry]) -> dict[str, ErrorCodeEntry]:
    registry: dict[str, ErrorCodeEntry] = {}
    for entry in entries:
        if entry.code in registry:
            raise ValueError(f'Duplicate error code: {entry.code}')
        registry[entry.code] = entry
    return registry


ERROR_REGISTRY: dict[str, ErrorCodeEntry] = _build_registry((
    ErrorCodeEntry('api_connection_failed', 'The API connection failed.', 'Check connectivity. No subscription fallback or automatic retry is used.', OPERATIONS, 'local'),
    ErrorCodeEntry('api_gateway_error', "The gateway enclosed a rejection in a failed response event.", "Look for the specific code in the message or run codex-api explain.", OPERATIONS, 'local'),
    ErrorCodeEntry('api_response_deadline', 'The total generation deadline was exceeded.', 'The connection is closed and unconfirmed usage retains its full reservation.', OPERATIONS, 'local'),
    ErrorCodeEntry('api_timeout', 'An API phase exceeded its deadline.', 'No automatic retry is made. Run codex-api reconcile if the request may have reached the provider.', OPERATIONS, 'local'),
    ErrorCodeEntry('checkpoint_review_required', 'A project checkpoint or restore needs review.', 'Use checkpoint preview before restore; use checkpoint recover after an interruption. Keep editors quiet during restore. API accounting is never restored.', 'docs/REQUEST_CONTROLS.md#explicit-project-undo', 'local'),
    ErrorCodeEntry('client_cancelled', 'The client cancelled the request.', 'Unsent requests release their reservation; possibly dispatched requests retain it until usage is confirmed.', OPERATIONS, 'local'),
    ErrorCodeEntry('context_length_exceeded', 'The conversation exceeds the model context limit.', 'Use /new, or /compact if quota remains.', OPERATIONS, 'local'),
    ErrorCodeEntry('controls_changed', 'Reviewed controls changed, disappeared, or were interrupted during application.', 'Restore the reviewed file or repeat the original controls apply command while stopped. Usage was not reset.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('controls_invalid', 'Optional request controls do not match their supported schema or current model policy.', 'Inspect controls show and the private draft. Apply only its exact reviewed digest; do not edit the active file.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('cost_above_reservation', 'Confirmed cost exceeded its reviewed reservation.', 'Inspect report and pricing. The confirmed amount remains recorded. Use controls resume --reviewed only after resolving unknown requests and correcting the cause.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('credit_balance_exhausted', 'The provider reports exhausted balance or billing quota.', 'Review Billing. The local token ledger is not proof of free eligibility; no top-up is automatic.', OPERATIONS, 'external'),
    ErrorCodeEntry('daily_token_limit', 'The daily pool cannot cover the full input and output reservation.', 'Shorten the conversation, select an approved model in a pool with capacity if available, or wait for 00:00:15 UTC. Existing usage and uncertain reservations are preserved.', OPERATIONS, 'local'),
    ErrorCodeEntry('duplicate_operation', 'This explicit operation ID was already admitted.', 'Inspect the original request before intentionally starting new work. The harness does not replay saved answer content or dispatch again.', OPERATIONS, 'local'),
    ErrorCodeEntry('endpoint_disabled', 'This API endpoint is disabled.', 'Use the supported local Responses route. Media, storage, and hosted tools remain disabled.', OPERATIONS, 'local'),
    ErrorCodeEntry('extension_review_required', 'This extension is unreviewed, changed, or requests unsupported capabilities.', 'Inspect the staged exact files. Approve only the reviewed digest; use a dedicated adapter for MCP, hooks or credentials.', 'docs/EXTENSIONS.md', 'local'),
    ErrorCodeEntry('free_eligibility_unconfirmed', 'Free-only mode cannot establish that counting and local-tool inference are complimentary for this account.', 'Keep requests blocked if zero charges are required. Explicitly choose API charges only if intended; token protection remains enabled.', 'SETUP.md', 'local'),
    ErrorCodeEntry('gateway_auth_failed', 'The guest and gateway credentials do not match.', 'Exit and restart the dedicated API environment. Do not log in with the subscription account.', OPERATIONS, 'local'),
    ErrorCodeEntry('gateway_lifecycle_unverified', "The gateway process could not be verified.", "Use codex-api status and stop the dedicated environment if needed. Do not kill an unrelated process.", OPERATIONS, 'doctor'),
    ErrorCodeEntry('gateway_state_unavailable', 'Local configuration, accounting, or connection state is unavailable.', 'Run codex-api doctor.', OPERATIONS, 'local'),
    ErrorCodeEntry('gateway_stopped', 'The dedicated API gateway is stopping or stopped.', 'Run codex-api in the host terminal to enter the dedicated environment.', OPERATIONS, 'local'),
    ErrorCodeEntry('guest_state_preservation_failed', "The guest session state could not be preserved safely.", "Review the sandbox and its session backup before retrying preparation. Do not reset the ledger.", OPERATIONS, 'local'),
    ErrorCodeEntry('input_count_unavailable', 'Exact input token counting failed.', 'No model inference was sent. Check codex-api doctor and retry manually after the cause is resolved.', OPERATIONS, 'local'),
    ErrorCodeEntry('input_type_disabled', 'This input type is disabled.', 'Use a supported input. Audio and external file/URL ingestion remain disabled.', OPERATIONS, 'local'),
    ErrorCodeEntry('insufficient_quota', 'The provider reports insufficient account quota.', 'Review Billing and Limits. Local daily token limits and account billing limits are separate.', OPERATIONS, 'external'),
    ErrorCodeEntry('integrity_failed', 'An owned installation file or launcher is missing or does not match the expected installation.', 'Restore or update through the dedicated installer; do not bypass the integrity check.', 'docs/UPDATES.md', 'local'),
    ErrorCodeEntry('invalid_api_key', 'The API key is invalid, expired, or bound to the wrong account.', 'Update only the dedicated API key. Subscription login is not required.', OPERATIONS, 'external'),
    ErrorCodeEntry('invalid_operation_id', 'The explicit operation identifier is malformed or ambiguous.', 'Use one supported Idempotency-Key header with 8–128 safe ASCII characters.', OPERATIONS, 'local'),
    ErrorCodeEntry('isolation_acceptance_missing', "The installation has no complete saved isolation acceptance.", "Run codex-api prepare to verify the dedicated sandbox.", 'SETUP.md', 'doctor'),
    ErrorCodeEntry('local_policy_rejected', 'The request did not satisfy the local policy.', 'Run codex-api doctor and inspect the specific error before retrying.', OPERATIONS, 'local'),
    ErrorCodeEntry('model_not_allowed', 'The model is outside the owner-approved model allowlist.', 'Choose an allowed model with /model.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('operation_id_conflict', 'The same operation ID was used with different request content.', 'Use a new operation ID only for intentionally new work; do not automatically retry uncertain requests.', OPERATIONS, 'local'),
    ErrorCodeEntry('operation_state_invalid', "The saved operation state could not be verified.", "Use codex-api report and reconcile. Do not retry uncertain work automatically.", 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('organization_spend_limit_exceeded', 'The organization spending hard limit was reached.', 'Review organization Limits and usage across projects.', OPERATIONS, 'external'),
    ErrorCodeEntry('organization_usage_unknown', 'Traffic outside this gateway is not accounted for.', 'Review organization callers before enabling shared daily quota assumptions.', OPERATIONS, 'local'),
    ErrorCodeEntry('policy_baseline_required', 'Prior usage is missing or exceeds the proposed daily budget.', 'Provide confirmed prior input plus output usage for each new pool. Never reset an existing baseline or assume zero.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_change_pending', 'An owner policy change was interrupted.', 'Repeat the original reviewed policy apply command. Never delete its fence or restore an earlier ledger.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_history_conflict', 'This policy change would discard or reassign recorded usage.', 'Keep existing pool identities and baselines. Lower limits must still cover usage and reservations.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_invalid', 'The model, quota and service-tier policy could not be verified.', 'Run codex-api policy show and codex-api doctor. Configure the actual account allowance; run prepare after a reviewed upgrade.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_review_required', 'The exact configuration has not been reviewed.', 'Use policy check, review its models, effective budgets and tier, then apply its digest.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_shared_authority', 'This installation cannot replace the shared coordinator policy.', 'Joined clients use the reviewed invitation. An initialized coordinator supports allocation changes, but whole-policy replacement requires a reviewed migration.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('policy_stop_required', 'A policy change requires a stopped API environment.', 'Exit the API session and stop its gateway or coordinator, then repeat the reviewed command.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('pricing_expired', 'Reviewed upper-bound model pricing expired.', 'Verify current worst-case model and tier prices before applying an updated controls digest.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('project_spend_limit_exceeded', 'The project spending hard limit was reached.', 'Review project Limits. Do not raise it simply to bypass an unexplained charge.', OPERATIONS, 'external'),
    ErrorCodeEntry('protected_paths_invalid', 'Owner-selected path settings are invalid or disagree with native rules.', 'Use exact relative paths and codex-api protect. Do not edit generated policy files.', 'SETUP.md', 'local'),
    ErrorCodeEntry('provider_clock_mismatch', 'The local clock and the provider clock differ by more than six seconds.', 'Enable automatic date and time on the coordinator or personal gateway host, then retry manually. No model inference was dispatched; counting may already have occurred.', OPERATIONS, 'local'),
    ErrorCodeEntry('provider_clock_unverified', 'The token-count response did not provide a valid GMT clock reference.', 'No model inference was dispatched. Check the provider response and retry manually; counting may already have occurred.', OPERATIONS, 'local'),
    ErrorCodeEntry('provider_disabled', 'This provider is disabled.', 'Check the configured capability. No alternate provider is selected automatically.', OPERATIONS, 'local'),
    ErrorCodeEntry('quota_day_changed', 'The UTC date changed between counting and dispatch.', 'Send the request again. A request that was not dispatched does not consume a reservation.', OPERATIONS, 'local'),
    ErrorCodeEntry('quota_history_unknown', 'Earlier usage cannot yet be assigned safely.', 'Run codex-api reconcile and review the unconfirmed requests.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('quota_reconciliation_required', 'The ledger needs investigation before more model requests are safe.', 'Run codex-api doctor and codex-api reconcile. Do not delete the ledger or witness.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('quota_settings_changed', 'The configured limit and recorded budget disagree.', 'Run codex-api doctor. Changing a limit must preserve recorded usage and reservations.', OPERATIONS, 'local'),
    ErrorCodeEntry('quota_state_unavailable', 'The local quota state could not be verified.', 'Run codex-api doctor. Do not reset or recreate the usage database.', OPERATIONS, 'local'),
    ErrorCodeEntry('rate_limit_error', 'The provider request or token rate limit was reached.', 'Wait and retry manually. No automatic provider or model switch occurs.', OPERATIONS, 'external'),
    ErrorCodeEntry('rate_limit_exceeded', 'The provider request or token rate limit was reached.', 'Wait and retry manually.', OPERATIONS, 'external'),
    ErrorCodeEntry('reasoning_not_allowed', 'The reasoning settings do not fit the approved model.', 'Choose an effort listed for that model. Native CLI effort names alone do not prove API support.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('repeated_request_error', 'The same request error repeated up to the reviewed threshold.', 'Inspect report, then acknowledge that exact run with session continue RUN_ID --reviewed. Existing holds and limits remain.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('request_failed', "A run failed without recording a specific error code.", "Inspect codex-api report and reconcile before retrying work that might have been sent.", 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('request_in_progress', 'Another model request already owns the single request slot.', 'Wait for it to finish or cancel it before retrying.', OPERATIONS, 'local'),
    ErrorCodeEntry('service_tier_disabled', 'The request uses a service tier outside the owner policy.', 'Use the selected tier shown by codex-api policy show. Changing it requires a reviewed policy update; auto and silent fallback stay disabled.', 'docs/CONFIGURATION.md', 'local'),
    ErrorCodeEntry('session_request_limit', 'The reviewed run request ceiling was reached.', 'Inspect the run for repeated failures before authorizing more work.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('session_token_limit', 'This run cannot reserve its full next input and maximum output.', 'Inspect report. Review the run ceiling or intentionally begin different work; the daily ceiling remains in force.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('slow_down', "The provider asked the client to reduce its request rate.", "Wait and retry manually. Check reconciliation first if completion is uncertain.", OPERATIONS, 'external'),
    ErrorCodeEntry('spending_limit', 'The reviewed USD ceiling cannot cover the next request.', 'Inspect report and the active daily/monthly upper-bound budget. No model or provider fallback is used.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('storage_low', 'Private storage is below the reviewed free-space floor.', 'Free space deliberately. The harness does not delete project files, sessions, ledgers or unrelated Docker resources.', 'docs/REQUEST_CONTROLS.md', 'local'),
    ErrorCodeEntry('subscription_config_changed', 'The subscription config differs from its installation-time baseline, or that comparison is unavailable.', 'Review independent subscription edits if unexpected. This is informational, does not block API use, and does not prove the API harness changed the file. Do not overwrite subscription settings to clear the warning.', OPERATIONS, 'doctor'),
    ErrorCodeEntry('team_account_binding_invalid', "The coordinator cannot verify the member's account binding.", "Ask the owner to review the member's project binding. Do not use a personal fallback.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_allocation_invalid', "The proposed allocation does not fit the approved pools or limits.", "Review codex-api team allocations and provide amounts for the approved pools.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_already_initialized', "A coordinator is already installed here.", "Use the existing coordinator or choose a separate installation. Do not reset its ledger.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_auth_failed', 'The member credential is invalid or revoked.', 'Ask the owner for a renewed private invitation, then use team join --replace-member-credential.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_client_required', 'This installation owns the shared coordinator and cannot also run an independent personal ledger.', 'Use a separate client installation joined to that coordinator. Other organization callers must also be coordinated.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_configuration_invalid', "A coordinator identifier or configuration is invalid.", "Review the team setup instructions and the account or member identifiers.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_connection_interrupted', 'The shared response connection ended before completion.', 'Check team usage and uncertain requests with the owner. No automatic retry or quota refund was made.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_connection_invalid', "The private team connection or invitation is invalid or unsafe.", "Review the original private invitation and use the supported tunnel or local join.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_headers_invalid', "The coordinator rejected invalid or duplicate request headers.", "Use the supported client with the reviewed invitation. Do not forward arbitrary headers.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_host_invalid', "The request did not target the coordinator's loopback host.", "Use the reviewed local endpoint or managed tunnel.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_identity_changed', 'The endpoint does not match the approved coordinator and member identity.', 'Stop and verify the owner invitation. Never bypass the identity check.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_member_exists', "The member or their private files already exist.", "Inspect existing membership before rotating or creating a different member.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_member_revoked', 'This membership was revoked by the owner.', 'Ask the owner. Its usage and uncertain reservations remain accounted for.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_not_initialized', "The coordinator has not been initialized.", "Have the owner follow team initialization with verified organization baselines.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_operation_conflict', "An operation ID was already used with different changes.", "Inspect the original operation before choosing a new ID.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_operation_invalid', "The administrative operation ID is invalid.", "Provide a valid operation ID and preserve it for retries of the same change.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_operation_required', "The coordinator requires a request ID.", "Use a supported client version. No provider request was sent.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_owner_command_failed', "The coordinator could not complete an owner command.", "Inspect coordinator state and the prior operation before retrying.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_path_too_long', "The private coordinator socket path is too long.", "Choose a shorter private installation path. Do not move active accounting files.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_policy_changed', 'The coordinator policy differs from the approved invitation.', 'Requests stopped. Review and rejoin a refreshed invitation from the same coordinator.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_project_unknown', "The coordinator does not know the requested project.", "Review the coordinator's project and membership configuration.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_protocol_error', "The coordinator response could not be verified.", "Check the coordinator and client versions and connection. Do not use a personal fallback.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_request_expired', "The quota request expired at the UTC reset.", "Review the new day's allocations before submitting another request.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_request_forbidden', "This installation cannot access or resolve the team operation.", "Ask the coordinator owner to inspect or reconcile it.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_request_invalid', "The quota request is malformed or outside the approved pools.", "Use an approved pool and a positive amount within its limit.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_request_rejected', "The coordinator rejected the request without a usable code.", "Check membership, allocation, and any retained usage with the owner.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_request_unknown', "The coordinator could not find the quota request.", "List codex-api team requests and verify the request ID.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_revision_conflict', 'The allocation changed since it was reviewed.', 'Read the latest team allocations before submitting a new change.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_address_invalid', "The forwarding service cannot use the selected listen address.", "Review the listen addresses and restrict access to the intended network.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_configuration_failed', 'The dedicated forwarding service failed its OpenSSH configuration check.', 'Review the supported OpenSSH installation. Do not enable normal shell login as a workaround.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_host_key_changed', "The dedicated SSH host key differs from its pin.", "Verify the coordinator with the owner. Do not bypass host-key checks.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_key_conflict', "The tunnel key conflicts with another configured identity.", "Review existing tunnel identities and use a dedicated member key.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_key_invalid', "The tunnel key does not meet the format or ownership checks.", "Use a supported dedicated key and keep the private key local.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_keygen_failed', "The dedicated SSH key could not be generated.", "Check the local OpenSSH installation and private directory. Do not reuse a personal key.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_path_invalid', "The managed SSH service cannot use a configured path.", "Use a supported private directory outside the project.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_port_invalid', "A managed SSH or coordinator port is invalid.", "Choose a supported unused port without stopping an unrelated service.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_start_failed', "The dedicated SSH forwarding service did not start.", "Review the dedicated service and port. Do not change the system SSH service.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_state_unsafe', "The managed SSH state has unsafe ownership, permissions, or links.", "Inspect the private SSH directory. Do not bypass the check.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_stop_unconfirmed', 'The dedicated forwarding child did not confirm shutdown within the bounded wait.', 'Shared request admission is stopped and the ledger is closed. Retry stopping the coordinator; never kill a system SSH service or delete accounting state.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_unavailable', "A required OpenSSH executable or service is unavailable.", "Check the supported OpenSSH installation before retrying.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_ssh_user_invalid', "The forwarding service cannot use the selected user.", "Run it as the supported unprivileged coordinator owner.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_state_invalid', "The coordinator records do not match the expected policy or state.", "Ask the owner to inspect the coordinator and reconcile accounting. Do not reset it.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_state_unavailable', "Coordinator state or its connection could not be verified.", "Inspect the coordinator and reconcile any possibly dispatched requests before retrying.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_state_unsafe', "The private coordinator state path or permissions are unsafe.", "Review ownership and permissions. Do not create a replacement ledger.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_stop_required', "The coordinator, gateway, or session must be stopped before this change.", "Stop the named process through its supported command, then repeat the reviewed operation.", 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_transfer_unavailable', 'The donor lacks enough unused and unreserved tokens.', 'Review current allocations. Tokens already used or held by uncertain requests cannot be transferred.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('team_unavailable', 'The shared coordinator or encrypted tunnel is unavailable.', 'Keep the owner Mac awake and start codex-api team serve. Check SSH in your own terminal. No local or subscription fallback is used.', 'docs/SHARED.md', 'local'),
    ErrorCodeEntry('terminal_usage_conflict', 'Terminal usage events disagree.', 'The full reservation remains held; investigate before sending more work.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('terminal_usage_invalid', 'The provider returned malformed terminal usage.', 'The full reservation remains held. Review the response contract and reconcile only with independent evidence.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('terminal_usage_missing', 'No complete terminal usage record was received.', 'The full reservation remains. Inspect codex-api reconcile before retrying uncertain work.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('tool_arguments_invalid', "The tool name or arguments are unsupported.", "Use the bundled tool schema and keep credentials out of URLs and queries.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_budget_unverified', "The search budget does not match the approved free evidence.", "Inspect codex-api tools status and review actual allowance and prior use without resetting the ledger.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_connection_failed', "A public fetch could not complete.", "Check approved host availability before retrying manually.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_content_denied', "Tool input or output is not supported bounded text.", "Use supported text and remove sensitive material from the selected input.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_disabled', 'The requested hosted or unreviewed tool is disabled.', 'Use an approved local tool. This command does not enable tools.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_dns_unverified', "The public DNS check could not complete safely.", "Inspect the hostname and try again only after the earlier lookup completes.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_evidence_expired', 'Free tool evidence expired or its allowance month changed.', 'Keep search stopped until the current free allowance and prior usage are verified. No automatic credit reset or paid fallback occurs.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_file_changed', "A selected file changed during the bounded read.", "Wait for the writer to finish and search the file again.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_free_limit', 'The whole search operation cannot fit its verified free budget.', 'Wait for a confirmed new allowance period or deliberately review the account. No recharge or paid fallback occurs.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_gateway_error', "The guest did not receive a usable tool rejection from the gateway.", "Run codex-api tools status in the host terminal.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_gateway_unavailable', "The guest cannot verify or reach its scoped tool gateway.", "Run codex-api doctor in the host terminal. Do not reuse host credentials.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_host_not_approved', 'The public fetch host is outside the approved list.', 'Review the exact hostname in a private tools draft; redirects need approval too. No wildcard or private-network access is granted.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_http_error', "The approved public host returned an unsuccessful HTTP status.", "Check the URL and upstream availability before retrying manually.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_input_too_large', "The selected files exceed the tool input limit.", "Select fewer or smaller files. Do not bypass the bounded read.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_key_changed', 'The search credential differs from the privately approved key binding.', 'Review the account and allowance again. An existing same-month budget cannot be rebound or reset.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_key_missing', "A supported private search credential is missing or unsafe.", "Use codex-api tools credentials and fill the private file locally.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_local_error', "The bundled tool failed without a more specific local code.", "Inspect codex-api tools status in the host terminal.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_path_denied', "The file path is protected, linked, or otherwise unsafe to read.", "Use an ordinary unprotected workspace file. Do not loosen the path masks.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_policy_changed', 'Reviewed tool policy changed or its application was interrupted.', 'Reapply the exact reviewed draft while stopped. Do not delete the ledger or reset a tool budget.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_policy_invalid', 'The tool policy is incomplete or unsupported.', 'Use tools template/check/apply in the host terminal. Unknown provider options and unverified payment settings remain blocked.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_private_address', 'DNS includes a private, mapped or reserved address.', 'Use an ordinary public HTTPS source. Localhost and host services require a dedicated reviewed adapter.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_protocol_invalid', "The bounded local tool request has an invalid protocol or JSON shape.", "Use the bundled client and supported MCP version.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_provider_error', "The search provider rejected the request after dispatch.", "Inspect codex-api tools status. The full hold remains. Do not retry until completion is understood.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_redirect_denied', "A redirect has no supported destination or exceeded the redirect limit.", "Use the direct approved public URL.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_result_too_large', "The tool response exceeded its size bound.", "Use smaller input or a smaller result. Do not bypass the bound.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_sandbox_required', "The tool was called outside the dedicated API sandbox.", "Start codex-api on the host and use the bundled tool inside its sandbox.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_shared_disabled', 'Shared mode does not coordinate search or public fetch in this release.', 'Local file search remains available. Do not create an independent provider ledger around a shared client.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_timeout', "The public fetch deadline expired.", "Check the approved source before intentionally retrying.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_unconfirmed_request', 'An earlier tool request has uncertain completion or usage.', 'Inspect tools status. Leave it blocked while completion is unknown. After verified completion, tools resolve retains the entire debit without a refund.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_url_denied', "The URL is not an approved form of public HTTPS or may contain credentials.", "Use a public HTTPS hostname without credentials, fragments, or nonstandard ports.", 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('tool_usage_unconfirmed', 'Provider usage is missing, invalid or above the conservative hold.', 'No automatic retry is made. Inspect tools status and provider completion; any dispatched request retains its full reservation.', 'docs/TOOLS.md', 'local'),
    ErrorCodeEntry('unsupported_request', 'The CLI sent a field the adapter does not support.', 'Check the supported CLI version and run codex-api doctor; do not enable broad passthrough.', OPERATIONS, 'local'),
    ErrorCodeEntry('upgrade_in_progress', "A code upgrade owns the installation.", "Wait for the upgrade to finish before starting the coordinator.", 'docs/UPDATES.md', 'local'),
    ErrorCodeEntry('upgrade_pending', "A pending code upgrade blocks coordinator changes.", "Run codex-api upgrade recover. Do not delete the activation journal.", 'docs/UPDATES.md', 'local'),
    ErrorCodeEntry('upgrade_recovery_required', 'A code activation was interrupted or the active generation changed.', 'Run codex-api upgrade recover for an interrupted activation. It preserves current usage; never delete the journal or restore an old ledger.', 'docs/UPDATES.md', 'local'),
    ErrorCodeEntry('upgrade_review_required', 'The candidate code, review, layout or runtime pins did not satisfy the updater.', 'Inspect the staged digest and exact failure. Do not overwrite installed files or bypass the check.', 'docs/UPDATES.md', 'local'),
    ErrorCodeEntry('upstream_error', "The API rejected the request without a usable error identifier.", "Check the saved status and use codex-api reconcile if completion is uncertain.", OPERATIONS, 'local'),
    ErrorCodeEntry('upstream_response_failed', 'The provider reported a failed response without a usable error detail.', 'The full reservation remains held. Review the uncertain request before intentionally retrying.', OPERATIONS, 'local'),
    ErrorCodeEntry('usage_above_reservation', 'Actual usage exceeded the reserved maximum.', 'Review the count discrepancy and record confirmed usage with codex-api reconcile. The safety stop remains until investigated.', 'docs/OPERATIONS.md#uncertain-usage', 'local'),
    ErrorCodeEntry('utc_day_transition', 'New model requests pause during the first 15 seconds of the UTC day.', 'Retry manually at 00:00:15 UTC. No model inference was dispatched; an earlier token count may already have occurred.', OPERATIONS, 'local'),
    ErrorCodeEntry('workspace_policy_failed', 'The workspace contains a forbidden path, link, or credential-like filename.', 'Use the startup message to locate the item and move credentials outside the shared workspace.', 'SETUP.md', 'local'),
))
EXPLANATIONS: dict[str, tuple[str, str]] = {code: (entry.meaning, entry.next_step) for code, entry in ERROR_REGISTRY.items()}


def lookup_error_code(code: str) -> ErrorCodeEntry | None:
    return ERROR_REGISTRY.get(code)


def explain_code(code: str, *, message: str = '') -> dict[str, Any]:
    entry = lookup_error_code(code)
    if entry is None:
        meaning = 'This error code has no dedicated local explanation.'
        result = {'code':code, 'meaning':meaning, 'summary':meaning,
                  'next_step':'Run codex-api doctor and review the error code without sharing keys or prompts.',
                  'docs_anchor':OPERATIONS, 'source':'unknown', 'registered':False}
    else:
        result = {**entry.to_dict(), 'registered':True}
    if message: result['message'] = message
    return result


def list_error_codes() -> list[dict[str, str]]:
    return [ERROR_REGISTRY[code].to_dict() for code in sorted(ERROR_REGISTRY)]


def explanation(code):
    result = explain_code(code)
    return {key:result[key] for key in ('code', 'summary', 'next_step')}


def doctor_guidance(checks: list[dict[str, Any]]) -> None:
    for check in checks:
        if 'code' in check:
            guide = explain_code(check['code'])
            check.update(next_step=guide['next_step'], docs_anchor=guide['docs_anchor'])
