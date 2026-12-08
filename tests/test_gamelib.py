"""The installed game library (gamelib.py): launcher files -> games, running process -> game."""
import json

from sanae.gamelib import Game, Library, acf_values, epic_games, library_paths, match, steam_games, xbox_games

VDF = '''"libraryfolders"
{
	"0"
	{
		"path"		"%s"
		"apps" { "228980" "1" }
	}
}'''


def acf(appid, name, inst):
    return f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{inst}"\n}}\n'


def test_steam_libraries_and_manifests(tmp_path):
    root, other = tmp_path / "Steam", tmp_path / "D" / "SteamLibrary"
    for lib in (root, other):
        (lib / "steamapps").mkdir(parents=True)
    (root / "steamapps" / "libraryfolders.vdf").write_text(VDF % str(other).replace("\\", "\\\\"))
    (root / "steamapps" / "appmanifest_1174180.acf").write_text(acf(1174180, "Red Dead Redemption 2", "Red Dead Redemption 2"))
    (root / "steamapps" / "appmanifest_228980.acf").write_text(acf(228980, "Steamworks Common Redistributables", "Steamworks Shared"))
    (other / "steamapps" / "appmanifest_1903340.acf").write_text(acf(1903340, "Clair Obscur: Expedition 33", "Expedition 33"))
    games = steam_games(str(root))
    assert [g.name for g in games] == ["Red Dead Redemption 2", "Clair Obscur: Expedition 33"]
    assert games[1].folder.endswith("Expedition 33") and games[1].store == "steam" and games[1].id == "1903340"
    assert acf_values(acf(1, "A", "B"))["installdir"] == "B"
    assert library_paths(VDF % r"C:\\Steam") == [r"C:\Steam"]


def test_epic_and_xbox(tmp_path):
    (tmp_path / "m").mkdir()
    (tmp_path / "m" / "a.item").write_text(json.dumps({"DisplayName": "Hades", "InstallLocation": "D:/Epic/Hades",
                                                        "AppName": "Min", "AppCategories": ["public", "games"]}))
    (tmp_path / "m" / "b.item").write_text(json.dumps({"DisplayName": "Unreal Engine", "InstallLocation": "D:/UE",
                                                        "AppCategories": ["engines"]}))
    assert [g.name for g in epic_games(tmp_path / "m")] == ["Hades"]
    (tmp_path / "XboxGames" / "Forza Horizon 5" / "Content").mkdir(parents=True)
    (tmp_path / "XboxGames" / "GameSave").mkdir()
    assert [g.name for g in xbox_games([str(tmp_path)])] == ["Forza Horizon 5"]


def test_running_game_is_any_process_in_its_folder_but_not_launchers():
    common = "C:/Program Files (x86)/Steam/steamapps/common/"      # normpath turns / into \ on Windows
    games = [Game("Red Dead Redemption 2", common + "Red Dead Redemption 2", "steam"),
             Game("Clair Obscur: Expedition 33", common + "Expedition 33", "steam"),
             Game("Minecraft", exe="Minecraft.Windows.exe")]
    stub = [("PlayRDR2.exe", common + "Red Dead Redemption 2/PlayRDR2.exe"), ("chrome.exe", "C:/chrome.exe")]
    assert match(games, stub) is None                                     # the launcher stub alone isn't the game
    deep = [("SandFall-Win64-Shipping.exe", common + "Expedition 33/Sandfall/Binaries/Win64/SandFall-Win64-Shipping.exe")]
    assert match(games, deep).name == "Clair Obscur: Expedition 33"
    assert match(games, [("RDR2.exe", common.lower() + "red dead redemption 2/RDR2.exe")]).name == "Red Dead Redemption 2"
    assert match(games, [("Minecraft.Windows.exe", "")]).name == "Minecraft"
    assert match(games, [("RDR2.exe", common + "Red Dead Redemption 2 Mods/RDR2.exe")]) is None   # a sibling folder


def test_library_rescans_names_and_speaks():
    t = [0.0]
    scans = []
    lib = Library(scanner=lambda: scans.append(1) or [Game("Red Dead Redemption 2", "x"), Game("Grand Theft Auto V Enhanced", "y"),
                                                       Game("Clair Obscur: Expedition 33", "z")],
                  every_s=100, procs=lambda: [], clock=lambda: t[0])
    assert lib.named("red dead").name == "Red Dead Redemption 2" and lib.named("RDR 2").name == "Red Dead Redemption 2"
    assert lib.named("gta").name.startswith("Grand Theft") and lib.named("expedition 33").name.startswith("Clair")
    assert lib.named("minecraft") is None and lib.running() is None
    assert lib.spoken() == ("3 games installed: Red Dead Redemption 2, Grand Theft Auto V Enhanced and "
                            "Clair Obscur: Expedition 33.")
    assert len(scans) == 1
    t[0] = 200
    lib.games()
    assert len(scans) == 2
