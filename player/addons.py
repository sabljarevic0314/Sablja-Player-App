"""Small Stremio add-on client used by the streaming page."""

import json
import os
import ssl
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

AGENT = "SabljaPlayer/1.3"
KEEP = {"catalog": 600, "meta": 1800, "stream": 180}      # seconds for which an answer is used again


class AddonError(Exception):
    pass


def _http_url(url):
    p = urlsplit(str(url).strip())
    if p.scheme not in ("http", "https") or not p.netloc or p.username or p.password:
        raise AddonError("Add-on and stream URLs must use HTTP or HTTPS")
    return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))


_roots = set()


def _open(request, timeout):
    """urlopen, with one more try after a certificate Python does not know. Windows installs many root certificates only
    when its own network code meets them, which Python never brings about: Windows' curl does, for that one host. The
    second try checks the certificate just as strictly."""
    try:
        return urlopen(request, timeout=timeout)
    except URLError as e:
        host = urlsplit(request.full_url).hostname
        if not isinstance(e.reason, ssl.SSLCertVerificationError) or host in _roots:
            raise
        _roots.add(host)
        curl = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "curl.exe")
        try:
            subprocess.run([curl, "-sI", "--max-time", "8", f"https://{host}/"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
        except (OSError, subprocess.SubprocessError):
            raise e from None
        return urlopen(request, timeout=timeout, context=ssl.create_default_context())


def fetch_json(url):
    try:
        request = Request(_http_url(url), headers={"User-Agent": AGENT, "Accept": "application/json"})
        with _open(request, 15) as response:
            if response.status != 200:
                raise AddonError(f"Server returned HTTP {response.status}")
            raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise AddonError("Add-on response is too large")
        return json.loads(raw.decode("utf-8"))
    except HTTPError as e:
        raise AddonError(f"The add-on's server answered with error {e.code}") from e
    except (URLError, TimeoutError, OSError, ValueError) as e:
        raise AddonError(f"Could not reach add-on: {e}") from e


def fetch_bytes(url, limit=5 * 1024 * 1024):
    try:
        request = Request(_http_url(url), headers={"User-Agent": AGENT})
        with _open(request, 10) as response:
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


def _list(value):
    return [x for x in value if x] if isinstance(value, list) else []


def manifest(url):
    full = manifest_url(url)
    data = fetch_json(full)
    if not isinstance(data, dict) or not data.get("id") or not data.get("name"):
        raise AddonError("That URL did not return a Stremio add-on manifest")
    hints = data.get("behaviorHints")
    return {"url": full, "id": str(data["id"]), "name": str(data["name"]), "version": str(data.get("version", "")),
            "description": str(data.get("description") or ""), "types": _list(data.get("types")), "catalogs": _list(data.get("catalogs")),
            "resources": _list(data.get("resources")), "prefixes": _list(data.get("idPrefixes")),
            "hints": hints if isinstance(hints, dict) else {}}


def serves(addon, name, kind=None, ident=None):
    """Whether the add-on answers for this. What a resource leaves out (types, id prefixes), its manifest says for all."""
    for resource in addon.get("resources", []):
        full = resource if isinstance(resource, dict) else {"name": resource}
        if full.get("name") != name:
            continue
        kinds = full.get("types") or addon.get("types")
        prefixes = full.get("idPrefixes") or addon.get("prefixes")
        if (kind is None or not kinds or kind in kinds) and \
                (ident is None or not prefixes or any(str(ident).startswith(str(p)) for p in prefixes)):
            return True
    return False


_answers, _lock = {}, threading.Lock()


def request(addon, resource, kind, ident, extra=None):
    parsed = urlsplit(addon["url"])
    base = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rsplit("/manifest.json", 1)[0], "", ""))
    path = f"{resource}/{quote(str(kind), safe='')}/{quote(str(ident), safe=':')}"
    if extra:
        path += "/" + urlencode(extra, quote_via=quote)
    url = base + "/" + path + ".json" + ("?" + parsed.query if parsed.query else "")
    now = time.monotonic()
    with _lock:
        if (hit := _answers.get(url)) and hit[0] > now:
            return hit[1]
    data = fetch_json(url)
    data = data if isinstance(data, dict) else {}
    if any(data.values()) and resource in KEEP:             # an empty answer may be a passing trouble: asked again
        with _lock:
            _answers[url] = (now + KEEP[resource], data)
            while len(_answers) > 300:
                _answers.pop(next(iter(_answers)))
    return data


