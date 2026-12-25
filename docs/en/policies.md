# Result policies

[Documentation](README.md) | [한국어](../ko/policies.md)

Ranger decides permissions. Result policies take only what Ranger cannot do: **what can be judged only by looking at the result**.
Policies apply to `impala_execute_query` only, and there to the statements that read rows (`SELECT`, `WITH`). The other tools return what Impala and Ranger give.
Policies do not apply to queries made directly, through Hue or JDBC.

Policies are written in one file (`POLICY_FILE`), in TOML. Without the file no policy applies, and statements run as they were written
(one setting changes a statement without a policy file: `QUERY_NOT_IN_NULL_GUARD`, in [Settings](configuration.md#other)).
Start from [mcp/examples/policy.toml](../../mcp/examples/policy.toml).

```toml
[common]
masked_values = ['^M[A-Z]{7}$']
schema = {key = "customer_no", direct = ["customers"], safe = ["offices"]}

# these accounts see aggregates only, and no value that stands for fewer than 5 customers
[[policies]]
use = "small_count"
users = ["planner"]
minimum = 5

[[policies]]
use = "policies/own_customers.py:OwnCustomers"
users = ["advisor"]

[[policies]]
use = "display_masks"
masks = [['^M[A-Z]{7}$', 'M*******']]
```

- Text after `#` is a comment. The file can say why a rule is there.
- Write patterns in single quotes. Inside single quotes a `\` is written once (`'^\d{3}$'`).
- One policy is one `[[policies]]` block.

| `use` | What it does | Main values |
|---|---|---|
| `small_count` | The accounts in `users` may see aggregates only (counts, sums and the like, by group), and a result row is released only when it stands for `minimum` customers or more | `users`, `minimum`, `schema`, `masked_values` |
| `display_masks` | Shows values of a given form in the documented masked form | `masks`, (`users`) |
| `column_masks` | Changes the values only when every value of a column has that form | `masks`, (`users`) |
| `file.py:Class` | A policy the site wrote itself. The path is relative to the folder the policy file is in | The values that policy defines |

- The values in `common` go into every policy as defaults. A value of the same name in a policy's own entry wins.
- A policy without `users` applies to every account. `small_count` must have `users`.
- For one query, the policies that apply to the account are applied **in the order they are written**. Of the policies that change the statement, only the first is used.
- If the policy file has a mistake, the server does not start. This keeps it from coming up without the protection that was asked for.
- The number of policies in force is in `policies` of `/healthz`; their names are in the start-up log.
- `schema` tells `small_count` how the tables lead to a customer: `key` is the customer key, `direct` the tables that carry it, `paths` how the other tables reach one of those, and `safe` the tables with no customer in them. `minimum` is 5 when it is left out. Each value is explained in the example file.

**Changing the sentences**: every sentence the server writes is in the one file [messages.py](../../mcp/src/cloudera_mcp/messages.py). The default sentences are Korean. The sentences of the built-in policies (the `small_count.*` codes)
are changed under `[messages]` in the policy file. The `query.*` and `server.*` sentences cannot be changed there. For example, a site that calls its "customers" "subscribers" writes this.

```toml
[messages]
small_count.suppressed = "{rows} items that stand for fewer than {n} subscribers are not shown."
```

The words in braces are filled in by the server. A word may be left out, but a word the sentence does not have cannot be added.

**Site policies** are classes that inherit `cloudera_mcp.policies.Policy`. Site code imports only from `cloudera_mcp.policies`. A policy steps in at two places: before the run (`before`: change the statement or refuse it) and
after it (`after`: take out rows and columns, and attach a notice). [mcp/examples/policies/own_customers.py](../../mcp/examples/policies/own_customers.py) is
an example that shows a user only the data of their own customers. Do not copy this server's code and change it: keep your policy in the site's folder, beside the policy file.

<a id="result-format"></a>

## Result format

The result of `impala_execute_query` has the form below. A client goes by the **code**, not by the sentence. The sentence is for showing to people.

```json
{
  "columns": ["branch", "customers"], "rows": [["B101", 40]], "row_count": 1, "truncated": false, "duration_ms": 412,
  "suppressed_rows": 1,
  "notice": "고객 수가 5명 미만으로 좁혀지는 결과는 제공할 수 없습니다. 해당하는 1개 항목은 표시하지 않았습니다.",
  "notices": [{"code": "small_count.suppressed", "text": "고객 수가 5명 미만으로 ..."}],
  "policy": {"small_count_protection": "applied", "minimum_customers": 5, "outcome": "released 1 rows, suppressed 1", "executed_statement": "SELECT ..."}
}
```

- `notice`, `notices`, `suppressed_rows` and `policy` are there only when a policy did something.
- When the server refuses a statement without running it, it returns an error whose text ends with `refused[code]: sentence`. In front of it the MCP library puts `Error executing tool <tool name>: `. The sentence may be shown to the person who asked as it is.
- An error without a code (an error from Impala, for one) is system wording, and is better not shown to users as it is.

| Code | Meaning |
|---|---|
| `query.read_only`, `query.single_statement` | Only one statement is run, and only one that reads (refusal) |
| `query.unreadable` | The statement cannot be read, because a quote or a comment is not closed (refusal) |
| `query.timeout` | The query ran past the time limit and the cluster stopped it (refusal) |
| `server.rate_limited` | The user went over the call limit for one minute. Any tool can answer this (refusal) |
| `small_count.unverifiable` | The statement has a form in which the number of customers cannot be checked, so it was not run (refusal) |
| `small_count.suppressed` | Rows below the minimum were left out |
| `small_count.below_minimum` | Fewer customers than the minimum meet the conditions |
| `small_count.detail` | The rows are customer-level detail, so they were not released |
| `small_count.whole`, `small_count.difference` | Not released, because the missing values could be worked out from a total or a share, or by holding the result against an earlier one |
| `small_count.identifier_columns` | Columns that hold customer identification were left out |

Site policies use codes of their own (in the example: `own_customers.removed`).

The sentence for every code is in [Notices and refusals, in the tool reference](tools.md#codes).
