import asyncio
import sys

from mcp import Client, StdioServerParameters, stdio_client

from infobueso import doctor, mcp_server
from infobueso.engines import Result


def test_a_real_client_sees_the_tools_and_gets_errors_as_text(tmp_path):
    async def go():
        server = StdioServerParameters(
            command=sys.executable, args=["-m", "infobueso.cli", "--mcp"],
            env={"INFOBUESO_HOME": str(tmp_path), "INFOBUESO_KEYS": str(tmp_path / "none.json")})
        async with Client(stdio_client(server)) as client:
            tools = await client.list_tools()
            answer = await client.call_tool("infobueso_read", {"url": "http://127.0.0.1/secret"})
            return tools.tools, answer.content[0].text

    tools, text = asyncio.run(go())
    assert [tool.name for tool in tools] == ["infobueso", "infobueso_read"]
    assert tools[0].input_schema["required"] == ["question"]
    assert text == "Could not open http://127.0.0.1/secret: address not allowed"


def test_doctor_says_what_works_and_how_to_fix_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("INFOBUESO_HOME", str(tmp_path))
    monkeypatch.setenv("INFOBUESO_KEYS", str(tmp_path / "none.json"))
    monkeypatch.delenv("EXA_API_KEY", raising=False)
    tried = []

    def look(works):
        async def run(context, engine, *rest):
            tried.append(engine)
            return ([Result("https://a.com", "Page")], "") if engine == works else ([], "HTTP 429")
        return run

    lines, ready = asyncio.run(doctor.check(look("keenable")))
    text = "\n".join(lines)
    assert ready and "ok" in lines[0]
    assert "FAILED (HTTP 429): add a free key" in text
    assert not {"google", "exa"} & set(tried)
    assert not asyncio.run(doctor.check(look("arxiv")))[1]
    monkeypatch.setenv("PARALLEL_API_KEY", "k")
    lines, _ = asyncio.run(doctor.check(look("keenable")))
    assert "FAILED (HTTP 429): check the key and its balance" in "\n".join(lines)


def test_the_search_tool_passes_the_choices_on_and_cuts_long_answers(monkeypatch):
    seen = []

    async def run(*args):
        seen.append(args)
        return "report"

    monkeypatch.setattr(mcp_server, "run", run)
    monkeypatch.setattr(mcp_server, "render", lambda report: "x" * 50_000)
    text = asyncio.run(mcp_server.infobueso("q", ["a"], "2", "law", "week"))
    asyncio.run(mcp_server.infobueso("q"))
    assert seen == [("q", ["a"], 2, "law", "week"), ("q", None, None, None, "")]
    assert text.endswith("[cut at 48000 characters]") and len(text) < 48_100
