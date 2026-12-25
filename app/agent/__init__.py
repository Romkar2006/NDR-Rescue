"""Conversation agent: turns, replies, LLM client and address helper.

Pure logic. No DB, no HTTP, no TMS imports. All I/O goes through the injected
llm, pin_check and execute callbacks.
"""
