# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.5.0 Height-Aware Aerial Combat AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.5.0 tall-target aerial attacks

- Detects tall targets by comparing the mob's hitbox height with the maid's height. The current threshold is at least 1.95 blocks and at least 0.40 blocks taller than the maid.
- At close-to-mid range, checks for enough ceiling clearance before launching the aerial move.
- Performs a two-stage jump with forward momentum through the target while starting the WOM jump attack in the same tick.
- Two-Hand uses **Ender Blaster Two-Hand Tishnaw**, WOM's dedicated two-handed jump attack.
- One-Hand uses its native **One-Hand Jumpkick**.
- The aerial attack is not used against ordinary-height mobs and has a short per-target combat cadence to prevent uncontrolled jump spam.

## 1.4.0 combat continuity fixes retained

- Suppresses TLM's independent follow-owner walk/teleport while the maid has an active combat target. The original restriction center/radius is restored when combat ends or the skill is disabled.
- Locks the current live target until it dies, is removed, or becomes allied, even if it moves beyond the initial 64-block detection radius.
- Chains the next WOM attack after the final attack-contact window, skipping the long non-damaging recovery tail.
- Removes the artificial reload trigger after eight shots.
- Detects incoming threats from nearby hostile mobs targeting the maid, including mobs that pause during their wind-up.
- Uses collision-aware lateral dodges and a short retreat impulse.

## Earlier mobility improvements

- Retains emergency double-jump recovery for genuine water, block, or pathfinding stalls.
- Uses block-collider-only line tracing with `Fluid.NONE`, so water itself does not block the shot while solid blocks do.
- Searches for reachable firing angles around blocked lines of sight.
- Uses controlled lateral movement during WOM attack animations rather than random repeated strafing.

## Combat behavior

- Detection radius for newly acquired targets: 64 blocks.
- Firing range: up to 48 blocks.
- Preferred range: around 22 blocks.
- Two-Hand uses Shoot 1–4 (including laser), directional/layed shots, Pistolero, and Auto 1–4/Tishnaw/Tomahawk.
- Two-Hand requires an Ender Blaster in both the maid's main hand and offhand.
- One-Hand retains shooting, dash, air-shot, jumpkick, and close-combat moves.

## Two-Hand equipment requirement

WOM 2.0.171 selects Two-Hand only when an Ender Blaster is equipped in **both the maid's main hand and offhand**. The patch reads WOM's resolved style rather than forcing an artificial Two-Hand style.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid. Equip Ender Blasters in both hands for Two-Hand and set the maid's task to Fight Mode.

## Build

GitHub Actions reconstructs the source archive, overlays the reviewed 1.5.0 combat controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.5.0` from the successful workflow run.

## Test status and limitations

Build success verifies compilation and reobfuscation, **not in-game behavior**. In-game testing is still required for hitbox alignment, the Tishnaw jump arc, ceiling clearance, target traversal, and animation transitions. The second jump impulse is a movement assist layered into WOM's native jump-attack animation; it cannot guarantee complete traversal through every mob hitbox or obstacle.
