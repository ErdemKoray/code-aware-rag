"""The tracer (S31): the model follows a flow from the front end to the data with read-only tools.

It starts from the context `rag ask` would send and looks only for the links that are missing. What
it finds it records link by link (`chain`), each checked against the lines it has seen; the tools
(`tools`) give it nothing but the indexed and masked files of one repository (`files`) and the
links of its symbol graph (`edges`). The loop (`loop`) keeps to limits on steps, tokens, time and
cost, and whatever ends it, the links found so far are the answer.
"""
