"""Small Stremio add-on client used by the streaming page."""

import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen


class AddonError(Exception):
    pass


def _http_url(url):
    p = urlsplit(str(url).strip())
    if p.scheme not in ("http", "https") or not p.netloc or p.username or p.password:
        raise AddonError("Add-on and stream URLs must use HTTP or HTTPS")
    return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))


def fetch_json(url):
    try:
        request = Request(_http_url(url), headers={"User-Agent": "SabljaPlayer/0.1", "Accept": "application/json"})
        with urlopen(request, timeout=12) as response:
            if response.status != 200:
                raise AddonError(f"Server returned HTTP {response.status}")
            raw = response.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            raise AddonError("Add-on response is too large")
        return json.loads(raw.decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as e:
        raise AddonError(f"Could not reach add-on: {e}") from e


def fetch_bytes(url, limit=5 * 1024 * 1024):
    try:
        request = Request(_http_url(url), headers={"User-Agent": "SabljaPlayer/0.1"})
        with urlopen(request, timeout=10) as response:
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise AddonError("Image is too large")
        return raw
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as e:
        raise AddonError(f"Could not load image: {e}") from e


def manifest_url(url):
    """The manifest address behind whatever was copied: a manifest, a /configure page or a stremio:// install link."""
    url = str(url).strip()
    if url.lower().startswith("stremio://"):
        url = "https://" + url[len("stremio://"):]
    p = urlsplit(_http_url(url))
    path = p.path.rstrip("/").removesuffix("/manifest.json").removesuffix("/configure")
    return urlunsplit((p.scheme, p.netloc, path + "/manifest.json", p.query, ""))


def manifest(url):
    full = manifest_url(url)
    data = fetch_json(full)
    if not isinstance(data, dict) or not data.get("id") or not data.get("name"):
        raise AddonError("That URL did not return a Stremio add-on manifest")
    return {"url": full, "id": str(data["id"]), "name": str(data["name"]), "version": str(data.get("version", "")),
            "description": str(data.get("description", "")), "types": data.get("types", []), "catalogs": data.get("catalogs", []),
            "resources": data.get("resources", [])}


def _resource_has(addon, name, kind=None):
    for resource in addon.get("resources", []):
        if resource == name:
            return True
        if isinstance(resource, dict) and resource.get("name") == name:
            if kind is None or kind in resource.get("types", []):
                return True
    return False


def request(addon, resource, kind, ident, extra=None):
    parsed = urlsplit(addon["url"])
    base = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rsplit("/manifest.json", 1)[0], "", ""))
    path = f"{resource}/{kind}/{ident}"
    if extra:
        path += "/" + urlencode(extra, quote_via=quote)
    return fetch_json(base + "/" + path + ".json" + ("?" + parsed.query if parsed.query else ""))


def catalogs(addons):
    out = []
    for addon in addons:
        for item in addon.get("catalogs", []):
            if isinstance(item, dict) and item.get("type") and item.get("id"):
                out.append((addon, item))
    return out


def details(addons, kind, ident):
    for addon in addons:
        if not _resource_has(addon, "meta", kind):
            continue
        prefixes = []
        for resource in addon.get("resources", []):
            if isinstance(resource, dict) and resource.get("name") == "meta" and kind in resource.get("types", []):
                prefixes.extend(resource.get("idPrefixes", []))
        if prefixes and not any(str(ident).startswith(p) for p in prefixes):
            continue
        try:
            response = request(addon, "meta", kind, ident)
            value = response.get("meta")
            if isinstance(value, dict):
                return value
            if isinstance(value, list) and value:
                return value[0]
        except AddonError:
            continue
    return None


def streams(addons, kind, ident):
    out = []
    for addon in addons:
        if not _resource_has(addon, "stream", kind):
            continue
        prefixes = []
        for resource in addon.get("resources", []):
            if isinstance(resource, dict) and resource.get("name") == "stream" and kind in resource.get("types", []):
                prefixes.extend(resource.get("idPrefixes", []))
        if prefixes and not any(str(ident).startswith(p) for p in prefixes):
            continue
        try:
            response = request(addon, "stream", kind, ident)
            for stream in response.get("streams", []):
                if isinstance(stream, dict):
                    out.append((addon, stream))
        except AddonError:
            continue
    return out



def subtitles(addons, kind, ident):
    """[{url, lang}] from every installed subtitle add-on."""
    out = []
    for addon in addons:
        if not _resource_has(addon, "subtitles"):
            continue
        try:
            found = request(addon, "subtitles", kind, ident).get("subtitles") or []
        except AddonError:
            continue
        out += [x for x in found if isinstance(x, dict) and isinstance(x.get("url"), str)]
    return out
