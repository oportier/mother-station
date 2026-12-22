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

The same files let the web interface play sounds **in the browser** (🎧 buttons: sounds, alarms, the sound
of each alert) and play the sound of an alert when it reaches the browser.

On a development machine, a `config.toml` in the folder the station is started from is read before
`/etc/mother-station/config.toml`, for example:

```toml
library_dir = "../sound_e_animation"
```

Missing files are skipped (a warning is logged). A Mother that was never reset does not need a library.

Creating an original, freely licensed library is on the roadmap.
