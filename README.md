# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.2.0 Stable Tactical AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.2.0 combat changes

- Removes routine vault/jump decisions from the combat loop. The maid no longer jumps simply because an enemy is close.
- Removes artificial post-shot and post-move timers. After WOM's current attack animation finishes, the controller selects its next attack on the first available server tick.
- Stops stale navigation when the maid enters a clear firing lane, preventing her from running around while shooting.
- Replaces random repeated strafing with a short lateral reposition only every few seconds at medium range.
- Adds block-collider-only line tracing with `Fluid.NONE`: water does not count as a wall, but solid blocks still block the shot.
- Uses TLM's active maid navigation. TLM swaps the maid to its amphibious navigator when swimming; blocked sight lines now trigger a search for a reachable angle around the target.
- Adds evasive movement only when a nearby hostile mob is targeting the maid and its relative velocity shows that it is closing in. It does not promise invulnerability; the sidestep is designed to reduce contact and the selected WOM evade/dash animation remains style-correct.
- Keeps Two-Hand and One-Hand styles separate. Two-Hand uses WOM's left/right evade shots; One-Hand uses its own dash animation rather than incorrectly playing a Two-Hand evade.
- Retains WOM's original animations and original server-side EnderBullet projectile behavior.

## Combat behavior

- Detection radius: 64 blocks.
- Firing range: up to 48 blocks.
- Preferred range: around 22 blocks.
- Two-Hand uses Shoot 1–4 (including laser), directional/layed shots, reload, Pistolero at appropriate mid-close range, and Auto 1–4/Tishnaw/Tomahawk at close range.
- Two-Hand does not routinely spam vaults or jumps.
- One-Hand's original shooting and close-combat moves remain supported.

## Two-Hand equipment requirement

WOM 2.0.171 selects Two-Hand only when an Ender Blaster is equipped in **both the maid's main hand and offhand**. The patch reads WOM's resolved style rather than forcing an artificial Two-Hand style.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

For testing:

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid. Equip Ender Blasters in both hands for Two-Hand and set the maid's task to Fight Mode.

## Build

GitHub Actions reconstructs the source archive, overlays the reviewed 1.2.0 combat controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.2.0` from the successful workflow run.

## Test status and limitations

Build success verifies compilation and reobfuscation, **not in-game behavior**. The revised controller reduces random movement and jump spam, improves water navigation/line-of-sight handling, and performs predictive lateral dodges. Please test underwater pathfinding, corner navigation, animation transitions, projectile behavior, and close-range dodges in a live Minecraft world.

The dodge is not guaranteed damage immunity: Epic Fight/WOM animation invulnerability frames (if any) are defined by the original mods. The AI only moves away based on an approaching hostile's target and velocity.
