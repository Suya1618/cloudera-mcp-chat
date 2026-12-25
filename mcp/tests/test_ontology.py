from cloudera_mcp import ontology


def fake_atlas(calls):
    def atlas(method, path, params=None, body=None):
        calls.append((method, path, params, body))
        if path == "v2/glossary":
            return [{"guid": "g1", "name": "NL2SQL"}, {"guid": "g2", "name": "DEMO"}]
        if path == "v2/glossary/g1/detailed":
            return {"name": "NL2SQL", "shortDescription": "용어집 설명",
                    "categoryInfo": {"c1": {"name": "지표", "terms": [{"termGuid": "t1"}]}, "c2": {"name": "기간 표현", "terms": [{"termGuid": "t2"}]}},
                    "termInfo": {
                        "t1": {"name": "순매출", "shortDescription": "정상 결제 건 합계",
                               "longDescription": "동의어: 넷세일즈\n산식: 합계 - 취소\n출처: 문서.docx\n근거 문장: 원문"},
                        "t2": {"name": "이번 달", "shortDescription": "1일부터 어제까지", "longDescription": "기준일: 이번 달 1일 ~ 어제"},
                        "t3": {"name": "미분류", "shortDescription": "분류 없음", "longDescription": ""}}}
        if path == "v2/search/basic":
            return {"entities": [{"guid": "e1"}]} if body["typeName"] == "iceberg_table" else {}
        if path == "v2/entity/bulk":
            return {"entities": [{"guid": "e1", "attributes": {"name": "payments", "comment": "결제 내역", "columns": [{"guid": "k2"}, {"guid": "k1"}, {"guid": "k3"}]}}],
                    "referredEntities": {
                        "k1": {"attributes": {"name": "paid_dt", "type": "date", "comment": "결제일", "position": 0},
                               "relationshipAttributes": {"meanings": [{"displayText": "순매출"}, {"displayText": "삭제됨", "relationshipStatus": "DELETED"}]}},
                        "k2": {"attributes": {"name": "customer_name", "type": "string", "position": 1}, "classifications": [{"typeName": "PII_NAME"}]},
                        "k3": {"status": "DELETED", "attributes": {"name": "old_col", "type": "int", "position": 2}}}}
        raise AssertionError(path)
    return atlas


def test_document_contains_tables_columns_and_terms():
    calls = []
    doc = ontology.fetch(fake_atlas(calls), "sales", ["nl2sql"], ["iceberg_table", "hive_table"])
    text = doc["ontology"]
    assert (doc["tables"], doc["columns"], doc["terms"], doc["glossaries"]) == (1, 2, 3, ["NL2SQL"])
    assert "### sales.payments" in text and "결제 내역" in text
    assert "- `paid_dt` date: 결제일 (용어: 순매출)" in text and "- `customer_name` string (분류: PII_NAME)" in text
    assert text.index("`paid_dt`") < text.index("`customer_name`") and "old_col" not in text and "삭제됨" not in text
    assert "### 지표 (1)" in text and "- **순매출**: 정상 결제 건 합계" in text and "  - 산식: 합계 - 취소" in text
    assert "### 기간 표현 (1)" in text and "### 기타 (1)" in text
    assert "출처" not in text and "근거 문장" not in text
    assert not any(c[1] == "v2/glossary/g2/detailed" for c in calls)  # only the configured glossary
    search = next(c for c in calls if c[1] == "v2/search/basic")
    assert search[3]["entityFilters"]["attributeValue"] == "sales."


def test_provenance_can_be_included():
    assert "출처: 문서.docx" in ontology.fetch(fake_atlas([]), "sales", ["NL2SQL"], ["iceberg_table"], include_provenance=True)["ontology"]


def test_cache_is_per_key():
    cache, built = ontology.OntologyCache(60), []
    make = lambda: built.append(1) or {"n": len(built)}
    assert cache.get(("advisor", "db"), make) == {"n": 1} and cache.get(("advisor", "db"), make) == {"n": 1}
    assert cache.get(("admin_user", "db"), make) == {"n": 2}


def test_excluded_tables_and_code_values():
    doc = ontology.fetch(fake_atlas([]), "sales", ["NL2SQL"], ["iceberg_table"], exclude_tables=["PAYMENTS"],
                         code_rows=[["PAYMENT_STATUS", "결제상태", "10", "정상"], ["PAYMENT_STATUS", "결제상태", "90", "취소"], ["CHANNEL_CD", "판매경로", "03", "온라인"]])
    assert doc["tables"] == 0 and "payments" not in doc["ontology"] and doc["codes"] == 3
    assert "- PAYMENT_STATUS (결제상태): 10=정상, 90=취소" in doc["ontology"] and "- CHANNEL_CD (판매경로): 03=온라인" in doc["ontology"]


