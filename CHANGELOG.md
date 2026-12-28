# Changelog

Every release's section is its GitHub Release notes and its Nexus changelog (`tools/package.sh`). Add a
`## <version>` section before tagging `v<version>`.

## 0.3.1

- Works with Cyberpunk 2077 2.51: 0.3.0 stopped the game at startup there ("Failed to find the address
  for the hash 4201325776"). Needs game 2.51 with NightCoop 0.2.3 or later and, for the menu, Cyber
  Engine Tweaks 1.39 or later. For game 2.5 keep VoiceChat 0.3.0.
- RED4ext showed the version as 0.2.0: it now shows the real one.

## 0.3.0

- Lip sync: characters move their mouth with the voice, through the game's own face rig, tuned on
  the game's own lipsync (partners' characters, and your V in mirrors and photo mode). Off in Environment >
  Mouth. Adds `archive/pc/mod/VoiceChatFace.archive`.

## 0.2.0

- First public release: proximity voice for NightCoop co-op, voice over NightCoop's SDK (nothing to set up).
- Walls, doors and openings, room reverb, optional realistic acoustics with Valve's Steam Audio.
- Shouting carries further, game noise covers distant voices.
- Party radio at any distance.
- Echo cancellation and noise suppression (classic or AI/RNNoise), push-to-talk or open mic.
- End-to-end encrypted voice; manual mode with an optional relay server and random room codes.
- Guided setup, CET menu, HUD icon, diagnostics (who has the mod, voice latency and loss, push-to-talk keys
  NightCoop also uses). English and Italian.
