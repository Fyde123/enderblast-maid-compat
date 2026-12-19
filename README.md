# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.7.0 Wall-Aware Melee, Safe Catch-Up and Fall Protection AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.7.0 melee obstruction, catch-up and fall protection

- Close-range melee combos require multi-height block-ray coverage across the target hitbox. If blocks obstruct most of the attack corridor, the maid does not start or chain a close-range attack.
- Emergency climb movement also refuses to start its close-range attack when that melee corridor is blocked.
- The controller searches reachable melee approach angles around the target to get around one- or two-block cover.
- When the target is more than 30 blocks away, the maid attempts a catch-up teleport to a verified safe position 2.8–6 blocks from the target. It never selects the target's occupied position.
- Catch-up placement requires a sturdy support block, clear maid-sized headroom, no fluid at the feet/head, and no nearby hazards such as lava, fire, cactus, magma, berry bushes, wither roses, powder snow, or campfires.
- A remembered combat target can remain locked up to 256 blocks so catch-up has time to act even when the maid was displaced far away.
- Emergency triple-jump recovery requires the maid to be grounded, sufficient headroom, and a safe landing surface ahead. It will not launch if the tested landing route has no safe ground or requires dropping more than one block.
- The three emergency vertical impulses are reduced and tightly timed to keep the jump arc below the usual fall-damage threshold.
- Tall-target aerial attacks also require a clear multi-height melee corridor and a safe landing route. Their second jump impulse is reduced and the cooldown is longer.
- Routine close-combat combos no longer select Tishnaw or Jumpkick. Those aerial moves are reserved for the dedicated tall-target attack, with safety checks.

## 1.6.0 obstruction and target-leash improvements

- Searches a wider 12-angle ring around the target at several heights instead of checking only eight flat positions.
- Uses safe intermediate approach positions when no firing angle is immediately reachable. It no longer uses the target's exact block position as a fallback.
- After combat, the maid walks back to the owner while owner-follow teleport is suppressed. The original follow restriction is restored only after she is close enough.
- During combat, the controller clears TLM's special going-to-breathe teleport flag while preserving the existing air-seeking navigation target.

## 1.5.0 tall-target aerial attacks

- Detects tall targets by comparing the mob's hitbox height with the maid's height.
- Two-Hand uses **Ender Blaster Two-Hand Tishnaw**.
- One-Hand uses its native **One-Hand Jumpkick**.
- The aerial attack keeps the WOM animation and a limited forward/vertical movement assist, subject to the 1.7.0 safety checks.

## 1.4.0 combat continuity fixes retained

- Suppresses TLM's independent follow-owner walk/teleport while the maid has an active combat target.
- Chains the next WOM attack after the final attack-contact window.
- Removes the artificial reload trigger after eight shots.
- Detects incoming threats during wind-up and uses collision-aware lateral dodges.

## Combat behavior

- Detection radius for newly acquired targets: 64 blocks.
- Firing range: up to 48 blocks.
- Preferred range: around 22 blocks.
- Two-Hand uses Shoot 1–4, directional/layed shots, Pistolero, and Auto 1–4/Tomahawk.
- Two-Hand requires an Ender Blaster in both the maid's main hand and offhand.
- One-Hand retains shooting, dash, air-shot, and close-combat moves.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid, then set her task to Fight Mode.

## Build and test status

GitHub Actions reconstructs the source archive, overlays the reviewed 1.7.0 controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.7.0` from the successful workflow run.

Build success verifies compilation and reobfuscation, **not in-game behavior**. In-game testing is still required for melee collision precision, safe teleport placement, jump trajectories, and fall-damage outcomes.