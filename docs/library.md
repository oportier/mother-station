# Sound and animation library

A Mother keeps her sounds and animations in flash memory. A factory-reset Mother has lost them and
asks the server for them (library version `0`).

**Mother station ships no sounds or animations**: the original files belong to their authors. If you
own files you have the right to use, point `library_dir` (in `config.toml`) at a folder laid out like this:

```
library/
  sound/
    wakeup.wav  start.wav  asleep.wav  …   (one file per sound id, WAV 16 kHz mono)
  animation/
    idle.json  start.json  sleep.json  …   (one file per animation id)
```

Sound ids: `wakeup start asleep generic duck hawaii piano saxo xylo metalo ah hum mmm medication
teeth sleep presencein presenceout door down up water coffee temperature fridge check plant walk registration`.

Animation ids: `idle newstate nonetwork noplateform noregistration registration start upgrading demo wakeup sleep`.

The layout of the original package also works, with one folder per library version
(`sound/00102/wakeup.wav`, `animation/00103/idle.json`): the newest version that has the file is used.

## Getting the original package

The original Sen.se files are not part of this project. They are published by the
[freemother](https://github.com/ccarlo64/freemother) project (carlo64, 2018), from which you can fetch
them yourself, under your own responsibility: they remain the property of their authors.

From the `mother-station` folder (the `sound_e_animation/` folder it creates is ignored by git):

```
curl -L -o sound_e_animation.zip https://raw.githubusercontent.com/ccarlo64/freemother/d5ffdec4078525f90d4be4db868c2b4c1b7a1f9e/ver_11/sound_e_animation.zip
shasum -a 256 sound_e_animation.zip      # Linux: sha256sum sound_e_animation.zip
unzip sound_e_animation.zip
```

The fingerprint must be `61bbaa938d65f72089af9760707e83d0cd24c0ca27f028761715115e30afb0e3`
(31 sounds and 33 animations, a 1.2 MB archive). Then:

- on a Pi or a Linux computer: `sudo bash deploy/install.sh … --library sound_e_animation`;
- on a Mac: `library_dir = "./sound_e_animation"` in `config.toml`, then restart the station.

The same files let the web interface play sounds **in the browser** (🎧 buttons: sounds, alarms, the sound
of each alert) and play the sound of an alert when it reaches the browser.

On a development machine, a `config.toml` in the folder the station is started from is read before
`/etc/mother-station/config.toml`, for example:

```toml
library_dir = "../sound_e_animation"
```

Missing files are skipped (a warning is logged). A Mother that was never reset does not need a library.

Creating an original, freely licensed library is on the roadmap.