def extras(catalog):
    """What a catalog can be asked for: {"skip": {...}, "genre": {...}}, from the new and the old way to declare it."""
    out = {n: {"name": n, "isRequired": n in (catalog.get("extraRequired") or [])} for n in catalog.get("extraSupported") or []}
    if "genre" in out and catalog.get("genres"):
        out["genre"]["options"] = catalog["genres"]
    return out | {e.get("name"): e for e in catalog.get("extra") or [] if isinstance(e, dict)}


def required(catalog):
    return {n for n, e in extras(catalog).items() if e.get("isRequired")} | set(catalog.get("extraRequired") or [])


def catalogs(addons):
    out = []
    for addon in addons:
        for item in addon.get("catalogs", []):
            if isinstance(item, dict) and item.get("type") and item.get("id"):
                out.append((addon, item))
    return out


def lists_for(addon, installed):
    """The other add-ons' lists of titles this one can find sources for: what to browse in an add-on without lists."""
    def prefixes(a, name):
        full = next((r for r in a.get("resources", []) if isinstance(r, dict) and r.get("name") == name), {})
        return [str(p) for p in full.get("idPrefixes") or a.get("prefixes") or []]

    mine, out = prefixes(addon, "stream"), []
    for a, c in catalogs([a for a in installed if a is not addon and not kept_apart(a)]):
        theirs = prefixes(a, "meta")
        if serves(addon, "stream", c["type"]) and (not mine or not theirs or any(x.startswith(y) or y.startswith(x) for x in mine for y in theirs)):
            out.append((a, c))
    return out


def details(addons, kind, ident, origin=None):
    """The title's page. The add-on it was found in is asked first."""
    for addon in sorted(addons, key=lambda a: a["url"] != origin):
        if not serves(addon, "meta", kind, ident):
            continue
        try:
            value = request(addon, "meta", kind, ident).get("meta")
        except AddonError:
            continue
        if isinstance(value, list):
            value = value[0] if value else None
        if isinstance(value, dict) and value:
            return value
    return None


def stream_sources(addons, kind, ident):
    return [a for a in addons if serves(a, "stream", kind, ident)]


def streams_of(addon, kind, ident):
    try:
        return [(addon, s) for s in request(addon, "stream", kind, ident).get("streams") or [] if isinstance(s, dict)]
    except AddonError:
        return []


def streams(addons, kind, ident):
    """[(add-on, stream)], in the order of the add-ons. They are asked at the same time, so the slowest sets the wait."""
    ask = stream_sources(addons, kind, ident)
    if not ask:
        return []
    with ThreadPoolExecutor(min(8, len(ask))) as pool:
        return [row for rows in pool.map(lambda a: streams_of(a, kind, ident), ask) for row in rows]


def subtitles(addons, kind, ident):
    """[{url, lang}] from every installed subtitle add-on."""
    out = []
    for addon in addons:
        if not serves(addon, "subtitles", kind, ident):
            continue
        try:
            found = request(addon, "subtitles", kind, ident).get("subtitles") or []
        except AddonError:
            continue
        out += [x for x in found if isinstance(x, dict) and isinstance(x.get("url"), str)]
    return out


def headers_of(stream):
    """What the stream's server wants to be sent along (many refuse a player without the right Referer)."""
    hints = stream.get("behaviorHints") or {}
    wanted = (hints.get("proxyHeaders") or {}).get("request") if isinstance(hints.get("proxyHeaders"), dict) else None
    out = {}
    for name, value in (wanted or {}).items() if isinstance(wanted, dict) else ():
        name, value = str(name).strip(), str(value).strip()
        if name and not any(c in name + value for c in "\r\n\0") and ":" not in name and name.lower() not in ("host", "range", "content-length"):
            out[name] = value
    return out


def kept_apart(addon):
    """An add-on for adults, or one whose titles only it knows, stays out of the shared Movies and Series walls."""
    prefixes = addon.get("prefixes") or []
    return bool(addon.get("hints", {}).get("adult")) or bool(prefixes and not any(p.startswith(("tt", "kitsu", "tmdb", "mal", "anilist"))
                                                                                  for p in map(str, prefixes)))
