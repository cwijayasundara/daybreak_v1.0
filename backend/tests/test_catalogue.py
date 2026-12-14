import dataclasses
import shutil

import pytest

from daybreak.catalogue import CatalogueError, _check_unique, load_catalogue


def test_real_catalogue_loads(settings):
    c = load_catalogue(settings.catalogue_dir, settings.skills_dir)
    assert set(c.templates) == {"dashboard", "weekly-report", "lookup", "blank"}
    assert set(c.servers) == {"enterprise-data", "people-directory", "slack-read"}
    assert set(c.prompts) == {"plain", "exec-brief", "analyst", "ops-watch"}
    assert {"daybreak-app", "data-access", "charts", "tables-and-filters", "report-layout"} <= set(c.skills)
    assert c.skills["daybreak-app"].locked and c.skills["data-access"].requires_server == "enterprise-data"
    assert all(t.readonly and t.runtime for t in c.servers["enterprise-data"].tools)
    assert c.prompts["plain"].body == ""
    assert c.templates["weekly-report"].servers["people-directory"] == ("list_people", "get_person")


def test_slack_unavailable_without_token(settings):
    c = load_catalogue(settings.catalogue_dir, settings.skills_dir)
    s = dataclasses.replace(settings, slack_bot_token=None)
    assert c.availability(s)["server:slack-read"].startswith("not connected")
    assert c.availability(dataclasses.replace(s, slack_bot_token="x"))["server:slack-read"] is None
    assert c.availability(s)["server:enterprise-data"] is None


def _copy(tmp_path, settings):
    shutil.copytree(settings.catalogue_dir, tmp_path / "cat")
    return tmp_path / "cat"


def test_bad_reference_names_the_file(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    (cat / "templates/dashboard.yaml").write_text(
        "name: D\nicon: x\ndescription: d\nservers: {nope: []}\nskills: []\nprompt: plain\nspec_hints: ''\n")
    with pytest.raises(CatalogueError, match=r"templates/dashboard\.yaml.*nope"):
        load_catalogue(cat, settings.skills_dir)


def test_tool_not_on_server_fails(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    (cat / "templates/dashboard.yaml").write_text(
        "name: D\nicon: x\ndescription: d\nservers: {enterprise-data: [send_mail]}\nskills: []\n"
        "prompt: plain\nspec_hints: ''\n")
    with pytest.raises(CatalogueError, match="send_mail"):
        load_catalogue(cat, settings.skills_dir)


def test_unknown_skill_and_prompt_fail(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    (cat / "templates/blank.yaml").write_text(
        "name: B\nicon: x\ndescription: d\nservers: {}\nskills: [ghost]\nprompt: plain\nspec_hints: ''\n")
    with pytest.raises(CatalogueError, match="ghost"):
        load_catalogue(cat, settings.skills_dir)
    (cat / "templates/blank.yaml").write_text(
        "name: B\nicon: x\ndescription: d\nservers: {}\nskills: []\nprompt: shout\nspec_hints: ''\n")
    with pytest.raises(CatalogueError, match="shout"):
        load_catalogue(cat, settings.skills_dir)


def test_duplicate_ids_ignoring_case_fail(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    if (cat / "prompts/PLAIN.md").exists():
        pytest.skip("case-insensitive filesystem cannot hold both files")
    shutil.copy(cat / "prompts/plain.md", cat / "prompts/Plain.md")
    with pytest.raises(CatalogueError, match="duplicate"):
        load_catalogue(cat, settings.skills_dir)


def test_duplicate_check_ignores_case():
    with pytest.raises(CatalogueError, match="duplicate"):
        _check_unique(["plain", "Plain"], "prompts")
    _check_unique(["plain", "analyst"], "prompts")


@pytest.mark.parametrize("field", ["readonly", "runtime"])
@pytest.mark.parametrize("value", ['"false"', '"no"', "1", '"yes"'])
def test_tool_flags_must_be_yaml_bools(tmp_path, settings, field, value):
    cat = _copy(tmp_path, settings)
    path = cat / "servers/people-directory.yaml"
    path.write_text(path.read_text().replace(f"{field}: true", f"{field}: {value}", 1))
    with pytest.raises(CatalogueError, match=rf"servers/people-directory\.yaml.*{field}.*true or false"):
        load_catalogue(cat, settings.skills_dir)


def test_server_module_must_be_registered(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    path = cat / "servers/people-directory.yaml"
    path.write_text(path.read_text().replace("module: people", "module: nope"))
    with pytest.raises(CatalogueError, match=r"servers/people-directory\.yaml.*module 'nope'"):
        load_catalogue(cat, settings.skills_dir)


def test_server_tools_must_be_implemented(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    path = cat / "servers/people-directory.yaml"
    path.write_text(path.read_text() + '  - {name: fire_person, readonly: false, runtime: false, description: "x"}\n')
    with pytest.raises(CatalogueError, match=r"servers/people-directory\.yaml.*fire_person"):
        load_catalogue(cat, settings.skills_dir)


def test_missing_frontmatter_names_the_file(tmp_path, settings):
    cat = _copy(tmp_path, settings)
    (cat / "prompts/analyst.md").write_text("no frontmatter here")
    with pytest.raises(CatalogueError, match=r"prompts/analyst\.md"):
        load_catalogue(cat, settings.skills_dir)


def test_public_view_has_hashes_and_tokens(settings):
    pub = load_catalogue(settings.catalogue_dir, settings.skills_dir).public(
        dataclasses.replace(settings, slack_bot_token=None))
    assert {"templates", "servers", "skills", "prompts"} <= set(pub)
    assert all(len(s["hash"]) == 12 and s["tokens"] > 0 for s in pub["skills"])
    slack = next(s for s in pub["servers"] if s["id"] == "slack-read")
    assert slack["available"] is False and slack["reason"].startswith("not connected")
    assert next(s for s in pub["skills"] if s["id"] == "daybreak-app")["locked"] is True
