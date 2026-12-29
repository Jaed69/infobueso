import asyncio
import json
import os

import httpx
import pytest

from infobueso import core, rank, reader, route
from infobueso.cli import main
from infobueso.engines import Context, Result, search
from infobueso.store import NAMES, Store, load_keys, save_keys


@pytest.fixture(autouse=True)
def every_program_installed(monkeypatch):
    monkeypatch.setattr("infobueso.engines.shutil.which", lambda name: f"/bin/{name}")


@pytest.mark.parametrize("question, topic", [
    ("Ley 31435 libro de reclamaciones plazo 15 días hábiles", "law"),
    ("GDPR fines for a missing data processing agreement", "law"),
    ("Keiningham 2007 longitudinal examination of net promoter Journal of Marketing", "academic"),
    ("SOP-guided LLM agent benchmark structured workflow accuracy arXiv 2025", "academic"),
    ("junior data analyst internship Madrid 2026", "jobs"),
    ("cheap hotels in Lisbon phone number", "local"),
    ("basketball court size", "general"),
    ("Vue custom directive example", "general"),
    ("Meltano license MIT open source", "code"),
    ("Guaman Poma manuscript Royal Danish Library", "general"),
])
def test_topic(question, topic):
    assert route.topic_of(question) == topic


@pytest.mark.parametrize("question, depth", [
    ("Meltano license", 0),
    ("Ley 31435 libro de reclamaciones plazo 15 días hábiles", 1),
    ("últimas noticias de Anthropic", 1),
    ("SQLMesh vs dbt Core 2026 small team PostgreSQL license", 2),
    ("investiga a fondo cómo medir la satisfacción en restaurantes", 3),
])
def test_depth(question, depth):
    assert route.depth_of(question)[0] == depth


@pytest.mark.parametrize("question, parts", [
    ("compare licenses of Airbyte, Meltano and Windmill", ["Airbyte licenses", "Meltano licenses", "Windmill licenses"]),
    ("SQLMesh vs dbt Core license comparison", ["SQLMesh license", "dbt Core license"]),
    ("teletrabajo en Perú: ley, reglamento y desconexión digital",
     ["teletrabajo en Perú ley", "teletrabajo en Perú reglamento", "teletrabajo en Perú desconexión digital"]),
    ("What is Meltano? Who owns it now?", ["What is Meltano", "Meltano Who owns it now"]),
    # Shapes that only look like several questions
    ("Romeo and Juliet publication date", []), ("Peru vs Chile", []), ("Meltano license", []),
    ("Error: cannot find module foo and bar", []), ("Moffatt v. Air Canada decision, damages and total", []),
])
def test_split(question, parts):
    assert route.split(question) == parts


def test_the_question_is_split_only_when_nobody_chose_the_searches(tmp_path):
    good = {"keenable": ([hit("https://k.com", "compare licenses of A and B")], "")}
    _, calls = ask(tmp_path, "compare licenses of A and B", good, pages=0)
    assert [q for name, q in calls if name == "keenable"] == ["compare licenses of A and B", "A licenses", "B licenses"]
    _, calls = ask(tmp_path, "compare licenses of A and B", good, pages=0, extra=["mine"])
    assert [q for name, q in calls if name == "keenable"] == ["compare licenses of A and B", "mine"]
    _, calls = ask(tmp_path, "compare licenses of A and B", good, only=["keenable"])
    assert [q for _, q in calls] == ["compare licenses of A and B"]


def test_agent_choice_wins_over_rules():
    plan = route.plan("Meltano license", depth=3, topic="academic")
    assert (plan.depth, plan.topic) == (3, "academic")
    assert "openalex" in plan.engines


def test_same_document_is_merged_and_agreement_ranks_first():
    a = [Result("https://a.com/only", "Only in A", engines=["x"]),
         Result("https://www.b.com/doc/?utm_source=z", "Doc", "short", engines=["x"])]
    b = [Result("https://b.com/doc", "Doc", "a longer snippet", engines=["y"])]
    fused = rank.fuse([a, b])
    assert [r.title for r in fused] == ["Doc", "Only in A"]
    assert fused[0].engines == ["x", "y"] and fused[0].snippet == "a longer snippet"


