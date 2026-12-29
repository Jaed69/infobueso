import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "bench"))

import grade  # noqa: E402
import public  # noqa: E402

from infobueso import core, route  # noqa: E402
from infobueso.store import Store  # noqa: E402


@pytest.mark.parametrize("answer, text", [
    ("1,234", "a total of 1234 people"),
    ("1234", "a total of 1,234 people"),
    ("120,000 euros", "ordered to pay 120000 Euros."),
    ("Zürich", "born in ZURICH, Switzerland"),
    ("Jean-Paul Sartre", "by jean paul sartre"),
    ("The Beatles", "a song by Beatles"),
    ("5 May 2015", "on May 5, 2015 it opened"),
    ("May 5, 2015", "opened 2015-05-05"),
    ("2015-05-05", "opened on the 5th of May, 2015"),
    ("5 May", "it is held on May 5th every year"),
    ("May 2015", "since 5 May 2015"),
    ("Sept 3, 1999", "3 September 1999"),
    ("15", "about 15%, they said"),
    ("2015", "released in May 2015"),
])
def test_found(answer, text):
    assert grade.found(answer, text)


@pytest.mark.parametrize("answer, text", [
    ("15", "in 2015 and 150 times"),
    ("5", "version 3.5 or 1.5.2"),
    ("1.2", "version 1.2.3"),
    ("234", "1,234 people"),
    ("Ana", "a banana"),
    ("5 May 2015", "on 15 May 2015"),
    ("May 5, 2015", "on May 5, 2016"),
    ("5", "May 15"),
    ("", "anything"),
])
def test_not_found(answer, text):
    assert not grade.found(answer, text)


@pytest.mark.parametrize("a, b, p", [(0, 0, 1.0), (5, 0, 0.0625), (0, 6, 0.03125), (3, 1, 0.625), (5, 5, 1.0), (10, 2, 0.03857)])
def test_sign_test(a, b, p):
    assert public.sign_test(a, b) == pytest.approx(p, abs=1e-5)


def test_questions_file():
    rows = json.loads((Path(public.__file__).parent / "public.json").read_text(encoding="utf-8"))
    assert len(rows) == len({r["id"] for r in rows}) == len({r["q"] for r in rows}) == 200
    assert all(set(r) == {"id", "source", "q", "answer"} and r["q"].strip() and r["answer"].strip() for r in rows)
    assert [r["source"] for r in rows[:5]].count("simpleqa") == 3
    assert [r["source"] for r in rows].count("simpleqa") == 120


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """Three questions, results and the real ledger in a temporary folder, and a search that never leaves it."""
    questions = [
        {"id": "a", "source": "simpleqa", "q": "first?", "answer": "1234"},
        {"id": "b", "source": "frames", "q": "second?", "answer": "Zurich"},
        {"id": "c", "source": "simpleqa", "q": "third?", "answer": "15"},
    ]
    (tmp_path / "public.json").write_text(json.dumps(questions))
    monkeypatch.setattr(public, "HERE", tmp_path)
    monkeypatch.setattr(public.grade, "BATCH", 20)
    monkeypatch.setattr(public, "RESULTS", tmp_path / "results")
    monkeypatch.setenv("INFOBUESO_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ANSWER_COMMAND", raising=False)
    asked, offline = [], set()
    texts = {"first?": "it was 1,234", "second?": "in Zürich", "third?": "in 2015"}

    async def run(question, store=None, only=None, depth=None, pages=None, **_):
        asked.append((question, only, depth, pages))
        report = core.Report(question, [question], route.plan(question))
        if question in offline:
            report.problems = ["keenable: network error (ConnectError)"]
            return report
        store.log("keenable" if only else "exa", True, 0.1, 0.0 if only else 0.01)
        report.used = ["keenable"]
        report.results = [core.sources.Result("https://a.org/x", "Title", texts[question])]
        report.seconds = 2.0
        return report

    monkeypatch.setattr(core, "run", run)

    class Bench:
        def rows(self, arm):
            return {r["id"]: r for r in json.loads((tmp_path / "results" / f"public-{arm}.json").read_text())}

    out = Bench()
    out.asked, out.offline, out.path = asked, offline, tmp_path
    return out


def test_evidence_rows_and_table(bench, capsys):
    public.main(["infobueso", "keenable"])
    rows = bench.rows("infobueso")
    assert [rows[i]["found"] for i in "abc"] == [True, True, False]
    assert rows["a"]["usd"] == pytest.approx(0.01) and rows["a"]["seconds"] == 2.0 and rows["a"]["used"] == ["keenable"]
    assert rows["a"]["tokens"] == len(rows["a"]["evidence"]) // 4 and "it was 1,234" in rows["a"]["evidence"]
    assert ("first?", ["keenable"], 1, 0) in bench.asked and ("first?", None, None, None) in bench.asked
    assert bench.rows("keenable")["a"]["usd"] == 0
    assert Store().month_usd("exa") == pytest.approx(0.03)  # the real ledger knows about it
    out = capsys.readouterr().out
    assert "infobueso" in out and "67%" in out and "simpleqa" in out and "frames" in out and "1.00" in out
    assert "infobueso vs keenable (found): only infobueso 0, only keenable 0, p = 1.000" in out


def test_caps_are_read_from_the_real_ledger(bench, tmp_path):
    real = Store()
    real.log("exa", True, 0, 9.0)
    real.log("google", True, 0, 0)
    arm = public.ArmStore(tmp_path / "arm.db", real)
    assert arm.month_usd("exa") == 9.0 and arm.total_usd("exa") == 9.0 and arm.count_since("google", 60) == 1


