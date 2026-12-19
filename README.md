# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.4.0 Combat Continuity AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.4.0 combat fixes

- Suppresses TLM's independent follow-owner walk/teleport while the maid has an active combat target. The original restriction center/radius is restored when combat ends or the skill is disabled. The emergency owner teleport threshold during combat is moved to approximately 1,026 blocks.
- Locks the current live target until it dies, is removed, or becomes allied, even if it moves beyond the initial 64-block detection radius. A nearby next hostile is scanned almost immediately after a kill.
- Chains the next WOM attack after the final attack-contact window, skipping the long non-damaging recovery tail. This preserves the real hit frames rather than cutting off an attack before it can connect.
- Removes the artificial reload trigger after eight shots, which had inserted an unnecessary pause into the autonomous sequence. WOM's native attack and projectile animations remain responsible for their own damage behavior.
- Detects incoming threats from all nearby hostile mobs targeting the maid. The dodge considers attack-swing progress, facing direction, and approach velocity, so it can react when a mob stops moving during its wind-up.
- Uses collision-aware lateral dodges with a short retreat impulse; it checks both sides and falls back away from the attacker if both are blocked.
- Retains the 1.3.0 emergency double-jump recovery, aquatic line-of-sight handling, and controlled strafe movement.

## Combat behavior

- Detection radius: 64 blocks.
- Firing range: up to 48 blocks.
- Preferred range: around 22 blocks.
- Two-Hand uses Shoot 1–4 (including laser), directional/layed shots, Pistolero at appropriate mid-close range, and Auto 1–4/Tishnaw/Tomahawk at close range.
- Two-Hand requires an Ender Blaster in both the maid's main hand and offhand.
- One-Hand retains its shooting, dash, air-shot, and close-combat moves.
- Emergency double-jumps occur only after a genuine water, block, or pathfinding stall.

## Two-Hand equipment requirement

WOM 2.0.171 selects Two-Hand only when an Ender Blaster is equipped in **both the maid's main hand and offhand**. The patch reads WOM's resolved style rather than forcing an artificial Two-Hand style.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid. Equip Ender Blasters in both hands for Two-Hand and set the maid's task to Fight Mode.

## Build

GitHub Actions reconstructs the source archive, overlays the reviewed 1.4.0 combat controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.4.0` from the successful workflow run.

## Test status and limitations

Build success verifies compilation and reobfuscation, **not in-game behavior**. The owner-follow suppression, animation contact chaining, and predictive dodges still require live Minecraft testing. Attack animations that do not expose an Epic Fight `AttackAnimation` contact phase will keep their native full duration. Dodge movement reduces the chance of being hit but cannot guarantee invulnerability against every mob, hitbox, projectile, or latency condition.
