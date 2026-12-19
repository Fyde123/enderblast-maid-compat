# EF-TLM × Weapons of Miracles — Maid Ender Blast (Forge 1.20.1)

Version **1.8.0 Smooth Animation and Threat-Weighted Defense AI** targets Minecraft 1.20.1 Forge 47.4.4, Epic Fight 20.15.4, Touhou Little Maid 1.5.3, EpicFight × Touhou Little Maid 1.3.6, and Weapons of Miracles 2.0.171.

## 1.8.0 animation and defensive behavior

- Attack chains no longer cut immediately at the end of the final hit-contact window. The controller allows the current animation to reach its final recovery pose before starting the next move.
- WOM animation changes use an additional Epic Fight transition blend modifier to soften pose changes between attacks and evades.
- Lateral combat strafing eases into and out of movement instead of applying a sharp first-tick velocity impulse.
- Enemy threat analysis checks vanilla swing progress and Epic Fight's active AttackAnimation wind-up/contact phase via the enemy MobPatch, plus facing direction, closing velocity, target intent, and the mob's Attack Damage attribute.
- Aggressive mobs entering close melee reach are assessed even if their target assignment has not yet updated to the maid.
- Higher-damage attackers receive higher threat priority and a longer dodge reaction cooldown, reducing repeated evade-animation restarts during one attack.
- Dodge directions are checked for both collision clearance and a safe landing/support block. The maid avoids stepping off ledges merely to evade.

## 1.7.0 wall-aware melee and fall protection

- Close-range melee combos require multi-height block-ray coverage across the target hitbox. If blocks obstruct most of the attack corridor, the maid does not start or chain a close-range attack.
- Emergency climb movement also refuses to start its close-range attack when that melee corridor is blocked.
- The controller searches reachable melee approach angles around the target to get around one- or two-block cover.
- When the target is more than 30 blocks away, the maid attempts a catch-up teleport to a verified safe position 2.8–6 blocks from the target. It never selects the target's occupied position.
- Catch-up placement requires a sturdy support block, clear maid-sized headroom, no fluid at the feet/head, and no nearby hazards such as lava, fire, cactus, magma, berry bushes, wither roses, powder snow, or campfires.
- A remembered combat target can remain locked up to 256 blocks so catch-up has time to act.
- Emergency triple-jump recovery requires the maid to be grounded, sufficient headroom, and a safe landing surface ahead. Its vertical impulses are reduced.
- Tall-target aerial attacks require a clear multi-height melee corridor and a safe landing route. Routine close-combat combos do not select Tishnaw or Jumpkick.

## Earlier combat behavior retained

- Automatic target detection, Ender Blaster shooting, Two-Hand/One-Hand WOM moves, and water-aware navigation.
- Collision-aware evasions, wall-aware firing-position search, and suppression of TLM owner-follow teleport while fighting.
- Tall-target aerial attacks with a cautious movement assist and cooldown.
- Existing EnderBullet projectile spawning and original WOM attack animations.

## Combat behavior

- Detection radius for newly acquired targets: 64 blocks.
- Firing range: up to 48 blocks.
- Preferred range: around 22 blocks.
- Two-Hand requires an Ender Blaster in both the maid's main hand and offhand.
- The controller reads the resolved WOM holding style instead of forcing an artificial Two-Hand style.

## Skill book

Altar recipe: 1 Book + 1 Diamond + 1 Ender Pearl, Altar Power 1.0.

```mcfunction
/give @p ef_tlm_wom_compat:ender_blast_skill_book
```

Hold the book and right-click the maid, then set her task to Fight Mode.

## Build and test status

GitHub Actions reconstructs the source archive, overlays the reviewed 1.8.0 controller, and builds/reobfuscates with ForgeGradle. Download the artifact named `enderblast-maid-compat-1.8.0` from the successful workflow run.

Build success verifies compilation and reobfuscation, **not in-game behavior**. The mod cannot force the Minecraft client to render at 60 FPS: actual frame rate still depends on the client, graphics settings, mods, CPU, GPU, and display. This version targets smoother animation transitions and less abrupt AI movement, while in-game testing is still needed to assess the visible result. Attack Damage is used as a threat estimate; custom mob abilities can deal additional damage beyond that attribute.