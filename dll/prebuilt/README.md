# Bridge DLL for player releases

The binary checked into this source tree predates the PROFILE command.
Source installs require a local Release build. With the game and launcher
closed, back up any existing game-folder `version.dll` before installing.

```powershell
python setup.py build-dll
python setup.py install-dll
```

The release workflow packages its own build in this directory inside
the player zip. Players using that package do not need a compiler.
Keep binary refreshes separate from source changes.
