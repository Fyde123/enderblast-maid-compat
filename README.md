# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.6.0 Target-Aware Obstacle Combat AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.6.0 obstruction, leash, and climbing fixes

- Requires clear block-only sight to both the target's body and eye line before starting a new attack.
- If the line is blocked, the maid searches a wider 12-angle ring around the target at several heights, instead of checking only eight flat positions at the target's Y level.
- If no firing angle is immediately reachable, it searches for a safe intermediate position around the target. It no longer uses the target's exact block position as a fallback destination.
- During a blocked approach, the maid can perform a three-stage upward climb after a real collision or pathfinding stall. It checks headroom first and does not start an airborne shot into the wall it is trying to climb.
- Newly acquired targets remain limited to 64 blocks. A locked target is released if it gets more than 80 blocks from the maid, and combat is abandoned if the maid gets more than 96 blocks from the owner.
- After combat, the maid walks back to the owner while owner-follow teleport is suppressed. The original follow restriction is restored only after she is close enough, avoiding a sudden long-distance return teleport.
- During combat, the controller also clears TLM's special going-to-breathe teleport flag while preserving the existing air-seeking navigation target.

## 1.5.0 tall-target aerial attacks

- Detects tall targets by comparing the mob's hitbox height with the maid's height. The threshold is at least 1.95 blocks and at least 0.40 blocks taller than the maid.
- At close-to-mid range, checks for enough ceiling clearance before launching the aerial move.
- Performs a two-stage jump with forward momentum through the target while starting the WOM jump attack in the same tick.
- Two-Hand uses **Ender Blaster Two-Hand Tishnaw**.
- One-Hand uses its native **One-Hand Jumpkick**.
- The aerial attack is not used against ordinary-height mobs and has a cooldown to prevent uncontrolled jump spam.

## 1.4.0 combat continuity fixes retained

- Suppresses TLM's independent follow-owner walk/teleport while the maid has an active combat target.
- Chains the next WOM attack after the final attack-contact window, skipping the long non-damaging recovery tail.
- Removes the artificial reload trigger after eight shots.
- Detects incoming threats from nearby hostile mobs targeting the maid, including mobs that pause during their wind-up.
- Uses collision-aware lateral dodges and a short retreat impulse.

## Earlier mobility improvements

- Uses block-collider-only line tracing with `Fluid.NONE`, so water itself does not block the shot while solid blocks do.
- Uses controlled lateral movement during WOM attack animations rather than random repeated strafing.
- Keeps the existing emergency double-jump recovery and water-aware navigation.
- Retains the original WOM projectile and animation logic.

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

GitHub Actions reconstructs the source archive, overlays the reviewed 1.6.0 combat controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.6.0` from the successful workflow run.

## Test status and limitations

Build success verifies compilation and reobfuscation, **not in-game behavior**. In-game testing is still required for the new firing-angle search, wall traversal, triple-jump timing, return-to-owner pathing, and TLM interaction. When a shot is already in progress and an obstacle suddenly moves between the maid and target, that animation may finish; the controller will not start the next attack while the line is blocked.
