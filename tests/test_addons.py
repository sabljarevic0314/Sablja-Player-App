from player import addons


def test_copied_links_become_the_manifest_url():
    want = "https://torrentio.strem.fun/manifest.json"
    for url in ("https://torrentio.strem.fun/configure", "https://torrentio.strem.fun/configure/",
                "https://torrentio.strem.fun/configure/manifest.json", "stremio://torrentio.strem.fun/manifest.json",
                "https://torrentio.strem.fun", want):
        assert addons.manifest_url(url) == want
    assert addons.manifest_url("https://torrentio.strem.fun/sort=seeders/configure") == \
        "https://torrentio.strem.fun/sort=seeders/manifest.json"