def test_arxiv_and_its_doi_are_the_same_paper():
    assert rank.canonical("https://arxiv.org/pdf/2309.15217v2") == \
        rank.canonical("https://doi.org/10.48550/arXiv.2309.15217")


def test_one_site_cannot_fill_the_list():
    many = [Result(f"https://one.com/{i}", f"Page {i}") for i in range(6)] + [Result("https://two.com/", "Other")]
    assert rank.fuse([many], keep=4)[3].url == "https://two.com/"


def test_passages_keep_the_answer_from_a_long_page():
    page = "\n\n".join([f"Relleno número {i} " + "texto sin relación " * 30 for i in range(40)])
    page += "\n\nEl plazo de respuesta es de quince días hábiles improrrogables."
    assert "quince días hábiles" in rank.passages("plazo de respuesta días hábiles", page)


def fake_search(answers, calls):
    async def run(context, engine, query, count, since, max_age):
        calls.append((engine, query))
        return answers.get(engine, ([], "offline"))
    return run


async def fake_read(context, url):
    return ("", "cerrada") if "closed" in url else (f"text of {url}", "")


def ask(tmp_path, question, answers, **options):
    calls = []
    report = asyncio.run(core.run(question, store=Store(tmp_path / "t.db"), keys={"exa": "k"},
                                  search=fake_search(answers, calls), read=fake_read, **options))
    return report, calls


def hit(url, title):
    return Result(url, title, engines=["e"])


def test_quick_question_uses_one_engine_and_opens_nothing(tmp_path):
    report, calls = ask(tmp_path, "Meltano license", {"keenable": ([hit("https://m.com", "Meltano license")], "")})
    assert [c[0] for c in calls] == ["keenable"]
    assert report.pages == [] and not report.escalated


def test_quick_question_with_weak_results_asks_another_engine_and_opens_pages(tmp_path):
    report, calls = ask(tmp_path, "Meltano license", {
        "keenable": ([hit("https://x.com", "Unrelated")], ""),
        "exa": ([hit("https://m.com", "Meltano license")], "")})
    assert [c[0] for c in calls] == ["keenable", "exa"]
    assert report.escalated and len(report.pages) == 2


def test_failed_engine_is_replaced_and_reported(tmp_path):
    good = ([hit("https://k.com", "Ley 31435 libro reclamaciones plazo")], "")
    report, calls = ask(tmp_path, "Ley 31435 libro de reclamaciones plazo de respuesta", {
        "keenable": good, "parallel": good}, depth=1)
    assert [c[0] for c in calls] == ["keenable", "exa", "parallel"]
    assert report.problems == ["exa: offline"]


def test_a_normal_question_stops_when_the_first_engine_covers_it(tmp_path):
    question = "Ley 31435 libro de reclamaciones plazo de respuesta"
    good = ([hit("https://k.com", "Ley 31435: plazo de respuesta del libro de reclamaciones")], "")
    weak = ([hit("https://x.com", "Something else")], "")
    report, calls = ask(tmp_path, question, {"keenable": good, "exa": good})
    assert ([c[0] for c in calls], report.pages, report.enough) == (["keenable"], [], True)
    report, calls = ask(tmp_path, question, {"keenable": weak, "exa": good})
    assert ([c[0] for c in calls], report.pages, report.enough) == (["keenable", "exa", "parallel"], [], False)
    # Whoever chooses the depth, the pages or the searches gets all of it.
    for choice in (dict(depth=1), dict(pages=1), dict(extra=["another fact"])):
        report, calls = ask(tmp_path, question, {"keenable": good, "exa": good}, **choice)
        assert "exa" in [c[0] for c in calls] and len(report.pages) == choice.get("pages", 0)


