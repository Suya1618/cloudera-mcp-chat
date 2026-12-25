"""Who is who: the caller of a request, and the server itself towards the cluster.

  context.py   what a request carries to the tools once the caller is known (the user name, the session)
  caller.py    CALLER_AUTH: the front door that lets a request in only with a credential that checks out
  knox.py      a Knox token (Authorization: Bearer)
  ldap.py      a user name and password, checked with an LDAP bind (Authorization: Basic)
  backend.py   BACKEND_AUTH: how the server signs in to the cluster services (a Kerberos keytab, or an account)

Another way for a caller to sign in is another file here, used from caller.py.
"""
