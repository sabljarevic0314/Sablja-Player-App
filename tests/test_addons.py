from player import addons


def test_copied_links_become_the_manifest_url():
    want = "https://torrentio.strem.fun/manifest.json"
    for url in ("https://torrentio.strem.fun/configure", "https://torrentio.strem.fun/configure/",
                "https://torrentio.strem.fun/configure/manifest.json", "stremio://torrentio.strem.fun/manifest.json",
                "https://torrentio.strem.fun", want):
        assert addons.manifest_url(url) == want
    assert addons.manifest_url("https://torrentio.strem.fun/sort=seeders/configure") == \
        "https://torrentio.strem.fun/sort=seeders/manifest.json"


def test_what_an_addon_answers_for():
    old = {"url": "u", "id": "x", "resources": ["stream", {"name": "meta", "types": ["tv"], "idPrefixes": ["ch"]}], "types": ["movie"], "prefixes": ["tt"]}
    assert addons.serves(old, "stream", "movie", "tt1") and not addons.serves(old, "stream", "movie", "kitsu:1")
    assert not addons.serves(old, "stream", "series") and addons.serves(old, "meta", "tv", "ch1") and not addons.serves(old, "meta", "movie")
    assert addons.serves({"resources": [{"name": "stream"}]}, "stream", "anything", "1")         # says nothing: asked for everything


def test_catalogs_of_the_old_kind_have_pages_too():
    cat = {"extraSupported": ["skip", "genre"], "extraRequired": ["genre"], "genres": ["A"]}
    assert "skip" in addons.extras(cat) and addons.required(cat) == {"genre"} and addons.extras(cat)["genre"]["options"] == ["A"]


def test_headers_a_stream_asks_for():
    stream = {"behaviorHints": {"proxyHeaders": {"request": {"Referer": "https://a/", "X": "1\r\nEvil: 2", "Host": "b"}}}}
    assert addons.headers_of(stream) == {"Referer": "https://a/"} and addons.headers_of({}) == {}


def test_apart():
    assert addons.kept_apart({"prefixes": ["pt"]}) and addons.kept_apart({"hints": {"adult": True}, "prefixes": ["tt"]})
    assert not addons.kept_apart({"prefixes": ["tt", "x"]}) and not addons.kept_apart({"prefixes": []})


def test_torrent_cache_keeps_to_its_limit(tmp_path):
    import os
    from player.torrent import make_room
    for n, name in enumerate(("a" * 40, "b" * 40, "keep-me")):
        (tmp_path / name).mkdir()
        f = tmp_path / name / "x"
        f.write_bytes(os.urandom(100_000))
        os.utime(f, (1000 + n, 1000 + n))
    make_room(tmp_path, 150_000)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["b" * 40, "keep-me"]