def test_the_other_engines_are_asked_together_and_a_slow_first_one_is_not_waited_for(tmp_path, monkeypatch):
    def timed(delays):
        async def search(context, name, query, *_):
            await asyncio.sleep(delays[name])
            return [hit(f"https://{name}.com", "Something else")], ""

        return asyncio.run(core.run("Ley 31435 libro de reclamaciones plazo", store=Store(tmp_path / "t.db"),
                                    keys={"exa": "k"}, search=search, read=fake_read))

    report = timed({"keenable": 0, "exa": 0.3, "parallel": 0.3})
    assert report.used == ["keenable", "exa", "parallel"] and report.seconds < 0.5
    monkeypatch.setattr(core, "PATIENCE", 0.05)
    report = timed({"keenable": 5, "exa": 0.1, "parallel": 0.1})
    assert report.used == ["exa", "parallel"]
    assert report.seconds < 1 and "keenable: too slow, not waited for" in report.problems


def test_a_slow_paper_index_is_not_waited_for_when_the_web_answered(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "EXTRA_NORMAL", 0.1)

    def timed(web):
        async def search(context, name, query, *_):
            await asyncio.sleep(0 if name in route.FALLBACK else 0.5)
            return (web if name in route.FALLBACK else [hit("https://doi.org/1", "Paper")]), ""

        return asyncio.run(core.run("sleep trial", ["another fact"], topic="academic", store=Store(tmp_path / "t.db"),
                                    keys={}, search=search, read=fake_read))

    report = timed([hit("https://k.com", "sleep trial")])
    assert report.used == ["keenable"] and report.seconds < 0.4
    assert "openalex: too slow, not waited for" in report.problems
    assert "openalex" in timed([]).used  # nothing else answered: it is worth the wait


def test_unreadable_page_is_replaced_by_the_next(tmp_path):
    results = [hit("https://closed.com", "Meltano license A"), hit("https://open.com", "Meltano license B")]
    report, _ = ask(tmp_path, "Meltano license", {"keenable": (results, "")}, pages=1)
    assert [p.url for p in report.pages] == ["https://open.com"]


def test_a_page_that_never_answers_does_not_hold_the_search(tmp_path, monkeypatch):
    async def stuck(context, url):
        if "slow" in url:
            await asyncio.sleep(60)
        return f"text of {url}", ""

    monkeypatch.setattr(core, "READ_SECONDS", [0.2] * 4)
    results = [hit("https://slow.com", "Meltano license A"), hit("https://fast.com", "Meltano license B")]
    report = asyncio.run(core.run("Meltano license", store=Store(tmp_path / "t.db"), keys={}, pages=2,
                                  search=fake_search({"keenable": (results, "")}, []), read=stuck))
    assert [p.url for p in report.pages] == ["https://fast.com"] and report.seconds < 2
    assert report.problems == ["1 page(s) could not be opened in time"]


def test_the_best_page_wins_over_the_fastest_and_failures_are_replaced(tmp_path):
    async def uneven(context, url):
        await asyncio.sleep(0.1 if "best" in url else 0)
        return ("", "cerrada") if "closed" in url else (f"text of {url}", "")

    results = [hit("https://best.com", "Meltano license")] + [
        hit(f"https://closed{i}.com", f"Meltano license {i}") for i in range(4)] + [
        hit("https://last.com", "Meltano license last")]

    def pages(amount):
        report = asyncio.run(core.run("Meltano license", store=Store(tmp_path / f"{amount}.db"), keys={}, pages=amount,
                                      search=fake_search({"keenable": (results, "")}, []), read=uneven))
        return [p.url for p in report.pages]

    assert pages(1) == ["https://best.com"]
    assert pages(2) == ["https://best.com", "https://last.com"]


