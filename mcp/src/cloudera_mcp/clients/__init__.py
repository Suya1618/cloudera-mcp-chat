"""The cluster services this server talks to, one client a file.

  impala.py            Impala over HiveServer2-HTTP
  rest.py              Ranger Admin and Atlas, both plain REST with `doAs`
  semantic_search.py   Cloudera Semantic Search (OpenSearch), through Knox

A client knows how to reach a service and how to read what it answers. What a tool offers to a caller is in tools/.
"""
