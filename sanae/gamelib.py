"""The games installed on this laptop, read from the launchers' own files (nothing is sent anywhere).

  Steam   registry SteamPath -> steamapps/libraryfolders.vdf (every library) -> appmanifest_*.acf
  Epic    C:/ProgramData/Epic/EpicGamesLauncher/Data/Manifests/*.item (JSON)
  GOG     registry SOFTWARE/WOW6432Node/GOG.com/Games/*
  Xbox    <drive>:/XboxGames/<game>/Content (Game Pass / Microsoft Store)
  config  game_mode.games (exe names) and game_mode.folders ({name: folder}) for anything else

A game counts as running when a process runs from inside its install folder (so Expedition 33's
exe deep under Sandfall/Binaries/Win64 is found without knowing its name), except launcher stubs,
installers, crash reporters and anti-cheat services, which also run without the game.
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# Steam's own runtimes and tools, not games
STEAM_SKIP = {"228980", "1070560", "1391110", "1628350", "1493710", "250820", "1826330"}
STEAM_SKIP_NAME = re.compile(r"redistributable|proton|steam linux runtime|steamvr|dedicated server|soundtrack|sdk\b", re.I)
# processes in a game's folder that aren't the game: launcher stubs (PlayGTAV.exe), installers, crash/anti-cheat helpers
HELPER = re.compile(r"^(play[a-z0-9]+|unins\w*|.*setup.*|.*redist.*|vc_?redist.*|dxsetup|.*crash.*|.*report.*|"
                    r"beservice.*|easyanticheat.*|eac\w*|.*launcher.*|.*installer.*|.*updater?)$", re.I)


@dataclass(frozen=True)
class Game:
    name: str
    folder: str = ""          # install folder; "" for a game known only by its exe
    store: str = "config"     # steam / epic / gog / xbox / config
    id: str = ""              # the store's id (Steam appid...)
    exe: str = ""             # a configured exe name, matched by name anywhere


# ----- Steam's text formats -----

KV = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"\s+"([^"\\]*(?:\\.[^"\\]*)*)"')


def acf_values(text: str) -> dict[str, str]:
    """Top-level "key" "value" pairs of a .acf / .vdf file (first one wins; nested blocks don't matter here)."""
    out: dict[str, str] = {}
    for k, v in KV.findall(text):
        out.setdefault(k.lower(), v.replace("\\\\", "\\"))
    return out


def library_paths(vdf: str) -> list[str]:
    return [v.replace("\\\\", "\\") for k, v in KV.findall(vdf) if k.lower() == "path"]


def steam_games(steam_root: str | None) -> list[Game]:
    if not steam_root:
        return []
    root = Path(steam_root)
    libs = [root]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        libs += [Path(p) for p in library_paths(vdf.read_text(encoding="utf-8", errors="replace"))]
    games, seen = [], set()
    for lib in libs:
        apps = lib / "steamapps"
        for acf in sorted(apps.glob("appmanifest_*.acf")) if apps.is_dir() else []:
            try:
                v = acf_values(acf.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            appid, name, inst = v.get("appid", ""), v.get("name", ""), v.get("installdir", "")
            if not name or not inst or appid in STEAM_SKIP or appid in seen or STEAM_SKIP_NAME.search(name):
                continue
            seen.add(appid)
            games.append(Game(name, str(apps / "common" / inst), "steam", appid))
    return games


def steam_root() -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return str(winreg.QueryValueEx(k, "SteamPath")[0])
    except OSError:
        return None


def epic_games(manifests: str | Path = r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests") -> list[Game]:
    out = []
    folder = Path(manifests)
    for item in sorted(folder.glob("*.item")) if folder.is_dir() else []:
        try:
            j = json.loads(item.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            continue
        if j.get("bIsApplication", True) is False or "games" not in (j.get("AppCategories") or ["games"]):
            continue
        if j.get("DisplayName") and j.get("InstallLocation"):
            out.append(Game(j["DisplayName"], j["InstallLocation"], "epic", j.get("AppName", "")))
    return out


def gog_games() -> list[Game]:
    if os.name != "nt":
        return []
    out = []
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games") as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                gid = winreg.EnumKey(k, i)
                with winreg.OpenKey(k, gid) as g:
                    try:
                        out.append(Game(str(winreg.QueryValueEx(g, "gameName")[0]), str(winreg.QueryValueEx(g, "path")[0]), "gog", gid))
                    except OSError:
                        pass
    except OSError:
        pass
    return out


def xbox_games(drives: list[str] | None = None) -> list[Game]:
    if drives is None:
        drives = [f"{c}:\\" for c in "CDEFG" if os.path.isdir(f"{c}:\\XboxGames")] if os.name == "nt" else []
    out = []
    for d in drives:
        root = Path(d) / "XboxGames"
        for g in sorted(root.iterdir()) if root.is_dir() else []:
            if g.is_dir() and (g / "Content").is_dir():
                out.append(Game(g.name, str(g / "Content"), "xbox", g.name))
    return out


def scan(extra_exes: list[str] = (), extra_folders: dict[str, str] | None = None) -> list[Game]:
    """Every installed game, once each (by name)."""
    games: list[Game] = []
    for part in (lambda: steam_games(steam_root()), epic_games, gog_games, xbox_games):
        try:
            games += part()
        except Exception as exc:
            log.debug("game scan: %s", exc)
    for name, folder in (extra_folders or {}).items():
        games.append(Game(str(name), os.path.expanduser(str(folder)), "config"))
    from .gamemode import game_name

    for exe in extra_exes or []:
        games.append(Game(game_name(exe), "", "config", exe=exe))
    out, names = [], set()
    for g in games:
        if g.name.lower() not in names:
            names.add(g.name.lower())
            out.append(g)
    return out


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)).rstrip("\\/") + os.sep


def match(games: list[Game], procs: list[tuple[str, str]]) -> Game | None:
    """The game one of these (name, exe path) processes belongs to, else None."""
    folders = [(_norm(g.folder), g) for g in games if g.folder]
    exes = {g.exe.lower().removesuffix(".exe"): g for g in games if g.exe}
    for name, path in procs:
        stem = (name or "").lower().removesuffix(".exe")
        if stem in exes:
            return exes[stem]
        if not path or HELPER.match(stem):
            continue
        p = os.path.normcase(os.path.normpath(path))
        for folder, g in folders:
            if p.startswith(folder):
                return g
    return None


def processes() -> list[tuple[str, str]]:
    import psutil

    out = []
    for proc in psutil.process_iter(["name", "exe"]):
        info = proc.info
        out.append((info.get("name") or "", info.get("exe") or ""))
    return out


class Library:
    """The installed games, scanned again every `every_s` (a new install shows up within the hour)."""

    def __init__(self, extra_exes: list[str] = (), extra_folders: dict[str, str] | None = None,
                 every_s: float = 1800, scanner=None, procs=processes, clock=time.monotonic):
        self.extra_exes, self.extra_folders = list(extra_exes or []), dict(extra_folders or {})
        self.every_s, self.clock, self.procs = every_s, clock, procs
        self.scanner = scanner or (lambda: scan(self.extra_exes, self.extra_folders))
        self._games: list[Game] = []
        self._at = None
        self._lock = threading.Lock()

    def games(self) -> list[Game]:
        with self._lock:
            if self._at is None or self.clock() - self._at > self.every_s:
                try:
                    self._games = self.scanner()
                    log.info("game library: %s", ", ".join(g.name for g in self._games) or "(none)")
                except Exception:
                    log.exception("game library scan failed")
                self._at = self.clock()
            return list(self._games)

    def running(self) -> Game | None:
        games = self.games()
        return match(games, self.procs()) if games else None

    def named(self, text: str) -> Game | None:
        """The installed game a phrase means ("red dead", "expedition 33", "gta")."""
        games, t = self.games(), (text or "").lower().strip()
        if not t:
            return None
        for g in games:
            n = g.name.lower()
            words = re.findall(r"[a-z0-9]+", n)
            short = "".join(w[0] for w in words if not w.isdigit())                # rdr
            numbered = short + "".join(w for w in words if w.isdigit())          # rdr2
            if t in n or n in t or t.replace(" ", "") in (short, numbered):
                return g
        if t in ("gta", "gta 5", "gta v", "gta five"):
            return next((g for g in games if g.name.lower().startswith("grand theft auto")), None)
        best = difflib.get_close_matches(t, [g.name.lower() for g in games], n=1, cutoff=0.6)
        return next((g for g in games if g.name.lower() == best[0]), None) if best else None

    def spoken(self) -> str:
        games = self.games()
        if not games:
            return "I don't see any games installed on this laptop."
        names = [g.name for g in games]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return f"{len(names)} game{'s' if len(names) != 1 else ''} installed: {listed}."