def parallel_requests(tmp_path, keys, spent=0.0):
    seen = []

    def reply(request):
        seen.append(request)
        row = {"url": "https://p.com", "title": "Parallel page", "excerpts": ["one", "two"], "publish_date": None}
        if request.url.host == "api.parallel.ai":
            return httpx.Response(200, json={"results": [row]})
        inner = json.dumps({"results": [row]})
        return httpx.Response(200, json={"result": {"content": [{"text": inner}]}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            store = Store(tmp_path / "p.db")
            store.log("parallel", True, 1, spent)
            found = await search(Context(http, keys, store), "parallel", "plazo de reclamos", 15, "2026-01-01")
            return found, store.month_usd("parallel")

    return (*asyncio.run(go()), seen)


def test_parallel_uses_its_key_and_counts_the_cost(tmp_path):
    (results, error), usd, seen = parallel_requests(tmp_path, {"parallel": "k"})
    assert (error, results[0].snippet, results[0].date) == ("", "one … two", "")
    assert usd == pytest.approx(0.001)
    assert [str(r.url) for r in seen] == ["https://api.parallel.ai/v1/search"]
    assert seen[0].headers["x-api-key"] == "k"
    assert json.loads(seen[0].content) == {
        "objective": "plazo de reclamos", "search_queries": ["plazo de reclamos"], "mode": "fast",
        "advanced_settings": {"max_results": 10, "source_policy": {"after_date": "2026-01-01"}}}


@pytest.mark.parametrize("keys, spent", [({}, 0.0), ({"parallel": "k"}, 4.5)])
def test_parallel_without_key_or_balance_uses_the_free_service(tmp_path, keys, spent):
    (results, error), usd, seen = parallel_requests(tmp_path, keys, spent)
    assert (error, len(results), usd) == ("", 1, spent)
    assert [r.url.host for r in seen] == ["search.parallel.ai"]
    assert "x-api-key" not in seen[0].headers


def test_parallel_takes_sub_questions_only_with_a_key(tmp_path):
    def calls(keys):
        seen = []
        good = {"parallel": ([hit("https://p.com", "a b")], "")}
        asyncio.run(core.run("a b", ["c d"], depth=2, store=Store(tmp_path / f"{len(keys)}.db"), keys=keys,
                             pages=0, search=fake_search(good, seen), read=fake_read))
        return [q for name, q in seen if name == "parallel"]

    assert calls({"parallel": "k"}) == ["a b", "c d"]
    assert calls({}) == ["a b", "c d"]  # the second one, later and alone


def octen_request(tmp_path, spent, keys, answer=None):
    seen = []

    def reply(request):
        seen.append(request)
        return httpx.Response(200, json=answer or {"code": 0, "data": {"results": [
            {"url": "https://o.com", "title": "Octen page", "highlight": "one\n\ntwo",
             "time_published": "2026-10-15T00:00:00Z"}]}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            store = Store(tmp_path / "o.db")
            with store.db:  # spent long ago: Octen's balance is not monthly
                store.db.execute("INSERT INTO usage VALUES (0, 'octen', 1, 1, ?)", (spent,))
            return await search(Context(http, keys, store), "octen", "plazo", 20, "2026-01-01"), store.total_usd("octen")

    return (*asyncio.run(go()), seen)


def test_octen_uses_its_key_and_counts_the_cost(tmp_path):
    (results, error), usd, seen = octen_request(tmp_path, 0, {"octen": "k"})
    assert (error, results[0].snippet, results[0].date) == ("", "one two", "2026-10-15")
    assert usd == pytest.approx(0.001)
    assert (str(seen[0].url), seen[0].headers["x-api-key"]) == ("https://api.octen.ai/search", "k")
    assert json.loads(seen[0].content) == {"query": "plazo", "count": 20, "start_time": "2026-01-01T00:00:00Z"}


@pytest.mark.parametrize("keys, spent, message", [({}, 0, "no key"), ({"octen": "k"}, 4.5, "free balance used")])
def test_octen_stops_before_costing_money(tmp_path, keys, spent, message):
    (results, error), usd, seen = octen_request(tmp_path, spent, keys)
    assert (results, error, usd, seen) == ([], message, spent, [])


def test_octen_error_inside_a_good_reply_is_reported(tmp_path):
    (results, error), usd, _ = octen_request(tmp_path, 0, {"octen": "k"}, {"code": 403, "msg": "x"})
    assert (results, error, usd) == ([], "code 403", 0)


@pytest.mark.parametrize("keys, spent, used", [
    ({"exa": "k", "parallel": "k"}, 0, ["keenable", "parallel"]),
    ({"exa": "k", "parallel": "k"}, 4.5, ["keenable", "exa"]),
    ({"exa": "k"}, 0, ["keenable", "exa"])])
def test_second_engine_is_parallel_while_it_has_balance(tmp_path, keys, spent, used):
    seen, store = [], Store(tmp_path / "s.db")
    store.log("parallel", True, 1, spent)
    good = ([hit("https://k.com", "Ley 31435 libro reclamaciones plazo"), ], "")
    asyncio.run(core.run("Ley 31435 libro de reclamaciones plazo", depth=1, store=store, keys=keys, pages=0,
                         search=fake_search({"keenable": good, "exa": good, "parallel": good}, seen), read=fake_read))
    assert [name for name, _ in seen] == used


def test_engines_without_key_are_not_tried_as_replacement(tmp_path):
    seen = []
    asyncio.run(core.run("a b", store=Store(tmp_path / "n.db"), keys={}, pages=0,
                         search=fake_search({}, seen), read=fake_read))
    assert "octen" not in [name for name, _ in seen]
    seen.clear()
    asyncio.run(core.run("a b", store=Store(tmp_path / "n.db"), keys={"octen": "k"}, pages=0,
                         search=fake_search({}, seen), read=fake_read))
    assert "octen" in [name for name, _ in seen]


def test_the_saved_octen_key_is_loaded(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text('{"octen": "k"}')
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    for name in ("KEENABLE", "EXA", "PARALLEL", "OCTEN"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    assert load_keys() == {"octen": "k"}


def test_the_saved_parallel_key_is_loaded(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text('{"parallel": "k"}')
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    for name in ("KEENABLE", "EXA", "PARALLEL"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    assert load_keys() == {"parallel": "k"}


def test_a_topic_index_does_not_displace_the_web_results():
    web = Result("https://w.com", "Web answer", engine="keenable")
    paper = Result("https://doi.org/10.1/x", "Loose match", engine="openalex")
    assert rank.fuse([[paper], [web]], "academic", keep=1) == [web]


def test_who_gets_the_sub_questions(tmp_path):
    good = ([hit("https://k.com", "bakery opening hours")], "")
    _, calls = ask(tmp_path, "bakery opening hours", {n: good for n in ("keenable", "exa", "google")},
                   extra=["other search"], depth=1)
    assert sorted(calls) == [("exa", "bakery opening hours"), ("google", "bakery opening hours"),
                             ("keenable", "bakery opening hours"), ("keenable", "other search")]
    _, calls = ask(tmp_path, "compare a and b", {n: good for n in ("keenable", "exa")}, extra=["other"], depth=2)
    assert calls == [("keenable", "compare a and b"), ("keenable", "other")]  # one engine is enough
    report, calls = ask(tmp_path, "compare a and b", {n: good for n in ("keenable", "exa")}, extra=["other"], depth=3)
    assert ("exa", "other") in calls and report.pages


def test_sub_questions_are_searched_when_the_main_engine_fails(tmp_path):
    good = ([hit("https://k.com", "bakery opening hours")], "")
    report, calls = ask(tmp_path, "bakery opening hours", {"exa": good}, extra=["other search"], depth=1)
    assert ("exa", "other search") in calls
    report, calls = ask(tmp_path, "a b", {"parallel": good}, extra=["c d"], only=["parallel"])
    assert calls == [("parallel", "a b"), ("parallel", "c d")]
    report, _ = ask(tmp_path, "a b", {"openalex": good}, only=["openalex"])
    assert report.problems == []


def test_an_unanswered_sub_question_is_reported(tmp_path):
    async def only_main(context, engine, query, count, since, max_age):
        return ([hit("https://k.com", "a b")], "") if query == "a b" else ([], "")

    report = asyncio.run(core.run("a b", ["c d"], store=Store(tmp_path / "t.db"), keys={}, pages=0,
                                  search=only_main, read=fake_read))
    assert report.problems == ["nothing found for: c d"]


def test_repeated_search_comes_from_the_cache_without_cost(tmp_path, monkeypatch):
    count = []

    async def engine(context, query, number, since):
        count.append(query)
        return [Result("https://a.com", "A")], 0.007

    monkeypatch.setitem(__import__("infobueso.engines").engines.ENGINES, "exa", engine)
    store = Store(tmp_path / "t.db")
    context = type("C", (), {"store": store})()
    first = asyncio.run(search(context, "exa", "Hola  mundo"))
    second = asyncio.run(search(context, "exa", "hola mundo"))
    assert first == second and len(count) == 1
    assert store.month_usd("exa") == pytest.approx(0.007)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost:18080/", "http://192.168.1.1/", "http://169.254.169.254/", "file:///etc/passwd"])
def test_pages_on_this_computer_or_network_are_refused(url):
    assert asyncio.run(reader.is_public(url)) is False


def test_plan_shows_the_decision_without_searching(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("INFOBUESO_HOME", str(tmp_path))
    monkeypatch.setenv("INFOBUESO_KEYS", str(tmp_path / "none.json"))
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    monkeypatch.delenv("PARALLEL_API_KEY", raising=False)
    main(["--plan", "SQLMesh vs dbt license"])
    assert capsys.readouterr().out == (
        "topic code · level 1 (compares options) · sources: keenable, parallel, github · 0 pages\n")


def test_unknown_engine_is_rejected(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--engines", "bing", "hola"])
    assert stop.value.code == 2 and "unknown source: bing" in capsys.readouterr().err


@pytest.mark.parametrize("key, engines", [("k", "keenable, parallel"), ("", "keenable, exa")])
def test_plan_shows_the_engines_that_will_run(tmp_path, monkeypatch, capsys, key, engines):
    monkeypatch.setenv("EXA_API_KEY", "k")
    monkeypatch.setenv("INFOBUESO_HOME", str(tmp_path))
    monkeypatch.setenv("INFOBUESO_KEYS", str(tmp_path / "none.json"))
    monkeypatch.setenv("PARALLEL_API_KEY", key)
    main(["--plan", "--depth", "1", "Zulip"])
    assert f"sources: {engines} ·" in capsys.readouterr().out


@pytest.mark.parametrize("keys, sent", [({"openalex": "k"}, "k"), ({}, None)])
def test_openalex_sends_its_key_only_when_there_is_one(tmp_path, keys, sent):
    seen = []

    def reply(request):
        seen.append(request.url)
        return httpx.Response(200, json={"results": [{"id": "https://openalex.org/W1", "title": "Some paper"}]})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            return await search(Context(http, keys, Store(tmp_path / "a.db")), "openalex", "nps")

    results, error = asyncio.run(go())
    assert (error, len(results)) == ("", 1)
    assert seen[0].params.get("api_key") == sent


def test_the_saved_openalex_key_is_loaded(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text('{"openalex": "k"}')
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    for name in ("KEENABLE", "EXA", "PARALLEL", "OCTEN", "OPENALEX"):
        monkeypatch.delenv(f"{name}_API_KEY", raising=False)
    assert load_keys() == {"openalex": "k"}


def test_without_keys_or_programs_it_uses_only_what_works(tmp_path, monkeypatch):
    monkeypatch.setattr("infobueso.engines.shutil.which", lambda name: None)
    calls, good = [], ([hit("https://k.com", "compare bakery opening hours github")], "")
    report = asyncio.run(core.run(
        "compare bakery opening hours", topic="local", store=Store(tmp_path / "z.db"), keys={}, pages=0,
        search=fake_search({"keenable": good, "parallel": good}, calls), read=fake_read))
    assert [name for name, _ in calls] == ["keenable", "parallel"]
    assert report.problems == []


def test_setup_saves_keys_privately_and_never_shows_them(tmp_path, monkeypatch, capsys):
    path = tmp_path / "new" / "keys.json"
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    for name in NAMES:
        monkeypatch.delenv(f"{name.upper()}_API_KEY", raising=False)
    answers = iter(["first-key", "", "has space", "", ""])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))
    main(["--setup"])
    assert load_keys() == {"keenable": "first-key"}
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    output = capsys.readouterr().out
    assert "first-key" not in output and "has space" not in output
    monkeypatch.setattr("getpass.getpass", lambda prompt: "")
    main(["--setup"])
    assert load_keys() == {"keenable": "first-key"}


def test_own_keys_win_over_the_shared_file(tmp_path, monkeypatch):
    monkeypatch.delenv("INFOBUESO_KEYS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for name in NAMES:
        monkeypatch.delenv(f"{name.upper()}_API_KEY", raising=False)
    shared = tmp_path / ".gentle-shell" / "agent" / "web-search.json"
    shared.parent.mkdir(parents=True)
    shared.write_text(json.dumps({"exaApiKey": "shared", "keenableApiKey": "shared",
                                  "customSearchProviders": {"octen": {"apiKey": "shared"}}}))
    save_keys({"exa": "own"})
    assert load_keys() == {"keenable": "shared", "exa": "own", "octen": "shared"}


def test_a_key_file_in_the_older_format_still_works(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text('{"exaApiKey": "e", "customSearchProviders": {"octen": {"apiKey": "o"}}}')
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    for name in NAMES:
        monkeypatch.delenv(f"{name.upper()}_API_KEY", raising=False)
    assert load_keys() == {"exa": "e", "octen": "o"}


def test_saving_never_replaces_a_damaged_key_file(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text('{"exa": "e",}')
    monkeypatch.setenv("INFOBUESO_KEYS", str(path))
    with pytest.raises(SystemExit) as stop:
        save_keys({"parallel": "p"})
    assert str(path) in str(stop.value)
    assert path.read_text() == '{"exa": "e",}'


def test_a_page_that_does_not_open_ends_with_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("INFOBUESO_HOME", str(tmp_path))
    monkeypatch.setenv("INFOBUESO_KEYS", str(tmp_path / "none.json"))
    with pytest.raises(SystemExit) as stop:
        main(["--read", "http://127.0.0.1/", "a question"])
    assert str(stop.value) == "infobueso: could not open http://127.0.0.1/: address not allowed"


def test_the_ledger_and_keys_survive_the_change_of_name(tmp_path, monkeypatch):
    for name in ("INFOBUESO_HOME", "BUSCADOR_HOME", "INFOBUESO_KEYS", "BUSCADOR_KEYS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    old = tmp_path / ".local" / "share" / "buscador"
    old.mkdir(parents=True)
    before = Store(old / "buscador.db")
    before.log("octen", True, 1, 4.5)
    before.db.close()
    assert Store().total_usd("octen") == 4.5
    Store().log("octen", True, 1, 0.5)
    assert Store().total_usd("octen") == 5.0  # copied once, not every time
    keys = tmp_path / "config" / "buscador" / "keys.json"
    keys.parent.mkdir(parents=True)
    keys.write_text('{"exa": "e"}')
    assert load_keys()["exa"] == "e"


@pytest.mark.parametrize("url, honest", [
    ("https://en.wikipedia.org/wiki/Lima", True), ("https://notwikipedia.org/a", False), ("https://example.com/a", False)])
def test_wikimedia_is_told_who_reads(monkeypatch, url, honest):
    seen = []

    async def public(_):
        return True

    def reply(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, text="text")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http:
            await reader._download(http, url)

    monkeypatch.setattr(reader, "is_public", public)
    asyncio.run(go())
    assert seen[0].startswith("infobueso" if honest else "Mozilla")
