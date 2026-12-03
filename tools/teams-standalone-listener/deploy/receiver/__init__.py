"""Receiver side of the Teams standalone listener (runs in Azure Functions later).

The ASGI app validates the inbound Bot Framework JWT, sanity-checks the
activity, enqueues the RAW body and returns 200 -- all within the 10-15 s
Teams response budget (design lock #1).
"""
