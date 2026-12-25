"""What this server does with a statement before it goes to Impala.

  guard.py    which statements run at all: one at a time, and only one that reads
  not_in.py   an optional correction for `NOT IN (SELECT ...)` over a list that holds empty values
"""