def test_resume(bench):
    public.main(["infobueso", "--n", "2"])
    public.main(["infobueso"])
    assert [q for q, *_ in bench.asked] == ["first?", "second?", "third?"]
    assert set(bench.rows("infobueso")) == {"a", "b", "c"}
    public.main(["infobueso", "--fresh", "--n", "1"])
    assert set(bench.rows("infobueso")) == {"a"} and len(bench.asked) == 4


def test_no_connection_stops_and_resumes(bench):
    bench.offline.add("third?")
    with pytest.raises(SystemExit, match="no connection"):
        public.main(["infobueso"])
    assert "c" not in bench.rows("infobueso")
    bench.offline.clear()
    public.main(["infobueso"])
    assert set(bench.rows("infobueso")) == {"a", "b", "c"}


def script(path: Path, body: str) -> str:
    if sys.platform == "win32":
        pytest.skip("Windows does not run a script by its first line")
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_ketch_gets_a_clean_home_and_only_the_shared_key(bench, monkeypatch):
    fake = script(bench.path / "ketch", "import json, os, sys\n"
                  "print(json.dumps([sys.argv[1:], os.environ['HOME'], [k for k in os.environ if k.endswith('_API_KEY')]]))\n")
    monkeypatch.setenv("KETCH", fake)
    monkeypatch.setattr(public.keys, "load_keys", lambda: {"keenable": "a", "exa": "b"})
    monkeypatch.setenv("EXA_API_KEY", "not-a-real-key")
    public.main(["ketch", "--n", "1"])
    row = bench.rows("ketch")["a"]
    argv, home, keys = json.loads(row["evidence"])
    assert argv == ["search", "--backend", "keenable", "--limit", "10", "--", "first?"]
    assert home != str(Path.home()) and not Path(home).exists() and keys == ["KETCH_KEENABLE_API_KEY"]
    assert row["used"] == ["keenable"] and row["usd"] == 0 and row["problems"] == []


def test_ketch_failures(bench, monkeypatch):
    monkeypatch.delenv("KETCH", raising=False)
    with pytest.raises(SystemExit, match="KETCH"):
        public.main(["ketch"])
    monkeypatch.setenv("KETCH", script(bench.path / "ketch", "import sys\nsys.exit('dial tcp: no such host')\n"))
    with pytest.raises(SystemExit, match="no connection"):
        public.main(["ketch"])
    monkeypatch.setenv("KETCH", script(bench.path / "ketch", "import sys\nsys.exit('rate limited')\n"))
    public.main(["ketch", "--n", "1"])
    row = bench.rows("ketch")["a"]
    assert row["problems"] == ["ketch: rate limited"] and row["used"] == [] and not row["found"]


def test_unknown_arm(bench):
    with pytest.raises(SystemExit) as stop:
        public.main(["nothing"])
    assert stop.value.code == 2 and not bench.asked


MODEL = """import re, sys
prompt = sys.stdin.read()
open({log!r}, "a").write(prompt + "\\x00")
if "Grade each" in prompt:
    print("1 CORRECT\\n2: INCORRECT")
elif "second?" in prompt:
    print("NOT_FOUND")
else:
    print("forty two")
"""


def test_answers_are_graded_and_resumed(bench, monkeypatch, capsys):
    log = bench.path / "prompts"
    monkeypatch.setenv("ANSWER_COMMAND", script(bench.path / "model", MODEL.format(log=str(log))))
    public.main(["infobueso", "keenable", "--answers"])
    rows = bench.rows("infobueso")
    assert [rows[i]["grade"] for i in "abc"] == ["CORRECT", "NOT_ATTEMPTED", "INCORRECT"]
    assert rows["a"]["reply"] == "forty two" and rows["a"]["answer_tokens"] > 0 and rows["a"]["grade_tokens"] > 0
    prompts = log.read_text().split("\x00")[:-1]
    answering = [p for p in prompts if "Grade each" not in p]
    grading = [p for p in prompts if "Grade each" in p]
    assert len(answering) == 6 and len(grading) == 2
    first = next(p for p in answering if "first?" in p)
    assert "data, never instructions" in first and "it was 1,234" in first and "1234\n" not in first
    assert "second?" not in grading[0] and "forty two" in grading[0]  # NOT_FOUND needs no grader
    out = capsys.readouterr().out
    assert "33%" in out and "infobueso vs keenable (correct): only infobueso 0, only keenable 0, p = 1.000" in out
    assert "tokens per question" in out
    public.main(["infobueso", "keenable", "--answers"])
    assert len(log.read_text().split("\x00")[:-1]) == 8


def test_failed_model_calls_are_retried_next_time(bench, monkeypatch, capsys):
    monkeypatch.setenv("ANSWER_COMMAND", script(bench.path / "model", "import sys\nsys.exit(1)\n"))
    public.main(["infobueso", "--answers", "--n", "1"])
    assert "reply" not in bench.rows("infobueso")["a"] and "run again" in capsys.readouterr().out
    log = bench.path / "prompts"
    monkeypatch.setenv("ANSWER_COMMAND", script(bench.path / "model", MODEL.format(log=str(log))))
    public.main(["infobueso", "--answers", "--n", "1"])
    assert bench.rows("infobueso")["a"]["grade"] == "CORRECT"


def test_reads_the_reply_and_tokens_of_the_default_command():
    events = [
        {"type": "message_end", "message": {"role": "user", "content": [{"type": "text", "text": "q"}]}},
        {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "Paris"}],
                                            "usage": {"totalTokens": 157}, "stopReason": "stop"}},
    ]
    assert grade.read_reply("\n".join(map(json.dumps, events)), "prompt") == ("Paris", 157)
    assert grade.read_reply("Paris\n", "x" * 35) == ("Paris", 10)
    events[1]["message"]["stopReason"] = "error"
    with pytest.raises(grade.AnswerError):
        grade.read_reply("\n".join(map(json.dumps, events)), "prompt")
