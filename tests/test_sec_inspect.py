import io
import zipfile

from swing_bot import sec_inspect


def make_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("SUBMISSION.tsv", "ACCESSION_NUMBER\tFILING_DATE\tISSUERTRADINGSYMBOL\nA1\t02-JAN-2015\tXYZ\nA2\t03-JAN-2015\tABC\n")
        z.writestr("NONDERIV_TRANS.tsv", "ACCESSION_NUMBER\tTRANS_CODE\tTRANS_SHARES\nA1\tP\t100\n")
        z.writestr("FORM345_metadata.json", "{}")
    return buf.getvalue()


def test_describe_lists_tables_columns_and_rows():
    info = sec_inspect.describe(make_zip())
    assert info["SUBMISSION.tsv"]["rows"] == 2
    assert info["SUBMISSION.tsv"]["columns"] == ["ACCESSION_NUMBER", "FILING_DATE", "ISSUERTRADINGSYMBOL"]
    assert info["NONDERIV_TRANS.tsv"]["sample"][0]["TRANS_CODE"] == "P"
    assert info["FORM345_metadata.json"]["rows"] is None


def test_find_zip_url_resolves_relative_and_absolute_links():
    html = ('<a href="/files/structureddata/data/foo/2014q4_form345.zip">Q4</a>'
            '<a href="https://www.sec.gov/x/2015q1_form345.zip">Q1</a><a href="/other.pdf">doc</a>')
    assert sec_inspect.find_zip_url(html, "2015q1") == "https://www.sec.gov/x/2015q1_form345.zip"
    assert sec_inspect.find_zip_url(html, "2014q4") == "https://www.sec.gov/files/structureddata/data/foo/2014q4_form345.zip"
    assert sec_inspect.find_zip_url(html, "2016q1") is None


def test_fetch_reads_the_page_then_downloads_the_link_it_found(monkeypatch):
    seen = []

    class R:
        def __init__(self, code, content=b"", text=""):
            self.status_code, self.content, self.text = code, content, text

    class S:
        headers = {}
        def get(self, url, timeout=0):
            seen.append((url, dict(self.headers)))
            if url == sec_inspect.PAGE:
                return R(200, b"x", '<a href="/dl/2015q1_form345.zip">z</a>')
            return R(200, make_zip())
    monkeypatch.setenv("SEC_USER_AGENT", "test-project test@example.invalid")
    blob = sec_inspect.fetch("2015q1", session=S())
    assert blob[:2] == b"PK" and [u for u, _ in seen] == [sec_inspect.PAGE, "https://www.sec.gov/dl/2015q1_form345.zip"]
    assert all(h["User-Agent"] == "test-project test@example.invalid" for _, h in seen)


def test_blank_user_agent_stops_before_any_request(monkeypatch):
    import pytest
    monkeypatch.setenv("SEC_USER_AGENT", "   ")
    calls = []

    class S:
        headers = {}
        def get(self, url, timeout=0):
            calls.append(url)
    with pytest.raises(SystemExit):
        sec_inspect.fetch("2015q1", session=S())
    assert calls == []
