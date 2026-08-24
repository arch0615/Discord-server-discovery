"""Background workers.

The discovery pipeline runs here rather than in a request. A discovery job
issues hundreds of external calls over minutes, which is not something an HTTP
request can hold open, and each stage has different rate limits and failure
modes that deserve their own queue.
"""