def test_restricted_classification_marks_table_without_columns():
    calls = []
    base = fake_atlas(calls)
    def atlas(method, path, params=None, body=None):
        data = base(method, path, params, body)
        if path == "v2/entity/bulk":
            data["entities"][0]["classifications"] = [{"typeName": "NOT_APPROVED"}]
        return data
    doc = ontology.fetch(atlas, "sales", ["NL2SQL"], ["iceberg_table"], restricted_classifications=["not_approved"])
    text = doc["ontology"]
    assert doc["tables"] == 1 and doc["restricted_tables"] == 1 and doc["columns"] == 0
    assert "### sales.payments [분류: NOT_APPROVED]" in text and "사용 금지" in text and "`paid_dt`" not in text


def test_description_corrections_are_shown_next_to_the_database_comment():
    d = ontology._describe
    assert d({"comment": "생년월일", "description": "생년월일"}) == "생년월일"
    assert d({"comment": "생년월일", "description": ""}) == "생년월일" and d({"description": "설명만"}) == "설명만"
    assert d({"comment": "생년월일", "description": "[참고] 문자형 YYYY-MM-DD"}) == "생년월일 / [참고] 문자형 YYYY-MM-DD"
    assert d({"comment": "생년월일", "description": "생년월일. 문자형"}) == "생년월일. 문자형"


def test_glossary_is_found_after_a_rename_and_foreign_term_links_are_left_out():
    def atlas(method, path, params=None, body=None):
        if path == "v2/glossary":
            return [{"guid": "g1", "name": "새 이름", "qualifiedName": "OLD_NAME"}, {"guid": "g2", "name": "연습"}]
        if path == "v2/glossary/g1/detailed":
            return {"name": "새 이름", "termInfo": {"t1": {"name": "순매출", "shortDescription": "합계"}}}
        if path == "v2/search/basic":
            return {"entities": [{"guid": "e1"}]} if body["typeName"] == "iceberg_table" else {}
        if path == "v2/entity/bulk":
            return {"entities": [{"guid": "e1", "attributes": {"name": "payments", "columns": [{"guid": "k1"}]}}],
                    "referredEntities": {"k1": {"attributes": {"name": "fee", "type": "bigint", "position": 0}, "relationshipAttributes": {
                        "meanings": [{"guid": "t1", "displayText": "순매출"}, {"guid": "x9", "displayText": "연습용어"}]}}}}
        raise AssertionError(path)

    for configured in ("OLD_NAME", "새 이름"):
        result = ontology.fetch(atlas, "sales", [configured], ["iceberg_table"])
        assert result["terms"] == 1 and "용어: 순매출)" in result["ontology"]
        assert "연습용어" not in result["ontology"]
    # with no glossary chosen, every linked term is shown
    assert "연습용어" in ontology.fetch(lambda *a, **k: atlas(*a, **k) if a[1] != "v2/glossary/g2/detailed" else {}, "sales", [], ["iceberg_table"])["ontology"]


def test_masking_tags_stay_out_of_the_document_and_the_cache_can_be_cleared():
    def atlas(method, path, params=None, body=None):
        if path == "v2/glossary":
            return []
        if path == "v2/search/basic":
            return {"entities": [{"guid": "e1"}]} if body["typeName"] == "iceberg_table" else {}
        if path == "v2/entity/bulk":
            return {"entities": [{"guid": "e1", "classifications": [{"typeName": "MASK_TABLE"}], "attributes": {"name": "customers", "columns": [{"guid": "k1"}]}}],
                    "referredEntities": {"k1": {"attributes": {"name": "phone", "type": "string", "position": 0},
                                                "classifications": [{"typeName": "PII_PHONE"}, {"typeName": "MASK_CONTACT"}]}}}
        raise AssertionError(path)
    document = ontology.fetch(atlas, "sales", [], ["iceberg_table"], hidden_tag_prefixes=["MASK_"])["ontology"]
    assert "PII_PHONE" in document and "MASK_" not in document
    assert "MASK_CONTACT" in ontology.fetch(atlas, "sales", [], ["iceberg_table"])["ontology"]

    cache, built = ontology.OntologyCache(300), []
    build = lambda: built.append(1) or {"n": len(built)}
    assert cache.get(("u",), build) == cache.get(("u",), build) == {"n": 1}
    cache.clear()
    assert cache.get(("u",), build) == {"n": 2}
