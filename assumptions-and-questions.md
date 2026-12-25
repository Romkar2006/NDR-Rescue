# Assumptions and questions

## Assumptions

1. **RTO window**: 24 hours from NDR creation. Used to compute `rto_deadline_at`. Documented assumption per contract.
2. **Cost model**: LLM input = 5 paise/1K tokens, output = 15 paise/1K tokens. Assumption per contract.
3. **Re-attempt dates**: today to +3 days IST, no Sundays. Slot options: morning, afternoon, evening.
4. **Language detection**: LLM classifies into en/hi/hinglish/ta. Fake mode uses keyword matching.
5. **Single process**: Per-AWB locks are in-process. Multi-process deployments need DB-level locks (not implemented).
6. **SQLite**: Single file, one writer. Fine for pilot scale.
7. **Console auth**: HTTP Basic with user "desk". Empty password = open (dev only).
8. **Poller interval**: 20s. NDR feed polled, not pushed (webhook is hint only).
9. **Sweep timers**: Reminder after 30 min, handoff after 60 min. Shortened to 1s/2s in eval.
10. **Phone masking**: 10-digit Indian mobile numbers. International formats may not be fully covered.
11. **Pincode**: 6-digit Indian pincodes. Serviceability checked via TMS.
12. **Address parsing**: Local regex-based. Complex addresses may need manual desk handling.

## Open questions

1. Should the bot send messages via actual WhatsApp API or is the console chat sufficient for pilot?
2. What is the escalation path when TMS write returns needs_check? (Currently: handoff to desk.)
3. Should opt-out be reversible? (Currently: permanent for the conversation.)
4. How to handle multiple NDRs for the same AWB? (Currently: one conversation per AWB, idempotent create.)
5. Should the poller mark NDR as seen before or after conversation creation? (Currently: after, for retry safety.)
