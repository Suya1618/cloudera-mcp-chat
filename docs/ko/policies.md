# 결과 정책

[문서 안내](README.md) | [English](../en/policies.md)

권한 판단은 Ranger가 합니다. 결과 정책은 Ranger로 할 수 없는 것, 곧 **결과를 봐야 판단되는 것**만 맡습니다.
정책은 `impala_execute_query`에만, 그중 행을 읽는 문장(`SELECT`, `WITH`)에만 적용됩니다. 다른 도구는 Impala와 Ranger가 주는 대로 돌려줍니다.
Hue나 JDBC로 직접 접속한 조회에는 적용되지 않습니다.

정책은 파일 하나(`POLICY_FILE`)에 TOML 형식으로 적습니다. 파일이 없으면 아무 정책도 적용되지 않고 조회문은 쓴 그대로 실행됩니다
(정책 파일 없이 조회문을 바꾸는 설정이 하나 있습니다. [설정](configuration.md#other)의 `QUERY_NOT_IN_NULL_GUARD`입니다).
[mcp/examples/policy.toml](../../mcp/examples/policy.toml)에서 시작하세요.

```toml
[common]
masked_values = ['^M[A-Z]{7}$']
schema = {key = "customer_no", direct = ["customers"], safe = ["offices"]}

# 이 계정들은 집계만 보고, 고객 5명 미만인 값은 보지 못한다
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

- `#` 뒤는 주석입니다. 규칙을 왜 넣었는지 파일에 적어 둘 수 있습니다.
- 패턴은 작은따옴표로 씁니다. 작은따옴표 안에서는 `\`를 한 번만 씁니다(`'^\d{3}$'`).
- 정책 하나가 `[[policies]]` 한 묶음입니다.

| `use` | 하는 일 | 주요 값 |
|---|---|---|
| `small_count` | `users`의 계정은 집계만 볼 수 있고, 결과 행은 고객이 `minimum`명 이상일 때만 내보냅니다 | `users`, `minimum`, `schema`, `masked_values` |
| `display_masks` | 정해진 형식의 값을 문서화된 가림 형식으로 보여 줍니다 | `masks`, (`users`) |
| `column_masks` | 한 열의 값이 모두 그 형식일 때만 바꿔 보여 줍니다 | `masks`, (`users`) |
| `파일.py:클래스` | 사이트가 직접 쓴 정책. 경로는 정책 파일이 있는 폴더 기준입니다 | 그 정책이 정한 값 |

- `common`의 값은 모든 정책에 기본으로 들어가고, 정책 항목에 같은 이름이 있으면 그 값이 이깁니다.
- `users`가 없는 정책은 모든 계정에 적용됩니다. `small_count`는 `users`가 꼭 있어야 합니다.
- 한 조회에는 그 계정에 해당하는 정책이 **적힌 순서대로** 적용됩니다. 조회문을 바꾸는 정책은 그중 첫 번째 것만 쓰입니다.
- 정책 파일에 틀린 곳이 있으면 서버는 시작하지 않습니다. 요청한 보호 없이 뜨는 일을 막기 위해서입니다.
- 적용 중인 정책 수는 `/healthz`의 `policies`, 이름은 시작 로그에서 확인합니다.
- `schema`는 `small_count`에게 테이블이 고객으로 이어지는 길을 알려 줍니다. `key`는 고객 키, `direct`는 그 키가 있는 테이블, `paths`는 다른 테이블이 그 테이블에 닿는 길, `safe`는 고객이 없는 테이블입니다. `minimum`은 적지 않으면 5입니다. 값마다 설명은 예시 파일에 있습니다.

**안내 문구 바꾸기**: 서버가 쓰는 문장은 모두 [messages.py](../../mcp/src/cloudera_mcp/messages.py) 한 파일에 있습니다. 포함된 정책의 문장(`small_count.*` 코드)은
정책 파일의 `[messages]`에서 바꿉니다. `query.*`와 `server.*` 문장은 여기서 바꿀 수 없습니다. 예를 들어 "고객"을 "가입자"로 부르는 곳이라면 이렇게 적습니다.

```toml
[messages]
small_count.suppressed = "가입자 {n}명 미만인 항목 {rows}개는 표시하지 않았습니다."
```

중괄호 안의 낱말은 서버가 채웁니다. 뺄 수는 있지만 그 문장에 없는 낱말을 새로 넣을 수는 없습니다.

**사이트 전용 정책**은 `cloudera_mcp.policies.Policy`를 상속한 클래스입니다. 사이트 코드는 `cloudera_mcp.policies`에서만 가져다 씁니다. 실행 전(`before`: 조회문을 바꾸거나 거절)과
실행 후(`after`: 행·열을 빼고 안내를 붙임) 두 곳에 끼어듭니다. [mcp/examples/policies/own_customers.py](../../mcp/examples/policies/own_customers.py)가
본인 고객 자료만 보여 주는 예시입니다. 이 서버의 코드를 복사해 고치지 말고, 사이트 폴더에 정책 파일과 함께 두세요.

<a id="result-format"></a>

## 결과 형식

`impala_execute_query`의 결과는 아래 형식입니다. 클라이언트는 문장이 아니라 **코드**를 보고 판단합니다. 문장은 사람에게 보여 주는 용도입니다.

```json
{
  "columns": ["지점", "고객수"], "rows": [["B101", 40]], "row_count": 1, "truncated": false, "duration_ms": 412,
  "suppressed_rows": 1,
  "notice": "고객 수가 5명 미만으로 좁혀지는 결과는 제공할 수 없습니다. 해당하는 1개 항목은 표시하지 않았습니다.",
  "notices": [{"code": "small_count.suppressed", "text": "고객 수가 5명 미만으로 ..."}],
  "policy": {"small_count_protection": "applied", "minimum_customers": 5, "outcome": "released 1 rows, suppressed 1", "executed_statement": "SELECT ..."}
}
```

- `notice`, `notices`, `suppressed_rows`, `policy`는 정책이 무언가를 했을 때만 들어갑니다.
- 서버가 조회문을 실행하지 않고 거절하면 오류로 돌려주고, 글은 `refused[코드]: 문장`으로 끝납니다. 그 앞에는 MCP 라이브러리가 `Error executing tool <도구 이름>: `을 붙입니다. 이 문장은 요청한 사람에게 그대로 보여 줘도 됩니다.
- 코드가 없는 오류(Impala가 낸 오류 등)는 시스템 문구이므로 사용자에게 그대로 보여 주지 않는 것이 좋습니다.

| 코드 | 뜻 |
|---|---|
| `query.read_only`, `query.single_statement` | 조회문 하나만, 읽기만 실행합니다 (거절) |
| `query.unreadable` | 따옴표나 주석이 닫히지 않아 조회문을 읽을 수 없습니다 (거절) |
| `query.timeout` | 조회 시간이 제한을 넘어 클러스터가 중단했습니다 (거절) |
| `server.rate_limited` | 한 사용자의 1분 호출 한도를 넘었습니다. 어느 도구에서나 날 수 있습니다 (거절) |
| `small_count.unverifiable` | 고객 수를 확인할 수 없는 형태라 실행하지 않았습니다 (거절) |
| `small_count.suppressed` | 기준 미만인 행을 뺐습니다 |
| `small_count.below_minimum` | 조건에 맞는 고객이 기준 미만입니다 |
| `small_count.detail` | 고객 단위 상세라 내보내지 않았습니다 |
| `small_count.whole`, `small_count.difference` | 합계·비중이나 앞선 결과와 견주면 빠진 값을 계산할 수 있어 내보내지 않았습니다 |
| `small_count.identifier_columns` | 고객 식별 정보가 담긴 열을 뺐습니다 |

사이트 전용 정책은 자기 코드를 씁니다(예시: `own_customers.removed`).

코드마다의 문장은 [도구 명세의 안내와 거절 코드](tools.md#codes)에 있습니다.
