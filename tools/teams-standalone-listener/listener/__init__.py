"""Workstation-side poller for the Teams standalone listener.

Runs OUTSIDE Azure (outbound-only network): polls the Storage Queue, dedupes
on activity.id, resolves the clicker's identity, resumes the paused playbook
through pyfsr, and answers back over the Bot Connector REST API with a
client-credentials token from the TENANT endpoint (design lock #8 -- the
botframework.com pseudo-tenant endpoint fails for single-tenant apps).
"""
